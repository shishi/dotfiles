#!/usr/bin/env python3
"""Summarize Kata runs, reviews, and provider-specific usage."""

import argparse
from collections import defaultdict
import json
import math
import os
from pathlib import Path
import sys


TOKEN_NAMES = {
    'input_tokens': 'input', 'output_tokens': 'output', 'cached_input_tokens': 'cached_input',
    'cache_read_input_tokens': 'cache_read', 'cache_creation_input_tokens': 'cache_creation',
    'cache_write_input_tokens': 'cache_write', 'reasoning_tokens': 'reasoning', 'total_tokens': 'total',
}
COUNTERS = ('api_calls', 'api_cost_usd', 'estimated_cost_usd')
METRICS = (*TOKEN_NAMES, *COUNTERS)
DEFINITIONS = {
    'claude': 'Input excludes cache reads and writes. Total includes both caches and output.',
    'codex': 'Cached input is part of input. Reasoning output is a breakdown of output. Preserve the CLI total when present.',
}
END_STATES = {'done', 'partial', 'blocked', 'error', 'cancelled'}


def is_number(value):
    return type(value) is int and value >= 0 or type(value) is float and math.isfinite(value) and value >= 0


def sum_known(values):
    known = [value for value in values if is_number(value)]
    return sum(known) if known else None


def read_events(path):
    try:
        with path.open(encoding='utf-8', errors='replace') as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict) and isinstance(event.get('run_id'), str) and event['run_id']:
                    yield event
    except OSError:
        return


def read_agent_runs(directory):
    if not directory.is_dir():
        return
    for path in sorted(directory.glob('run-*')):
        try:
            record = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict) or record.get('provider') not in ('claude', 'codex', 'agy'):
            continue
        actual_models = record.get('actual_models')
        if not isinstance(actual_models, list):
            actual_models = []
        model = actual_models[0] if len(actual_models) == 1 else 'multiple' if actual_models else record.get('requested_model')
        usage = record.get('usage')
        yield {key: value for key, value in {
            'run_id': f'agent-run:{path.name}', 'agent_run_id': path.name, 'session_id': record.get('session_id'),
            'harness': record['provider'], 'model': model, 'actual_models': actual_models or None,
            'reasoning': record.get('effort'), 'status': record.get('task_status'),
            'started_at': record.get('started_at'), 'finished_at': record.get('finished_at'),
            'duration_seconds': record.get('duration_seconds'), 'reworks': record.get('rework_count'),
            'steps': [record['role']] if isinstance(record.get('role'), str) else [],
            'usage': {**usage, 'kind': 'cumulative'} if isinstance(usage, dict) and usage else None,
        }.items() if value is not None}


