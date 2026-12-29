"""Offline integration tests for memory audit checkpoints."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


# 実行したエージェントの印をテストの間だけ消す。個人の git 設定の hook がエージェントの commit として検査しないようにする。
_AGENT_MARKERS = {}


def setUpModule():
    for name in ("CLAUDECODE", "CODEX_THREAD_ID", "ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID"):
        if name in os.environ:
            _AGENT_MARKERS[name] = os.environ.pop(name)


def tearDownModule():
    os.environ.update(_AGENT_MARKERS)


CLI = Path(__file__).resolve().parents[1] / "agent-shared/bin/memory-cases.py"


class CaseAuditTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.repo = self.work / "memory"
        self.guide = self.work / "guidance"
        for repo in (self.repo, self.guide):
            subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        (self.guide / "AGENTS.md").write_text("Read the original report.")
        self.commit(self.guide)
        (self.repo / "projects").mkdir()
        (self.repo / "MEMORY.md").write_text("# Index\n")
        (self.repo / "projects/k.md").write_text("<!-- decision: sample -->\n故障時の備えを定期的に点検する。\n\n"
                                                  "大切な写真を失った。予備の複製から元に戻せた。", encoding="utf-8")
        (self.repo / "z.md").write_text("満開の桜が川沿いに続き、花見客が昼食を楽しんだ。", encoding="utf-8")
        (self.repo / "a.md").write_text("中古の自転車を買い、坂道に備えてブレーキを交換した。", encoding="utf-8")
        self.commit(self.repo)

    def commit(self, repo):
        subprocess.run(["git", "-C", repo, "add", "-A"], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", "commit", "-qm", "fixture"], check=True)

    def call(self, *args, ok=True):
        env = dict(os.environ, HOME=str(self.work), USERPROFILE=str(self.work), XDG_CACHE_HOME=str(self.work / "cache"), TMPDIR=str(self.work))
        env["XDG_DATA_HOME"] = str(self.work / "empty-data")
        result = subprocess.run([sys.executable, CLI, "--repo", self.repo, "--guidance-repo", self.guide, *args],
                                env=env, capture_output=True, encoding="utf-8")
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        return result.stderr

    def test_audit_and_checkpoint(self):
        report = self.call("audit")
        self.assertEqual(report["changed"], ["a.md", "projects/k.md", "z.md"])
        self.assertEqual({row["path"] for row in report["catalog"]}, set(report["changed"]))
        self.assertEqual(self.call("ack", report["fingerprint"]), {"acknowledged": report["fingerprint"]})
        self.assertEqual(self.call("audit")["status"], "unchanged")
        self.assertEqual(self.call("audit", "--full")["catalog"], report["catalog"])
        (self.repo / "a.md").write_text("事故で消した画像をバックアップから復元した。", encoding="utf-8")
        (self.repo / "new.md").write_text("保存していた画像の控えで失われたデータを取り戻せた。", encoding="utf-8")
        self.commit(self.repo)
        self.assertIn("stale", self.call("ack", report["fingerprint"], ok=False))
        update = self.call("audit")
        self.assertEqual(update["changed"], ["a.md", "new.md"])
        self.assertEqual([r["path"] for r in update["catalog"]], update["changed"])
        self.assertIn("z.md", update["unindexed"])
        self.call("ack", update["fingerprint"])
        (self.repo / "new.md").unlink()
        self.commit(self.repo)
        deletion = self.call("audit")
        self.assertEqual(deletion["removed"], ["new.md"])
        self.assertNotIn("new.md", [row["path"] for row in deletion["catalog"]])
        self.call("ack", deletion["fingerprint"])
        (self.guide / "AGENTS.md").write_text("Trace provenance when restoring files.")
        self.commit(self.guide)
        rerun = self.call("audit")
        self.assertEqual(rerun["guidance_changed"], ["AGENTS.md"])
        self.assertEqual(len(rerun["catalog"]), 3)
        self.assertFalse((self.work / "empty-data").exists())

    def test_catalog_excerpts_exclude_decisions_and_keep_original_line_ranges(self):
        (self.repo / "CORE.md").write_text("# Values\n\n## Policy\n"
                                           "<!-- decision: policy -->\n- Restore the backup regularly.")
        (self.repo / "projects/k.md").write_text(
            "---\ntitle: test\n---\n# Operations\n\n## 2026-09-10\n"
            "<!-- decision: policy -->\n- Use snapshots.\n\nPhotos recovered from backup.\n"
            "## Recovery\nDeleted files recovered from the archive.\n")
        self.commit(self.repo)
        (self.repo / "projects/k.md").write_text("Uncommitted content")
        result = self.call("audit", "--full")
        self.assertNotIn("CORE.md", [row["path"] for row in result["catalog"]])
        rows = [row for row in result["catalog"] if row["path"] == "projects/k.md"]
        self.assertEqual([(r["heading"], r["lines"], r["excerpt"]) for r in rows],
                         [("2026-09-10", [6, 10], "Photos recovered from backup."),
                          ("Recovery", [11, 12], "Deleted files recovered from the archive.")])

        self.call("ack", result["fingerprint"])
        (self.repo / "projects/k.md").write_text(
            subprocess.check_output(["git", "-C", self.repo, "show", "HEAD:projects/k.md"], text=True)
            .replace("Deleted files", "Deleted notes"))
        self.commit(self.repo)
        self.assertEqual([r["heading"] for r in self.call("audit")["catalog"]], ["Recovery"])

    @unittest.skipUnless(os.name == "posix" and os.geteuid() != 0, "requires POSIX file permissions")
    def test_existing_read_only_cache_uses_private_temporary_storage(self):
        self.call("audit")
        folder = self.work / "cache/agent-memory-cases"
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        result = self.call("audit")
        self.assertEqual(result["cache"], "temporary")
        self.call("ack", result["fingerprint"])
        self.assertEqual(self.call("audit")["status"], "unchanged")

    def test_suspect_guidance_name_is_withheld_but_change_is_reviewed(self):
        folder = self.guide / "agent-shared/hooks"
        folder.mkdir(parents=True)
        private_name = "sk-" + "x" * 24
        path = folder / private_name
        path.write_text("initial")
        self.commit(self.guide)
        report = self.call("audit")
        names = [name for name in report["guidance_changed"] if name.startswith("[withheld] ")]
        self.assertEqual(len(names), 1)
        self.assertNotIn(private_name, json.dumps(report))
        self.call("ack", report["fingerprint"])
        path.unlink()
        self.commit(self.guide)
        self.assertEqual(self.call("audit")["guidance_changed"], names)

    def test_blocks_suspected_secret_without_echo(self):
        fake = "ghp_" + "x" * 28
        (self.repo / "a.md").write_text(fake)
        self.commit(self.repo)
        error = self.call("audit", ok=False)
        self.assertIn("screening", error)
        self.assertNotIn(fake, error)


if __name__ == "__main__":
    unittest.main()
