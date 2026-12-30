from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

import test_memory_decision as decisions

SQLITE = decisions.CLI.parent / "memory-sqlite"
WRITE_NOTE = """
import io, json, os, subprocess, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import memory_sync_personal as ssh
import personal_sync as folder
os.umask(0o077)
def write_note():
    subprocess.run([sys.executable, ssh.BIN / "memory-note", "--project", "demo", "put", "draft"],
                   input=b"offline", check=True)
"""


class PersonalSyncTest(unittest.TestCase):
    def setUp(self):
        self.fixture = decisions.MemoryDecisionTest()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.root = Path(self.fixture.tmp.name)
        self.exchange = self.root / "exchange"
        self.exchange.mkdir(mode=0o700)
        self.a, self.b = self.root / "a", self.root / "b"
        self.sql(self.a, "adopt", self.fixture.repo)
        self.sql(self.b, "adopt", self.fixture.repo)

    def run_cli(self, home, *args, cli=SQLITE, value=""):
        env = {**self.fixture.env, "HOME": str(home), "USERPROFILE": str(home)}
        return subprocess.run([sys.executable, cli, *args], env=env, capture_output=True,
                              encoding="utf-8", input=value)

    def sql(self, home, *args):
        result = self.run_cli(home, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def sync(self, home, *args):
        return self.sql(home, "sync-personal", self.exchange, *args)

    def patch(self, home, changes):
        base = self.sql(home, "status")["revision"]
        path = home / "patch"
        path.write_text(json.dumps(dict(base=base, changes=changes)))
        self.sql(home, "patch", base, path, "fixture", *changes)

    def failed_sync(self, home, *args):
        before = self.sql(home, "revisions")
        result = self.run_cli(home, "sync-personal", self.exchange, *args)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(self.sql(home, "revisions"), before)
        return result.stderr

    def test_first_receive_replaces_only_the_unedited_initial_documents(self):
        self.sync(self.a)
        fresh = self.root / "new"
        self.sql(fresh, "init")
        self.assertTrue(self.sync(fresh, "--receive-only")["current"])
        self.sql(fresh, "checkout", fresh / "copy")
        self.assertIn("Use A.", (fresh / "copy/CORE.md").read_text())
        self.assertTrue(self.sync(fresh)["current"])
        edited = self.root / "edited"
        self.sql(edited, "init")
        self.patch(edited, {"CORE.md": "Local edit."})
        self.assertIn("--conflicts", self.failed_sync(edited, "--receive-only"))
        conflicts = self.sync(edited, "--conflicts")["conflicts"]
        self.assertEqual(set(conflicts), {"CORE.md"})
        self.assertEqual(conflicts["CORE.md"]["local"], "Local edit.")

    def test_initial_receive_keeps_local_additions_and_accepts_shared_documents(self):
        self.sync(self.a)
        fresh = self.root / "new"
        self.sql(fresh, "init")
        self.patch(fresh, {"local.md": "Local addition."})
        latest = self.exchange / "personal/latest.zst"
        shared = latest.read_bytes()
        self.assertFalse(self.sync(fresh, "--receive-only")["current"])
        self.assertEqual(latest.read_bytes(), shared)
        self.sql(fresh, "checkout", fresh / "copy")
        self.assertEqual((fresh / "copy/local.md").read_text(), "Local addition.")
        self.assertIn("Use A.", (fresh / "copy/CORE.md").read_text())
        self.assertTrue(self.sync(fresh)["current"])
        self.assertTrue(self.sync(self.a)["current"])
        self.sql(self.a, "checkout", self.a / "copy")
        self.assertEqual((self.a / "copy/local.md").read_text(), "Local addition.")

    def test_incompatible_trees_require_explicit_resolution(self):
        self.patch(self.a, {"notes/Foo.md": "one", "topic.md": "page",
                            "CORE.md": "<!-- decision: example -->\nFirst.\n"})
        self.patch(self.b, {"notes/foo.md": "two", "topic.md/detail.md": "detail",
                            "shell.md": "<!-- decision: example -->\nSecond.\n"})
        self.sync(self.a)
        self.assertIn("--conflicts", self.failed_sync(self.b))
        shown = self.sync(self.b, "--conflicts")
        changes = {"notes/Foo.md": "one and two", "notes/foo.md": None,
                   "topic.md": None, "topic.md/detail.md": "page and detail",
                   "CORE.md": "<!-- decision: example -->\nCombined.\n", "shell.md": "second"}
        self.assertEqual(set(shown["conflicts"]), set(changes))
        answer = self.b / "answer"
        answer.write_text(json.dumps(dict(base=shown["base"], changes=changes)))
        answer.chmod(0o600)
        self.sync(self.b, "--resolve", answer)
        self.sync(self.a)
        self.sql(self.a, "checkout", self.a / "copy")
        self.assertEqual((self.a / "copy/notes/Foo.md").read_text(), "one and two")
        self.assertEqual((self.a / "copy/topic.md/detail.md").read_text(), "page and detail")

    def test_receive_only_keeps_late_edits_local_until_next_sync(self):
        self.sync(self.a)
        self.sync(self.b)
        self.patch(self.a, {"remote.md": "shared"})
        self.sync(self.a)
        self.patch(self.b, {"late.md": "local"})
        for _ in range(2):
            result = self.sync(self.b, "--receive-only")
            self.assertEqual(result, {"current": False})
        self.sql(self.b, "checkout", self.b / "copy")
        self.assertEqual((self.b / "copy/remote.md").read_text(), "shared")
        self.assertEqual((self.b / "copy/late.md").read_text(), "local")
        self.assertEqual(self.sync(self.b), {"current": True})
        self.assertEqual(self.sync(self.a, "--receive-only"), {"current": True})

    def test_folder_metadata_is_ignored(self):
        self.sync(self.a)
        (self.exchange / "personal/.DS_Store").write_bytes(b"metadata")
        (self.exchange / "personal/._latest.zst").write_bytes(b"metadata")
        self.assertEqual(self.sync(self.b), {"current": True})

    def test_case_collision_cannot_break_checkout(self):
        self.patch(self.a, {"notes/Foo.md": "one"})
        self.patch(self.b, {"notes/foo.md": "two"})
        self.sync(self.a)
        self.assertIn("--conflicts", self.failed_sync(self.b))
        self.assertEqual(set(self.sync(self.b, "--conflicts")["conflicts"]), {"notes/Foo.md", "notes/foo.md"})

    def test_directory_aliases_remain_distinct_until_resolved(self):
        self.patch(self.a, {"Notes/alpha.md": "one"})
        self.patch(self.b, {"notes/beta.md": "two"})
        self.sync(self.a)
        self.assertEqual(set(self.sync(self.b, "--conflicts")["conflicts"]),
                         {"Notes/alpha.md", "notes/beta.md"})

    def test_resolution_requires_current_local_and_shared_versions(self):
        self.patch(self.a, {"shell.md": None, "new.md": "new"})
        self.patch(self.b, {"shell.md": "local edit"})
        self.sync(self.a)
        self.assertIn("--conflicts", self.failed_sync(self.b))
        answer = self.b / "answer"
        args = ("--resolve", answer)
        changes = {"shell.md": "merged"}

        def resolve(changes):
            shown = self.sync(self.b, "--conflicts")
            answer.write_text(json.dumps(dict(base=shown["base"], changes=changes)))
            answer.chmod(0o600)
            return shown["conflicts"]

        self.assertEqual(resolve(changes), {"shell.md": dict(local="local edit", shared=None)})
        self.patch(self.b, {"shell.md": "second edit"})
        self.failed_sync(self.b, *args)
        resolve(changes)
        self.patch(self.a, {"other.md": "other"})
        self.sync(self.a)
        self.failed_sync(self.b, *args)
        resolve({})
        self.failed_sync(self.b, *args)
        resolve({"shell.md": "token: " + "x" * 12})
        self.failed_sync(self.b, *args)
        resolve(changes)
        answer.write_text('{"changes":{"shell.md":null},' + answer.read_text()[1:])
        self.failed_sync(self.b, *args)
        resolve(changes)
        self.sync(self.b, *args)
        self.sync(self.a)
        self.sql(self.a, "checkout", self.a / "copy")
        self.assertEqual((self.a / "copy/shell.md").read_text(), "merged")
        self.sql(self.b, "checkout", self.b / "copy")
        self.assertEqual((self.b / "copy/new.md").read_text(), "new")

    def test_different_migration_requires_review_of_every_difference(self):
        other = self.root / "other"
        self.fixture.write("shell.md", "other")
        self.fixture.commit()
        self.sql(other, "adopt", self.fixture.repo)
        self.patch(self.a, {"extra.md": "extra"})
        self.sync(self.a)
        self.failed_sync(other)
        shown = self.sync(other, "--conflicts")
        self.assertEqual(set(shown["conflicts"]), {"shell.md", "extra.md"})
        answer = other / "answer"
        answer.write_text(json.dumps(dict(base=shown["base"], changes={"shell.md": "other", "extra.md": None})))
        answer.chmod(0o600)
        self.sync(other, "--resolve", answer)
        self.sync(self.a)
        self.sql(self.a, "checkout", self.a / "copy")
        self.assertFalse((self.a / "copy/extra.md").exists())
        self.assertEqual((self.a / "copy/shell.md").read_text(), "other")

    def test_only_latest_survives_multiple_updates(self):
        shown = self.sync(self.a, "--conflicts")
        self.assertEqual(shown["conflicts"], {})
        self.assertIn("base", shown)
        self.assertFalse((self.exchange / "personal").exists())
        self.assertEqual(self.sync(self.a), {"current": True})
        self.patch(self.a, {"shell.md": None})
        self.assertEqual(self.sync(self.a), {"current": True})
        self.assertEqual(list((self.exchange / "personal").iterdir()), [self.exchange / "personal/latest.zst"])
        self.sync(self.b)
        self.sql(self.b, "checkout", self.b / "copy")
        self.assertFalse((self.b / "copy/shell.md").exists())

    def test_failed_replace_keeps_both_edits_for_retry(self):
        self.patch(self.b, {"remote.md": "received"})
        self.sync(self.b)
        self.patch(self.a, {"local.md": "unsent"})
        latest = self.exchange / "personal/latest.zst"
        before = latest.read_bytes()
        script = """
import os, runpy, sys
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(sys.argv[0]))
def fail(source, target):
    raise OSError("disk full")
os.replace = fail
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        result = self.run_cli(self.a, script, SQLITE, "sync-personal", self.exchange, cli="-c")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(latest.read_bytes(), before)
        self.patch(self.b, {"remote.md": "updated"})
        self.sync(self.b)
        self.sync(self.a)
        self.sync(self.b)
        self.sql(self.b, "checkout", self.b / "copy")
        self.assertEqual((self.b / "copy/local.md").read_text(), "unsent")
        self.assertEqual((self.b / "copy/remote.md").read_text(), "updated")

    def test_local_save_during_folder_io_invalidates_pending_sync(self):
        self.sync(self.a)
        self.patch(self.a, {"pending.md": "unsent"})
        latest = self.exchange / "personal/latest.zst"
        before = latest.read_bytes()
        for step in ("read", "publish"):
            with self.subTest(step=step):
                script = WRITE_NOTE + """
def during_io(*args):
    write_note()
    return read_latest(*args)
read_latest = folder.read_latest
if sys.argv[3] == "read":
    folder.read_latest = during_io
try:
    folder.sync(Path(sys.argv[2]), False, None, before_publish=(
        None if sys.argv[3] == "read" else lambda *_: write_note()))
except ValueError:
    sys.exit(0)
sys.exit(2)
"""
                result = self.run_cli(self.a, script, SQLITE.parent, self.exchange, step, cli="-c")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(latest.read_bytes(), before)
                self.patch(self.a, {"notebooks/demo/draft": None})
        self.sync(self.a)
        self.sync(self.b)
        self.sql(self.b, "checkout", self.b / "copy")
        self.assertEqual((self.b / "copy/pending.md").read_text(), "unsent")

    def test_retry_preserves_withdrawal_during_folder_replace(self):
        self.sync(self.a)
        self.patch(self.b, {"remote.md": "received"})
        self.sync(self.b)
        self.patch(self.a, {"notebooks/demo/draft": "withdraw me"})
        script = WRITE_NOTE + """
replace = os.replace
def withdraw(source, target):
    with ssh.memory.connect() as db:
        revision = ssh.memory.current(db)
    subprocess.run([sys.executable, ssh.BIN / "memory-note", "--project", "demo",
                    "remove", "draft", "--base", revision], check=True)
    replace(source, target)
os.replace = withdraw
try:
    folder.sync(Path(sys.argv[2]), False, None)
except ValueError as error:
    sys.stderr.buffer.write(str(error).encode())
    sys.exit(1)
"""
        result = self.run_cli(self.a, script, SQLITE.parent, self.exchange, cli="-c")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("再実行", result.stderr)
        self.sync(self.a)
        self.sync(self.b)
        for home in (self.a, self.b):
            self.sql(home, "checkout", home / "copy")
            self.assertFalse((home / "copy/notebooks/demo/draft").exists())
            self.assertEqual((home / "copy/remote.md").read_text(), "received")

    def test_local_save_during_ssh_ack_survives_retry(self):
        script = WRITE_NOTE + """
ssh.config = lambda: {"peer": "example", "id": "demo"}
with ssh.memory.connect() as db:
    revision = ssh.memory.current(db)
    files = ssh.memory.read(db, revision)
def line(data):
    return json.dumps(data).encode() + b"\\n"
ssh.client(io.BytesIO(line(dict(digest=ssh.memory.manifest(files), revision=revision))), io.BytesIO())
files["remote.md"] = "received"
digest = ssh.memory.manifest(files)
class Peer(io.BytesIO):
    def readline(self):
        if self.tell():
            write_note()
        return super().readline()
reply = line(dict(files=files, digest=digest))
ack = line(dict(revision="next", digest=digest))
try:
    ssh.client(Peer(reply + ack), io.BytesIO())
except ValueError:
    pass
else:
    sys.exit(2)
files["notebooks/demo/draft"] = "offline"
ssh.client(io.BytesIO(reply + line(dict(revision="final", digest=ssh.memory.manifest(files)))), io.BytesIO())
"""
        result = self.run_cli(self.a, script, SQLITE.parent, cli="-c")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.sql(self.a, "checkout", self.a / "copy")
        self.assertEqual((self.a / "copy/notebooks/demo/draft").read_text(), "offline")
        self.assertEqual((self.a / "copy/remote.md").read_text(), "received")

    def test_concurrent_writers_can_retry_without_losing_edits(self):
        self.patch(self.a, {"a.md": "first"})
        self.patch(self.b, {"b.md": "second"})
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda home: self.run_cli(home, "sync-personal", self.exchange),
                                     (self.a, self.b)))
        self.assertIn(0, [result.returncode for result in outcomes])
        for result in outcomes:
            if result.returncode:
                self.assertIn("再実行", result.stderr)
        self.sync(self.a)
        self.sync(self.b)
        self.sync(self.a)
        for home in (self.a, self.b):
            self.sql(home, "checkout", home / "copy")
            self.assertEqual((home / "copy/a.md").read_text(), "first")
            self.assertEqual((home / "copy/b.md").read_text(), "second")

    def test_interrupted_publication_can_retry(self):
        self.sync(self.a)
        self.patch(self.a, {"local.md": "retry"})
        latest = self.exchange / "personal/latest.zst"
        before = latest.read_bytes()
        script = """
import os, runpy, sys
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(sys.argv[0]))
def interrupted(source, target):
    os._exit(37)
