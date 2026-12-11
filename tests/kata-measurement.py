#!/usr/bin/env python3
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


RECORD, USAGE = sys.argv[1:3]


class MeasurementTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.events = self.root / 'events.jsonl'
        self.runs = self.root / 'agent-runs'
        self.runs.mkdir()

    def invoke(self, script, args, payload=None, env=None):
        return subprocess.run([sys.executable, script, *args], text=True, capture_output=True,
                              input=json.dumps(payload) if payload is not None else '',
                              env={**os.environ, **(env or {})})

    def record(self, **event):
        result = self.invoke(RECORD, ['--file', self.events], event)
        self.assertEqual(result.returncode, 0, result.stderr)

    def report(self):
        result = self.invoke(USAGE, ['--events', self.events, '--agent-runs', self.runs,
                                     '--compare', 'scoped,full,upstream-equivalent'])
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_opencode_review_and_reported_usage_remain_attributed(self):
        model = 'opencode/muse-ember-1.1-free'
        self.record(task_id='t', run_id='r', harness='opencode', status='running',
                    model=model, actual_models=[model], review_target_ids=['change'])
        self.record(run_id='r', status='done', acceptance='pass',
                    usage={'total_tokens': 42, 'source': 'measured', 'kind': 'cumulative'},
                    review_gate={'target_id': 'change', 'attempt': 1, 'spec': 'pass', 'correctness': 'pass'})
        data = self.report()
        self.assertEqual(data['by_harness']['opencode']['total_tokens'], 42)
        self.assertEqual(data['by_model'][model]['total_tokens'], 42)
        self.assertEqual(json.loads(self.events.read_text().splitlines()[0])['actual_models'], [model])
        self.assertEqual(data['tasks']['t']['review_gate']['first_pass_rate'], 1.0)

    def test_opencode_preserves_model_names_with_multiple_segments(self):
        models = ['openrouter/anthropic/claude-sonnet-5.5', 'vllm//models/example']
        for index, model in enumerate(models):
            self.record(task_id='t', run_id=f'r{index}', harness='opencode', model=model,
                        actual_models=[model], usage={'total_tokens': 42, 'source': 'measured'})
        report = self.report()
        self.assertEqual([report['by_model'][model]['total_tokens'] for model in models], [42, 42])
        self.assertEqual([json.loads(line)['actual_models'] for line in self.events.read_text().splitlines()],
                         [[model] for model in models])

    def test_cumulative_usage_preserves_separate_review_and_status(self):
        self.record(task_id='t1', run_id='r1', harness='codex', started_at=100,
                    context_mode='scoped', skills=['kata-mode'], playbook='feature', status='running')
        self.record(run_id='r1', event_id='inc1', usage={'input_tokens': 50, 'output_tokens': 10})
        self.record(run_id='r1', usage={'input_tokens': 90, 'output_tokens': 20, 'kind': 'cumulative'},
                    review_gate={'attempt': 1, 'spec': 'fail'})
        self.record(run_id='r1', usage={'input_tokens': 100, 'output_tokens': 30, 'kind': 'cumulative'},
                    review_gate={'attempt': 1, 'correctness': 'pass'})
        self.record(run_id='r1', review_gate={'attempt': 1, 'correctness': 'pass'})
        self.record(run_id='r1', status='done', acceptance='pass', finished_at=140)
        data = self.report()
        self.assertEqual(data['tasks']['t1']['tokens']['input'], 100)
        self.assertEqual(data['tasks']['t1']['tokens']['total'], 130)
        self.assertEqual(data['by_skill']['kata-mode']['token_source'], 'estimated')
        self.assertEqual(data['by_playbook']['feature']['runs'], 1)
        self.assertEqual(data['comparisons']['scoped']['duration_seconds'], 40)
        self.assertEqual(data['comparisons']['scoped']['review_gate']['attempts'], 1)
        self.assertEqual(data['comparisons']['scoped']['review_gate']['first_pass_rate'], 0.0)

    def test_duplicate_delivery_preserves_equal_distinct_increments(self):
        for event_id in ('tick-a', 'tick-a', 'tick-b'):
            self.record(task_id='t', run_id='r', event_id=event_id, harness='codex',
                        usage={'input_tokens': 10, 'cached_input_tokens': 3, 'output_tokens': 7,
                               'reasoning_tokens': 2})
        usage = self.report()['tasks']['t']['tokens']
        self.assertEqual(usage['input'], 20)
        self.assertEqual(usage['total'], 34)
        self.assertEqual(usage['cached_input'], 6)
        self.assertEqual(usage['reasoning'], 4)

    def test_review_denominators_and_completion_distinguish_missing_from_failure(self):
        self.record(task_id='t1', run_id='r1', harness='codex', context_mode='full',
                    started_at=100, finished_at=110, status='done', acceptance='pass',
                    retries=0, reworks=0, tests={'status': 'pass', 'passed': 2, 'failed': 0},
                    usage={'input_tokens': 0, 'output_tokens': 10},
                    review_gate={'attempt': 1, 'spec': 'pass', 'correctness': 'unavailable'})
        self.record(task_id='t2', run_id='r2', harness='codex', context_mode='full',
                    started_at=200, finished_at=210, status='blocked', acceptance='fail',
                    retries=1, reworks=2, usage={'input_tokens': 20, 'output_tokens': 0},
                    review_gate={'attempt': 1, 'spec': 'unavailable', 'correctness': 'unavailable'})
        self.record(task_id='t2', run_id='r2', review_gate={'attempt': 2, 'correctness': 'fail'})
        self.record(task_id='t3', run_id='r3', harness='codex', context_mode='full',
                    started_at=300, status='running')
        comp = self.report()['comparisons']['full']
        self.assertEqual(comp['completion_rate'], 0.5)
        self.assertEqual(comp['unknown_tasks'], 1)
        self.assertEqual(comp['duration_seconds'], 20)
        self.assertEqual(comp['retries'], 1)
        self.assertEqual(comp['reworks'], 2)
        self.assertEqual(comp['review_gate']['reruns'], 1)
        self.assertIsNone(comp['review_gate']['first_pass_rate'])
        self.assertEqual(comp['review_gate']['spec_fail_rate'], 0.0)
        self.assertEqual(comp['review_gate']['correctness_fail_rate'], 1.0)
        self.assertIsNone(comp['total_tokens_per_completed_task'])
        self.assertEqual(comp['tests']['success_rate'], 1.0)

    def test_two_review_targets_keep_independent_attempts_in_one_task(self):
        self.record(task_id='queue', run_id='r', harness='codex', context_mode='scoped', status='running')
        for target, attempt, spec in (('first', 1, 'fail'), ('second', 1, 'pass'), ('first', 2, 'pass')):
            self.record(run_id='r', review_gate={'target_id': target, 'attempt': attempt,
                                                'spec': spec, 'correctness': 'pass'})
        self.record(run_id='r', status='done')
        review = self.report()['comparisons']['scoped']['review_gate']
        self.assertEqual(review['attempts'], 3)
        self.assertEqual(review['reruns'], 1)
        self.assertEqual(review['first_pass_tasks'], 1)
        self.assertEqual(review['first_pass_rate'], 0.0)
        self.assertAlmostEqual(review['spec_fail_rate'], 1 / 3)

    def test_unfinished_review_target_prevents_a_partial_first_pass(self):
        self.record(task_id='queue', run_id='r', harness='codex', context_mode='scoped', status='running',
                    review_target_ids=['first', 'second'])
        self.record(run_id='r', review_gate={'target_id': 'first', 'attempt': 1,
                                            'spec': 'pass', 'correctness': 'pass'})
        self.record(run_id='r', status='blocked')
        review = self.report()['comparisons']['scoped']['review_gate']
        self.assertEqual(review['attempts'], 1)
        self.assertEqual(review['first_pass_unavailable'], 1)
        self.assertIsNone(review['first_pass_rate'])

    def test_comparison_counts_roots_per_mode_and_keeps_harness_definitions(self):
        self.record(task_id='same-task', run_id='s', harness='codex', context_mode='scoped',
                    status='done', usage={'input_tokens': 20, 'output_tokens': 5, 'cached_input_tokens': 10})
        self.record(run_id='s-child', parent_run_id='s', harness='claude', steps=['review'],
                    usage={'input_tokens': 1, 'output_tokens': 2, 'cache_read_input_tokens': 6,
                           'cache_creation_input_tokens': 3})
        self.record(task_id='same-task', run_id='f', harness='codex', context_mode='full',
                    status='done', usage={'input_tokens': 30, 'output_tokens': 20})
        self.record(task_id='same-task', run_id='u', harness='codex', config='upstream-equivalent', context_mode='full',
                    status='done', usage={'input_tokens': 40, 'output_tokens': 50})
        data = self.report()
        scoped, full = (data['comparisons'][mode] for mode in ('scoped', 'full'))
        self.assertEqual(scoped['runs'], 2)
        self.assertEqual(scoped['completed_tasks'], 1)
        self.assertIsNone(scoped['total_tokens'])
        self.assertEqual(scoped['total_tokens_per_completed_task_by_harness'], {'claude': 12, 'codex': 25})
        self.assertEqual(full['total_tokens_per_completed_task'], 50)
        self.assertEqual(data['comparisons']['upstream-equivalent']['total_tokens'], 90)
        self.assertEqual(data['by_step']['review']['total_tokens'], 12)

    def test_agent_run_alias_uses_identity_and_does_not_drop_identical_independent_run(self):
        rec = {'provider': 'codex', 'requested_model': 'model-requested', 'actual_models': ['model-used'],
               'effort': 'high', 'role': 'correctness', 'started_at': 100, 'finished_at': 110,
               'duration_seconds': 10, 'task_status': 'done', 'exit_code': 0,
               'usage': {'input_tokens': 11, 'output_tokens': 9}}
        for name in ('run-linked', 'run-independent'):
            (self.runs / name).write_text(json.dumps(rec), encoding='utf-8')
        self.record(task_id='t', run_id='parent', harness='claude', context_mode='scoped',
                    started_at=90, status='done', finished_at=120)
        self.record(run_id='child-alias', parent_run_id='parent', agent_run_id='run-linked')
        self.record(run_id='child-canonical', parent_run_id='parent', agent_run_id='run-linked')
        data = self.report()
        self.assertEqual(data['tasks']['t']['runs'], 2)
        self.assertEqual(data['by_harness']['codex']['runs'], 2)
        self.assertEqual(data['by_harness']['codex']['input_tokens'], 22)
        self.assertEqual(data['by_model']['model-used']['runs'], 2)
        self.assertEqual(data['comparisons']['scoped']['tokens_by_harness']['codex']['input_tokens'], 11)

    def hook(self, harness, payload, env=None):
        result = self.invoke(RECORD, ['--file', self.events, '--hook', harness], payload, env)
        self.assertEqual(result.returncode, 0, result.stderr)
        if harness == 'codex':
            self.assertEqual(result.stdout, '{}\n')
        else:
            self.assertEqual(result.stdout, '')

    def transcript(self, name, rows):
        path = self.root / name
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
        return str(path)

    def test_codex_stop_uses_only_registered_task_delta_and_preserves_native_metrics(self):
        def token(second, total, output, reasoning):
            return {'type': 'event_msg', 'timestamp': f'1970-01-01T00:01:{second:02}Z',
                    'payload': {'type': 'token_count', 'info': {'total_token_usage': {
                        'input_tokens': total, 'output_tokens': output, 'reasoning_output_tokens': reasoning,
                        'cached_input_tokens': 0, 'total_tokens': total + output},
                        'last_token_usage': {'input_tokens': 99}, 'last_usage_includes_reasoning': True}}}
        transcript = self.transcript('rollout-native.jsonl', [
            {'type': 'session_meta', 'payload': {'id': 'root-thread'}}, token(35, 30, 12, 4),
            {'type': 'turn_context', 'timestamp': '1970-01-01T00:01:45Z',
             'payload': {'model': 'model-used', 'effort': 'high'}}, token(50, 50, 20, 6),
        ])
        payload = {'hook_event_name': 'Stop', 'session_id': 'root-thread', 'transcript_path': transcript,
                   'last_assistant_message': 'secret-hook-body'}
        self.hook('codex', payload)
        self.assertFalse(self.events.exists())
        self.record(task_id='t', run_id='r', session_id='root-thread', harness='codex', started_at=100,
                    context_mode='scoped', status='running')
        self.hook('codex', payload)
        self.hook('codex', payload)
        usage = self.report()['tasks']['t']['tokens']
        self.assertEqual((usage['input'], usage['output'], usage['reasoning'], usage['total']), (20, 8, 2, 28))
        self.assertEqual(self.report()['by_model']['model-used']['runs'], 1)
        self.assertNotIn('secret-hook-body', self.events.read_text(encoding='utf-8'))

    def test_delayed_stop_excludes_consumption_after_task_finishes(self):
        transcript = self.transcript('rollout-closed.jsonl', [
            {'type': 'session_meta', 'payload': {'id': 's'}},
            {'type': 'event_msg', 'timestamp': 110, 'payload': {'type': 'token_count',
                'info': {'total_token_usage': {'input_tokens': 3, 'output_tokens': 5}}}},
            {'type': 'event_msg', 'timestamp': 130, 'payload': {'type': 'token_count',
                'info': {'total_token_usage': {'input_tokens': 200, 'output_tokens': 50}}}},
        ])
        self.record(task_id='t', run_id='r', session_id='s', harness='codex', started_at=100,
                    context_mode='scoped', status='running')
        self.record(run_id='r', status='done', finished_at=120)
        self.hook('codex', {'hook_event_name': 'Stop', 'session_id': 's', 'transcript_path': transcript})
        self.assertEqual(self.report()['tasks']['t']['tokens']['total'], 8)

    def test_stop_observes_a_linked_worker_with_its_own_session(self):
        transcript = self.transcript('separate-worker.jsonl', [
            {'type': 'session_meta', 'payload': {'id': 'worker-session'}},
            {'type': 'event_msg', 'timestamp': 115, 'payload': {'type': 'token_count',
                'info': {'total_token_usage': {'input_tokens': 17, 'output_tokens': 3}}}},
        ])
        self.record(task_id='t', run_id='root', session_id='root-session', harness='claude',
                    started_at=100, context_mode='scoped', status='running')
        self.record(run_id='worker', parent_run_id='root', session_id='worker-session',
                    harness='codex', started_at=110, status='running')
        self.hook('codex', {'hook_event_name': 'Stop', 'session_id': 'worker-session', 'transcript_path': transcript})
        self.assertEqual(self.report()['tasks']['t']['tokens_by_harness']['codex']['total_tokens'], 20)

    def test_claude_stop_separates_agent_transcript_and_deduplicates_content_blocks(self):
        def row(message, second, output, agent=None):
            return {'type': 'assistant', 'timestamp': f'1970-01-01T00:01:{second:02}Z',
                    'agentId': agent, 'message': {'id': message, 'model': 'claude-model',
                        'content': ['secret-transcript'], 'usage': {'input_tokens': 3,
                        'cache_read_input_tokens': 9, 'cache_creation_input_tokens': 7, 'output_tokens': output}}}
        parent_log = self.transcript('parent.jsonl', [row('m1', 39, 7), row('m2', 41, 1), row('m2', 43, 4)])
        child_log = self.transcript('agent-a.jsonl', [row('m3', 42, 5, 'a'), row('m3', 44, 5, 'a')])
        result = self.invoke(RECORD, ['--file', self.events], {'task_id': 't', 'run_id': 'r',
                             'harness': 'claude', 'started_at': 100, 'context_mode': 'scoped'},
                             {'CLAUDE_CODE_SESSION_ID': 'session1'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.hook('claude', {'hook_event_name': 'SubagentStop', 'session_id': 'session1', 'agent_id': 'a',
                             'transcript_path': parent_log, 'agent_transcript_path': child_log})
        self.hook('claude', {'hook_event_name': 'Stop', 'session_id': 'session1', 'transcript_path': parent_log})
        task = self.report()['tasks']['t']
        self.assertEqual(task['runs'], 2)
        self.assertEqual(task['tokens']['total'], 47)
        self.assertEqual(self.report()['by_harness']['claude']['api_calls'], 2)
        raw = self.events.read_text(encoding='utf-8')
        self.assertNotIn('secret-transcript', raw)
        self.assertNotIn(parent_log, raw)
        self.assertTrue(any(row.get('parent_run_id') == 'r' and row.get('parent_session_id') == 'session1'
                            for row in map(json.loads, raw.splitlines())))

    def test_native_child_hook_and_later_run_metadata_are_one_launch(self):
        self.record(task_id='t', run_id='root', session_id='s', harness='codex', started_at=100,
                    context_mode='scoped', status='running')
        self.hook('codex', {'hook_event_name': 'SubagentStart', 'session_id': 's', 'agent_id': 'child',
                            'agent_type': 'kata-agent'})
        self.record(run_id='child-declared', session_id='child', harness='codex', parent_run_id='root',
                    steps=['implement'], usage={'input_tokens': 10, 'output_tokens': 5})
        data = self.report()
        self.assertEqual(data['tasks']['t']['runs'], 2)
        self.assertEqual(data['tasks']['t']['agent_launches'], 1)
        self.assertEqual(data['by_skill']['kata-agent']['total_tokens'], 15)

    def test_latest_unavailable_snapshot_does_not_certify_earlier_tokens_as_complete(self):
        self.record(task_id='t', run_id='r', harness='codex', context_mode='scoped', status='running',
                    usage={'source': 'measured', 'kind': 'cumulative', 'input_tokens': 10, 'output_tokens': 5})
        self.record(run_id='r', status='done', usage={'source': 'unavailable', 'kind': 'cumulative'})
        comp = self.report()['comparisons']['scoped']
        self.assertIsNone(comp['total_tokens_per_completed_task'])
        self.assertEqual(comp['unavailable_runs'], 1)

    def test_each_increment_can_supply_total_or_provider_breakdown(self):
        self.record(task_id='t', run_id='r', harness='codex', event_id='a', usage={'total_tokens': 10})
        self.record(run_id='r', event_id='b', usage={'input_tokens': 20, 'output_tokens': 5})
        self.assertEqual(self.report()['tasks']['t']['tokens']['total'], 35)

    def test_missing_hook_log_leaves_tokens_unavailable(self):
        self.record(task_id='t', run_id='r', session_id='s', harness='codex', started_at=100,
                    context_mode='scoped', status='running')
        self.hook('codex', {'hook_event_name': 'Stop', 'session_id': 's',
                            'transcript_path': str(self.root / 'absent.jsonl')})
        t = self.report()['tasks']['t']['tokens']
        self.assertIsNone(t['input'])
        self.assertEqual(t['unavailable_runs'], 1)
        self.assertEqual(t['source'], 'unavailable')

    def test_record_strips_unknown_metadata_and_respects_configuration(self):
        layout = self.root / 'layout'
        (layout / 'scripts').mkdir(parents=True)
        script = layout / 'scripts' / 'kata-record.py'
        script.write_bytes(Path(RECORD).read_bytes())
        config = layout / 'profiles.json'
        config.write_text(json.dumps({'measurement': {'enabled': True, 'eventsFile': str(self.events)}}))
        result = self.invoke(script, [], {'run_id': 'r', 'task_id': 't', 'started_at': 100, 'finished_at': 130,
                             'skills': ['kata-mode', 'contains private text'],
                             'prompt': 'secret-prompt', 'code': 'secret-code',
                             'usage': {'input_tokens': float('inf'), 'token': 'secret-usage'},
                             'review_gate': {'attempt': 1, 'spec': 'secret-verdict'}})
        self.assertEqual(result.returncode, 0, result.stderr)
        raw = self.events.read_text(encoding='utf-8')
        self.assertNotIn('secret', raw)
        self.assertNotIn('Infinity', raw)
        e = json.loads(raw)
        self.assertEqual(e['skills'], ['kata-mode'])
        self.assertEqual(e['duration_seconds'], 30)
        config.write_text(json.dumps({'measurement': {'enabled': False, 'eventsFile': str(self.events)}}))
        result = self.invoke(script, [], {'run_id': 'r2'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.events.read_text(encoding='utf-8'), raw)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]])
