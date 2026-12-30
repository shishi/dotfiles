from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest


BIN = Path(__file__).resolve().parents[1] / "agent-shared/bin"


class MemorySaveTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.env = dict(os.environ, HOME=temp.name, USERPROFILE=temp.name, AGENT_HISTORY_DB="")
        self.base = self.sql("init")["revision"]

    def command(self, name, *args, data=b"", code=0, timeout=15):
        result = subprocess.run([sys.executable, BIN / name, *args], cwd=self.home, env=self.env,
                                input=data, capture_output=True, timeout=timeout)
        self.assertEqual(result.returncode, code, result.stderr.decode(errors="replace"))
        return result.stdout

    def sql(self, *args):
        return json.loads(self.command("memory-sqlite", *args))

    def submit(self, *args, data=b""):
        ticket = self.command("memory-save", *args, data=data, timeout=4).decode().strip()
        self.assertRegex(ticket, r"^[0-9a-f]{32}$")
        self.addCleanup(self.wait, ticket)
        return ticket

    def state(self, ticket):
        result = subprocess.run([sys.executable, BIN / "memory-save", "status", ticket],
                                cwd=self.home, env=self.env, capture_output=True, timeout=4)
        state = result.stdout.decode().rstrip()
        self.assertEqual(result.stderr, b"")
        self.assertEqual(result.returncode, 1 if state.startswith("failed ") else 0)
        return state

    def wait(self, ticket):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            state = self.state(ticket)
            if state != "pending":
                return state
            time.sleep(0.05)
        self.fail(f"Save {ticket} remained pending")

    def saved(self, ticket):
        state = self.wait(ticket)
        self.assertRegex(state, r"^saved [0-9a-f]{32}$")
        return state.split()[1]

    @contextmanager
    def lock_database(self):
        database = self.home / ".local/state/agent-memory/personal.sqlite3"
        db = sqlite3.connect(database)
        try:
            db.execute("BEGIN IMMEDIATE")
            yield
        finally:
            db.close()

    def test_decision_returns_ticket_while_sqlite_write_is_locked(self):
        key = "demo.setting"
        value = "次もこの設定を使います。\n".encode()
        with self.lock_database():
            ticket = self.submit("decision", "set", key, "--scope", "global", data=value)
            self.assertEqual(self.state(ticket), "pending")
        revision = self.saved(ticket)
        self.assertNotEqual(revision, self.base)
        self.assertEqual(self.command("memory-decision", "get", key), value)
        withdrawn = self.submit("decision", "unset", key, "--scope", "global")
        self.assertNotEqual(self.saved(withdrawn), revision)
        self.command("memory-decision", "get", key, code=1)
        self.assertEqual(self.saved(ticket), revision)

    def test_patch_saves_submitted_bytes_after_original_file_is_replaced(self):
        draft = self.home / "draft"
        body = b"# Updated\n\nReviewed text.\n"
        self.sql("checkout", draft)
        (draft / "CORE.md").write_bytes(body)
        patch = self.home / "change.patch"
        patch.write_bytes(self.command("memory-sqlite", "diff", self.base, draft, "CORE.md"))
        with self.lock_database():
            ticket = self.submit("patch", self.base, patch, "-", "CORE.md", data=b"memory: review text")
            patch.write_bytes(b"Replaced after submission")
        revision = self.saved(ticket)
        saved_draft = self.home / "saved"
        self.sql("checkout", saved_draft, "--revision", revision)
        self.assertEqual((saved_draft / "CORE.md").read_bytes(), body)

    def test_note_file_is_captured_before_submitter_deletes_it(self):
        original = self.home / "private draft.txt"
        body = "開発メモ\r\n本文".encode()
        original.write_bytes(body)
        args = ["--project", "demo"]
        name = "design notes"
        with self.lock_database():
            ticket = self.submit("note", *args, "put", name, "--file", original)
            original.unlink()
        revision = self.saved(ticket)
        self.assertEqual(self.command("memory-note", *args, "get", name), body)
        remove = self.submit("note", *args, "remove", name, "--base", revision)
        self.assertNotEqual(self.saved(remove), revision)
        self.assertEqual(json.loads(self.command("memory-note", *args, "list"))["names"], [])

    def test_concurrent_note_updates_report_the_losing_edit(self):
        args = ["--project", "demo"]
        name = "plan"
        initial = self.submit("note", *args, "put", name, data=b"initial")
        base = self.saved(initial)
        with self.lock_database():
            before = self.submit("note", *args, "put", name, "--base", base, data=b"first")
            after = self.submit("note", *args, "put", name, "--base", base, data=b"second")
        states = (self.wait(before), self.wait(after))
        self.assertEqual(states.count("failed conflict"), 1)
        winner = b"second" if states[0] == "failed conflict" else b"first"
        self.assertEqual(self.command("memory-note", *args, "get", name), winner)

    def test_independent_saves_survive_the_same_write_lock(self):
        with self.lock_database():
            decisions = [self.submit("decision", "set", key, "--scope", "global", data=key.encode())
                         for key in ("demo.first", "demo.second")]
            notes = [self.submit("note", "--project", "demo", "put", name, data=name.encode())
                     for name in ("one", "two")]
            self.assertEqual(self.state(notes[-1]), "pending")
        for ticket in decisions + notes:
            self.saved(ticket)
        for key in ("demo.first", "demo.second"):
            self.assertEqual(self.command("memory-decision", "get", key), key.encode() + b"\n")
        for name in ("one", "two"):
            self.assertEqual(self.command("memory-note", "--project", "demo", "get", name), name.encode())

    def test_concurrent_changes_to_one_decision_conflict(self):
        with self.lock_database():
            tickets = [self.submit("decision", "set", "demo.choice", "--scope", "global", data=value)
                       for value in (b"first", b"second")]
        states = [self.wait(ticket) for ticket in tickets]
        self.assertEqual(states.count("failed conflict"), 1)
        winner = b"second\n" if states[0] == "failed conflict" else b"first\n"
        self.assertEqual(self.command("memory-decision", "get", "demo.choice"), winner)

    def submit_without_worker(self):
        script = """import runpy, sys
from unittest.mock import patch
sys.argv = sys.argv[1:]
with patch('subprocess.Popen'):
    runpy.run_path(sys.argv[0], run_name='__main__')
"""
        output = subprocess.check_output(
            [sys.executable, "-c", script, BIN / "memory-save", "note", "--project", "demo", "put", "draft"],
            input=b"original", env=self.env, cwd=self.home)
        return output.decode().strip()

    def test_status_recovers_when_worker_never_starts(self):
        ticket = self.submit_without_worker()
        with self.lock_database():
            self.assertEqual(self.state(ticket), "pending")
        self.assertRegex(self.state(ticket), "^saved ")
        self.assertEqual(self.command("memory-note", "--project", "demo", "get", "draft"), b"original")

    def test_status_does_not_repeat_interrupted_work(self):
        ticket = self.submit_without_worker()
        job = self.home / ".local/state/agent-memory/save-receipts" / ticket
        with self.lock_database():
            with subprocess.Popen([sys.executable, BIN / "memory-save", "--worker", ticket], env=self.env,
                                  cwd=self.home) as worker:
                try:
                    deadline = time.monotonic() + 4
                    while not (job / "running").exists():
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.05)
                finally:
                    worker.kill()
        self.assertEqual(self.state(ticket), "failed interrupted")
        self.assertFalse((job / "running").exists())
        self.assertEqual(self.sql("status")["revision"], self.base)

    def test_failed_save_cannot_publish_private_input_as_diagnostics(self):
        text = b"person's private note\x00"
        ticket = self.submit("note", "--project", "demo", "put", "plan", data=text)
        self.assertEqual(self.wait(ticket), "failed invalid-input")
        self.assertEqual(self.sql("status")["revision"], self.base)

    def test_save_accepts_only_mutating_commands_and_issued_ticket_ids(self):
        self.command("memory-save", "decision", "list", code=2)
        self.command("memory-save", "note", "--project", "demo", "get", "plan", code=2)
        self.command("memory-save", "status", "../../personal.active", code=2)
        self.command("memory-save", "status", "0" * 32, code=2)


if __name__ == "__main__":
    unittest.main()
