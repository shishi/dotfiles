#!/usr/bin/env python3
"""Append Kata lifecycle metadata and observe native CLI usage."""

import argparse
import datetime
import json
import math
import os
from pathlib import Path
import re
import sys
import time


IDENTIFIER = re.compile(r'[A-Za-z0-9_.:@+-]{1,128}\Z')
MODEL_IDENTIFIER = re.compile(r'[A-Za-z0-9_.:@+-]+(?:/[A-Za-z0-9_.:@+/-]+)?\Z')
IDENTIFIERS = {
    'task_id', 'run_id', 'parent_run_id', 'session_id', 'parent_session_id', 'event_id',
    'agent_run_id', 'reasoning', 'kata_version', 'upstream_commit',
    'context_mode', 'config', 'playbook',
}
IDENTIFIER_LISTS = {'skills', 'steps', 'child_run_ids', 'actual_models', 'review_target_ids'}
COUNTS = {'retries', 'reworks', 'agent_launches'}
TIMES = {'started_at', 'finished_at', 'duration_seconds', 'observed_at'}
TOKEN_FIELDS = {
    'input_tokens', 'output_tokens', 'cached_input_tokens', 'cache_read_input_tokens',
    'cache_creation_input_tokens', 'cache_write_input_tokens', 'reasoning_tokens', 'total_tokens',
}
USAGE_COUNTS = TOKEN_FIELDS | {'api_calls'}
USAGE_COSTS = {'api_cost_usd', 'estimated_cost_usd'}
SOURCES = {'measured', 'estimated', 'unavailable'}
VERDICTS = {'pass', 'fail', 'unavailable'}
STATES = {'running', 'done', 'partial', 'blocked', 'error', 'cancelled', 'unknown'}
SESSION_ENV = {'claude': 'CLAUDE_CODE_SESSION_ID', 'codex': 'CODEX_THREAD_ID'}


def identifier(value):
    return value if isinstance(value, str) and IDENTIFIER.fullmatch(value) else None


def model_identifier(value):
    return value if isinstance(value, str) and len(value) <= 128 and MODEL_IDENTIFIER.fullmatch(value) else None


def choice(value, choices):
    return value if isinstance(value, str) and value in choices else None


def count(value):
    return value if type(value) is int and value >= 0 else None


def number(value):
    if type(value) is int and value >= 0:
        return value
    return value if type(value) is float and math.isfinite(value) and value >= 0 else None


def fields(obj, keys, parse):
    if not isinstance(obj, dict):
        return {}
    return {key: value for key in keys if (value := parse(obj.get(key))) is not None}


def scrub(event):
    out = {**fields(event, IDENTIFIERS, identifier), **fields(event, {'model'}, model_identifier),
           **fields(event, COUNTS, count),
           **fields(event, TIMES, number)}
    for key in IDENTIFIER_LISTS:
        if isinstance(event.get(key), list):
            parse = model_identifier if key == 'actual_models' else identifier
            out[key] = list(dict.fromkeys(value for value in event[key] if parse(value)))[:128]
    for key, choices in (
        ('harness', {'claude', 'codex', 'agy', 'opencode'}), ('status', STATES), ('acceptance', VERDICTS),
        ('observation', {'hook'}),
    ):
        out.update(fields(event, {key}, lambda value: choice(value, choices)))
    if isinstance(usage := event.get('usage'), dict):
        out['usage'] = {**fields(usage, USAGE_COUNTS, count), **fields(usage, USAGE_COSTS, number),
                        **fields(usage, {'source'}, lambda value: choice(value, SOURCES)),
                        **fields(usage, {'kind'}, lambda value: choice(value, {'cumulative', 'incremental'}))}
    if isinstance(review := event.get('review_gate'), dict) and count(review.get('attempt')):
        out['review_gate'] = {'attempt': review['attempt'],
                              **fields(review, {'target_id'}, identifier),
                              **fields(review, {'spec', 'correctness'}, lambda value: choice(value, VERDICTS))}
    if isinstance(tests := event.get('tests'), dict):
        out['tests'] = {**fields(tests, {'passed', 'failed'}, count),
                        **fields(tests, {'status'}, lambda value: choice(value, VERDICTS))}
    return out


def read_config(name, fallback):
    root = Path(__file__).resolve().parent.parent
    for path in (root / 'policies' / name, root / fallback):
        try:
            value = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(value, dict):
                return value
        except (OSError, ValueError):
            continue
    return {}


def jsonl(path, markers=()):
    with path.open(encoding='utf-8', errors='replace') as stream:
        for line in stream:
            if markers and not any(marker in line for marker in markers):
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                yield record


