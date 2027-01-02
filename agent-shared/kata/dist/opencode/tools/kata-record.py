#!/usr/bin/env python3
"""Append Kata lifecycle metadata and observe native CLI usage."""

import argparse
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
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
SESSION_ENV = {'claude': 'CLAUDE_CODE_SESSION_ID', 'codex': 'CODEX_THREAD_ID',
               'agy': 'ANTIGRAVITY_CONVERSATION_ID', 'opencode': 'OPENCODE_SESSION_ID'}
CHANGE_PLAYBOOKS = {'feature', 'bug-fix', 'refactoring', 'perf-issue', 'hillclimb',
                    'authoring-a-skill', 'visual-parity', 'prototype', 'shipping', 'autopilot-full',
                    'autopilot-stack'}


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


def transcript_event(value, run):
    session = run['session_id']
    harness = run['harness']
    path = Path(value['evidence']).resolve()
    if harness == 'codex':
        root = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'sessions'
    elif harness == 'claude':
        root = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude') / 'projects'
    elif harness == 'agy':
        root = Path.home() / '.gemini/antigravity-cli/brain'
        if path != root.resolve() / session / '.system_generated/logs/transcript.jsonl':
            return
    else:
        return
    if not path.is_relative_to(root.resolve()) or not path.is_file() or not count(value.get('line')):
        return
    with path.open('rb') as stream:
        for index, line in enumerate(stream, 1):
            if index == 1 and harness == 'codex':
                header = json.loads(line)
                if header.get('type') != 'session_meta' or header['payload']['id'] != session:
                    return
            if index == value['line']:
                row = json.loads(line)
                if harness == 'claude':
                    parent = run.get('parent_session_id')
                    if row.get('sessionId') != (parent or session) or row.get('agentId') != (session if parent else None):
                        return
                return row


def opencode_event(value, run):
    data = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')
    path = data / 'opencode/opencode.db'
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        row = db.execute("""SELECT data FROM session_part WHERE session_id=? AND message_id=?
                            AND call_id=? AND type='tool'""",
                         (run['session_id'], value['message_id'], value['call_id'])).fetchone()
    finally:
        db.close()
    if row:
        return json.loads(row[0])


def command_result(value, run):
    harness = run['harness']
    if harness == 'opencode':
        item = opencode_event(value, run)
        if item and item['name'] == 'shell' and item['state']['status'] == 'completed':
            state = item['state']
            return (item['time']['ran'] / 1000, state['metadata']['exit'], state['content'], state['input'])
        return
    row = transcript_event(value, run)
    if not row:
        return
    moment = timestamp(row.get('timestamp', row.get('created_at')))
    if harness == 'codex' and row.get('type') == 'event_msg':
        payload = row['payload']
        item = payload.get('item', {})
        if payload['type'] == 'item_completed' and item.get('type') == 'CommandExecution':
            if item['status'] in ('completed', 'failed') and (item['status'] == 'completed') == (item['exit_code'] == 0):
                duration = item.get('duration') or {}
                start = moment - duration.get('secs', 0) - duration.get('nanos', 0) / 1e9
                return start, item['exit_code'], item['aggregated_output'], item['command']
    if harness == 'agy' and row.get('type') == 'GENERIC' and row.get('status') == 'DONE':
        return moment, row['exit_code'], row['content'], row['step_index']
    if harness == 'claude' and row.get('type') == 'user':
        result = row['toolUseResult']
        if result.get('backgroundTaskId') or result.get('interrupted') or result.get('returnCodeInterpretation'):
            return
        parts = row['message']['content']
        if len(parts) == 1 and parts[0]['type'] == 'tool_result' and not parts[0].get('is_error'):
            return moment, None, result['stdout'] + result['stderr'], parts[0]['tool_use_id']


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def target_digest(targets, moment):
    if not isinstance(targets, list) or not targets:
        return
    digest = hashlib.sha256()
    for name in targets:
        path = Path(name).resolve()
        if not path.is_file():
            return
        with path.open('rb') as stream:
            version = hashlib.sha256()
            for chunk in iter(lambda: stream.read(65536), b''):
                version.update(chunk)
            stat = os.fstat(stream.fileno())
            if stat.st_mtime > moment or stat.st_ctime > moment:
                return
        digest.update(fingerprint([str(path), version.hexdigest()]).encode())
    return digest.hexdigest()


