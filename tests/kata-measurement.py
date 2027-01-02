#!/usr/bin/env python3
# test-support: tests/kata.sh が検査対象のパスを渡して実行する
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


RECORD, USAGE = sys.argv[1:3]


class SharedChecksTest(unittest.TestCase):
    recorder = Path(__file__).resolve().parents[1] / 'agent-shared/bin/kata-record.py'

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
                              env={**os.environ, 'CODEX_HOME': str(self.root), **(env or {})})

    def record(self, **event):
        result = self.invoke(self.recorder, ['--file', self.events], event)
        self.assertEqual(result.returncode, 0, result.stderr)

    def report(self):
        result = self.invoke(USAGE, ['--events', self.events, '--agent-runs', self.runs,
                                     '--compare', 'scoped,full,upstream-equivalent'])
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def command(self, *, session='s', exit_code=0, moment=None):
        log = self.root / 'sessions' / f'rollout-test-{session}.jsonl'
        log.parent.mkdir(exist_ok=True)
        target = self.root / 'private-target'
        if not target.exists():
            target.write_text('version 1')
        item = {'type': 'CommandExecution', 'exit_code': exit_code, 'command': ['private-check'],
                'status': 'completed' if exit_code == 0 else 'failed', 'aggregated_output': 'private output'}
        rows = [{'type': 'session_meta', 'payload': {'id': session}},
                {'type': 'event_msg', 'timestamp': moment or time.time(),
                 'payload': {'type': 'item_completed', 'item': item}}]
        log.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        return {'status': 'pass', 'evidence': str(log), 'line': 2, 'targets': [str(target)]}

    def test_registered_reviews_need_passes_and_an_independent_result(self):
        self.record(run_id='r', harness='codex', session_id='s', status='running',
                    required_checks=['release'], review_target_ids=['deploy'])
        self.record(run_id='review', harness='codex', session_id='other', parent_run_id='r', status='running')
        self.record(run_id='r', review_gate=dict(target_id='deploy', attempt=1, spec='pass', correctness='fail'))
        close = dict(run_id='r', status='done', tests={'status':'pass'}, acceptance='pass')
        check = {**self.command(session='other'), 'source_run_id':'review'}
        self.record(**close, checks={'release':check})
        self.assertTrue(self.pending())
        self.record(run_id='r', review_gate=dict(target_id='deploy', attempt=2, spec='pass', correctness='pass'))
        self.record(**close, checks={'release':self.command()})
        self.assertTrue(self.pending())
        self.record(**close, checks={'release':check})
        self.assertFalse(self.pending())
        Path(check['targets'][0]).write_text('updated after review')
        updated = {**self.command(session='other'), 'source_run_id':'review'}
        self.record(**close, checks={'release':updated})
        self.assertIn('review_outdated', self.pending()[0]['issues'])

    def verify(self, key, proof, session='w', root='r'):
        result = self.invoke(self.recorder, ['--file', self.events], {
            'run_id': root, 'verified_checks': {key: proof}}, {'CODEX_THREAD_ID': session})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_promoting_a_check_reopens_it_until_a_child_verifies_it_again(self):
        self.record(run_id='r', harness='codex', session_id='s', required_checks=['save'])
        self.record(run_id='worker', harness='codex', session_id='w', parent_run_id='r')
        close = dict(run_id='r', status='done', tests={'status': 'pass'}, acceptance='pass')
        old = dict(self.command(session='w'), source_run_id='worker')
        self.record(**close, checks={'save': old})
        self.assertFalse(self.pending())
        self.record(run_id='r', independent_checks=['save'])
        self.assertEqual([p['outstanding'] for p in self.pending()], [{'save': 'missing'}])
        self.record(**close, checks={'save': old})
        self.assertTrue(self.pending())
        proof = dict(self.command(session='w'), source_run_id='worker')
        self.record(**close, checks={'save': proof})
        self.assertTrue(self.pending())
        self.verify('save', proof)
        self.record(**close, checks={'save': proof})
        self.assertFalse(self.pending())
        self.record(run_id='r', independent_checks=['save'])
        self.assertEqual(self.pending()[0]['outstanding'], {'save': 'missing'})
        self.record(**close, checks={'save': proof})
        self.assertTrue(self.pending())
        proof = dict(self.command(session='w'), source_run_id='worker')
        self.verify('save', proof)
        self.record(**close, checks={'save': proof})
        self.assertFalse(self.pending())

    def test_retry_requires_separate_child_evidence_for_each_independent_check(self):
        self.record(run_id='first', task_id='t', session_id='s', required_checks=['save'])
        self.record(run_id='first', independent_checks=['save'])
        self.record(run_id='r', task_id='t', session_id='s', harness='codex', required_checks=['save'])
        self.record(run_id='first', independent_checks=['restore'])
        self.assertEqual(self.pending()[0]['outstanding'], {'save': 'missing', 'restore': 'missing'})
        self.record(run_id='alias', harness='codex', session_id='s', parent_run_id='r')
        self.record(run_id='worker', harness='codex', session_id='w', parent_run_id='r')
        self.record(run_id='other', harness='codex', session_id='o', parent_run_id='r')
        restore = dict(self.command(session='w'), source_run_id='worker')
        self.verify('restore', restore)
        close = dict(run_id='r', status='done', tests={'status': 'pass'}, acceptance='pass')
        for source in ('r', 'alias'):
            self.record(**close, checks={'save': dict(self.command(), source_run_id=source), 'restore': restore})
            self.assertEqual(self.pending()[0]['outstanding'], {'save': 'unavailable'})
        save = dict(self.command(session='o'), source_run_id='other')
        denied = self.invoke(self.recorder, ['--file', self.events], {
            'run_id': 'r', 'verified_checks': {'save': save}}, {'CODEX_THREAD_ID': 's'})
        self.assertNotEqual(denied.returncode, 0)
        self.verify('save', save, 'o')
        self.record(**close, checks={'save': restore, 'restore': save})
        self.assertTrue(self.pending())
        self.record(**close, checks={'save': save, 'restore': restore})
        self.assertFalse(self.pending())

    def test_one_execution_cannot_replace_multiple_required_checks(self):
        self.record(run_id='r', harness='codex', session_id='s', status='running', required_checks=['a','b'])
        proof = self.command()
        self.record(run_id='r', status='done', tests={'status':'pass'}, acceptance='pass',
                    checks={'a':proof, 'b':proof})
        self.assertTrue(self.pending())

    def test_a_shorter_plan_cannot_complete_a_partial_migration(self):
        self.record(run_id='r', task_id='t', playbook='feature', status='running', harness='codex', session_id='s',
                    required_checks=['import', 'collect'])
        self.record(run_id='r', required_checks=['storage'])
        self.record(run_id='r', required_checks=['import'])
        close = self.invoke(self.recorder, ['--file', self.events], {
            'run_id': 'r', 'status': 'done', 'acceptance': 'pass',
            'checks': {'import': self.command()}})
        self.assertEqual(self.report()['tasks']['t']['statuses'], ['partial'])
        self.assertEqual(json.loads(close.stdout)['outstanding'], {'collect': 'missing', 'storage': 'missing'})
        self.assertEqual(json.loads(self.events.read_text().splitlines()[-1])['acceptance'], 'unavailable')
        self.assertNotIn('private', self.events.read_text() + close.stdout + close.stderr)

    def test_a_feature_needs_a_prior_baseline_even_when_no_checks_are_sent(self):
        self.record(run_id='root', session_id='s', playbook='feature', status='running')
        self.record(run_id='root', status='done', acceptance='pass')
        self.assertEqual(json.loads(self.events.read_text().splitlines()[-1])['status'], 'partial')

    def pending(self, session='s'):
        result = self.invoke(self.recorder, ['--file', self.events, '--pending', session])
        self.assertEqual(result.returncode, 0, result.stderr)
        return [json.loads(line) for line in result.stdout.splitlines()]

    def test_pending_only_tracks_registered_root_changes_for_this_session(self):
        self.events.write_text('{"session_id":"s","run_id":"old","playbook":"feature","status":"running"}\n')
        self.record(session_id='s', run_id='read', playbook='investigation', status='running')
        self.record(session_id='s', run_id='child', parent_run_id='read', playbook='feature', status='running')
        self.record(session_id='other', run_id='another', required_checks=['other'])
        self.assertEqual(self.pending(), [])
        self.record(session_id='s', run_id='change', harness='codex', playbook='feature', status='running')
        self.assertEqual(self.pending()[0]['issues'], ['no_baseline'])
        self.assertEqual(self.pending()[0].get('status'), 'running')
        self.record(run_id='change', required_checks=['save'])
        for status in ['running', 'partial', 'error', 'blocked', 'cancelled', 'done']:
            with self.subTest(status=status):
                self.record(run_id='change', status=status)
                pending = self.pending()
                self.assertEqual([p['outstanding'] for p in pending], [{'save': 'missing'}])
                self.assertEqual('recorded_at' in pending[0], status in ('blocked', 'cancelled'))
        self.record(run_id='change', status='done', acceptance='pass', tests={'status': 'pass'},
                    checks={'save': self.command()})
        self.assertEqual(self.pending(), [])
        self.record(run_id='change', required_checks=['restore'])
        self.assertEqual(self.pending()[0]['outstanding'], {'restore': 'missing'})

    def test_pending_survives_attempts_to_relabel_a_root_as_a_delegate(self):
        self.record(session_id='s', run_id='r', status='running', required_checks=['enable'])
        self.invoke(self.recorder, ['--file', self.events], {'run_id': 'r', 'parent_run_id': 'other', 'status': 'done'})
        self.assertEqual([p['outstanding'] for p in self.pending()], [{'enable': 'missing'}])

    def test_change_registration_requires_an_observable_session(self):
        for field in [{'playbook': 'feature', 'status': 'running'}, {'required_checks': ['apply']}]:
            start = self.invoke(self.recorder, ['--file', self.events], {'run_id':'r', 'harness':'agy', **field},
                                {'ANTIGRAVITY_CONVERSATION_ID': ''})
            self.assertEqual(start.returncode, 2)
            self.assertFalse(self.events.exists())
        start = self.invoke(self.recorder, ['--file', self.events], {'run_id':'r', 'harness':'agy', **field},
                            {'ANTIGRAVITY_CONVERSATION_ID': 'actual-session'})
        self.assertEqual(json.loads(start.stdout)['session_id'], 'actual-session')

    def test_retry_cannot_remove_an_obligation_by_omitting_status(self):
        self.record(session_id='s', task_id='t', run_id='r', status='running', required_checks=['save'])
        self.record(session_id='s', task_id='t', run_id='second', required_checks=['deploy'])
        self.assertEqual(self.pending()[0]['outstanding'], {'deploy': 'missing', 'save': 'missing'})

    def test_pause_rejects_a_claude_tool_failure_and_a_summary(self):
        home = {'CLAUDE_CONFIG_DIR': str(self.root)}
        log = self.root / 'projects/s.jsonl'
        log.parent.mkdir()
        self.record(session_id='s', run_id='r', harness='claude', status='running', required_checks=['save'])
        header = {'type': 'user', 'sessionId': 's', 'timestamp': time.time()}
        rows = [{**header, 'isCompactSummary': True, 'message': {'content': 'private summary'}},
                {**header, 'message': {'content': [{'type': 'tool_result', 'is_error': True}]}}]
        log.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        for status, reason, line in [('cancelled', 'user_stop', 1), ('blocked', 'authentication_required', 2)]:
            pause = {'reason': reason, 'evidence': str(log), 'line': line}
            self.invoke(self.recorder, ['--file', self.events], {'run_id': 'r', 'status': status, 'pause': pause}, home)
            self.assertTrue(self.pending())

    def test_claude_reports_only_its_observed_synchronous_tool_status(self):
        self.record(session_id='s', run_id='r', harness='claude', required_checks=['check'])
        log = self.root / 'projects/s.jsonl'
        log.parent.mkdir()
        target = self.root / 'version'
        target.write_text('tested')
        row = {'type': 'user', 'sessionId': 's', 'timestamp': time.time(),
               'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'test'}]},
               'toolUseResult': {'stdout': 'ok', 'stderr': '', 'interrupted': False}}
        log.write_text(json.dumps(row) + '\n')
        check = {'status': 'pass', 'evidence': str(log), 'line': 1, 'targets': [str(target)]}
        self.invoke(self.recorder, ['--file', self.events], {'run_id': 'r', 'status': 'done', 'tests': {'status': 'pass'},
                    'acceptance': 'pass', 'checks': {'check': check}}, {'CLAUDE_CONFIG_DIR': str(self.root)})
        last = json.loads(self.events.read_text().splitlines()[-1])
        self.assertEqual(last['status'], 'done')
        self.assertNotIn('exit_code', last['checks']['check'])

    def test_claude_child_requires_matching_agent_and_parent(self):
        self.record(session_id='s', run_id='r', harness='claude', required_checks=['check'])
        self.record(session_id='child', parent_session_id='s', run_id='worker', parent_run_id='r', harness='claude')
        log = self.root / 'projects/subagents/agent-child.jsonl'
        log.parent.mkdir(parents=True)
        target = self.root / 'version'
        target.write_text('tested')
        for session, agent, expected in [('s', 'another', 'partial'), ('other', 'child', 'partial'), ('s', 'child', 'done')]:
            row = {'type': 'user', 'sessionId': session, 'agentId': agent, 'timestamp': time.time(),
                   'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'test'}]},
                   'toolUseResult': {'stdout': 'ok', 'stderr': '', 'interrupted': False}}
            log.write_text(json.dumps(row) + '\n')
            check = {'status': 'pass', 'source_run_id': 'worker', 'evidence': str(log), 'line': 1, 'targets': [str(target)]}
            self.invoke(self.recorder, ['--file', self.events], {'run_id': 'r', 'status': 'done', 'tests': {'status': 'pass'},
                        'acceptance': 'pass', 'checks': {'check': check}}, {'CLAUDE_CONFIG_DIR': str(self.root)})
            self.assertEqual(json.loads(self.events.read_text().splitlines()[-1])['status'], expected)

    def test_pause_rejects_antigravity_user_input_in_the_current_conversation(self):
        transcript = self.root / '.gemini/antigravity-cli/brain/s/.system_generated/logs/transcript.jsonl'
        transcript.parent.mkdir(parents=True)
        self.record(session_id='s', run_id='r', harness='agy', status='running', required_checks=['save'])
        transcript.write_text(json.dumps({'type': 'USER_INPUT', 'source': 'USER_EXPLICIT',
                                          'created_at': time.time()}) + '\n')
        pause = {'reason': 'user_stop', 'evidence': str(transcript), 'line': 1}
        result = self.invoke(self.recorder, ['--file', self.events], {'run_id': 'r', 'status': 'cancelled', 'pause': pause},
                             {'HOME': str(self.root), 'USERPROFILE': str(self.root)})
        self.assertEqual(result.returncode, 0)
        self.assertTrue(self.pending())

    def test_pause_rejects_opencode_user_and_synthetic_messages(self):
        directory = self.root / 'opencode'
        directory.mkdir()
        self.record(session_id='s', run_id='r', harness='opencode', status='running', required_checks=['save'])
        with sqlite3.connect(directory / 'opencode.db') as db:
            db.execute('CREATE TABLE session_message (session_id, id, type, time_created)')
            for kind in ['synthetic', 'user']:
                db.execute('INSERT INTO session_message VALUES (?,?,?,?)', ('s', kind, kind, time.time() * 1000))
        db.close()
        for kind in ['synthetic', 'user']:
            pause = {'reason': 'user_stop', 'message_id': kind}
            result = self.invoke(self.recorder, ['--file', self.events], {'run_id': 'r', 'status': 'cancelled', 'pause': pause},
                                 {'XDG_DATA_HOME': str(self.root)})
            self.assertEqual(result.returncode, 0)
            self.assertTrue(self.pending())

    def test_pause_needs_a_current_event_from_the_same_session(self):
        home = {'CODEX_HOME': str(self.root)}
        log = self.root / 'sessions/rollout-test-s.jsonl'
        log.parent.mkdir()
        self.record(session_id='s', run_id='r', harness='codex', status='running', required_checks=['save'])
        rows = [{'type': 'session_meta', 'payload': {'id': 's'}},
                {'type': 'event_msg', 'timestamp': 1, 'payload': {'type': 'user_message'}},
                {'type': 'event_msg', 'timestamp': time.time(), 'payload': {'type': 'error', 'message': 'private'}},
                {'type': 'event_msg', 'timestamp': time.time(), 'payload': {'type': 'user_message', 'message': 'private'}},
                {'type': 'event_msg', 'timestamp': time.time(), 'payload': {'type': 'turn_aborted', 'reason': 'interrupted'}}]
        log.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        for status, reason, line, allowed in [('cancelled', 'user_stop', 2, False),
                                               ('cancelled', 'user_stop', 3, False),
                                               ('blocked', 'approval_required', 4, False),
                                               ('blocked', 'external_blocker', 3, False),
                                               ('cancelled', 'user_stop', 4, False),
                                               ('cancelled', 'user_stop', 5, True)]:
            with self.subTest(reason=reason, line=line):
                pause = {'reason': reason, 'evidence': str(log), 'line': line}
                self.invoke(self.recorder, ['--file', self.events], {'run_id': 'r', 'status': status, 'pause': pause}, home)
                self.assertEqual(not self.pending(), allowed)
        self.record(run_id='r', independent_checks=['save'])
        self.assertFalse(self.pending())
        self.assertNotIn('private', self.events.read_text())
        self.assertNotIn(str(log), self.events.read_text())
        self.record(run_id='r', status='running')
        self.assertEqual(self.pending()[0]['outstanding'], {'save': 'missing'})
        resumed = self.invoke(self.recorder, ['--file', self.events, '--recoverable', 's'])
        self.assertIn('running', resumed.stdout)
        self.invoke(self.recorder, ['--file', self.events], {'run_id': 'r', 'status': 'cancelled', 'pause': pause}, home)
        self.assertTrue(self.pending())
        rows[0]['payload']['id'] = 'other'
        log.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        self.invoke(self.recorder, ['--file', self.events], {'run_id': 'r', 'status': 'cancelled', 'pause': pause}, home)
        self.assertEqual(self.pending()[0]['outstanding'], {'save': 'missing'})

    def test_a_retry_keeps_the_task_requirements_without_inheriting_passes(self):
        self.record(run_id='first', task_id='t', session_id='s', status='running', required_checks=['restart'])
        proof = {'status': 'pass', 'exit_code': 0, 'evidence': str(self.events)}
        self.record(run_id='first', status='partial', checks={'restart': proof})
        self.record(run_id='second', task_id='t', harness='codex', session_id='s', status='running', required_checks=['save'])
        close = self.invoke(self.recorder, ['--file', self.events], {
            'run_id': 'second', 'status': 'done', 'acceptance': 'pass', 'checks': {'save': self.command()}})
        self.assertEqual(json.loads(close.stdout)['outstanding'], {'restart': 'missing'})

    def test_kata_checks_the_working_version_before_and_after_cleanup(self):
        self.record(run_id='r', session_id='s', harness='codex', playbook='kata', status='running',
                    required_checks=['behavior'])
        before = self.command()
        self.record(run_id='r', steps=['before'], checks={'behavior': before})
        Path(before['targets'][0]).write_text('version 2')
        close = dict(run_id='r', status='done', acceptance='pass', tests={'status': 'pass'})
        self.record(**close, checks={'behavior': before})
        self.assertEqual(json.loads(self.events.read_text().splitlines()[-1])['status'], 'partial')
        self.record(run_id='worker', parent_run_id='r', harness='codex', session_id='child')
        after = {**self.command(session='child'), 'source_run_id': 'worker'}
        self.record(run_id='r', steps=['after'], checks={'behavior': after})
        self.record(**close, checks={'behavior': after})
        rows = [json.loads(line) for line in self.events.read_text().splitlines()]
        steps = {r['steps'][0]: r['checks']['behavior'] for r in rows if r.get('steps')}
        self.assertEqual(steps['before']['status'], 'pass')
        self.assertEqual(steps['after']['status'], 'pass')
        self.assertNotEqual(steps['before']['target_sha256'], steps['after']['target_sha256'])
        self.assertEqual(rows[-1]['status'], 'done')

    def test_an_unverified_acceptance_or_failed_suite_prevents_completion(self):
        self.record(run_id='r', session_id='s', harness='codex', required_checks=['save'])
        proof = self.command()
        for metadata in [{}, {'acceptance': 'pass'}, {'acceptance': 'unavailable'}, {'acceptance': 'fail'},
                         {'acceptance': 'pass', 'tests': {'failed': 1, 'status': 'pass'}},
                         {'acceptance': 'pass', 'tests': {'status': 'unavailable'}}]:
            with self.subTest(metadata=metadata):
                self.record(run_id='r', status='done', checks={'save': proof}, **metadata)
                self.assertEqual(json.loads(self.events.read_text().splitlines()[-1])['status'], 'partial')

    def test_final_evidence_must_support_every_check_in_this_run(self):
        self.record(run_id='r', session_id='s', harness='codex', status='running', required_checks=['deploy'])
        self.record(run_id='other', session_id='other', harness='codex', required_checks=['unrelated'])
        self.record(run_id='worker', session_id='worker', harness='codex', parent_run_id='r')
        old = self.root / 'private-plan'
        old.write_text('private plan')
        def finish(check, expected):
            self.record(run_id='r', status='done', acceptance='pass', tests={'status': 'pass'}, checks={'deploy': check})
            event = json.loads(self.events.read_text().splitlines()[-1])
            self.assertEqual(event['status'], 'done' if expected == 'pass' else 'partial')
            self.assertEqual(event['acceptance'], expected)
            return event['checks']['deploy']
        finish({'status': 'pass', 'evidence': str(old), 'exit_code': 0}, 'unavailable')
        finish({**self.command(exit_code=1), 'exit_code': 0}, 'fail')
        finish(self.command(moment=1), 'unavailable')
        finish({**self.command(), 'targets': []}, 'unavailable')
        finish({**self.command(), 'status': 'fail'}, 'fail')
        finish({**self.command(), 'status': 'unavailable'}, 'unavailable')
        finish({**self.command(session='other'), 'source_run_id': 'other'}, 'unavailable')
        finish(self.command(session='other'), 'unavailable')
        check = {**self.command(session='worker'), 'source_run_id': 'worker'}
        result = finish(check, 'pass')
        self.assertIn('sha256', result)
        self.assertIn('target_sha256', result)
        self.assertEqual(result['source_run_id'], 'worker')
        self.assertNotIn('private', self.events.read_text())
        os.utime(check['targets'][0], (time.time()+1, time.time()+1))
        finish(check, 'unavailable')


