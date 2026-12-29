from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

import test_memory_decision as decisions

SQLITE = decisions.CLI.parent / "memory-sqlite"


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
            self.assertEqual(result["generation"], 2)
            self.assertFalse(result["published"])
        self.sql(self.b, "checkout", self.b / "copy")
        self.assertEqual((self.b / "copy/remote.md").read_text(), "shared")
        self.assertEqual((self.b / "copy/late.md").read_text(), "local")
        self.assertTrue(self.sync(self.b)["published"])
        self.assertEqual(self.sync(self.a, "--receive-only")["generation"], 3)

    def test_folder_metadata_is_not_a_generation(self):
        self.sync(self.a)
        (self.exchange / "personal/.DS_Store").write_bytes(b"metadata")
        (self.exchange / "personal/._0000000000000001.zst").write_bytes(b"metadata")
        self.assertFalse(self.sync(self.b)["published"])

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

    def interrupt_publication(self, phase):
        script = """
import os, runpy, sys
phase, cli = sys.argv[1:3]
sys.argv = sys.argv[2:]
sys.path.insert(0, os.path.dirname(cli))
link = os.link
def interrupt(source, target):
    if phase == "after":
        link(source, target)
    os._exit(42)
os.link = interrupt
runpy.run_path(cli, run_name="__main__")
"""
        result = self.run_cli(self.a, script, phase, SQLITE, "sync-personal", self.exchange, cli="-c")
        self.assertEqual(result.returncode, 42, result.stderr)

    def test_another_writers_identical_change_is_not_my_pending_publication(self):
        self.sync(self.a)
        self.sync(self.b)
        original = self.sql(self.a, "status")["revision"]
        self.patch(self.a, {"shell.md": None})
        self.interrupt_publication("before")
        self.sql(self.a, "restore", original, "--base", self.sql(self.a, "status")["revision"])
        self.assertFalse(self.sync(self.a)["published"])
        self.patch(self.b, {"shell.md": None})
        self.sync(self.b)
        self.assertFalse(self.sync(self.a)["published"])
        self.sql(self.a, "checkout", self.a / "copy")
        self.assertFalse((self.a / "copy/shell.md").exists())

    def test_retry_after_publication_respects_subsequent_deletion(self):
        self.sync(self.a)
        self.patch(self.a, {"new.md": "new"})
        self.interrupt_publication("after")
        self.sync(self.b)
        self.patch(self.b, {"new.md": None})
        self.sync(self.b)
        self.sync(self.a)
        self.sql(self.a, "checkout", self.a / "copy")
        self.assertFalse((self.a / "copy/new.md").exists())

    def test_interruption_before_publication_preserves_incoming_and_unsent_edits(self):
        self.patch(self.b, {"remote.md": "received"})
        self.sync(self.b)
        self.patch(self.a, {"local.md": "unsent"})
        self.interrupt_publication("before")
        self.sql(self.a, "checkout", self.a / "copy")
        self.assertTrue((self.a / "copy/remote.md").is_file())
        self.patch(self.b, {"remote.md": "updated"})
        self.sync(self.b)
        self.sync(self.a)
        self.sync(self.b)
        self.sql(self.b, "checkout", self.b / "copy")
        self.assertEqual((self.b / "copy/local.md").read_text(), "unsent")
        self.assertEqual((self.b / "copy/remote.md").read_text(), "updated")

    def test_concurrent_writers_can_retry_without_overwriting_a_generation(self):
        self.patch(self.a, {"a.md": "first"})
        self.patch(self.b, {"b.md": "second"})
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda home: self.run_cli(home, "sync-personal", self.exchange),
                                     (self.a, self.b)))
        self.assertIn(0, [result.returncode for result in outcomes])
        for result in outcomes:
            if result.returncode:
                self.assertIn("再実行", result.stderr)
        first = min((self.exchange / "personal").glob("*.zst"))
        original = first.read_bytes()
        self.sync(self.a)
        self.sync(self.b)
        self.sync(self.a)
        self.assertEqual(first.read_bytes(), original)
        for home in (self.a, self.b):
            self.sql(home, "checkout", home / "copy")
            self.assertEqual((home / "copy/a.md").read_text(), "first")
            self.assertEqual((home / "copy/b.md").read_text(), "second")

    def test_refuses_truncation_rollback_and_unrelated_history(self):
        self.sync(self.a)
        self.patch(self.a, {"new.md": "new"})
        self.sync(self.a)
        latest = max((self.exchange / "personal").glob("*.zst"))
        original = latest.read_bytes()
        latest.write_bytes(original[:-5])
        self.assertIn("世代", self.failed_sync(self.b))
        latest.unlink()
        self.failed_sync(self.a)
        self.patch(self.b, {"other.md": "other"})
        self.sync(self.b)
        self.failed_sync(self.a)
        latest.write_bytes(original)
        self.assertFalse(self.sync(self.a)["published"])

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
        self.assertFalse(self.sync(self.b)["published"])
        self.assertEqual(self.sql(self.b, "revisions"), before)
        self.assertFalse((self.b / ".local/state/agent-memory/history.sqlite3").exists())


if __name__ == "__main__":
    unittest.main()
