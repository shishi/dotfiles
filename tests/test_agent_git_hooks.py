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
                            "hook", "list", "pre-commit"], capture_output=True, encoding="utf-8")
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
                           ("hook.agent-commit-msg.command", "bash " + shlex.quote((BIN / "agent-commit-msg.sh").as_posix())),
                           ("hook.agent-commit-msg.event", "commit-msg"),
                           ("hook.agent-pre-commit.command", "bash " + shlex.quote((BIN / "agent-pre-commit.sh").as_posix())),
                           ("hook.agent-pre-commit.event", "pre-commit")]:
            subprocess.run(["git", "config", "--file", str(self.config), key, value], check=True)
        config = self.config
        markers = ("CLAUDECODE", "CODEX_THREAD_ID", "ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID")
        self.env = {k: v for k, v in os.environ.items() if k not in markers}
        self.env.update({"GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1"})
        self.git("init", "-q", "-b", "main")
        self.write("README.md", "# 例\n\n既存の文はS3バケットのまま。\n")
        self.git("add", ".")
        self.git("commit", "-qm", "initial")

    def git(self, *args, agent: str | None = None, check=True):
        env = dict(self.env)
        if agent:
            env[agent] = "1"
        return subprocess.run(["git", *args], cwd=self.root, env=env, capture_output=True, encoding="utf-8", check=check)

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

    def test_antigravity_markers_each_activate_both_hooks(self):
        for marker in ("ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID"):
            with self.subTest(marker=marker):
                result = self.commit("update files", agent=marker)
                self.assertIn("Conventional Commit", result.stderr)
                self.assertNotEqual(result.returncode, 0)
                result = self.commit("docs: add a note", agent=marker, path="note.md", text="S3バケット。\n")
                self.assertIn("note.md:1", result.stderr)
                self.assertNotEqual(result.returncode, 0)
                self.git("reset", "-q", "--hard")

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
        hook.write_text("#!/usr/bin/env bash\necho repo >> \"$(git rev-parse --git-dir)/ran\"\n")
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

    def test_katakana_words_without_the_long_vowel_are_rejected(self):
        for word in ("ドライバ", "フィルタ"):
            with self.subTest(word=word):
                result = self.commit("docs: add a note", path="note.md", text=f"# メモ\n\n{word}を使う。\n")
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn("末尾に長音", result.stderr)
                self.git("reset", "-q", "--hard")
        text = "# メモ\n\nドライバーとフィルターを使う。\n\nフィルタリングもする。\n"
        result = self.commit("docs: add a clean note", path="note.md", text=text)
        self.assertEqual(result.returncode, 0, result.stderr)
        # Markdown の引用行は原文のまま残すので、送り仮名と長音を検査しない
        # インラインコードの後の > は引用ではないので検査する
        result = self.commit("docs: add a note", path="code.md", text="# メモ\n\n`count` > 0 ならサーバを起動する。\n")
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("末尾に長音", result.stderr)
        self.git("reset", "-q", "--hard")
        text = "# 引用\n\n> 共通経路と補完フィルタを調べる\n  > 設定を行なう\n\n- > フィルタを使う。\n"
        result = self.commit("docs: add a quote", path="quote.md", text=text)
        self.assertEqual(result.returncode, 0, result.stderr)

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
        result = subprocess.run(["git", "commit", "-q", "-m", "記憶を保存"], cwd=other, env=env, capture_output=True, encoding="utf-8")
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
                                capture_output=True, encoding="utf-8")
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("Conventional Commit", result.stderr)
        # 名前に空白を含む Markdown と、本文が「++ 」で始まる行の後の違反も検査する
        result = self.commit("docs: add a spaced note", path="my note.md", text="# メモ\n\n++ 増やす\n\nS3バケットに置く。\n")
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("my note.md:5", result.stderr)

    def test_new_mod_rs_is_rejected_in_cargo_repositories(self):
        self.write("Cargo.toml", "[package]\nname = \"x\"\n")
        self.git("add", "Cargo.toml")
        self.git("commit", "-qm", "chore: add cargo")
        result = self.commit("feat: add the foo module", path="src/foo/mod.rs", text="pub fn f() {}\n")
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("src/foo/mod.rs", result.stderr)
        self.git("reset", "-q", "--hard")
        self.assertEqual(self.commit("feat: add the foo module", path="src/foo.rs", text="pub fn f() {}\n").returncode, 0)
        # 既存の mod.rs を直すのは止めない。利用者の commit も止めない。
        self.assertEqual(self.commit("feat: add bar", agent=None, path="src/bar/mod.rs", text="pub fn g() {}\n").returncode, 0)
        self.assertEqual(self.commit("fix: change bar", path="src/bar/mod.rs", text="pub fn h() {}\n").returncode, 0)
        # 統合テストの共通部品と vendor、既存の mod.rs を含むモジュールの改名は止めない
        self.assertEqual(self.commit("test: share helpers", path="tests/common/mod.rs", text="pub fn s() {}\n").returncode, 0)
        self.assertEqual(self.commit("chore: vendor a crate", path="vendor/x/src/a/mod.rs", text="\n").returncode, 0)
        self.git("mv", "src/bar", "src/baz")
        result = self.git("commit", "-q", "-m", "refactor: rename bar to baz", agent="CLAUDECODE", check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        # foo.rs を foo/mod.rs へ移すのは、mod.rs を作るのと同じなので止める
        (self.root / "src/foo").mkdir()
        self.git("mv", "src/foo.rs", "src/foo/mod.rs")
        result = self.git("commit", "-q", "-m", "refactor: move foo", agent="CLAUDECODE", check=False)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("src/foo/mod.rs", result.stderr)

    def test_superseding_adrs_must_link_both_ways(self):
        self.write("docs/ADR/001-old.md", "# 古い決定\n\n- 状態: 採用\n")
        self.git("add", "docs/ADR/001-old.md")
        self.git("commit", "-qm", "docs: add the first adr")
        # 状態欄で置き換えを書いたのに、相手がリンクし返していなければ止める
        result = self.commit("docs: supersede the first adr", path="docs/ADR/002-new.md",
                             text="# 新しい決定\n\n## 状態\n\n採用。次を置き換える:\n[001](001-old.md)\n")
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("docs/ADR/001-old.md does not link back", result.stderr)
        self.write("docs/ADR/001-old.md", "# 古い決定\n\n- 状態: [002](002-new.md) で置き換え\n")
        self.git("add", "docs/ADR/001-old.md")
        result = self.git("commit", "-q", "-m", "docs: supersede the first adr", agent="CLAUDECODE", check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        # 逆リンクだけを消す変更も止める
        result = self.commit("docs: drop a link", path="docs/ADR/001-old.md", text="# 古い決定\n\n- 状態: 廃止\n")
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("does not link back", result.stderr)
        self.git("reset", "-q", "--hard")
        # 本文の「置き換える」や、索引の README・雛形は対象にしない
        self.assertEqual(self.commit("docs: add a decision", path="docs/ADR/003-key.md",
                                     text="# 鍵\n\n- 状態: 採用\n\n[001](001-old.md) のとおり鍵を置き換える。\n").returncode, 0)
        self.assertEqual(self.commit("docs: index adrs", path="docs/ADR/README.md",
                                     text="# ADR\n\n- Superseded by [002](002-new.md)\n").returncode, 0)
        # 利用者の diff の接頭辞の設定でも検査を外さない
        subprocess.run(["git", "config", "--file", str(self.config), "diff.noPrefix", "true"], check=True)
        result = self.commit("docs: supersede again", path="docs/ADR/004-next.md",
                             text="# 次\n\n- 状態: 採用。[003](003-key.md) を置き換える\n")
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("003-key.md does not link back", result.stderr)

    def test_adr_template_supersession_passes_and_deletion_is_checked(self):
        # adr skill の雛形どおり: 古い ADR の状態が新しい ADR を指し、新しい ADR は「関連」で古い ADR を指す
        self.write("docs/ADR/001-old.md", "# 古い決定\n\n- 状態: 採用\n")
        self.git("add", "docs/ADR/001-old.md")
        self.git("commit", "-qm", "docs: add the first adr")
        self.write("docs/ADR/001-old.md", "# 古い決定\n\n- 状態: [002](002-new.md) で置き換え\n")
        self.write("docs/ADR/002-new.md", "# 新しい決定\n\n- 状態: 採用\n\n## 関連 (任意)\n\n[001](001-old.md)\n")
        self.git("add", "docs/ADR")
        result = self.git("commit", "-q", "-m", "docs: supersede the first adr", agent="CLAUDECODE", check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        # コード例の中のリンクは逆リンクに数えない
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.write("docs/ADR/001-old.md", "# 古い決定\n\n- 状態: [002](002-new.md) で置き換え\n")
        self.write("docs/ADR/002-new.md", "# 新しい決定\n\n- 状態: 採用\n\n```md\n[001](001-old.md)\n```\n")
        self.git("add", "docs/ADR")
        result = self.git("commit", "-q", "-m", "docs: supersede the first adr", agent="CLAUDECODE", check=False)
        self.assertIn("001-old.md: docs/ADR/002-new.md does not link back", result.stderr)
        self.git("reset", "-q", "--hard")
        # 状態欄で指されている ADR を消すだけの commit も止める
        self.write("docs/ADR/002-new.md", "# 新しい決定\n\n- 状態: 採用\n\n[001](001-old.md)\n")
        self.write("docs/ADR/001-old.md", "# 古い決定\n\n- 状態: [002](002-new.md) で置き換え\n")
        self.git("add", "docs/ADR")
        self.git("commit", "-qm", "docs: supersede the first adr", "--no-verify")
        self.git("rm", "-q", "docs/ADR/002-new.md")
        result = self.git("commit", "-q", "-m", "docs: drop an adr", agent="CLAUDECODE", check=False)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("002-new.md, which is not in the commit", result.stderr)
        self.git("reset", "-q", "--hard")
        # 置き換えられた古い側を消し、新しい側の「関連」のリンクが切れるのも止める
        self.git("rm", "-q", "docs/ADR/001-old.md")
        result = self.git("commit", "-q", "-m", "docs: drop an adr", agent="CLAUDECODE", check=False)
        self.assertIn("002-new.md: links to docs/ADR/001-old.md, which is not in the commit", result.stderr)
        self.git("reset", "-q", "--hard")

    def test_renamed_adr_must_not_leave_old_links(self):
        # adr skill の `_` 付きの改名: 改名前のパスを指す状態欄が残れば止める
        self.write("docs/adr/_001-a.md", "# A\n\n- 状態: [002](002-b.md) で置き換え\n")
        self.write("docs/adr/002-b.md", "# B\n\n- 状態: 採用\n\n## 関連\n\n[001](_001-a.md)\n")
        self.git("add", "docs/adr")
        self.git("commit", "-qm", "docs: add adrs")
        self.git("mv", "docs/adr/002-b.md", "docs/adr/_002-b.md")
        self.write("docs/adr/_002-b.md", "# B\n\n- 状態: [003](003-c.md) で置き換え\n\n## 関連\n\n[001](_001-a.md)\n")
        self.write("docs/adr/003-c.md", "# C\n\n- 状態: 採用\n\n## 関連\n\n[002](_002-b.md)\n")
        self.git("add", "docs/adr")
        result = self.git("commit", "-q", "-m", "docs: supersede b", agent="CLAUDECODE", check=False)
        self.assertIn("_001-a.md: links to docs/adr/002-b.md, which is not in the commit", result.stderr)
        # 古い ADR のリンクも新しい名前に直せば通る。title 付きのリンクとルートからのリンクも読む。
        self.write("docs/adr/_001-a.md", "# A\n\n- 状態: [002](/docs/adr/_002-b.md \"B\") で置き換え\n")
        self.git("add", "docs/adr")
        result = self.git("commit", "-q", "-m", "docs: supersede b", agent="CLAUDECODE", check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_adr_links_in_code_and_prose_status_words_are_ignored(self):
        self.write("docs/adr/001-a.md", "# A\n\n- 状態: 採用\n")
        self.git("add", "docs/adr")
        self.git("commit", "-qm", "docs: add an adr")
        # インラインコードのリンクは逆リンクに数えない
        self.write("docs/adr/001-a.md", "# A\n\n- 状態: [002](002-b.md) で置き換え\n")
        self.write("docs/adr/002-b.md", "# B\n\n- 状態: 採用\n\n例: `[001](001-a.md)`\n")
        self.git("add", "docs/adr")
        result = self.git("commit", "-q", "-m", "docs: supersede a", agent="CLAUDECODE", check=False)
        self.assertIn("002-b.md does not link back", result.stderr)
        self.git("reset", "-q", "--hard")
        # 状態の行でも、置き換えの語を伴わないリンクは宣言ではない
        self.assertEqual(self.commit("docs: add a note", path="docs/adr/003-note.md",
                                     text="# Note\n\n- 状態: 採用 ([001](001-a.md) を補足)\n").returncode, 0)
        # 参照形式の宣言も読み、見出しや <...> で書いた逆リンクも数える
        self.write("docs/adr/001-a.md", "# A\n\n- 状態: [002][next] で置き換え\n\n[next]: <0 02-b.md>\n")
        self.write("docs/adr/0 02-b.md", "# B\n\n- 状態: 採用\n")
        self.git("add", "docs/adr")
        result = self.git("commit", "-q", "-m", "docs: supersede a", agent="CLAUDECODE", check=False)
        self.assertIn("0 02-b.md does not link back", result.stderr)
        self.write("docs/adr/0 02-b.md", "# B\n\n- 状態: 採用\n\n## 関連: [001](<001-a.md>)\n")
        self.git("add", "docs/adr")
        result = self.git("commit", "-q", "-m", "docs: supersede a", agent="CLAUDECODE", check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        # 英語の本文の「Status codes ...」は置き換えの宣言ではない
        result = self.commit("docs: add errors", path="docs/adr/002-errors.md",
                             text="# Errors\n\n- Status: Accepted\n\nStatus codes follow [ADR 1](001-a.md).\n")
        self.assertEqual(result.returncode, 0, result.stderr)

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
        subprocess.run(["git", "config", "--file", str(self.config), "diff.noPrefix", "true"], check=True)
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