class MeasurementTest(SharedChecksTest):
    recorder = RECORD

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
        self.record(task_id='t1', run_id='r1', harness='codex', session_id='s', started_at=100,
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
        scratch = self.root / '.local/state/kata/checks.jsonl'
        home = {'HOME': str(self.root), 'USERPROFILE': str(self.root)}
        start = self.invoke(script, [], {'run_id': 'r2', 'required_checks': ['deploy'],
                                         'usage': {'total_tokens': 123}, 'session_id': 's'}, home)
        self.assertEqual(start.returncode, 0, start.stderr)
        self.invoke(script, [], {'run_id': 'r2', 'status': 'done', 'acceptance': 'pass'}, home)
        pending = self.invoke(script, ['--pending', 's'], env=home)
        self.assertEqual(json.loads(pending.stdout)['outstanding'], {'deploy': 'missing'})
        self.invoke(script, [], {'run_id': 'worker', 'parent_run_id': 'r2', 'session_id': 'w',
                                 'harness': 'codex', 'usage': {'total_tokens': 55}}, home)
        self.invoke(script, [], {'run_id': 'r2', 'independent_checks': ['deploy']}, home)
        proof = dict(self.command(session='w'), source_run_id='worker')
        self.invoke(script, [], {'run_id': 'r2', 'verified_checks': {'deploy': proof}},
                    {**home, 'CODEX_THREAD_ID': 'w'})
        finish = self.invoke(script, [], {'run_id': 'r2', 'status': 'done', 'acceptance': 'pass',
                                         'tests': {'status': 'pass'}, 'checks': {'deploy': proof}}, home)
        self.assertEqual(json.loads(finish.stdout)['status'], 'done')
        self.assertNotIn('usage', scratch.read_text())
        self.assertEqual(self.events.read_text(encoding='utf-8'), raw)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]])
