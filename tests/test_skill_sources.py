import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


GENERATOR = Path("agent-shared/bin/skill-sources.py")
ROOT = Path(__file__).resolve().parents[1]
URL = "https://example.org/upstream"


class SkillSourcesTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "repo"
        (self.root / GENERATOR.parent).mkdir(parents=True)
        shutil.copy(ROOT / GENERATOR, self.root / GENERATOR)
        (self.root / "agent-shared" / "skills").mkdir(parents=True)
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q")
        self.cache = self.root / ".git/skill-sources.tsv"

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.root, env=self.env, encoding="utf-8",
        )

    def generate(self, *args, root=None, success=True):
        script = (root or self.root) / GENERATOR
        result = subprocess.run(
            [sys.executable, str(script), *args], cwd=self.root.parent,
            env=self.env, capture_output=True, encoding="utf-8",
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    def skill(self, name, data):
        directory = self.root / "agent-shared" / "skills" / name
        directory.mkdir()
        (directory / "SKILL.md").write_text("body", encoding="utf-8")
        directory.with_name(f"{name}.skill-source").write_text(data, encoding="utf-8")
        return directory

    @staticmethod
    def rows(table):
        return [line for line in table.splitlines() if not line.startswith("#")]

    def test_live_output_lists_pool_rows_once(self):
        common = f"./\t全体\t{URL}\n"
        alpha = self.skill("alpha", common + f"SKILL.md\t一節\t{URL}\n")
        self.skill("beta", f"SKILL.md\t別資料\t{URL}\n")
        (alpha.parent / "alias").symlink_to(alpha, target_is_directory=True)
        self.skill(".hidden", "invalid")
        cache = alpha.parent / "cache"
        cache.mkdir()
        (cache / "nested.skill-source").write_text("not a deployed skill", encoding="utf-8")
        output = self.generate().stdout
        self.assertEqual(self.rows(output), [
            f"alpha/\t全体\t{URL}\tshared",
            f"alpha/SKILL.md\t一節\t{URL}\tshared",
            f"beta/SKILL.md\t別資料\t{URL}\tshared",
        ])
        self.assertFalse(self.cache.exists())
        self.generate("--refresh")
        self.assertEqual(self.cache.read_text(encoding="utf-8"), output)

    def test_legacy_single_host_fork_is_listed_with_its_host(self):
        legacy = self.root / "claude" / "skills" / "legacyfork"
        legacy.mkdir(parents=True)
        (legacy / "SKILL.md").write_text("body", encoding="utf-8")
        (legacy.parent / "legacyfork.skill-source").write_text(f"./\t全体\t{URL}\n", encoding="utf-8")
        self.assertEqual(self.rows(self.generate().stdout), [f"legacyfork/\t全体\t{URL}\tclaude"])
        codex = self.root / "codex/skills"
        codex.mkdir(parents=True, exist_ok=True)
        (codex / "legacyfork").symlink_to("../../claude/skills/legacyfork")
        (codex / "legacyfork.skill-source").symlink_to("../../claude/skills/legacyfork.skill-source")
        self.assertEqual(self.rows(self.generate().stdout), [f"legacyfork/\t全体\t{URL}\tclaude,codex"])

    def test_an_explicit_declaration_can_name_a_skill_cache(self):
        self.skill("cache", f"./\tScope\t{URL}\n")
        self.assertEqual(self.rows(self.generate().stdout), [f"cache/\tScope\t{URL}\tshared"])

    def test_new_skill_without_a_source_stays_out_of_the_table_until_declared(self):
        self.generate("--refresh")
        skill = self.root / "agent-shared/skills/new"
        skill.mkdir()
        (skill / "SKILL.md").touch()
        self.assertEqual(self.rows(self.generate().stdout), [])
        skill.with_suffix(".skill-source").write_text(f"./\t本文\t{URL}\n", encoding="utf-8")
        self.generate("--refresh")
        self.assertEqual(self.rows(self.cache.read_text(encoding="utf-8")), [f"new/\t本文\t{URL}\tshared"])
        skill.with_suffix(".skill-source").unlink()
        self.assertEqual(self.rows(self.generate().stdout), [])

    def test_renames_changes_and_deletions_follow_the_working_tree(self):
        skill = self.skill("old", f"sample.sh\t全体\t{URL}\n")
        (skill / "sample.sh").touch()
        self.generate("--refresh")
        self.assertIn("old/sample.sh", self.cache.read_text(encoding="utf-8"))
        renamed = skill.rename(skill.with_name("new"))
        (renamed / "sample.sh").rename(renamed / "moved.sh")
        declaration = skill.with_suffix(".skill-source").rename(renamed.with_suffix(".skill-source"))
        declaration.write_text(f"moved.sh\t関数\t{URL}\n", encoding="utf-8")
        self.assertEqual(self.rows(self.generate().stdout), [f"new/moved.sh\t関数\t{URL}\tshared"])
        self.generate("--refresh")
        (renamed / "moved.sh").unlink()
        self.generate("--refresh")
        self.assertEqual(self.rows(self.cache.read_text(encoding="utf-8")), [])
        (renamed / "moved.sh").touch()
        self.assertEqual(len(self.rows(self.generate().stdout)), 1)
        (renamed / "SKILL.md").unlink()
        self.assertEqual(self.rows(self.generate().stdout), [])
        shutil.rmtree(renamed)
        self.assertEqual(self.rows(self.generate().stdout), [])

    def test_refresh_leaves_unchanged_cache_in_place(self):
        self.skill("alpha", f"./\t全体\t{URL}\n")
        self.generate("--refresh")
        before = self.cache.stat()
        status = self.git("status", "--porcelain")
        self.generate("--refresh")
        self.assertEqual(status, self.git("status", "--porcelain"))
        (self.root / "unrelated").touch()
        self.generate("--refresh")
        after = self.cache.stat()
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))

    def test_invalid_declarations_report_source_line_and_preserve_cache(self):
        skill = self.skill("alpha", f"./\t全体\t{URL}\n")
        self.generate("--refresh")
        original = self.cache.read_bytes()
        (skill / "link").symlink_to(skill / "SKILL.md")
        (skill / "linked-dir").symlink_to(skill, target_is_directory=True)
        (skill / "directory").mkdir()
        for bad in [
            "invalid", f"../alpha/SKILL.md\t範囲\t{URL}",
            f"{skill}/SKILL.md\t範囲\t{URL}", f"link\t範囲\t{URL}",
            f"linked-dir/SKILL.md\t範囲\t{URL}", f"SKILL.md\t \t{URL}",
            "SKILL.md\t範囲\thttps://", f"directory\t範囲\t{URL}",
        ]:
            with self.subTest(bad=bad):
                skill.with_suffix(".skill-source").write_text(f"# source\n{bad}\n", encoding="utf-8")
                result = self.generate("--refresh", success=False)
                self.assertIn("agent-shared/skills/alpha.skill-source:2", result.stderr)
                self.assertEqual(self.cache.read_bytes(), original)

    def test_skill_and_declaration_must_be_regular_files(self):
        skill = self.skill("beta", f"./\t全体\t{URL}\n")
        for path in (skill / "SKILL.md", skill.with_suffix(".skill-source")):
            with self.subTest(path=path):
                real_file = path.rename(skill / "moved")
                path.symlink_to(real_file)
                self.assertIn(path.name, self.generate(success=False).stderr)
                path.unlink()
                real_file.rename(path)

    def test_linked_worktree_uses_its_own_git_cache(self):
        self.skill("beta", f"SKILL.md\t本文\t{URL}\n")
        self.git("add", ".")
        self.git("-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qm", "fixture")
        worktree = self.root.parent / "linked"
        self.git("worktree", "add", "-q", "--detach", str(worktree))
        self.generate("--refresh", root=worktree)
        destination = self.git("-C", str(worktree), "rev-parse", "--git-path", "skill-sources.tsv").strip()
        self.assertEqual(Path(destination).read_text(encoding="utf-8"), self.generate(root=worktree).stdout)
        self.assertFalse(self.cache.exists())


if __name__ == "__main__":
    unittest.main()