def check_result(value, runs, root, key):
    unavailable = {'status': 'unavailable'}
    if not isinstance(value, dict) or value.get('status') != 'pass':
        return {'status': 'fail'} if isinstance(value, dict) and value.get('status') == 'fail' else unavailable
    try:
        source = value.get('source_run_id', root)
        run = runs[source]
        if source != root and run.get('parent_run_id') != root:
            return unavailable
        if key in runs[root].get('independent_checks', ()) and run.get('session_id') == runs[root]['session_id']:
            return unavailable
        observed = command_result(value, run)
        if not observed:
            return unavailable
        moment, code, output, command = observed
        if run['harness'] != 'claude' and type(code) != int:
            return unavailable
        if not runs[root]['registered'][key] <= moment <= time.time():
            return unavailable
        if not code and not output:
            return unavailable
        version = target_digest(value.get('targets'), moment)
        if not version:
            return unavailable
        outcome = {'exit_code': code} if code is not None else {'tool_status': 'completed'}
        return {**outcome, 'status': 'fail' if code else 'pass', 'observed_at': moment,
                'sha256': fingerprint(output), 'target_sha256': version,
                'execution_sha256': fingerprint(command), 'source_run_id': source}
    except (OSError, TypeError, AttributeError, KeyError, ValueError, sqlite3.Error):
        return unavailable


def pause_record(value, status, run):
    if not isinstance(value, dict) or status not in ('cancelled', 'blocked'):
        return
    try:
        row = transcript_event(value, run)
        if not row or not run.get('resumed_at', run['recorded_at']) <= timestamp(row.get('timestamp')) <= time.time():
            return
        reason = value.get('reason')
        if run['harness'] == 'codex' and row.get('type') == 'event_msg':
            payload = row['payload']
            if status == 'cancelled' and reason == 'user_stop':
                if payload.get('type') == 'turn_aborted' and payload.get('reason') == 'interrupted':
                    return {'reason': reason, 'sha256': fingerprint(row)}
            if status == 'blocked' and reason == 'approval_required':
                if payload.get('type') in ('exec_approval_request', 'apply_patch_approval_request'):
                    return {'reason': reason, 'sha256': fingerprint(row)}
        if run['harness'] == 'claude' and status == 'blocked' and reason == 'authentication_required':
            if row.get('isApiErrorMessage') is True and row.get('apiErrorStatus') == 401:
                return {'reason': reason, 'sha256': fingerprint(row)}
    except (OSError, TypeError, AttributeError, KeyError, ValueError):
        return


def change_runs(path):
    runs = {}
    if not path.is_file():
        return runs
    for event in jsonl(path):
        run_id = identifier(event.get('run_id'))
        if not run_id:
            continue
        run = runs.setdefault(run_id, {})
        for field in ('task_id', 'session_id', 'parent_session_id', 'harness', 'playbook', 'recorded_at'):
            if field in event:
                run.setdefault(field, event[field])
        if 'review_target_ids' in event:
            run.setdefault('targets', set()).update(event['review_target_ids'])
        if review := event.get('review_gate'):
            run.setdefault('reviews', {})[review.get('target_id')] = (review, event.get('recorded_at', 0))
        if 'verified_checks' in event:
            run.setdefault('verified', {}).update(event['verified_checks'])
        if event.get('status') == 'running' and 'recorded_at' in event:
            run['resumed_at'] = event['recorded_at']
        if 'required_checks' not in run and event.get('parent_run_id'):
            run['parent_run_id'] = event['parent_run_id']
        if 'required_checks' not in event:
            if 'status' in event and 'required_checks' not in run:
                run['status'] = event['status']
            continue
        run.setdefault('required_checks', set()).update(event['required_checks'])
        registered = run.setdefault('registered', {})
        for key in event['required_checks']:
            registered.setdefault(key, event['recorded_at'])
        independent = run.setdefault('independent_checks', set())
        for key in (set(event.get('independent_checks', ())) - independent) | set(event.get('reopened_checks', ())):
            independent.add(key)
            run.get('checks', {}).pop(key, None)
            run.get('verified', {}).pop(key, None)
            registered[key] = event['recorded_at']
        if 'status' in event:
            run['status'] = event['status']
            run['decision_at'] = event['recorded_at']
            run['pause'] = event.get('pause')
            run['issues'] = event.get('issues', [])
        if 'checks' in event:
            run['checks'] = event['checks']
    return runs


