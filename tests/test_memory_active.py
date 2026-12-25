import json
import os
import shutil
from pathlib import Path
import shlex
import subprocess
import sys
import unittest

import test_memory_decision as decisions


class ActiveMemoryTest(unittest.TestCase):
    def setUp(self):
        self.memory = decisions.MemoryDecisionTest()
        self.addCleanup(self.memory.doCleanups)
        self.memory.setUp()
        self.memory.env["USERPROFILE"] = self.memory.env["HOME"]

    def sqlite(self, command):
        cli = decisions.CLI.with_name("memory-sqlite")
        result = subprocess.run(
            [sys.executable, cli, command, self.memory.repo],
            env=self.memory.env, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    @unittest.skipIf(os.name == "nt", "PATH fixture uses a POSIX executable")
    def test_hooks_and_decisions_use_sqlite_for_document_content(self):
        memory = self.memory
        self.sqlite("activate")
        home = Path(memory.env["HOME"])
        wrapper = home / "git"
        wrapper.write_text(
            "#!/usr/bin/env bash\n"
            'case " $* " in *" cat-file --batch "*|*" show "*:*) exit 92 ;; esac\n'
            f'exec {shlex.quote(shutil.which("git"))} "$@"\n')
        wrapper.chmod(0o700)
        memory.env["PATH"] = str(home) + os.pathsep + memory.env["PATH"]
        self.assertEqual(memory.cli("get", decisions.KEY), "Use A.\n")
        hook = decisions.CLI.parents[1] / "hooks/inject-memory.sh"
        for mode in (["core"], ["lookup", "CORE.md"]):
            output = subprocess.check_output(
                [decisions.BASH, hook, memory.repo, *mode], env=memory.env, input=b"{}")
            self.assertIn(b"Use A.", output)

    def test_rejected_revision_does_not_repeat_import_on_every_read(self):
        memory = self.memory
        self.sqlite("activate")
        memory.write("shell.md", "token: " + "x" * 12)
        memory.commit()
        result = subprocess.run([sys.executable, decisions.CLI, "get", decisions.KEY],
                                env=memory.env, capture_output=True, check=True)
        self.assertEqual(result.stdout, b"Use A.\n")
        self.assertEqual(result.stderr.count(b"memory-sqlite:"), 1)
        memory.write("shell.md", "Restored.\n")
        memory.commit()
        self.assertEqual(memory.cli("get", decisions.KEY), "Use A.\n")
        self.assertEqual(json.loads(self.sqlite("status"))["backend"], "sqlite")

    def test_oversized_lookup_reads_pinned_sqlite_body(self):
        memory = self.memory
        body = "Long memory.\n" * 2000
        memory.write("shell.md", body)
        memory.commit()
        self.sqlite("activate")
        hook = decisions.CLI.parents[1] / "hooks/inject-memory.sh"
        response = subprocess.check_output(
            [decisions.BASH, hook, memory.repo, "lookup", "shell.md"], env=memory.env)
        lines = json.loads(response)["hookSpecificOutput"]["additionalContext"].splitlines()
        command = shlex.split(lines[-1])
        self.assertNotEqual(command[0], "git")
        self.assertEqual(subprocess.check_output(command, env=memory.env), body.encode())
        memory.write("shell.md", "Next version.\n")
        memory.commit()
        self.sqlite("refresh")
        self.assertEqual(subprocess.check_output(command, env=memory.env), body.encode())

    def test_published_decision_is_not_retried_when_database_cannot_be_replaced(self):
        memory = self.memory
        database = Path(json.loads(self.sqlite("activate"))["db"])
        database.rename(database.with_suffix(".saved"))
        database.mkdir()
        memory.cli("set", decisions.KEY, "--scope", "global", value="Use B.\n")
        self.assertIn("Use B.", memory.git("-C", memory.remote, "show", "main:CORE.md"))
        self.assertEqual(memory.cli("get", decisions.KEY), "Use B.\n")
        database.rmdir()
        self.sqlite("activate")
        self.assertEqual(memory.cli("get", decisions.KEY), "Use B.\n")

    def test_decision_survives_sqlite_round_trip(self):
        memory = self.memory
        self.sqlite("activate")
        self.assertEqual(memory.cli("get", decisions.KEY), "Use A.\n")
        memory.cli("set", decisions.KEY, "--scope", "global", value="Use B.\n")

        status = json.loads(self.sqlite("status"))
        revision = memory.git("-C", memory.repo, "rev-parse", "main").strip()
        self.assertEqual(status["backend"], "sqlite")
        self.assertEqual(status["revision"], revision)
        self.assertIs(type(status["files"]), int)
        self.assertEqual(status["files"], 4)
        self.assertIs(type(status["decisions"]), int)
        self.assertEqual(status["decisions"], 1)
        self.assertEqual(memory.git("-C", memory.remote, "rev-parse", "main").strip(), revision)
        self.assertIn(decisions.MARK + "Use B.", memory.git("-C", memory.remote, "show", "main:CORE.md"))
        self.assertEqual(memory.cli("get", decisions.KEY), "Use B.\n")

        self.sqlite("deactivate")
        self.assertEqual(json.loads(self.sqlite("status"))["backend"], "git")
        self.assertEqual(memory.cli("get", decisions.KEY), "Use B.\n")


if __name__ == "__main__":
    unittest.main()
