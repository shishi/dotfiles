import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

LIB = Path(__file__).resolve().parents[1] / "agent-shared/hooks/lib"
sys.path.insert(0, str(LIB))
import memory_snapshot
import personal_memory
from git_bash import bash


class MemoryLookupTest(unittest.TestCase):
    def setUp(self):
        previous_mask = os.umask(0o077)
        self.addCleanup(os.umask, previous_mask)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = dict(os.environ, HOME=tmp.name, USERPROFILE=tmp.name,
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", AGENT_HISTORY_DB="")

    def run_memory(self, *args, env=None, input="", ok=True):
        result = subprocess.run([sys.executable, "-B", LIB / "search-memory.py", *args],
                                cwd=self.home, env=env or self.env, capture_output=True,
                                input=input, encoding="utf-8")
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
        return result.stdout

    def test_screening_without_external_tools(self):
        with patch.dict(os.environ, PATH=""):
            memory_snapshot.scan("ordinary text\npassword: short\nnot_a_token: ordinary")
            for value in ("PaSsWoRd\t= " + "x" * 8, 'API-key": "' + "あ" * 3 + '"',
                          "sk-" + "x" * 20, "-----BEGIN " + "PRIVATE KEY-----"):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    memory_snapshot.scan("ordinary text\n" + value)

    def adopt(self, files):
        state = self.home / ".local/state/agent-memory"
        with patch.multiple(personal_memory, STATE=state, DATABASE=state / "personal.sqlite3",
                            MARKER=state / "personal.active"):
            personal_memory.adopt("abcd", files, None)

    def test_search_and_fetch_without_shell(self):
        self.adopt({"MEMORY.md": "# 索引", "one.md": "# 検索語\n本文の目印"})
        env = dict(self.env, PATH="")
        found = self.run_memory("search", "検索語", env=env)
        self.assertEqual(found.splitlines()[1:], ["one.md"])
        self.assertNotIn("本文の目印", found)
        result = self.run_memory("lookup", "MEMORY.md", "one.md", env=env)
        text = json.loads(result)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("# 索引", text)
        self.assertIn("# 検索語\n本文", text)
        self.assertEqual(self.run_memory("search", env=env, ok=False), "")
        self.assertEqual(self.run_memory("lookup", env=env, ok=False), "")
        self.assertEqual(self.run_memory("--hook", "invalid", self.home, env=env, input="{}", ok=False), "")

    def test_same_manual_results_as_bash(self):
        def compare(*args, ok=True):
            with self.subTest(args=args):
                reference = subprocess.run([bash(), LIB.parent / "inject-memory.sh", *args],
                                           cwd=self.home, env=self.env, input="",
                                           capture_output=True, encoding="utf-8")
                self.assertEqual(reference.returncode, 0 if ok else 2, reference.stderr)
                self.assertEqual(self.run_memory(*args, ok=ok), reference.stdout)

        compare("lookup", "MEMORY.md", ok=False)
        self.adopt({"MEMORY.md": "# 索引", "日本語 note.md": "# テーマ\n本文の目印"})
        compare("search", "テーマ 目印")
        compare("lookup", "日本語 note.md")
        compare("lookup", "MEMORY.md", "missing.md")
        compare("search", ok=False)

    def test_directory_memory_keeps_the_original_bash_path(self):
        directory = subprocess.check_output([bash(), "-c", "pwd"], cwd=self.home, env=self.env,
                                            encoding="utf-8").strip()
        slug = directory.replace("/", "-")
        self.adopt({"MEMORY.md": "# Index", "projects/.repository-routing-v1": "1",
                    f"projects/{slug}.md": f"---\nrepository: directory:{directory}\n---\n# Local"})
        self.assertEqual(self.run_memory("slug", env=dict(self.env, PATH="")).strip(), slug)

    def test_bash_retrieves_pinned_document_with_apostrophe(self):
        body = "本文\n" * 6000
        name = "user's note.md"
        self.adopt({"MEMORY.md": "# Index", name: body})
        result = subprocess.check_output([bash(), LIB.parent / "inject-memory.sh", "lookup", name],
                                         cwd=self.home, env=self.env, encoding="utf-8")
        command = json.loads(result)["hookSpecificOutput"]["additionalContext"].splitlines()[-1]
        self.assertEqual(subprocess.check_output([bash(), "-c", command], cwd=self.home,
                                                 env=self.env, encoding="utf-8"), body)

    def test_bash_hook_suggests_executable_lookup(self):
        self.adopt({"MEMORY.md": "# Index", "one.md": "# Theme\ncheck-content"})
        output = subprocess.check_output([bash(), LIB.parent / "inject-memory.sh", "lookup"],
                                         cwd=self.home, env=self.env, input='{"prompt":"Theme"}', encoding="utf-8")
        text = json.loads(output)["hookSpecificOutput"]["additionalContext"]
        command = next(line for line in text.splitlines() if "bash " in line and " lookup " in line)
        command = "bash " + command.split("bash ", 1)[1].split(" lookup ", 1)[0] + " lookup one.md"
        result = subprocess.check_output([bash(), "-c", command], cwd=self.home, env=self.env, encoding="utf-8")
        self.assertIn("check-content", json.loads(result)["hookSpecificOutput"]["additionalContext"])

    @unittest.skipUnless(os.name == "nt", "Git Bash maps the Windows temporary directory to /tmp")
    def test_bash_keeps_an_explicit_drive_path_inside_tmp(self):
        directory = "/" + self.home.drive[0].lower() + self.home.as_posix()[2:]
        slug = directory.replace("/", "-")
        self.adopt({"MEMORY.md": "# Index", "projects/.repository-routing-v1": "1",
                    f"projects/{slug}.md": f"---\nrepository: directory:{directory}\n---\n# Local"})
        result = subprocess.check_output([bash(), "-c", 'cd "$1" && bash "$2" slug',
                                          "_", directory, LIB.parent / "inject-memory.sh"], cwd=self.home,
                                         env=self.env, input="", encoding="utf-8")
        self.assertEqual(result.strip(), slug)

    def test_bash_search_uses_the_logical_working_directory(self):
        (self.home / "repo").mkdir()
        (self.home / "alias").symlink_to(self.home / "repo", target_is_directory=True)
        directory = subprocess.check_output([bash(), "-c", "cd alias && pwd"], cwd=self.home,
                                            env=self.env, encoding="utf-8").strip()
        slug = directory.replace("/", "-")
        self.adopt({"MEMORY.md": "# Index", "other.md": "# Project",
                    f"projects/{slug}.md": f"---\nrepository: directory:{directory}\n---\n# Project"})
        result = subprocess.check_output([bash(), "-c", 'cd alias && bash "$1" search Project',
                                          "_", LIB.parent / "inject-memory.sh"], cwd=self.home,
                                         env=self.env, encoding="utf-8")
        self.assertEqual(result.splitlines()[1:], [f"projects/{slug}.md", "other.md"])

    def test_project_matches_hook_with_incomplete_git_environment(self):
        subprocess.run(["git", "init", "-q"], cwd=self.home, env=self.env, check=True)
        subprocess.run(["git", "remote", "add", "origin", "ssh://git@GitHub.com:22/Team/Demo.git"],
                       cwd=self.home, env=self.env, check=True)
        expected = "repo-" + subprocess.check_output(["git", "hash-object", "--stdin"], input=b"github.com/team/demo",
                                                      cwd=self.home, env=self.env).decode().strip()
        env = dict(self.env, GIT_CONFIG_COUNT="1")
        env.pop("GIT_CONFIG_KEY_0", None)
        self.assertEqual(self.run_memory("slug", env=env).strip(), expected)
        history = self.run_memory("history-projects", env=env)
        self.assertEqual(history.splitlines()[0], expected)
        self.assertEqual(self.run_memory("--hook", "history-projects", self.home, input="{}"), history)


if __name__ == "__main__":
    unittest.main()