def outstanding(required, checks):
    statuses = {key: checks.get(key, {}).get('status', 'missing') for key in sorted(required)}
    return {key: status for key, status in statuses.items() if status != 'pass'}


def reconcile_checks(path, event, raw):
    closing = event.get('status') in STATES - {'unknown', 'running'}
    starting = event.get('status') == 'running'
    if not (starting or closing or 'checks' in raw or 'required_checks' in raw or 'independent_checks' in raw or 'verified_checks' in raw):
        return
    runs = change_runs(path)
    prior = runs.get(event['run_id'], {})
    if 'independent_checks' in raw and prior.get('task_id') and not prior.get('parent_run_id'):
        for run_id, run in reversed(runs.items()):
            if run.get('task_id') == prior['task_id'] and 'required_checks' in run and not run.get('parent_run_id'):
                if run_id != event['run_id']:
                    if closing or 'checks' in raw or 'verified_checks' in raw:
                        raise ValueError('register findings separately on the current run')
                    event['run_id'], prior = run_id, run
                break
    if 'verified_checks' in raw:
        proofs = raw['verified_checks']
        if not isinstance(proofs, dict) or not proofs or raw.keys() - {'run_id', 'verified_checks', 'kata_version', 'upstream_commit'}:
            raise ValueError('expected a separate verification event')
        verified = {}
        for key, proof in proofs.items():
            result = check_result(proof, runs, event['run_id'], key)
            source = runs.get(result.get('source_run_id'), {})
            session = os.environ.get(SESSION_ENV.get(source.get('harness'), ''))
            if (key not in prior.get('independent_checks', ()) or result['status'] != 'pass'
                    or not session or session != source.get('session_id')):
                raise ValueError('expected evidence from the verifying session')
            verified[key] = fingerprint(result)
        event['verified_checks'] = verified
        return
    if prior.get('parent_run_id') or (event.get('parent_run_id') and 'required_checks' not in prior):
        return
    if event.get('parent_run_id'):
        raise ValueError('cannot change the owner of a checklist')
    change = event.get('playbook', prior.get('playbook')) in CHANGE_PLAYBOOKS or 'required_checks' in prior
    before = set(prior.get('required_checks', ()))
    independent = set(prior.get('independent_checks', ()))
    task = prior.get('task_id', event.get('task_id'))
    if task and not prior.get('required_checks'):
        for run in runs.values():
            if run.get('task_id') == task and not run.get('parent_run_id'):
                before.update(run.get('required_checks', ()))
                independent.update(run.get('independent_checks', ()))
    required = before.copy()
    for field, destination in (('required_checks', required), ('independent_checks', independent)):
        if field not in raw:
            continue
        additions = raw[field]
        if not isinstance(additions, list) or not additions or not all(map(identifier, additions)):
            raise ValueError('expected check identifiers')
        destination.update(additions)
    if independent:
        event['independent_checks'] = sorted(independent)
        required.update(independent)
        reopened = set(raw.get('independent_checks', ())) & prior.get('independent_checks', set())
        if reopened:
            event['reopened_checks'] = sorted(reopened)
        before.difference_update(reopened | (independent - prior.get('independent_checks', set())))
    if not required and not change and 'checks' not in raw:
        return
    session = prior.get('session_id') or event.get('session_id')
    if not identifier(session):
        raise ValueError('session_id is required for changes')
    event['session_id'] = session
    event['required_checks'] = sorted(required)
    if pause := pause_record(raw.get('pause'), event.get('status'), prior):
        event['pause'] = pause
    if not closing and not prior.get('pause') and prior.get('status') in STATES - {'unknown', 'running'} and (
            required != before or 'checks' in raw):
        event.update(status='running', acceptance='unavailable')
    if not closing and 'checks' not in raw:
        return
    checks = raw.get('checks', {})
    if not isinstance(checks, dict):
        raise ValueError('expected check results')
    results = {key: check_result(value, runs, event['run_id'], key) for key, value in checks.items() if key in before}
    results.update({key: {'status': 'unverified'} for key in required - before})
    executions = {}
    for key, result in results.items():
        if result['status'] == 'pass':
            if key in independent and prior.get('verified', {}).get(key) != fingerprint(result):
                results[key] = {'status': 'unavailable'}
                continue
            identity = result['execution_sha256'], result['observed_at']
            executions.setdefault(identity, []).append(key)
    for keys in executions.values():
        if len(keys) > 1:
            for key in keys:
                results[key] = {'status': 'reused'}
    event['checks'] = results
    event['outstanding'] = outstanding(required, results)
    issues = []
    if not required:
        issues.append('no_baseline')
    tests = event.get('tests', {})
    if tests.get('failed') or tests.get('status') == 'fail':
        issues.append('tests_failed')
    elif closing and tests.get('status') != 'pass':
        issues.append('tests_unavailable')
    if closing and prior.get('targets'):
        for target in prior['targets']:
            verdict, reviewed_at = prior.get('reviews', {}).get(target, ({}, 0))
            if any(verdict.get(lane) != 'pass' for lane in ('spec', 'correctness')):
                issues.append('review_incomplete')
                break
            try:
                if any(result['status'] == 'pass' and
                       target_digest(checks[key]['targets'], reviewed_at) != result['target_sha256']
                       for key, result in results.items()):
                    issues.append('review_outdated')
                    break
            except (OSError, ValueError):
                issues.append('review_outdated')
                break
        if not any(result['status'] == 'pass' and runs[result['source_run_id']].get('session_id') not in (None, session)
                   for result in results.values()):
            issues.append('independent_evidence_missing')
    if closing and event.get('acceptance') != 'pass':
        issues.append('acceptance_' + event.get('acceptance', 'unavailable'))
    if issues:
        event['issues'] = issues
    if closing and (issues or event['outstanding']):
        if event['status'] == 'done':
            event['status'] = 'partial'
        failed = 'fail' in event['outstanding'].values() or 'tests_failed' in issues or 'acceptance_fail' in issues
        event['acceptance'] = 'fail' if failed else 'unavailable'