def merge_runs(events, agent_runs):
    aliases = {}
    agent_aliases = {}
    session_aliases = {}
    native_aliases = {}
    for event in events:
        run_id = event['run_id']
        agent_id = event.get('agent_run_id')
        if isinstance(agent_id, str):
            aliases[run_id] = agent_aliases.setdefault(agent_id, run_id)
    for event in events:
        run_id = event['run_id']
        session = (event.get('harness'), event.get('session_id'))
        parent = event.get('parent_run_id')
        if isinstance(parent, str) and all(isinstance(part, str) for part in session):
            root = aliases.get(parent, parent)
            canonical = native_aliases.setdefault((root, *session), aliases.get(run_id, run_id))
            aliases[run_id] = canonical
            session_aliases.setdefault(session, set()).add(canonical)

    runs = {}
    for event in [*agent_runs, *events]:
        run_id = event['run_id']
        if run_id.startswith('agent-run:'):
            key = (event.get('harness'), event.get('session_id'))
            matching = session_aliases.get(key, ())
            if len(matching) == 1:
                run_id = next(iter(matching))
            run_id = agent_aliases.get(event['agent_run_id'], run_id)
        run_id = aliases.get(run_id, run_id)
        run = runs.setdefault(run_id, {'run_id': run_id, 'reviews': {}, 'samples': {},
                                       'skills': set(), 'steps': set(), 'child_run_ids': set(), 'review_target_ids': set()})
        for key in ('task_id', 'parent_run_id', 'session_id', 'parent_session_id', 'harness', 'model',
                    'actual_models', 'reasoning', 'kata_version', 'upstream_commit', 'context_mode',
                    'config', 'playbook', 'status', 'acceptance', 'duration_seconds', 'tests'):
            if event.get(key) is not None:
                run[key] = event[key]
        for key in ('started_at', 'finished_at', 'retries', 'reworks', 'agent_launches'):
            if is_number(event.get(key)):
                op = min if key == 'started_at' else max
                run[key] = op(run.get(key, event[key]), event[key])
        for key in ('skills', 'steps', 'child_run_ids', 'review_target_ids'):
            if isinstance(event.get(key), list):
                run[key].update(value for value in event[key] if isinstance(value, str))
        if isinstance(usage := event.get('usage'), dict):
            sample = event.get('event_id') or json.dumps(usage, sort_keys=True)
            run['samples'].pop(sample, None)
            run['samples'][sample] = usage
        review = event.get('review_gate')
        if isinstance(review, dict) and type(review.get('attempt')) is int and review['attempt'] > 0:
            target = review.get('target_id')
            if not isinstance(target, str):
                target = None
            attempt = run['reviews'].setdefault((target, review['attempt']), {})
            for lane in ('spec', 'correctness'):
                if review.get(lane) in ('pass', 'fail'):
                    attempt[lane] = review[lane]

    for run in runs.values():
        if parent := run.get('parent_run_id'):
            run['parent_run_id'] = aliases.get(parent, parent)
        run['usage'] = run_usage(run.pop('samples').values(), run.get('harness'))
        if 'started_at' in run and 'finished_at' in run and run['finished_at'] >= run['started_at']:
            run['duration_seconds'] = run['finished_at'] - run['started_at']
    return runs


def run_usage(samples, harness):
    accumulated = [sample for sample in samples if sample.get('kind') == 'cumulative']
    selected = accumulated[-1:] if accumulated else samples
    combined = ('input_tokens', 'output_tokens')
    if harness == 'claude':
        combined += ('cache_read_input_tokens', 'cache_creation_input_tokens')
    normalized = []
    for sample in selected:
        values = {} if sample.get('source') == 'unavailable' else {
            key: sample[key] for key in METRICS if is_number(sample.get(key))}
        if 'total_tokens' not in values and harness in DEFINITIONS and all(key in values for key in combined):
            values['total_tokens'] = sum(values[key] for key in combined)
        normalized.append(values)
    totals = {}
    for metric in METRICS:
        values = [sample.get(metric) for sample in normalized]
        if values and all(value is not None for value in values):
            totals[metric] = sum(values)
    sources = {'estimated' if sample.get('source') == 'estimated' else 'measured' for sample in selected}
    has_tokens = any(metric in totals for metric in TOKEN_NAMES)
    totals['source'] = ('mixed' if len(sources) > 1 else next(iter(sources))) if has_tokens else 'unavailable'
    return totals


def roots_for_runs(runs):
    roots = {}
    for run_id, run in runs.items():
        cursor = run
        visited = {run_id}
        while (parent := cursor.get('parent_run_id')) in runs and parent not in visited:
            visited.add(parent)
            cursor = runs[parent]
        if cursor.get('parent_run_id') or not cursor.get('task_id'):
            continue
        roots[run_id] = cursor['run_id']
        for key in ('task_id', 'context_mode', 'config', 'playbook', 'kata_version', 'upstream_commit'):
            if key in cursor:
                run.setdefault(key, cursor[key])
    return roots


def usage_summary(runs, attributed=False):
    sources = {run['usage']['source'] for run in runs}
    source = next(iter(sources)) if len(sources) == 1 else 'mixed' if sources else 'unavailable'
    if attributed and source not in ('unavailable', 'mixed'):
        source = 'estimated'
    return {**{metric: sum_known(run['usage'].get(metric) for run in runs) for metric in METRICS},
            'runs': len(runs), 'token_source': source,
            'unavailable_runs': sum(run['usage']['source'] == 'unavailable' for run in runs),
            'missing_metrics': {metric: sum(metric not in run['usage'] for run in runs) for metric in METRICS},
            'duration_seconds': sum_known(run.get('duration_seconds') for run in runs),
            'reworks': sum_known(run.get('reworks') for run in runs),
            'retries': sum_known(run.get('retries') for run in runs)}


