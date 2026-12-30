import contextlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


BIN = Path(__file__).resolve().parents[1] / "agent-shared/bin"
LOCAL_PAIR = """
import os, runpy, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import memory_sync_config as config
peer = sys.argv[2]
def local(script, mode):
    start = "import os,runpy,sys; os.environ['HOME']=os.environ['USERPROFILE']=sys.argv[1]; sys.argv=sys.argv[2:]; runpy.run_path(sys.argv[0],run_name='__main__')"
    return [sys.executable, '-B', '-c', start, peer, str(config.BIN/script), mode]
config.ssh_command = local
if sys.argv[3:] == ["reject-backup"]:
    run = config.subprocess.run
    def limited_disk(args, *rest, **options):
        if args[1:2] == [config.BIN / "memory-sqlite"] and args[4:5] == ["backup"]:
            raise OSError("insufficient space for a second database")
        return run(args, *rest, **options)
    config.subprocess.run = limited_disk
sys.argv = [str(config.BIN/'memory_sync_history.py')]
runpy.run_path(sys.argv[0], run_name='__main__')
"""


class SyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.left, self.right = [Path(tmp.name) / name for name in ("first home", "次の端末")]
        for home in (self.left, self.right):
            (home / ".local/state/agent-memory").mkdir(mode=0o700, parents=True)

    def env(self, home):
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), PYTHONPATH=str(BIN),
                   PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        env.pop("AGENT_HISTORY_DB", None)
        return env

    def cli(self, home, project, *args, text=""):
        db = home / ".local/state/agent-memory/history.sqlite3"
        result = subprocess.run([sys.executable, BIN / "memory-sqlite", "--db", db, "--project", project, *args],
                                env=self.env(home), input=text, encoding="utf-8", capture_output=True, check=True)
        return json.loads(result.stdout)

    def personal(self, home, *args):
        result = subprocess.run([sys.executable, BIN / "memory-sqlite", *args], env=self.env(home),
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def patch(self, home, path, body):
        patch = home / "patch.json"
        revision = self.personal(home, "status")["revision"]
        patch.write_text(json.dumps({"base": revision, "changes": {path: body}}), encoding="utf-8")
        patch.chmod(0o600)
        self.personal(home, "patch", revision, patch, "fixture", path)

    def folder_job(self, home, *args, expected=0, extra_env=None):
        env = self.env(home) | (extra_env or {})
        result = subprocess.run([sys.executable, BIN / "memory-sync", *args], env=env,
                                capture_output=True, timeout=90)
        log = home / ".local/state/agent-memory/sync/sync.log"
        self.assertEqual(result.returncode, expected, (result.stderr, log.read_text() if log.exists() else ""))
        return json.loads(result.stdout) if result.stdout else None

    def configure_folder(self):
        shared = self.left.parent / "共有 folder"
        shared.mkdir(mode=0o700)
        folder_id = None
        for name, home in (("left", self.left), ("right", self.right)):
            config = home / ".config/agent-memory/sync.json"
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps({"job": "memory-sync-test", "id": name, "folder": str(shared)}),
                              encoding="utf-8")
            self.personal(home, "init")
            if folder_id is not None:
                self.folder_job(home, "--prepare-folder", "0" * 32, expected=1)
                prepared = self.folder_job(home, "--prepare-folder", folder_id)
                self.assertEqual(prepared["folder_id"], folder_id)
            else:
                folder_id = self.folder_job(home, "--prepare-folder")["folder_id"]
        return shared

    def test_folder_sync_bootstraps_and_repeats_without_republishing_history(self):
        shared = self.configure_folder()
        self.patch(self.left, "arbitrary.md", "first note")
        self.patch(self.right, "projects/other.md", "second note")
        self.cli(self.left, "first-only", "decide", "one", text="first")
        self.cli(self.right, "second-only", "decide", "two", text="second")
        for home in (self.left, self.right, self.left):
            self.folder_job(home)
        for home in (self.left, self.right):
            self.personal(home, "checkout", home / "checkout")
            self.assertEqual((home / "checkout/arbitrary.md").read_text(encoding="utf-8"), "first note")
            self.assertEqual((home / "checkout/projects/other.md").read_text(encoding="utf-8"), "second note")
            self.assertEqual(self.cli(home, "first-only", "heads", "one")[0]["body"], "first")
            self.assertEqual(self.cli(home, "second-only", "heads", "two")[0]["body"], "second")
        outgoing = {path: path.stat().st_mtime_ns for path in (shared / "history").rglob("*.zst")}
        self.assertTrue(outgoing)
        for home in (self.left, self.right):
            self.folder_job(home)
        self.assertEqual({path: path.stat().st_mtime_ns for path in (shared / "history").rglob("*.zst")},
                         outgoing)
        self.cli(self.left, "first-only", "decide", "one", text="next")
        self.folder_job(self.left)
        self.folder_job(self.right)
        self.assertEqual(self.cli(self.right, "first-only", "heads", "one")[0]["body"], "next")
        updated = {path: path.stat().st_mtime_ns for path in (shared / "history").rglob("*.zst")}
        self.assertEqual(len(updated), len(outgoing) + 1)
        self.assertTrue(outgoing.items() <= updated.items())
        self.assertFalse(list(shared.rglob("*.sqlite3")))

    def test_folder_conflict_keeps_both_notes_and_still_sends_history(self):
        shared = self.configure_folder()
        self.patch(self.left, "note.md", "base")
        self.folder_job(self.left)
        self.folder_job(self.right)
        for home, body in ((self.left, "left version"), (self.right, "right version")):
            self.patch(home, "note.md", body)
        self.cli(self.right, "solo", "decide", "new", text="received")
        self.folder_job(self.left)
        latest = shared / "personal/latest.zst"
        before = latest.read_bytes()
        self.folder_job(self.right, expected=1)
        self.assertEqual(latest.read_bytes(), before)
        self.folder_job(self.left)
        self.assertEqual(self.cli(self.left, "solo", "heads", "new")[0]["body"], "received")
        self.personal(self.right, "checkout", self.right / "checkout")
        self.assertEqual((self.right / "checkout/note.md").read_text(encoding="utf-8"), "right version")
        shown = self.folder_job(self.right, "--personal-conflicts")
        self.assertEqual(shown["conflicts"]["note.md"], {"local": "right version", "shared": "left version"})
        resolution = self.right / "resolve.json"
        resolution.write_text(json.dumps({"base": shown["base"],
                                          "changes": {"note.md": "left and right"}}), encoding="utf-8")
        resolution.chmod(0o600)
        self.folder_job(self.right, "--resolve-personal", resolution)
        self.folder_job(self.left)
        self.personal(self.left, "checkout", self.left / "resolved")
        self.assertEqual((self.left / "resolved/note.md").read_text(encoding="utf-8"), "left and right")

    def test_folder_conflicting_history_id_does_not_replace_either_side(self):
        self.configure_folder()
        self.cli(self.left, "demo", "decide", "shared", text="common")
        packet = self.left / "original.zst"
        self.cli(self.left, "demo", "export", packet)
        self.cli(self.right, "demo", "merge", packet)
        self.cli(self.right, "demo", "decide", "independent", text="right")
        with contextlib.closing(sqlite3.connect(self.right / ".local/state/agent-memory/history.sqlite3")) as db, db:
            db.execute("UPDATE events SET body=(SELECT max(number) FROM bodies) WHERE sequence=1")
        self.cli(self.left, "demo", "decide", "shared", text="left successor")
        self.folder_job(self.left)
        self.folder_job(self.right, expected=1)
        self.folder_job(self.left)
        self.assertEqual(self.cli(self.left, "demo", "heads", "shared")[0]["body"], "left successor")
        self.assertEqual(self.cli(self.right, "demo", "heads", "shared")[0]["body"], "right")
        self.assertEqual(self.cli(self.left, "demo", "heads", "independent")[0]["body"], "right")

    def test_folder_scan_failure_does_not_publish_data(self):
        shared = self.configure_folder()
        self.patch(self.left, "note.md", "first note")
        self.cli(self.left, "solo", "decide", "one", text="first")
        self.folder_job(self.left, expected=1, extra_env={"GITLEAKS_CONFIG": str(self.left / "missing.toml")})
        self.assertFalse(list(shared.rglob("*.zst")))
        self.folder_job(self.left)
        self.folder_job(self.right)
        self.assertEqual(self.cli(self.right, "solo", "heads", "one")[0]["body"], "first")

    def test_folder_gitleaks_detection_holds_record_but_transfers_other_history(self):
        shared = self.configure_folder()
        rule = self.left / "scan.toml"
        rule.write_text("[[rules]]\nid='sync-fixture'\nregex='SYNTHETIC_[A-Z]{12}'\n", encoding="utf-8")
        match = "SYNTHETIC_" + "EXAMPLEBLOCK"
        self.patch(self.left, "note.md", match)
        self.cli(self.left, "solo", "decide", "public", text="portable")
        self.cli(self.left, "solo", "decide", "held", text=match)
        self.folder_job(self.left, expected=1, extra_env={"GITLEAKS_CONFIG": str(rule)})
        self.assertFalse((shared / "personal/latest.zst").exists())
        self.folder_job(self.right)
        self.assertEqual(self.cli(self.right, "solo", "heads", "public")[0]["body"], "portable")
        self.assertEqual(self.cli(self.right, "solo", "heads", "held"), [])

    def test_folder_does_not_write_to_replacement_after_disconnect(self):
        shared = self.configure_folder()
        self.patch(self.left, "note.md", "private")
        self.cli(self.left, "solo", "decide", "one", text="local")
        original = shared.with_name("offline")
        shared.rename(original)
        shared.mkdir(mode=0o700)
        self.folder_job(self.left, expected=1)
        self.assertEqual(list(shared.iterdir()), [])
        self.assertEqual(self.cli(self.left, "solo", "heads", "one")[0]["body"], "local")
        self.personal(self.left, "checkout", self.left / "checkout")
        self.assertEqual((self.left / "checkout/note.md").read_text(encoding="utf-8"), "private")
        shared.rmdir()
        original.rename(shared)
        self.folder_job(self.left)

    def test_folder_can_select_another_share_then_return_to_the_first(self):
        self.configure_folder()
        self.patch(self.left, "note.md", "before change")
        self.folder_job(self.left)
        self.folder_job(self.right)
        config = self.left / ".config/agent-memory/sync.json"
        first = config.read_bytes()
        other = self.left.parent / "another share"
        other.mkdir(mode=0o700)
        config.write_text(json.dumps(json.loads(first) | {"folder": str(other)}), encoding="utf-8")
        self.folder_job(self.left, "--prepare-folder")
        self.patch(self.left, "note.md", "after change")
        self.folder_job(self.left)
        self.assertTrue((other / "personal/latest.zst").is_file())
        config.write_bytes(first)
        self.folder_job(self.left)
        self.folder_job(self.right)
        self.personal(self.right, "checkout", self.right / "checkout")
        self.assertEqual((self.right / "checkout/note.md").read_text(encoding="utf-8"), "after change")

    def exchange(self, expected=0, *, reject_backup=False):
        config = self.left / ".config/agent-memory/sync.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('{"peer":"test-peer","id":"left","job":"memory-sync-test"}', encoding="utf-8")
        args = ["reject-backup"] if reject_backup else []
        result = subprocess.run([sys.executable, "-B", "-c", LOCAL_PAIR, BIN, self.right, *args],
                                env=self.env(self.left), capture_output=True, timeout=90)
        self.assertEqual(result.returncode, expected, (result.stderr, result.stdout))
        return [json.loads(line) for line in result.stdout.splitlines()]

    def test_empty_history_reports_zero_transfers(self):
        for home in (self.left, self.right):
            self.cli(home, "demo", "search", "none")
        self.assertEqual(self.exchange(), [{"state": "ok", "sent": 0, "received": 0}])

    def test_ssh_sync_succeeds_without_space_for_a_database_copy(self):
        self.cli(self.left, "demo", "decide", "one", text="first")
        self.cli(self.right, "demo", "decide", "two", text="second")
        self.exchange(reject_backup=True)
        self.assertEqual(self.cli(self.right, "demo", "heads", "one")[0]["body"], "first")
        self.assertEqual(self.cli(self.left, "demo", "heads", "two")[0]["body"], "second")

    def test_held_project_does_not_block_others(self):
        self.cli(self.left, "demo", "decide", "one", text="first")
        self.cli(self.left, "private", "decide", "hold", text="held")
        self.cli(self.right, "ordinary", "decide", "two", text="second")
        name = "token=" + "x" * 20
        with contextlib.closing(sqlite3.connect(self.left / ".local/state/agent-memory/history.sqlite3")) as db, db:
            db.execute("UPDATE events SET project=? WHERE project='private'", (name,))
        result = self.exchange(expected=1)
        self.assertEqual(sum(row.get("held_send", 0) for row in result), 1)
        self.assertEqual(self.cli(self.left, "ordinary", "heads", "two")[0]["body"], "second")
        self.assertEqual(self.cli(self.right, "demo", "heads", "one")[0]["body"], "first")
        self.assertEqual(self.cli(self.right, name, "heads", "hold"), [])

    def test_conflicting_id_does_not_block_independent_decisions(self):
        self.cli(self.left, "demo", "decide", "shared", text="original")
        self.cli(self.left, "demo", "decide", "shared", text="intermediate")
        self.cli(self.right, "demo", "search", "none")
        self.exchange()
        self.cli(self.left, "demo", "decide", "shared", text="child")
        self.cli(self.left, "demo", "decide", "one", text="first")
        self.cli(self.right, "demo", "decide", "two", text="second")
        with contextlib.closing(sqlite3.connect(self.right / ".local/state/agent-memory/history.sqlite3")) as db, db:
            db.execute("UPDATE events SET body=(SELECT max(number) FROM bodies) WHERE sequence=1")
        result, = self.exchange(expected=1)
        self.assertEqual((result["sent"], result["received"]), (1, 1))
        self.assertEqual(self.cli(self.left, "demo", "heads", "shared")[0]["body"], "child")
        self.assertEqual(self.cli(self.right, "demo", "heads", "shared")[0]["body"], "intermediate")

    def test_sync_both_ways_and_repeat(self):
        generated = "ab" * 32
        self.cli(self.left, "demo", "decide", "one", text="first")
        self.cli(self.right, generated, "decide", "two", text="second")
        self.cli(self.right, "new-project", "decide", "other", text="new")
        result = self.exchange()
        self.assertEqual(sum(row["sent"] for row in result), 1)
        self.assertEqual(sum(row["received"] for row in result), 2)
        self.assertEqual(self.cli(self.left, generated, "heads", "two")[0]["body"], "second")
        self.assertEqual(self.cli(self.right, "demo", "heads", "one")[0]["body"], "first")
        self.assertEqual(self.cli(self.left, "new-project", "heads", "other")[0]["body"], "new")
        for row in self.exchange():
            self.assertEqual((row["sent"], row["received"]), (0, 0))

    def test_job_does_not_use_a_default_destination(self):
        result = subprocess.run([sys.executable, BIN / "memory-sync"], env=self.env(self.left),
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 1)
        log = (self.left / ".local/state/agent-memory/sync/sync.log").read_text()
        self.assertIn("personal_sync_job exit=1", log)
        self.assertIn("history_sync exit=1", log)


if __name__ == "__main__":
    unittest.main()