def recoverable(path, session, playbook=None):
    if not path.is_file() or not identifier(session):
        return
    runs = change_runs(path)
    for run_id, run in reversed(runs.items()):
        if run.get('session_id') != session or run.get('parent_run_id'):
            continue
        if playbook and run.get('playbook') != playbook:
            return
        if run.get('status') in ('running', 'partial') and 'recorded_at' in run and not run.get('pause'):
            print(json.dumps({'run_id': run_id, 'status': run['status']}))
        return


def pending(path, session, playbook=None):
    runs = change_runs(path)
    tasks = {}
    for run_id, run in runs.items():
        if run.get('session_id') == session and not run.get('parent_run_id') and 'required_checks' in run:
            tasks[run.get('task_id', run_id)] = run_id
    for run_id in tasks.values():
        run = runs[run_id]
        if playbook and run.get('playbook') != playbook:
            continue
        if run.get('status') == 'done' or run.get('pause'):
            continue
        missing = outstanding(run['required_checks'], run.get('checks', {}))
        issues = run.get('issues', []) if run['required_checks'] else ['no_baseline']
        report = {'run_id': run_id, 'status': run.get('status', 'running'), 'outstanding': missing, 'issues': issues}
        if report['status'] in ('blocked', 'cancelled'):
            report['recorded_at'] = run['decision_at']
        print(json.dumps(report))


