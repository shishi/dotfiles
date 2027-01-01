import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "agent-shared/bin/memory-decision"
# Windows は shebang を読まず、CreateProcess は PATH より System32 の bash.exe(WSL)を先に選ぶ。
BASH = shutil.which("bash") or "bash"
SQLITE = CLI.with_name("memory-sqlite")
KEY = "shell.choice"
MARK = f"<!-- decision: {KEY} -->\n"


class MemoryDecisionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.repo = root / "checkout"
        self.remote = root / "remote.git"
        self.env = {**os.environ, "HOME": str(root), "USERPROFILE": str(root), "XDG_STATE_HOME": str(root / "state"),
                    "XDG_CACHE_HOME": str(root / "cache"), "AGENT_MEMORY_DIR": str(self.repo), "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull}
        self.git("init", "--bare", "-b", "main", self.remote)
        self.git("clone", self.remote, self.repo)
        self.git("-C", self.repo, "config", "user.name", "Example")
        self.git("-C", self.repo, "config", "user.email", "example@example.invalid")
        self.write("MEMORY.md", "- [Core](CORE.md)\n- [Project](projects/demo.md)\n- [Shell](shell.md)\n")
        self.write("CORE.md", "# Core\n\n" + MARK + "Use A.\n")
        self.write("shell.md", "# Shell\n\nAn experience.\n")
        self.write("projects/demo.md", "# Project\n")
        self.git("-C", self.repo, "add", ".")
        self.commit()
        self.git("-C", self.repo, "push", "-u", "origin", "main")

    def git(self, *args):
        return subprocess.run(["git", *args], capture_output=True, env=self.env, check=True, text=True).stdout

    def write(self, name, body):
        target = self.repo / name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text(body, encoding="utf-8", newline="")

    def commit(self):
        self.git("-C", self.repo, "commit", "-am", "fixture")

    def sql(self, *args, ok=True):
        result = subprocess.run([sys.executable, SQLITE, *args], capture_output=True, env=self.env, encoding="utf-8")
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        if ok:
            return json.loads(result.stdout)

    def checkout(self, name, path):
        directory = self.repo.parent / name
        self.sql("checkout", directory)
        return (directory / path).read_text(encoding="utf-8")

    def cli(self, *args, value=None, status=0):
        result = subprocess.run([sys.executable, CLI, *args], input=value, text=True, capture_output=True, env=self.env)
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stdout

    def test_publish_replace_and_withdraw_project_override(self):
        self.sql("adopt", self.repo)
        scope = ["--scope", "project:demo"]
        self.assertEqual(self.cli("get", KEY, *scope), "Use A.\n")
        self.cli("set", KEY, *scope, "--file", "shell.md", value="- Choose B.\n  Keep the output.\n")
        self.assertEqual(self.cli("get", KEY, *scope), "- Choose B.\n  Keep the output.\n")
        self.assertEqual(self.cli("list", *scope), f"{KEY}\tproject:demo\tshell.md:5\n")
        self.assertEqual(self.cli("get", KEY), "Use A.\n")
        self.cli("set", KEY, *scope, value="Choose C.\n")
        self.assertIn("scope=project:demo -->\nChoose C.", self.checkout("selected", "shell.md"))
        self.cli("unset", KEY, *scope)
        self.assertEqual(self.cli("get", KEY, *scope), "Use A.\n")
        self.assertIn("An experience.", self.checkout("withdrawn", "shell.md"))
        self.cli("unset", KEY, "--scope", "global")
        self.cli("get", KEY, *scope, status=1)
        self.assertEqual(self.cli("list", *scope), "")
        self.assertEqual(self.git("-C", self.repo, "status", "--porcelain"), "")

    def test_environment_fallback_and_project_precedence(self):
        self.sql("adopt", self.repo)
        env = "env:laptop"
        project = "project:demo"
        scope = project + "/" + env
        self.cli("set", KEY, "--scope", env, value="Laptop")
        self.assertEqual(self.cli("get", KEY, "--scope", scope), "Laptop\n")
        self.cli("set", KEY, "--scope", project, value="Project")
        self.assertEqual(self.cli("get", KEY, "--scope", scope), "Project\n")
        self.cli("set", KEY, "--scope", scope, value="Exact")
        self.assertEqual(self.cli("get", KEY, "--scope", scope), "Exact\n")
        self.assertIn(scope, self.cli("list", "--scope", scope))
        self.assertEqual(self.cli("get", KEY, "--scope", env), "Laptop\n")
        self.cli("unset", KEY, "--scope", scope)
        self.assertEqual(self.cli("get", KEY, "--scope", scope), "Project\n")

    def test_startup_and_section_lookup_ignore_marker_size_and_keep_raw_revision_hashes(self):
        hook = CLI.parent.parent / "hooks/inject-memory.sh"
        explicit = json.dumps({"session_id": "case", "cwd": str(self.repo), "prompt": "CORE.md",
                               "memory_lookup_manual": True})
        def run_hook(*args):
            return subprocess.run([BASH, hook, *args], input=explicit, env=self.env,
                                  text=True, capture_output=True, check=True).stdout
        marked = "".join(f"<!-- decision: sample.{idx:04} -->\n- Keep this.\n" for idx in range(400))
        self.write("CORE.md", "# Core\n" + marked + MARK + "Default value.\n" +
                   f"<!-- decision: {KEY} scope=env:laptop -->\nLaptop value.\n")
        self.write("shell.md", "---\nretrieval: sections\n---\n# Shell\n\n## First\n" +
                   "<!-- decision: shell.term -->\nTermOne detail.\n\n## Second\nUnrelated detail.\n")
        self.commit()
        self.sql("adopt", self.repo)
        startup = run_hook("core")
        self.assertEqual(startup.count("Keep this."), 400)
        self.assertNotIn("<!-- decision:", startup)
        self.assertIn("［global］\nDefault value.", startup)
        self.assertNotIn("Laptop value.", startup)
        requested = json.loads(run_hook("lookup"))["hookSpecificOutput"]["additionalContext"]
        self.assertIn("［env:laptop］\nLaptop value.", requested)
        self.assertEqual(requested.count("Keep this."), 400)
        self.assertNotIn("Keep this.", run_hook("lookup"))
        delivered = json.loads(run_hook("lookup", "TermOne"))["hookSpecificOutput"]["additionalContext"]
        self.assertIn("決定の既定範囲 global", delivered)
        self.assertIn("TermOne detail.", delivered)
        self.assertNotIn("<!-- decision:", delivered)
        self.assertNotIn("Unrelated detail.", delivered)

    def test_snapshot_ignores_archive_fence_and_worktree(self):
        self.write("shell.md", "# Shell\n\n```md\n" + MARK + "example\n```\n")
        self.write("archives/old.md", MARK + "obsolete\n")
        self.git("-C", self.repo, "add", ".")
        self.commit()
        self.sql("adopt", self.repo)
        self.write("CORE.md", MARK + "uncommitted\n")
        self.assertEqual(self.cli("get", KEY), "Use A.\n")
        self.assertEqual(self.cli("audit"), "1 decisions\n")

    def test_patch_rejects_secrets_duplicate_and_invalid_markers_before_save(self):
        base = self.sql("adopt", self.repo)["revision"]
        patch = self.repo.parent / "batch.patch"
        for text in [MARK + "Conflicting value.\n", "<!-- decision: bad key -->\nInvalid.\n",
                     "<!-- decision: another -->\nValue.\n\npassword: " + "x" * 12]:
            patch.write_text(json.dumps(dict(base=base, changes={"shell.md": text})))
            self.assertEqual(self.cli("audit", "--patch", patch, status=2), "")
            self.sql("patch", base, patch, "memory: batch update", "shell.md", ok=False)
            self.assertEqual(self.sql("status")["revision"], base)

    def test_project_file_scope(self):
        self.sql("adopt", self.repo)
        self.cli("set", KEY, "--scope", "project:demo", value="New local choice.")
        self.assertIn(MARK + "New local choice.", self.checkout("current", "projects/demo.md"))
        self.assertEqual(self.cli("get", KEY, "--scope", "project:other"), "Use A.\n")

    def test_consecutive_decisions_are_available_when_set_returns(self):
        self.sql("adopt", self.repo)
        choices = [(KEY, "Choose D.\n"), ("shell.second", "Second.\n"), ("shell.third", "Third.\n")]
        for key, value in choices:
            self.cli("set", key, "--scope", "global", value=value)
        for key, value in choices:
            self.assertEqual(self.cli("get", key), value)
        self.assertIn("Use A.", self.git("-C", self.repo, "show", "main:CORE.md"))


if __name__ == "__main__":
    unittest.main()