os.replace = interrupted
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        result = self.run_cli(self.a, script, SQLITE, "sync-personal", self.exchange, cli="-c")
        self.assertEqual(result.returncode, 37, result.stderr)
        self.assertEqual(latest.read_bytes(), before)
        self.sync(self.a)
        self.sync(self.b)
        self.sql(self.b, "checkout", self.b / "copy")
        self.assertEqual((self.b / "copy/local.md").read_text(), "retry")

    def test_refuses_truncation_missing_file_and_legacy_exchange(self):
        self.failed_sync(self.a, "--receive-only")
        self.sync(self.a)
        latest = self.exchange / "personal/latest.zst"
        original = latest.read_bytes()
        latest.write_bytes(original[:-5])
        self.failed_sync(self.b)
        self.assertEqual(latest.read_bytes(), original[:-5])
        latest.unlink()
        self.failed_sync(self.a)
        legacy = latest.with_name("0000000000000001.zst")
        legacy.write_bytes(original)
        legacy.chmod(0o600)
        self.failed_sync(self.b)
        self.assertFalse(latest.exists())
        legacy.rename(latest)
        self.assertEqual(self.sync(self.a), {"current": True})

    def test_destination_must_exist_and_be_private(self):
        self.exchange.rmdir()
        self.assertIn("交換フォルダー", self.failed_sync(self.a))
        self.assertFalse(self.exchange.exists())
        if os.name == "posix":
            self.exchange.mkdir()
            self.exchange.chmod(0o755)
            self.failed_sync(self.a)
            self.assertFalse((self.exchange / "personal").exists())

    def test_first_sync_merges_offline_edits_and_propagates_withdrawal(self):
        self.patch(self.a, {"shell.md": None, "new.md": "新規"})
        self.patch(self.b, {"projects/demo.md": "更新"})
        self.sync(self.a)
        self.sync(self.b)
        self.sync(self.a)
        self.sql(self.a, "checkout", self.a / "copy")
        self.assertEqual((self.a / "copy/projects/demo.md").read_text(encoding="utf-8"), "更新")
        self.sql(self.b, "checkout", self.b / "copy")
        self.assertEqual((self.b / "copy/new.md").read_text(encoding="utf-8"), "新規")
        self.assertFalse((self.b / "copy/shell.md").exists())
        result = self.run_cli(self.a, "unset", decisions.KEY, "--scope", "global", cli=decisions.CLI)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.sync(self.a)
        self.sync(self.b)
        self.assertEqual(self.sql(self.b, "status")["decisions"], 0)
        before = self.sql(self.b, "revisions")
        self.assertEqual(self.sync(self.b), {"current": True})
        self.assertEqual(self.sql(self.b, "revisions"), before)
        self.assertFalse((self.b / ".local/state/agent-memory/history.sqlite3").exists())


if __name__ == "__main__":
    unittest.main()