def provider_usage(runs):
    groups = defaultdict(list)
    for run in runs:
        groups[run.get('harness', 'unknown')].append(run)
    return {name: usage_summary(members) for name, members in groups.items()}


def breakdown(runs, attributed=False):
    summary = usage_summary(runs, attributed)
    by_provider = provider_usage(runs)
    if len(by_provider) > 1:
        summary.update({metric: None for metric in METRICS})
        summary['token_source'] = 'mixed'
    return {**summary, 'tokens_by_harness': by_provider}


def rate(passed, total):
    return passed / total if total else None


def review_stats(root_runs):
    first = []
    attempts = []
    reruns = 0
    for run in root_runs:
        reviews = run['reviews']
        attempts.extend(reviews.values())
        reruns += sum(attempt > 1 for _, attempt in reviews)
        targets = run['review_target_ids'] | {target for target, _ in reviews}
        initial = [reviews.get((target, 1), {}) for target in targets]
        if any('fail' in lanes.values() for lanes in initial):
            first.append(False)
        elif initial and all(lanes.get('spec') == lanes.get('correctness') == 'pass' for lanes in initial):
            first.append(True)
    results = {'attempts': len(attempts), 'reruns': reruns, 'first_pass_tasks': len(first),
               'first_pass_passed': sum(first), 'first_pass_rate': rate(sum(first), len(first)),
               'first_pass_unavailable': len(root_runs) - len(first)}
    for lane in ('spec', 'correctness'):
        verdicts = [attempt[lane] for attempt in attempts if lane in attempt]
        results[f'{lane}_fail_rate'] = rate(verdicts.count('fail'), len(verdicts))
        results[f'{lane}_unavailable'] = len(attempts) - len(verdicts)
    return results


def task_stats(root_runs, members):
    done = sum(run.get('status') == 'done' for run in root_runs)
    finished = [run for run in root_runs if run.get('status') in END_STATES]
    durations = [run.get('duration_seconds') for run in finished]
    tests = [run['tests'] for run in members if isinstance(run.get('tests'), dict)]
    passed = sum_known(test.get('passed') for test in tests)
    failed = sum_known(test.get('failed') for test in tests)
    test_rate = rate(passed, passed + failed) if passed is not None and failed is not None else None
    acceptance = [run['acceptance'] for run in root_runs if run.get('acceptance') in ('pass', 'fail')]
    summary = breakdown(members)
    provider_totals = summary['tokens_by_harness']
    per_task = {name: rate(usage['total_tokens'], done)
                if not usage['missing_metrics']['total_tokens'] else None
                for name, usage in provider_totals.items()}
    known_children = {run['run_id'] for run in members if run.get('parent_run_id')}
    declared_children = {child for run in members for child in run['child_run_ids']}
    return {**summary, 'tasks': len(root_runs), 'completed_tasks': done,
            'unknown_tasks': len(root_runs) - len(finished), 'completion_rate': rate(done, len(finished)),
            'duration_seconds': sum_known(durations),
            'unavailable_durations': sum(value is None for value in durations),
            'agent_launches': max(len(known_children | declared_children),
                                  sum_known(run.get('agent_launches') for run in members) or 0),
            'acceptance_rate': rate(acceptance.count('pass'), len(acceptance)),
            'tests': {'passed': passed, 'failed': failed, 'success_rate': test_rate},
            'review_gate': review_stats(root_runs),
            'total_tokens_per_completed_task_by_harness': per_task,
            'total_tokens_per_completed_task': next(iter(per_task.values())) if len(per_task) == 1 else None}


def bucket(runs, key, many=False, attributed=False):
    groups = defaultdict(list)
    for run in runs.values():
        values = run.get(key, ()) if many else (run.get(key),)
        for value in values:
            if isinstance(value, str):
                groups[value].append(run)
    summaries = {}
    for value, members in groups.items():
        summary = breakdown(members, attributed)
        if len(summary['tokens_by_harness']) == 1 and not attributed:
            summary.pop('tokens_by_harness')
        summaries[value] = summary
    return summaries


