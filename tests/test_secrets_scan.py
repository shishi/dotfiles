import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent-shared/hooks/lib"))
from git_bash import bash

# 実行したエージェントの印をテストの間だけ消す。個人の git 設定の hook がエージェントの commit として検査しないようにする。
_AGENT_MARKERS = {}


def setUpModule():
    for name in ("CLAUDECODE", "CODEX_THREAD_ID", "ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID"):
        if name in os.environ:
            _AGENT_MARKERS[name] = os.environ.pop(name)


def tearDownModule():
    os.environ.update(_AGENT_MARKERS)


ROOT = Path(__file__).resolve().parents[1]
SCANNER = ROOT / "agent-shared/bin/scan-agent-secrets.sh"
BASH = bash()
SECRET = "audit-secret-123456"


class SecretsScanTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.outside = Path(temp.name)
        self.repo = self.outside / "repo"
        self.repo.mkdir()
        self.subdir = self.repo / "sub"
        self.subdir.mkdir()
        self.git("init", "-q")
        (self.repo / ".gitleaks.toml").write_text(
            "[[rules]]\nid = 'fixture'\ndescription = 'synthetic fixture'\n"
            r"regex = '''audit-secret-[0-9]{6}|target with spaces\n\n\z'''" "\n"
            "[allowlist]\npaths = ['''^sub/reviewed$''']\n"
        )
        self.tracked = self.repo / "tracked file"
        self.tracked.write_text("ordinary text\n")
        self.git("add", ".")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgSign=false", "commit", "-qm", "fixture")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True)

    def scan(self, *args, cwd=None, env=None):
        return subprocess.run([BASH, SCANNER, *args], cwd=cwd or self.subdir,
                              capture_output=True, text=True, env=env)

    def link(self, path, target):
        try:
            path.symlink_to(target)
        except OSError as error:
            if os.name == "nt" and error.winerror == 1314:
                self.skipTest("Creating Windows symlinks requires Developer Mode or privilege")
            raise

    def test_nested_invocation_scans_untracked_files(self):
        result = self.scan()
        self.assertEqual(result.returncode, 0, result.stderr)
        (self.repo / "untracked file").write_text(SECRET)
        for cwd in (self.subdir, self.repo):
            self.assertNotEqual(self.scan(cwd=cwd).returncode, 0)

    def test_temp_directory_inside_the_repo_excludes_scanner_manifests(self):
        (self.repo / SECRET).write_text("ordinary")
        temp = self.repo / "temporary"
        temp.mkdir()
        result = self.scan(env={**os.environ, "TMPDIR": str(temp)})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_worktree_links_scan_the_stored_text(self):
        outside_secret = self.outside / "external file"
        outside_secret.write_text(SECRET)
        self.link(self.repo / "external", outside_secret)
        self.link(self.subdir / "missing", "missing target")
        self.link(self.repo / "directory", "sub")
        self.link(self.subdir / "reviewed", SECRET)
        result = self.scan()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_secret_in_link_to_existing_file_fails(self):
        (self.repo / SECRET).write_text("ordinary")
        self.link(self.subdir / "leak", "../" + SECRET)
        self.assertNotEqual(self.scan().returncode, 0)

    @unittest.skipIf(os.name == "nt", "Windows paths cannot contain line breaks")
    def test_link_bytes_preserve_trailing_newlines(self):
        self.link(self.subdir / "link\nname", "target with spaces\n\n")
        result = self.scan()
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("READ FAILED", result.stderr)

    def test_staged_blobs_keep_paths_for_hidden_files_and_allowlists(self):
        (self.repo / ".gitleaksignore").write_text("sub/allowed:fixture:1\n")
        for name in ("allowed", "reviewed"):
            (self.subdir / name).write_text(SECRET)
        self.git("add", ".")
        result = self.scan()
        self.assertEqual(result.returncode, 0, result.stderr)
        hidden = self.repo / ".private"
        hidden.mkdir()
        path = hidden / ".input"
        path.write_text(SECRET)
        self.git("add", ".")
        path.unlink()
        self.assertNotEqual(self.scan().returncode, 0)

    def test_staged_ignore_file_cannot_hide_a_finding_after_its_removal(self):
        ignore = self.repo / ".gitleaksignore"
        ignore.write_text("sub/input:fixture:1\n")
        (self.subdir / "input").write_text(SECRET)
        self.git("add", ".")
        ignore.unlink()
        self.assertNotEqual(self.scan().returncode, 0)

    def test_path_allowlist_matches_the_file_path(self):
        config = self.repo / ".gitleaks.toml"
        config.write_text(config.read_text().replace("^sub/reviewed$", "^sub$"))
        (self.subdir / "input").write_text(SECRET)
        self.git("add", ".")
        self.assertNotEqual(self.scan().returncode, 0)

    def test_staged_and_link_inputs_use_worktree_relative_config_extensions(self):
        config_dir = self.repo / "config"
        config_dir.mkdir()
        shared = config_dir / "shared.toml"
        leaf = config_dir / "rules.toml"
        leaf.write_text((self.repo / ".gitleaks.toml").read_text())
        shared.write_text("[extend]\npath='config/rules.toml'\n")
        (self.repo / ".gitleaks.toml").write_text("[extend]\npath='config/shared.toml'\n")
        self.git("add", ".")
        self.link(self.subdir / "link", "missing")
        result = self.scan()
        self.assertEqual(result.returncode, 0, result.stderr)
        shared.write_text('title = "changed in index"\n')
        self.git("add", "config/shared.toml")
        shared.write_text("[extend]\npath='config/rules.toml'\n")
        self.tracked.write_text(SECRET)
        self.git("add", self.tracked.name)
        self.tracked.write_text("ordinary text\n")
        self.assertIn("leaks found: 1", self.scan().stderr)

    def test_staged_secret_survives_restoring_worktree_to_head(self):
        self.tracked.write_text(SECRET)
        self.git("add", self.tracked.name)
        self.tracked.write_text("ordinary text\n")
        self.assertNotEqual(self.scan().returncode, 0)

    def test_unstaged_and_staged_secrets_fail(self):
        self.tracked.write_text(SECRET)
        self.assertNotEqual(self.scan().returncode, 0)
        self.git("add", self.tracked.name)
        self.assertNotEqual(self.scan().returncode, 0)

    def test_explicit_files_are_checked_with_or_without_a_worktree(self):
        extra = self.outside / "message body"
        extra.write_text(SECRET)
        self.assertNotEqual(self.scan(extra).returncode, 0)
        self.assertNotEqual(self.scan("--files-only", extra).returncode, 0)
        extra.write_text("ordinary text")
        self.tracked.write_text(SECRET)
        for cwd in (self.subdir, self.outside):
            result = self.scan("--files-only", extra, cwd=cwd)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(self.scan(extra, cwd=self.outside).returncode, 0)
        self.assertNotEqual(self.scan("--files-only").returncode, 0)
        self.assertNotEqual(self.scan("--files-only", "relative path").returncode, 0)
        self.assertNotEqual(self.scan("--files-only", self.outside / "absent").returncode, 0)

    def test_explicit_link_is_rejected_even_when_it_points_to_a_clean_file(self):
        link = self.outside / "input"
        self.link(link, self.tracked)
        self.assertNotEqual(self.scan("--files-only", link).returncode, 0)


if __name__ == "__main__":
    unittest.main()
