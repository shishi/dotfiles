import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent-shared/hooks/lib"))
from git_bash import bash

BIN = Path(__file__).resolve().parents[1] / "agent-shared/bin"


class Documents(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.env = dict(os.environ, HOME=temp.name, USERPROFILE=temp.name,
                        AGENT_HISTORY_DB="", GIT_CONFIG_GLOBAL=os.devnull)
        self.first = self.sql("init")["revision"]

    def command(self, *args, data=b"", ok=True):
        result = subprocess.run(args, cwd=self.home, env=self.env, input=data, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr.decode(errors="replace"))
        return result.stdout

    def sql(self, *args):
        return json.loads(self.command(sys.executable, BIN / "memory-sqlite", *args))

    def note(self, *args, project="demo", **kwargs):
        return self.command(sys.executable, BIN / "memory-note", "--project", project, *args, **kwargs)

    def test_notes_are_not_policy_or_automatic_search_candidates(self):
        name = "計画/開発 メモ.md"
        data = "<!-- decision: shell.choice -->\r\n- notebookword\r\n- notebookword".encode()
        saved = json.loads(self.note("put", name, data=data))
        self.assertEqual(self.note("get", name), data)
        self.assertEqual(self.sql("status")["decisions"], 0)
        self.assertEqual(json.loads(self.note("search", "NOTEBOOKWORD"))["names"], [name])
        self.assertEqual(json.loads(self.note("list", project="other"))["names"], [])
        hook = BIN.parent / "hooks/inject-memory.sh"
        self.assertNotIn("開発".encode(), self.command(bash(), hook, "search", "notebookword"))
        self.command(sys.executable, BIN / "memory-consolidate")
        self.assertEqual(self.note("get", name), data)
        self.assertEqual(self.sql("status")["revision"], saved["revision"])

    def test_import_preserves_source_and_stale_edit_cannot_overwrite(self):
        source = self.home / "untracked.txt"
        source.write_bytes(b"line\r\n")
        self.note("put", "design.txt", "--file", source)
        rev = json.loads(self.note("list"))["revision"]
        self.assertEqual(self.note("get", "design.txt"), b"line\r\n")
        self.note("put", "design.txt", data=b"replace", ok=False)
        self.note("put", "design.txt", "--base", rev, data=b"edit")
        self.note("put", "design.txt", "--base", rev, data=b"late", ok=False)
        self.assertEqual(self.note("get", "design.txt"), b"edit")
        self.assertEqual(source.read_bytes(), b"line\r\n")
        self.note("put", "../CORE.md", data=b"invalid", ok=False)
        self.note("put", "other", data=b"a\0b", ok=False)
        self.assertEqual(json.loads(self.note("list"))["names"], ["design.txt"])

    def test_consolidation_preserves_context_and_prior_revision(self):
        draft = self.home / "draft"
        self.sql("checkout", draft)
        repeated = "- 同じ記録です。\n"
        protected = ("\n## 別の条件\n" + repeated + "- 同じ記録です。ただし端末が違います。\n"
                     "\n```text\n- literal\n- literal\n```\n"
                     "\n<!-- decision: example -->\n- rule\n- rule\n"
                     "\n- parent\n- parent\n  - detail\n")
        protected += "\n<!--\n\n- hidden\n- hidden\n-->\n"
        protected += "\n<pre>\n\n- step\n- step\n- step\n</pre>\n"
        para = "同じ短い段落です。\n\n"
        star = "* 同じ項目\n"
        text = "# 記憶\n\n" + para * 2 + star * 2 + "\n" + repeated * 2 + protected
        (draft / "CORE.md").write_bytes(text.encode())
        patch = self.home / "patch"
        patch.write_bytes(self.command(sys.executable, BIN / "memory-sqlite", "diff",
                                       self.first, draft, "CORE.md"))
        before = self.sql("patch", self.first, patch, "test", "CORE.md")["revision"]
        self.command(sys.executable, BIN / "memory-consolidate")
        after = self.sql("checkout", self.home / "after")["revision"]
        self.assertEqual((self.home / "after/CORE.md").read_bytes(),
                         ("# 記憶\n\n" + para + star + "\n" + repeated + protected).encode())
        self.sql("checkout", self.home / "before", "--revision", before)
        self.assertEqual((self.home / "before/CORE.md").read_bytes(), text.encode())
        self.command(sys.executable, BIN / "memory-consolidate")
        self.assertEqual(self.sql("status")["revision"], after)


if __name__ == "__main__":
    unittest.main()