def timestamp(value):
    if isinstance(value, str):
        try:
            parsed = datetime.datetime.fromisoformat(value.replace('Z', '+00:00'))
            if parsed.utcoffset() is not None:
                return parsed.timestamp()
        except (ValueError, OverflowError):
            pass
    return number(value)


def codex_usage(rows, start, end, session):
    baseline = {}
    latest = {}
    metadata = {}
    identity = None
    first = None
    for row in rows:
        payload = row.get('payload')
        if not isinstance(payload, dict):
            continue
        if row.get('type') == 'session_meta':
            identity = payload.get('id')
        moment = timestamp(row.get('timestamp'))
        if moment is None or (end is not None and moment > end):
            continue
        if row.get('type') == 'turn_context':
            metadata.update(fields(payload, {'model'}, model_identifier))
            metadata.update(fields(payload, {'effort'}, identifier))
        if payload.get('type') != 'token_count':
            continue
        info = payload.get('info')
        if not isinstance(info, dict):
            continue
        total = info.get('total_token_usage')
        if not isinstance(total, dict):
            continue
        usage = fields(total, TOKEN_FIELDS, count)
        if (reasoning := count(total.get('reasoning_output_tokens'))) is not None:
            usage['reasoning_tokens'] = reasoning
        if not usage:
            continue
        if moment < start:
            baseline = usage
        else:
            if first is None:
                first = moment
            previous = latest or baseline
            if any(value < previous.get(key, 0) for key, value in usage.items()):
                return {}, metadata, first
            latest = usage
    if identity not in (None, session):
        return {}, {}, None
    delta = {key: value - baseline.get(key, 0) for key, value in latest.items()
             if not baseline or key in baseline}
    return delta, metadata, first


def claude_usage(rows, start, end, agent):
    messages = {}
    for row in rows:
        if row.get('type') != 'assistant' or row.get('agentId') not in (None, agent):
            continue
        if agent is None and row.get('isSidechain'):
            continue
        message = row.get('message')
        moment = timestamp(row.get('timestamp'))
        if not isinstance(message, dict) or moment is None or (end is not None and moment > end):
            continue
        message_id = message.get('id') or row.get('requestId')
        usage = fields(message.get('usage'), TOKEN_FIELDS, count)
        if not isinstance(message_id, str) or not usage:
            continue
        first = messages.get(message_id, (moment, {}, {}))[0]
        metadata = fields(message, {'model'}, model_identifier)
        if effort := identifier(row.get('effort')):
            metadata['effort'] = effort
        messages[message_id] = min(first, moment), usage, metadata
    selected = [(moment, usage, metadata) for moment, usage, metadata in messages.values() if moment >= start]
    if not selected:
        return {}, {}, None
    keys = set.intersection(*(set(usage) for _, usage, _ in selected))
    totals = {key: sum(usage[key] for _, usage, _ in selected) for key in keys}
    totals['api_calls'] = len(selected)
    metadata = dict(selected[-1][2])
    models = sorted({meta['model'] for _, _, meta in selected if 'model' in meta})
    if len(models) > 1:
        metadata['model'] = 'multiple'
        metadata['actual_models'] = models
    return totals, metadata, min(moment for moment, _, _ in selected)


def child_transcript(harness, payload, native_id):
    if hint := payload.get('agent_transcript_path'):
        return Path(hint).expanduser()
    if harness == 'codex':
        path = Path(payload.get('transcript_path') or '')
        if path.name.endswith(f'-{native_id}.jsonl'):
            return path
        root = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'sessions'
        return next(root.rglob(f'rollout-*-{native_id}.jsonl'), None)
    return None


