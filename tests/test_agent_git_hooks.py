"""個人の git 設定の hook (agent-commit-msg・agent-pre-commit) を、使い捨ての repo と設定で実際に commit して確かめる。
使い方: python3 tests/test_agent_git_hooks.py
"""
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "agent-shared/bin"


def config_hooks_supported():
    probe = subprocess.run(["git", "-c", "hook.probe.command=true", "-c", "hook.probe.event=pre-commit",
                            "hook", "list", "pre-commit"], capture_output=True, text=True)
    return probe.returncode == 0 and "probe" in probe.stdout


@unittest.skipUnless(config_hooks_supported(), "this Git does not run hooks defined in the config")
class AgentGitHooksTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        # 空白を含むパスでも hook を呼べることを確かめるため、作業場所に空白を入れる
        self.root = Path(self.temporary.name) / "my repo"
        self.root.mkdir()
        self.config = Path(self.temporary.name) / "gitconfig"
        self.config.write_text("", encoding="utf-8")
        for key, value in [("user.name", "Test"), ("user.email", "test@example.invalid"), ("commit.gpgSign", "false"),
                           ("hook.agent-commit-msg.command", "sh " + shlex.quote((BIN / "agent-commit-msg.sh").as_posix())),
                           ("hook.agent-commit-msg.event", "commit-msg"),
                           ("hook.agent-pre-commit.command", "sh " + shlex.quote((BIN / "agent-pre-commit.sh").as_posix())),
                           ("hook.agent-pre-commit.event", "pre-commit")]:
            subprocess.run(["git", "config", "--file", str(self.config), key, value], check=True)
        config = self.config
        self.env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "CODEX_THREAD_ID")}
        self.env.update({"GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1"})
        self.git("init", "-q", "-b", "main")
        self.write("README.md", "# 例\n\n既存の文はS3バケットのまま。\n")
        self.git("add", ".")
        self.git("commit", "-qm", "initial")

    def git(self, *args, agent: str | None = None, check=True):
        env = dict(self.env)
        if agent:
            env[agent] = "1"
        return subprocess.run(["git", *args], cwd=self.root, env=env, capture_output=True, text=True, check=check)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="")

    def commit(self, message, agent: str | None = "CLAUDECODE", path="change.txt", text=None):
        self.write(path, text if text is not None else message + "\n")
        self.git("add", path)
        return self.git("commit", "-q", "-m", message, agent=agent, check=False)

    # 件名
    def test_agent_subject_must_be_conventional(self):
        result = self.commit("update files")
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("Conventional Commit", result.stderr)
        self.assertNotEqual(self.commit("update files", agent="CODEX_THREAD_ID").returncode, 0)
        self.assertEqual(self.commit("fix(hooks): keep line endings").returncode, 0)
        self.assertEqual(self.commit("wez: tune the font size").returncode, 0)

    def test_agent_subject_must_be_under_50_characters(self):
        result = self.commit("fix(hooks): " + "a" * 38)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("under 50 characters (now 50)", result.stderr)
        self.assertEqual(self.commit("fix(hooks): " + "a" * 37).returncode, 0)
        # 日本語も 1 文字を 1 と数える
        self.assertEqual(self.commit("docs: " + "あ" * 43).returncode, 0)
        self.assertNotEqual(self.commit("docs: " + "あ" * 44).returncode, 0)

    def test_only_feat_and_fix_mark_breaking_changes(self):
        result = self.commit("refactor!: rename the hook")
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("only feat! and fix!", result.stderr)
        self.assertEqual(self.commit("feat(setup)!: drop the old link").returncode, 0)
        self.assertEqual(self.commit("docs(hooks): allow feat!: only").returncode, 0)

    def test_subject_is_the_first_line_git_keeps(self):
        message = self.root.parent / "message.txt"
        message.write_text("#42 調査\n\nfix: repair\n", encoding="utf-8")
        self.write("change.txt", "hash subject\n")
        self.git("add", "change.txt")
        result = self.git("commit", "-q", "-F", str(message), agent="CLAUDECODE", check=False)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("#42", result.stderr)

    def test_human_commits_and_real_merges_keep_any_subject(self):
        self.assertEqual(self.commit("調査", agent=None).returncode, 0)
        self.assertNotEqual(self.commit("Merge branch 'x' of example").returncode, 0)
        self.git("reset", "-q", "--hard")
        self.git("checkout", "-q", "-b", "side", "HEAD~1")
        self.write("side.txt", "side\n")
        self.git("add", "side.txt")
        self.git("commit", "-qm", "side work")
        self.git("checkout", "-q", "-")
        result = self.git("merge", "--no-ff", "-q", "-m", "Merge branch 'side'", "side", agent="CLAUDECODE", check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_repository_hook_still_runs(self):
        hook = self.root / ".git/hooks/commit-msg"
        hook.write_text("#!/bin/sh\necho repo >> \"$(git rev-parse --git-dir)/ran\"\n")
        hook.chmod(0o755)
        self.assertEqual(self.commit("fix: run both hooks").returncode, 0)
        self.assertTrue((self.root / ".git/ran").exists())

    # 表記
    def test_added_markdown_lines_follow_the_style_rules(self):
        cases = [
            ("S3バケットに置く。\n", "和文と半角英数の間"),
            ("設定を行なう。\n", "「行なう」ではなく"),
            ("サーバに置く。\n", "末尾に長音"),
            ("ＡＢＣを使う。\n", "半角で書く"),
            ("赤、青、黄、緑を使う。\n", "読点が 3 つ以上"),
        ]
        for line, rule in cases:
            with self.subTest(line=line):
                result = self.commit("docs: add a note", path="note.md", text="# メモ\n\n" + line)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn(rule, result.stderr)
                self.git("reset", "-q", "--hard")

    def test_merge_and_rename_are_handled(self):
        # 名前を変えて行を足したファイルも検査する
        self.git("mv", "README.md", "GUIDE.md")
        self.write("GUIDE.md", "# 例\n\n既存の文はS3バケットのまま。\n\n新しい行はS3バケット。\n")
        self.git("add", "GUIDE.md")
        result = self.git("commit", "-q", "-m", "docs: rename the guide", agent="CLAUDECODE", check=False)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("GUIDE.md:5", result.stderr)
        self.git("reset", "-q", "--hard")
        # merge の途中の commit は、取り込んだ他人の Markdown を検査しない
        self.git("checkout", "-q", "-b", "theirs")
        self.write("theirs.md", "相手の文はS3バケットのまま。\n")
        self.write("both.txt", "theirs\n")
        self.git("add", ".")
        self.git("commit", "-qm", "their work")
        self.git("checkout", "-q", "-")
        self.write("both.txt", "ours\n")
        self.git("add", ".")
        self.git("commit", "-qm", "our work")
        self.git("merge", "-q", "theirs", check=False)
        self.write("both.txt", "merged\n")
        self.git("add", "both.txt")
        result = self.git("commit", "-q", "--no-edit", agent="CLAUDECODE", check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_tables_and_nested_fences(self):
        text = "# メモ\n\n| 色、形 | 大小、重さ | 値、単位 |\n|---|---|---|\n\n- 例\n\n    ```sh\n    echo 日本語abc\n    ```\n"
        self.assertEqual(self.commit("docs: add a table", path="note.md", text=text).returncode, 0)

    def test_style_check_skips_code_quotes_and_untouched_lines(self):
        text = ("# メモ\n\nS3 バケットに置く。\n\n`S3バケット` と「行なう」は引用する。\n\n"
                "```sh\necho 日本語abc\n```\n")
        self.assertEqual(self.commit("docs: add a clean note", path="note.md", text=text).returncode, 0)
        # 既存の違反がある README の、別の行だけを変えた commit は止めない
        self.write("README.md", "# 例\n\n既存の文はS3バケットのまま。\n\n追加した行は S3 バケットと書く。\n")
        self.git("add", "README.md")
        self.assertEqual(self.git("commit", "-q", "-m", "docs: extend the readme", agent="CLAUDECODE", check=False).returncode, 0)

    def test_memory_repository_is_not_checked(self):
        self.env["AGENT_MEMORY_DIR"] = str(self.root)
        self.assertEqual(self.commit("記憶を保存", path="note.md",
                                     text="S3バケットに、赤、青、黄を置く。\n").returncode, 0)
        # 記憶 repo の別 worktree でも検査しない
        other = Path(self.temporary.name) / "memory worktree"
        self.git("worktree", "add", "-q", "--detach", str(other))
        (other / "note2.md").write_text("S3バケットに置く。\n", encoding="utf-8")
        env = {**self.env, "CLAUDECODE": "1"}
        subprocess.run(["git", "add", "note2.md"], cwd=other, env=env, check=True)
        result = subprocess.run(["git", "commit", "-q", "-m", "記憶を保存"], cwd=other, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_worktrees_subdirectories_and_odd_paths_are_checked(self):
        # 記憶 repo が別にある状態で、作業用 worktree のサブディレクトリから commit しても検査する
        memory = Path(self.temporary.name) / "memory"
        subprocess.run(["git", "init", "-q", str(memory)], check=True)
        self.env["AGENT_MEMORY_DIR"] = str(memory)
        other = Path(self.temporary.name) / "work tree"
        self.git("worktree", "add", "-q", "--detach", str(other))
        (other / "sub").mkdir()
        (other / "sub/a.txt").write_text("x\n", encoding="utf-8")
        env = {**self.env, "CLAUDECODE": "1"}
        subprocess.run(["git", "add", "a.txt"], cwd=other / "sub", env=env, check=True)
        result = subprocess.run(["git", "commit", "-q", "-m", "update files"], cwd=other / "sub", env=env,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("Conventional Commit", result.stderr)
        # 名前に空白を含む Markdown と、本文が「++ 」で始まる行の後の違反も検査する
        result = self.commit("docs: add a spaced note", path="my note.md", text="# メモ\n\n++ 増やす\n\nS3バケットに置く。\n")
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("my note.md:5", result.stderr)

    def test_code_spans_blocks_and_other_languages_are_skipped(self):
        text = ("# メモ\n\n``S3バケット`` は例です。\n\n説明します。\n\n    echo 日本語abc\n\n"
                "> ```sh\n> echo 日本語abc\n> ```\n")
        self.assertEqual(self.commit("docs: add code examples", path="note.md", text=text).returncode, 0)
        self.assertEqual(self.commit("docs: add a chinese readme", path="README.zh-CN.md", text="请使用Python运行。\n").returncode, 0)

    def test_sentences_and_fullwidth_lines_are_checked(self):
        result = self.commit("docs: add a wrapped sentence", path="note.md", text="# メモ\n\n赤、青、\n黄、緑を使う。\n")
        self.assertIn("読点が 3 つ以上", result.stderr)
        self.git("reset", "-q", "--hard")
        result = self.commit("docs: add a fullwidth line", path="note.md", text="# メモ\n\n日本語の文書です。\n\nＡＢＣ１２３\n")
        self.assertIn("半角で書く", result.stderr)

    def test_user_diff_settings_do_not_change_the_lines(self):
        subprocess.run(["git", "config", "--file", str(self.config), "color.ui", "always"], check=True)
        subprocess.run(["git", "config", "--file", str(self.config), "diff.interHunkContext", "100"], check=True)
        self.write("README.md", "# 例\n\n先頭は S3 バケット。\n\n既存の文はS3バケットのまま。\n\n末尾は S3 バケット。\n")
        self.git("add", "README.md")
        result = self.git("commit", "-q", "-m", "docs: touch both ends", agent="CLAUDECODE", check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.write("README.md", "# 例\n\n先頭はS3バケット。\n\n既存の文はS3バケットのまま。\n\n末尾は S3 バケット。\n")
        self.git("add", "README.md")
        result = self.git("commit", "-q", "-m", "docs: break the first line", agent="CLAUDECODE", check=False)
        self.assertIn("README.md:3", result.stderr)
        self.assertNotIn("README.md:5", result.stderr)

    def test_human_markdown_is_not_checked(self):
        self.assertEqual(self.commit("メモ", agent=None, path="note.md", text="S3バケットに置く。\n").returncode, 0)


if __name__ == "__main__":
    unittest.main()