def default_events():
    if override := os.environ.get('KATA_EVENTS'):
        return override
    root = Path(__file__).resolve().parent.parent
    for path in (root / 'policies' / 'models.json', root / 'profiles.json'):
        try:
            config = json.loads(path.read_text(encoding='utf-8'))
            if dest := config.get('measurement', {}).get('eventsFile'):
                return dest
        except (OSError, ValueError, AttributeError):
            continue
    return '~/.local/state/kata/events.jsonl'


def main():
    parser = argparse.ArgumentParser(description='Aggregate Kata measurement events.')
    parser.add_argument('--events', action='append', default=[], help='events JSONL (repeatable, comma-separated allowed)')
    parser.add_argument('--agent-runs', default=os.environ.get('KATA_AGENT_RUNS') or str(
        Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local' / 'state') / 'agent-runs'))
    parser.add_argument('--compare', help='comma-separated context modes or configs to compare')
    parser.add_argument('--format', choices=('json', 'text'), default='json')
    args = parser.parse_args()
    paths = [path for item in args.events for path in item.split(',') if path] or [default_events()]
    events = [row for path in dict.fromkeys(paths) for row in read_events(Path(path).expanduser())]
    runs = merge_runs(events, read_agent_runs(Path(args.agent_runs).expanduser()))
    roots = roots_for_runs(runs)
    runs_by_root = defaultdict(list)
    for run_id, root_id in roots.items():
        runs_by_root[root_id].append(runs[run_id])
    tasks = defaultdict(list)
    for root_id in runs_by_root:
        tasks[runs[root_id]['task_id']].append(root_id)

    def summarize(root_ids):
        root_runs = [runs[root_id] for root_id in root_ids]
        members = [member for root_id in root_ids for member in runs_by_root[root_id]]
        return task_stats(root_runs, members)

    data = {'events': len(events), 'tasks': {}, 'usage_definitions': DEFINITIONS,
            'notes': [] if runs else ['No Kata events or agent-run records found.']}
    for task, root_ids in tasks.items():
        summary = summarize(root_ids)
        summary['tokens'] = {**{label: summary[key] for key, label in TOKEN_NAMES.items()},
                             'source': summary['token_source'], 'unavailable_runs': summary['unavailable_runs']}
        summary['statuses'] = sorted({runs[root_id]['status'] for root_id in root_ids if 'status' in runs[root_id]})
        data['tasks'][task] = summary
    for key, many, attributed in (
        ('harness', False, False), ('model', False, False), ('context_mode', False, False),
        ('skills', True, True), ('playbook', False, True), ('steps', True, True),
        ('kata_version', False, False),
    ):
        label = {'skills': 'skill', 'steps': 'step'}.get(key, key)
        data[f'by_{label}'] = bucket(runs, key, many=many, attributed=attributed)
    if args.compare:
        data['comparisons'] = {}
        for mode in (value.strip() for value in args.compare.split(',')):
            if mode:
                data['comparisons'][mode] = summarize([root_id for root_id in runs_by_root
                    if mode == (runs[root_id].get('config') or runs[root_id].get('context_mode'))])
    if args.format == 'text':
        print(f"Kata events: {data['events']}")
        for label in ('tasks', 'comparisons'):
            for name, stats in sorted(data.get(label, {}).items()):
                print(f"{name}: {stats['completed_tasks']}/{stats['tasks']} completed, "
                      f"{stats['duration_seconds']} s, {stats['retries']} retries, "
                      f"first review pass rate {stats['review_gate']['first_pass_rate']}")
                for harness, usage in sorted(stats['tokens_by_harness'].items()):
                    per_task = stats['total_tokens_per_completed_task_by_harness'][harness]
                    print(f"  {harness}: {usage['total_tokens']} total tokens, {per_task} per completion, "
                          f"{usage['unavailable_runs']} unavailable runs")
        for note in data['notes']:
            print(note)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False))


if __name__ == '__main__':
    sys.exit(main())