def hook_event(harness, payload, path, now):
    name = payload.get('hook_event_name')
    session = identifier(payload.get('session_id'))
    if not session:
        return None
    if name not in ('Stop', 'SubagentStart', 'SubagentStop') or not path.is_file():
        return None

    runs = {}
    for record in jsonl(path):
        if run_id := record.get('run_id'):
            runs.setdefault(run_id, {}).update(record)
    child = name in ('SubagentStart', 'SubagentStop')
    agent = identifier(payload.get('agent_id')) if child else None
    if child and not agent:
        return None
    parents = [run for run in runs.values() if run.get('session_id') == session
               and runs.get(run.get('parent_run_id'), {}).get('session_id') != session
               and run.get('harness') == harness and number(run.get('started_at')) is not None]
    native = [run for run in runs.values() if child and run.get('session_id') == agent
              and run.get('harness') == harness and run.get('parent_run_id')]
    if native and native[-1]['parent_run_id'] in runs:
        parent = runs[native[-1]['parent_run_id']]
    elif parents:
        parent = max(parents, key=lambda run: run['started_at'])
    else:
        return None
    if not child and parent.get('finished_at') is not None and parent.get('observed_at', 0) >= parent['finished_at']:
        return None

    if child:
        run_id = native[-1]['run_id'] if native else f'{harness}:{agent}'
        if name == 'SubagentStart' and parent.get('finished_at') is not None:
            return None
        transcript = child_transcript(harness, payload, agent) if name == 'SubagentStop' else None
    else:
        run_id = parent['run_id']
        transcript = Path(payload.get('transcript_path') or '').expanduser()

    start = runs.get(run_id, {}).get('started_at', parent['started_at'])
    end = None if child else parent.get('finished_at')
    usage, metadata, first = {}, {}, None
    if transcript and transcript.is_file():
        try:
            if harness == 'codex':
                rows = jsonl(transcript, ('"token_count"', '"turn_context"', '"session_meta"'))
                usage, metadata, first = codex_usage(rows, start, end, agent or session)
            else:
                usage, metadata, first = claude_usage(jsonl(transcript, ('"assistant"',)), start, end, agent)
        except OSError:
            pass
    if child and not native and parent.get('finished_at') is not None:
        if first is None or first > parent['finished_at']:
            return None
    event = {'run_id': run_id, 'harness': harness, 'session_id': agent or session,
             'observed_at': now, 'observation': 'hook'}
    if name != 'SubagentStart':
        event['usage'] = {**usage, 'kind': 'cumulative', 'source': 'measured' if usage else 'unavailable'}
    if 'model' in metadata:
        event['model'] = metadata['model']
    if 'actual_models' in metadata:
        event['actual_models'] = metadata['actual_models']
    if 'effort' in metadata:
        event['reasoning'] = metadata['effort']
    if child:
        role = identifier(payload.get('agent_type'))
        if role and role.removeprefix('kata:') in ('kata-agent', 'comment-sicko'):
            event['skills'] = [role.removeprefix('kata:')]
        event.update(parent_run_id=parent['run_id'], parent_session_id=session,
                     started_at=runs.get(run_id, {}).get('started_at', first or now))
        if name == 'SubagentStop':
            event['finished_at'] = now
    return event


def append_event(path, event, now):
    version = read_config('upstream.json', 'upstream.json')
    event.setdefault('kata_version', version.get('kataVersion') or os.environ.get('KATA_VERSION'))
    event.setdefault('upstream_commit', version.get('commit') or os.environ.get('KATA_UPSTREAM_COMMIT'))
    if 'session_id' not in event and event.get('harness') in SESSION_ENV and not event.get('parent_run_id'):
        event['session_id'] = os.environ.get(SESSION_ENV[event['harness']])
    event = scrub(event)
    if not event.get('run_id'):
        raise ValueError('run_id is required')
    if event.get('status') == 'running':
        event.setdefault('started_at', now)
    elif event.get('status') in STATES - {'unknown'} and not event.get('observation'):
        event.setdefault('finished_at', now)
    if 'started_at' in event and 'finished_at' in event:
        duration = event['finished_at'] - event['started_at']
        if duration >= 0:
            event.setdefault('duration_seconds', duration)
    event['recorded_at'] = now
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    line = (json.dumps(event, ensure_ascii=False, sort_keys=True, allow_nan=False) + '\n').encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(line)


def main():
    parser = argparse.ArgumentParser(description='Append one Kata measurement event as JSONL.')
    parser.add_argument('--file')
    parser.add_argument('--json', help='event JSON (default: read stdin)')
    parser.add_argument('--hook', choices=SESSION_ENV, help='consume a native CLI hook payload from stdin')
    args = parser.parse_args()
    if args.hook == 'codex':
        print('{}')
    measurement = read_config('models.json', 'profiles.json').get('measurement', {})
    if measurement.get('enabled') is False:
        return 0
    path = Path(args.file or os.environ.get('KATA_EVENTS') or measurement.get('eventsFile')
                or '~/.local/state/kata/events.jsonl').expanduser()
    try:
        event = json.loads(args.json if args.json is not None else sys.stdin.read())
        if not isinstance(event, dict):
            raise ValueError('expected a JSON object')
        now = time.time()
        if args.hook:
            event = hook_event(args.hook, event, path, now)
        if event is not None:
            append_event(path, event, now)
    except (OSError, TypeError, ValueError):
        print('kata-record: measurement event could not be recorded.', file=sys.stderr)
        return 0 if args.hook else 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
