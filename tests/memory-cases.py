"""Offline integration tests for memory audit checkpoints."""
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "agent-shared/bin/memory-cases.py"


class CaseAuditTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.env = dict(os.environ, HOME=str(self.work), USERPROFILE=str(self.work),
                        XDG_CACHE_HOME=str(self.work / "cache"), TMPDIR=str(self.work),
                        XDG_DATA_HOME=str(self.work / "empty-data"), GIT_CONFIG_GLOBAL=os.devnull)
        self.repo = self.work / "draft"
        self.guide = self.work / "guidance"
        self.sql("init")
        self.base = self.sql("checkout", self.repo)["revision"]
        self.previous = {"CORE.md"}
        (self.repo / "CORE.md").unlink()
        subprocess.run(["git", "init", "-q", "-b", "main", self.guide], env=self.env, check=True)
        (self.guide / "AGENTS.md").write_text("Read the original report.")
        self.commit_guidance()
        (self.repo / "projects").mkdir()
        (self.repo / "MEMORY.md").write_text("# Index\n")
        (self.repo / "projects/k.md").write_text("<!-- decision: sample -->\n故障時の備えを定期的に点検する。\n\n"
                                                  "大切な写真を失った。予備の複製から元に戻せた。", encoding="utf-8")
        (self.repo / "z.md").write_text("満開の桜が川沿いに続き、花見客が昼食を楽しんだ。", encoding="utf-8")
        (self.repo / "a.md").write_text("中古の自転車を買い、坂道に備えてブレーキを交換した。", encoding="utf-8")
        self.save()

    def commit_guidance(self):
        subprocess.run(["git", "-C", self.guide, "add", "-A"], env=self.env, check=True)
        subprocess.run(["git", "-C", self.guide, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", "commit", "-qm", "fixture"], env=self.env, check=True)

    def sql(self, *args):
        output = subprocess.check_output([sys.executable, CLI.with_name("memory-sqlite"), *args],
                                         env=self.env, encoding="utf-8")
        return json.loads(output)

    def save(self):
        names = {p.relative_to(self.repo).as_posix() for p in self.repo.rglob("*.md")}
        changes = self.sql("diff", self.base, self.repo, *(names | self.previous))
        patch = self.work / "patch"
        patch.write_text(json.dumps(changes))
        self.base = self.sql("patch", self.base, patch, "fixture", *changes["changes"])["revision"]
        self.previous = names

    def call(self, *args, ok=True, cli=CLI):
        result = subprocess.run([sys.executable, cli, "--guidance-repo", self.guide, *args],
                                env=self.env, capture_output=True, encoding="utf-8")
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
        self.save()
        self.assertIn("stale", self.call("ack", report["fingerprint"], ok=False))
        update = self.call("audit")
        self.assertEqual(update["changed"], ["a.md", "new.md"])
        self.assertEqual([r["path"] for r in update["catalog"]], update["changed"])
        self.assertIn("z.md", update["unindexed"])
        self.call("ack", update["fingerprint"])
        (self.repo / "new.md").unlink()
        self.save()
        deletion = self.call("audit")
        self.assertEqual(deletion["removed"], ["new.md"])
        self.assertNotIn("new.md", [row["path"] for row in deletion["catalog"]])
        self.call("ack", deletion["fingerprint"])
        (self.guide / "AGENTS.md").write_text("Trace provenance when restoring files.")
        self.commit_guidance()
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
        self.save()
        original = (self.repo / "projects/k.md").read_text()
        (self.repo / "projects/k.md").write_text("Uncommitted content")
        result = self.call("audit", "--full")
        self.assertNotIn("CORE.md", [row["path"] for row in result["catalog"]])
        rows = [row for row in result["catalog"] if row["path"] == "projects/k.md"]
        self.assertEqual([(r["heading"], r["lines"], r["excerpt"]) for r in rows],
                         [("2026-09-10", [6, 10], "Photos recovered from backup."),
                          ("Recovery", [11, 12], "Deleted files recovered from the archive.")])

        self.call("ack", result["fingerprint"])
        (self.repo / "projects/k.md").write_text(original.replace("Deleted files", "Deleted notes"))
        self.save()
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
        self.commit_guidance()
        report = self.call("audit")
        names = [name for name in report["guidance_changed"] if name.startswith("[withheld] ")]
        self.assertEqual(len(names), 1)
        self.assertNotIn(private_name, json.dumps(report))
        self.call("ack", report["fingerprint"])
        path.unlink()
        self.commit_guidance()
        self.assertEqual(self.call("audit")["guidance_changed"], names)

    def test_blocks_newly_suspect_excerpt_without_echo(self):
        cli = self.work / "bin" / CLI.name
        cli.parent.mkdir()
        shutil.copy(CLI, cli)
        lib = self.work / "hooks/lib"
        lib.mkdir(parents=True)
        for name in ("memory_snapshot.py", "personal_memory.py", "git_bash.py"):
            shutil.copy(CLI.parents[1] / "hooks/lib" / name, lib)
        (lib / "memory-secret-pattern.ere").write_text("sensitive-note")
        (self.repo / "a.md").write_text("sensitive-note")
        self.save()
        error = self.call("audit", ok=False, cli=cli)
        self.assertIn("screening", error)
        self.assertNotIn("sensitive-note", error)


if __name__ == "__main__":
    unittest.main()
