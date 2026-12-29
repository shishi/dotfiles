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
sys.argv = [str(config.BIN/'memory_sync_history.py')]
runpy.run_path(sys.argv[0], run_name='__main__')
"""


class SyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.left, self.right = [Path(tmp.name) / name for name in ("first home", "次の端末")]
        for home in (self.left, self.right):
            (home / ".local/state/agent-memory").mkdir(parents=True)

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

    def exchange(self, expected=0):
        result = subprocess.run([sys.executable, "-B", "-c", LOCAL_PAIR, BIN, self.right],
                                env=self.env(self.left), capture_output=True, timeout=90)
        self.assertEqual(result.returncode, expected, (result.stderr, result.stdout))
        return [json.loads(line) for line in result.stdout.splitlines()]

    def test_empty_history_reports_zero_transfers(self):
        for home in (self.left, self.right):
            self.cli(home, "demo", "search", "none")
        self.assertEqual(self.exchange(), [{"state": "ok", "sent": 0, "received": 0}])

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
