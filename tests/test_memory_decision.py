import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest


CLI = Path(__file__).resolve().parents[1] / "agent-shared/bin/memory-decision"
# Windows は shebang を読まず、CreateProcess は PATH より System32 の bash.exe(WSL)を先に選ぶ。
BASH = shutil.which("bash") or "bash"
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
                    "AGENT_MEMORY_DIR": str(self.repo), "GIT_CONFIG_NOSYSTEM": "1",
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

    def cli(self, *args, value=None, status=0):
        if args and args[0] in ("set", "unset"):
            args = (*args, "--wait")
        result = subprocess.run([sys.executable, CLI, *args], input=value, text=True, capture_output=True, env=self.env)
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stdout

    def test_publish_replace_and_withdraw_project_override(self):
        scope = ["--scope", "project:demo"]
        self.assertEqual(self.cli("get", KEY, *scope), "Use A.\n")
        self.cli("set", KEY, *scope, "--file", "shell.md", value="- Choose B.\n  Keep the output.\n")
        self.assertEqual(self.cli("get", KEY, *scope), "- Choose B.\n  Keep the output.\n")
        self.assertEqual(self.cli("list", *scope), f"{KEY}\tproject:demo\tshell.md:5\n")
        self.assertEqual(self.cli("get", KEY), "Use A.\n")
        self.cli("set", KEY, *scope, value="Choose C.\n")
        self.assertIn("scope=project:demo -->\nChoose C.", self.git("-C", self.remote, "show", "main:shell.md"))
        self.cli("unset", KEY, *scope)
        self.assertEqual(self.cli("get", KEY, *scope), "Use A.\n")
        self.assertIn("An experience.", self.git("-C", self.remote, "show", "main:shell.md"))
        self.cli("unset", KEY, "--scope", "global")
        self.cli("get", KEY, *scope, status=1)
        self.assertEqual(self.cli("list", *scope), "")
        self.assertEqual(self.git("-C", self.repo, "status", "--porcelain"), "")

    def test_environment_fallback_and_project_precedence(self):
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
            return subprocess.run([BASH, hook, self.repo, *args], input=explicit, env=self.env,
                                  text=True, capture_output=True, check=True).stdout
        marked = "".join(f"<!-- decision: sample.{idx:04} -->\n- Keep this.\n" for idx in range(400))
        self.write("CORE.md", "# Core\n" + marked + MARK + "Default value.\n" +
                   f"<!-- decision: {KEY} scope=env:laptop -->\nLaptop value.\n")
        self.write("shell.md", "---\nretrieval: sections\n---\n# Shell\n\n## First\n" +
                   MARK + "TermOne detail.\n\n## Second\nUnrelated detail.\n")
        self.commit()
        startup = run_hook("core")
        self.assertEqual(startup.count("Keep this."), 400)
        self.assertNotIn("<!-- decision:", startup)
        self.assertIn("［global］\nDefault value.", startup)
        self.assertIn("［env:laptop］\nLaptop value.", startup)
        self.assertNotIn("Keep this.", run_hook("lookup"))
        delivered = json.loads(run_hook("lookup", "TermOne"))["hookSpecificOutput"]["additionalContext"]
        self.assertIn("決定の既定範囲 global", delivered)
        self.assertIn("TermOne detail.", delivered)
        self.assertNotIn("<!-- decision:", delivered)
        self.assertNotIn("Unrelated detail.", delivered)

    def test_snapshot_archive_fence_and_conflict(self):
        self.write("shell.md", "# Shell\n\n```md\n" + MARK + "example\n```\n")
        self.write("archives/old.md", MARK + "obsolete\n")
        self.git("-C", self.repo, "add", ".")
        self.commit()
        self.write("CORE.md", MARK + "uncommitted\n")
        self.assertEqual(self.cli("get", KEY), "Use A.\n")
        self.assertEqual(self.cli("audit"), "1 decisions\n")
        self.write("shell.md", MARK + "conflicting\n")
        self.commit()
        self.assertEqual(self.cli("get", KEY, status=2), "")
        self.assertEqual(self.cli("audit", status=2), "")

    def test_scan_whole_document_and_reject_malformed_markers(self):
        self.write("CORE.md", MARK + "same value\n\npassword: " + "x" * 12 + "\n")
        self.commit()
        self.assertEqual(self.cli("get", KEY, status=2), "")
        self.assertEqual(self.cli("list", status=2), "")
        self.write("CORE.md", MARK + "\n# Missing value\n")
        self.commit()
        self.cli("audit", status=2)

    def test_batch_persistence_rejects_duplicate_or_invalid_marker_before_apply(self):
        helper = CLI.parent / "memory-write-finish.sh"
        base = self.git("-C", self.repo, "rev-parse", "HEAD").strip()
        draft = self.repo.parent / "draft"
        self.git("clone", self.remote, draft)
        for text in [MARK + "Conflicting value.\n", "<!-- decision: bad key -->\nInvalid.\n"]:
            (draft / "shell.md").write_text(text, encoding="utf-8", newline="")
            patch = self.repo.parent / "batch.patch"
            patch.write_bytes(self.git("-C", draft, "diff", "HEAD").encode())
            result = subprocess.run([BASH, helper, "--patch", self.repo, base, patch,
                                     "memory: batch update", "shell.md"], capture_output=True, env=self.env)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"did not pass audit", result.stderr)
            self.assertEqual(self.git("-C", self.repo, "status", "--porcelain"), "")
            self.assertEqual(self.git("-C", self.remote, "rev-parse", "main").strip(), base)
            self.assertFalse((self.repo / ".git/memory-write.lock").exists())

    def test_unrelated_remote_progress_and_project_file_scope(self):
        other = self.repo.parent / "other"
        self.git("clone", self.remote, other)
        (other / "shell.md").write_text("New experience.\n", encoding="utf-8", newline="")
        self.git("-C", other, "-c", "user.name=Other", "-c", "user.email=test@example.invalid",
                 "commit", "-am", "other")
        self.git("-C", other, "push")
        self.cli("set", KEY, "--scope", "project:demo", value="New local choice.")
        self.assertEqual(self.git("-C", self.remote, "show", "main:shell.md"), "New experience.\n")
        self.assertIn(MARK + "New local choice.", self.git("-C", self.remote, "show", "main:projects/demo.md"))
        self.assertEqual(self.cli("get", KEY, "--scope", "project:other"), "Use A.\n")

    def test_default_set_returns_before_push_and_consecutive_saves_all_publish(self):
        # push を release ができるまで止める。保存が push や裏の処理を待つと、release ができる前には返らない。
        release = self.remote / "release"
        hook = self.remote / "hooks/pre-receive"
        hook.write_text("#!/usr/bin/env bash\nfor _ in $(seq 1200); do [ -e release ] && break; sleep 0.1; done\n", encoding="utf-8", newline="\n")
        hook.chmod(0o755)
        timer = threading.Timer(60, release.touch)
        timer.start()
        self.addCleanup(timer.cancel)
        for key, value in ((KEY, "Choose D.\n"), ("shell.second", "Second.\n"), ("shell.third", "Third.\n")):
            started = time.monotonic()
            result = subprocess.run([sys.executable, CLI, "set", key, "--scope", "global"], input=value,
                                    text=True, capture_output=True, env=self.env)
            self.assertEqual(result.returncode, 0, result.stderr)
            # 通常は 2 秒以内に返る。並列実行で遅れる分を見て、利用者を待たせる変更だけを落とす。
            self.assertLess(time.monotonic() - started, 10)
            self.assertFalse(release.exists(), "set waited for the push")
        timer.cancel()
        release.touch()
        jobs = self.repo / ".git/memory-write-jobs"
        deadline = time.monotonic() + 300
        while any(not p.name.startswith(".") for p in jobs.iterdir()) or (self.repo / ".git/memory-write-jobs.lock").exists():
            self.assertLess(time.monotonic(), deadline, "background saves did not finish")
            time.sleep(0.1)
        self.assertFalse((self.repo / ".git/memory-write-failed").exists())
        core = self.git("-C", self.remote, "show", "main:CORE.md")
        for expected in (MARK + "Choose D.", "<!-- decision: shell.second -->\nSecond.",
                         "<!-- decision: shell.third -->\nThird."):
            self.assertIn(expected, core)


if __name__ == "__main__":
    unittest.main()
