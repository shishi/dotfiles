import json
from pathlib import Path
import subprocess
import sys
import unittest

import test_memory_decision as decisions


BIN = decisions.CLI.parent
PAIR = """
import os, runpy, sys
sys.path.insert(0, sys.argv[1])
import memory_sync_config as config
home = sys.argv[2]
def local(script, mode):
    start = "import os,runpy,sys; os.environ['HOME']=os.environ['USERPROFILE']=sys.argv[1]; sys.argv=sys.argv[2:]; runpy.run_path(sys.argv[0],run_name='__main__')"
    return [sys.executable, '-B', '-c', start, home, str(config.BIN/script), mode, config.client_id()]
config.ssh_command = local
sys.argv = [str(config.BIN/'memory_sync_personal.py')]
runpy.run_path(sys.argv[0], run_name='__main__')
"""


class PeerSync(unittest.TestCase):
    def setUp(self):
        fixture = decisions.MemoryDecisionTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.env = dict(fixture.env, PYTHONPATH=str(BIN), PYTHONUTF8="1")
        self.a, self.b, self.c = [Path(fixture.tmp.name) / name for name in ("a", "b", "c")]
        for home in (self.a, self.b, self.c):
            self.cli(home, "adopt", fixture.repo)
            if home != self.b:
                config = home / ".config/agent-memory/sync.json"
                config.parent.mkdir(parents=True)
                config.write_text(json.dumps({"id": home.name, "peer": "example"}))

    def cli(self, home, *args):
        result = subprocess.run([sys.executable, "-B", BIN / "memory-sqlite", *args],
                                env=dict(self.env, HOME=str(home), USERPROFILE=str(home)),
                                capture_output=True, check=True)
        return json.loads(result.stdout)

    def patch(self, home, changes):
        base = self.cli(home, "status")["revision"]
        patch = home / "patch"
        patch.write_text(json.dumps(dict(base=base, changes=changes)))
        self.cli(home, "patch", base, patch, "fixture", *changes)

    def sync(self, home, success=True):
        result = subprocess.run([sys.executable, "-B", "-c", PAIR, BIN, self.b],
                                env=dict(self.env, HOME=str(home), USERPROFILE=str(home)),
                                capture_output=True, timeout=60)
        self.assertEqual(result.returncode, int(not success), (result.stderr, result.stdout))
        self.assertEqual(json.loads(result.stdout), {"status": "current" if success else "outdated"})

    def test_three_peers_keep_changes_and_do_not_store_exchange_history(self):
        self.sync(self.a)
        self.sync(self.c)
        self.patch(self.a, {"new.md": "left"})
        self.patch(self.b, {"second.md": "right"})
        self.sync(self.a)
        self.sync(self.c)
        self.patch(self.c, {"new.md": None})
        self.sync(self.c)
        self.sync(self.a)
        before = self.cli(self.a, "status")
        self.sync(self.a)
        self.assertEqual(before, self.cli(self.a, "status"))
        for home in (self.a, self.b, self.c):
            self.cli(home, "checkout", home / "copy")
            self.assertFalse((home / "copy/new.md").exists())
            self.assertEqual((home / "copy/second.md").read_text(), "right")
            self.assertFalse(list((home / ".local/state/agent-memory").rglob("*.zst")))

    def test_unmatched_peer_cannot_overwrite_changes(self):
        self.patch(self.b, {"new.md": "right"})
        self.sync(self.a, False)
        self.cli(self.a, "checkout", self.a / "copy")
        self.assertFalse((self.a / "copy/new.md").exists())

    def test_a_restore_is_preserved(self):
        self.sync(self.a)
        self.patch(self.a, {"new.md": "temporary"})
        self.patch(self.a, {"new.md": None})
        self.patch(self.b, {"new.md": "right"})
        self.sync(self.a, False)
        self.cli(self.a, "checkout", self.a / "copy")
        self.assertFalse((self.a / "copy/new.md").exists())

    def test_a_restore_on_the_receiver_is_preserved(self):
        self.sync(self.a)
        self.patch(self.b, {"new.md": "temporary"})
        self.patch(self.b, {"new.md": None})
        self.patch(self.a, {"new.md": "right"})
        self.sync(self.a, False)
        self.cli(self.b, "checkout", self.b / "copy")
        self.assertFalse((self.b / "copy/new.md").exists())

    def test_different_endpoint_cannot_reuse_previous_match(self):
        self.sync(self.a)
        config = self.a / ".config/agent-memory/sync.json"
        config.write_text(json.dumps({"id": "a", "peer": "other"}))
        self.patch(self.b, {"new.md": "right"})
        self.sync(self.a, False)
        self.cli(self.a, "checkout", self.a / "copy")
        self.assertFalse((self.a / "copy/new.md").exists())

    def test_lost_acknowledgement_can_retry(self):
        self.sync(self.a)
        self.patch(self.a, {"write.md": "saved"})
        self.patch(self.b, {"other.md": "remote"})
        example = PAIR.replace("runpy.run_path(sys.argv[0], run_name='__main__')", """
import memory_sync_personal as app
read = app.read
def disconnect(stream):
    reply = read(stream)
    if set(reply) == {"digest", "revision"}:
        raise ConnectionError
    return reply
app.read = disconnect
try:
    app.main()
except ConnectionError:
    sys.exit(17)
""")
        result = subprocess.run([sys.executable, "-B", "-c", example, BIN, self.b],
                                env=dict(self.env, HOME=str(self.a), USERPROFILE=str(self.a)),
                                capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 17, result.stderr)
        self.cli(self.b, "checkout", self.b / "saved")
        self.assertEqual((self.b / "saved/write.md").read_text(), "saved")
        self.sync(self.a)
        self.sync(self.a)

    def test_conflict_keeps_both_originals(self):
        self.sync(self.a)
        self.patch(self.a, {"same.md": "left"})
        self.patch(self.b, {"same.md": "right"})
        self.sync(self.a, False)
        for home, value in [(self.a, "left"), (self.b, "right")]:
            self.cli(home, "checkout", home / "copy")
            self.assertEqual((home / "copy/same.md").read_text(), value)


if __name__ == "__main__":
    unittest.main()
