import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


RECOVER = Path(__file__).resolve().parents[1] / 'agent-shared/bin/agent-recover'
SESSION = '019182aa-99ba-7123-8901-123456789abc'


@unittest.skipUnless(sys.platform == 'linux', 'Linux kernel journal')
class RecoveryTest(unittest.TestCase):
    def launch(self, *args, state='running', playbook='kata', tty=True, **env):
        import pty
        import termios

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "run").mkdir()
            (root / "bin").mkdir()
            recover = shutil.copy(RECOVER, root / "bin")
            shutil.copy(RECOVER.with_name('kata-record.py'), root / "bin")
            cli = root / args[0]
            cli.write_text('''#!/usr/bin/env python3
import json, os, sys, time, tty
from pathlib import Path
log = Path("calls")
initial = not log.exists()
target = os.getenv("AGENT_RECOVERY_FILE")
with log.open("a") as stream:
    print(json.dumps([sys.argv[1:], target]), file=stream)
if initial or os.getenv("REPEAT"):
    if target and os.getenv("SESSION"):
        Path(target).write_text(os.environ["SESSION"] + "\\n")
    if os.getenv("EXIT"):
        sys.exit(int(os.environ["EXIT"]))
    if os.isatty(0):
        tty.setraw(0)
    pid = os.getpid() + int(os.getenv("OFFSET", "0"))
    Path("kernel").write_text(json.dumps({
        "MESSAGE": f"Out of memory: Killed process {pid} ({Path(sys.argv[0]).name}) total-vm:42kB",
        "__MONOTONIC_TIMESTAMP": str(time.monotonic_ns() // 1000),
        "_SOURCE_MONOTONIC_TIMESTAMP": "1" if os.getenv("STALE") else str(time.monotonic_ns() // 1000)
    }))
    os.kill(os.getpid(), 9)
''')
            journal = root / 'journalctl'
            journal.write_text("""#!/bin/sh
if [ "$DELAY" = 1 ] && [ ! -f queried ]; then
    touch queried
    exit 1
fi
cat kernel
""")
            for script in (cli, journal):
                script.chmod(0o755)
            events = root / 'events'
            events.write_text(json.dumps(dict(task_id='task', run_id='test', session_id=SESSION,
                                              status=state, playbook=playbook, harness=args[0], recorded_at=123,
                                              required_checks=['tests'])) + '\n')
            master, slave = pty.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, slave)
            attrs = termios.tcgetattr(slave)
            result = subprocess.run([recover, *args], cwd=root, timeout=10, stdin=slave if tty else subprocess.DEVNULL,
                                    stdout=slave, env=dict(PATH=tmp + ':' + os.environ['PATH'], HOME=tmp,
                                                           KATA_EVENTS=str(events), SESSION=SESSION) | env)
            calls = [json.loads(line) for line in (root / 'calls').read_text().splitlines()]
            if calls[0][1]:
                self.assertFalse(Path(calls[0][1]).exists())
                self.assertEqual(termios.tcgetattr(slave), attrs)
            return result.returncode, calls

    def test_resume_keeps_settings_and_replaces_old_prompt(self):
        for cli, options, prompt, resume in [
            ('codex', ['--no-daemon', '-s', 'read-only'], ['old'], ['resume', SESSION]),
            ('claude', ['--settings', 'settings.json'], ['old'], ['--resume', SESSION]),
            ('agy', ['--sandbox'], ['-i', 'old'], ['--conversation', SESSION, '-i']),
            ('opencode', ['--standalone', '.'], ['--prompt', 'old'], ['--session', SESSION, '--prompt']),
            ('opencode', ['--standalone'], ['--prompt', 'old'], ['--session', SESSION, '--prompt']),
        ]:
            with self.subTest(cli=cli):
                code, calls = self.launch(cli, *options, *prompt)
                self.assertEqual(code, 0)
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[0][0], options + prompt)
                self.assertEqual(calls[1][0][:-1], options + resume)
                self.assertNotIn('old', calls[1][0][-1])

    def test_no_restart_without_matching_kill_and_active_session(self):
        for params in [dict(EXIT='0'), dict(EXIT='137'), dict(OFFSET='1'), dict(STALE='1'),
                       dict(SESSION=''), dict(SESSION='other'), dict(state='done'),
                       dict(playbook='feature'), dict(state='blocked'), dict(state='cancelled')]:
            with self.subTest(params=params):
                code, calls = self.launch('codex', **params)
                self.assertEqual(len(calls), 1)
                self.assertEqual(code, int(params.get('EXIT', 137)))

    def test_resume_picker_does_not_swallow_following_permission_mode(self):
        code, calls = self.launch('claude', '--resume', '--permission-mode', 'plan')
        self.assertEqual(code, 0)
        self.assertEqual(calls[1][0][:-1], ['--permission-mode', 'plan', '--resume', SESSION])

    def test_waits_for_kernel_message(self):
        code, calls = self.launch('codex', '--no-daemon', 'resume', '--last', DELAY='1', state='partial')
        self.assertEqual(code, 0)
        self.assertEqual(calls[1][0][:-1], ['--no-daemon', 'resume', SESSION])

    def test_does_not_loop(self):
        code, calls = self.launch('codex', REPEAT='1')
        self.assertEqual(code, 137)
        self.assertEqual(len(calls), 2)

    def test_passthrough(self):
        for args, env in [(['codex', 'exec'], {}), (['claude', '-p'], {}), (['agy', 'acp'], {}),
                          (['opencode', 'run'], {}), (['codex'], dict(tty=False)),
                          (['codex'], dict(AGENT_DELEGATED_SESSION='1'))]:
            with self.subTest(args=args, env=env):
                self.assertEqual(self.launch(*args, EXIT='4', **env), (4, [[args[1:], None]]))


if __name__ == '__main__':
    unittest.main()