def append_event(path, event, now, checks_only=False):
    version = read_config('upstream.json', 'upstream.json')
    event.setdefault('kata_version', version.get('kataVersion') or os.environ.get('KATA_VERSION'))
    event.setdefault('upstream_commit', version.get('commit') or os.environ.get('KATA_UPSTREAM_COMMIT'))
    if 'session_id' not in event and event.get('harness') in SESSION_ENV and not event.get('parent_run_id'):
        event['session_id'] = os.environ.get(SESSION_ENV[event['harness']])
    raw = event
    event = scrub(raw)
    if not event.get('run_id'):
        raise ValueError('run_id is required')
    if checks_only:
        keys = {'task_id', 'run_id', 'session_id', 'parent_run_id', 'parent_session_id', 'harness',
                'status', 'playbook', 'acceptance', 'tests'}
        event = {key: value for key, value in event.items() if key in keys}
    reconcile_checks(path, event, raw)
    if checks_only and 'required_checks' not in event and 'verified_checks' not in event:
        parent = event.get('parent_run_id')
        if not parent or 'required_checks' not in change_runs(path).get(parent, {}):
            return
        event = {key: event[key] for key in ('run_id', 'session_id', 'parent_run_id', 'parent_session_id', 'harness')
                 if key in event}
    if event.get('status') == 'running':
        event.setdefault('started_at', now)
    elif event.get('status') in STATES - {'unknown'} and not event.get('observation'):
        event.setdefault('finished_at', now)
    if 'started_at' in event and 'finished_at' in event:
        duration = event['finished_at'] - event['started_at']
        if duration >= 0:
            event.setdefault('duration_seconds', duration)
    event['recorded_at'] = now
    line = (json.dumps(event, ensure_ascii=False, sort_keys=True, allow_nan=False) + '\n').encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(line)
    if 'required_checks' in event:
        print(json.dumps({key: event[key] for key in ('run_id', 'session_id', 'status', 'required_checks', 'independent_checks',
                                                      'outstanding', 'issues', 'pause')
                          if key in event}))


def main():
    parser = argparse.ArgumentParser(description='Append one Kata measurement event as JSONL.')
    parser.add_argument('--file')
    parser.add_argument('--playbook', help='limit pending and recovery queries to this workflow')
    parser.add_argument('--recoverable', metavar='SESSION_ID', help='find an interrupted root task')
    parser.add_argument('--pending', metavar='SESSION_ID', help='list unfinished changes for a session')
    parser.add_argument('--json', help='event JSON (default: read stdin)')
    parser.add_argument('--hook', choices=('claude', 'codex'), help='consume a native CLI hook payload from stdin')
    args = parser.parse_args()
    if args.hook == 'codex':
        print('{}')
    measurement = read_config('models.json', 'profiles.json').get('measurement', {})
    checks_only = measurement.get('enabled') is False
    if args.hook and checks_only:
        return 0
    path = Path(args.file or os.environ.get('KATA_EVENTS') or measurement.get('eventsFile')
                or '~/.local/state/kata/events.jsonl').expanduser()
    if checks_only:
        path = Path.home() / '.local/state/kata/checks.jsonl'
    try:
        if args.recoverable is not None:
            recoverable(path, args.recoverable, args.playbook)
            return 0
        if args.pending is not None:
            pending(path, args.pending, args.playbook)
            return 0
        event = json.loads(args.json if args.json is not None else sys.stdin.read())
        if not isinstance(event, dict):
            raise ValueError('expected a JSON object')
        now = time.time()
        if args.hook:
            event = hook_event(args.hook, event, path, now)
        if event is not None:
            if checks_only and not (event.get('parent_run_id') or event.get('status')
                                    or event.keys() & {'required_checks', 'independent_checks', 'checks', 'verified_checks'}):
                return 0
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with path.with_name(path.name + '.lock').open('a+b') as lock:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX)
                append_event(path, event, time.time(), checks_only)
    except (OSError, TypeError, ValueError):
        print('kata-record: measurement event could not be recorded.', file=sys.stderr)
        return 0 if args.hook else 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
