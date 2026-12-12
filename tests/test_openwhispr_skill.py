import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "agent-shared/skills/openwhispr-dictionary-tuning/scripts"


class OpenWhisprSkillTest(unittest.TestCase):
    def test_reads_history_from_the_literal_profile_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profile = root / "user#%23"
            db = profile / "open-whispr/transcriptions.db"
            db.parent.mkdir(parents=True)
            with closing(sqlite3.connect(db)) as connection, connection:
                connection.execute(
                    "CREATE TABLE transcriptions (id, created_at, raw_text, text, status, deleted_at)"
                )
                connection.execute(
                    "INSERT INTO transcriptions VALUES (1, '2026-01-01', '生文', '生文。', 'completed', NULL)"
                )
            result = subprocess.run(
                [sys.executable, SCRIPTS / "ow-history.py", "--raw-only"],
                env={**os.environ, "APPDATA": str(profile)}, capture_output=True, encoding="utf-8",
            )
            self.assertFalse((root / "user").exists())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), ["生文"])

    def test_counts_only_the_longest_spelling_at_each_position(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copy(SCRIPTS / "ow-cleanup-check.mjs", root)
            (root / "ow-eval.mjs").write_text("""
export async function openPanel() {
  const ow = {
    store: async () => ({ getState: () => ({}) }),
    mod: async () => ({}),
    reasoning: async () => ({ processText: (input) => input }),
  };
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  return {
    run: (body) => new AsyncFunction("ow", "localStorage", body)(ow, { getItem: () => "" }),
    close() {},
  };
}
""", encoding="utf-8")
            (root / "inputs.json").write_text(json.dumps(["サーバーとサーバ", "辞書名と辞書"]), encoding="utf-8")
            (root / "pairs.tsv").write_text("サーバ\tサーバー\n辞書\t表記\n辞書名\t辞典\n", encoding="utf-8")
            subprocess.run(
                ["node", "ow-cleanup-check.mjs", "inputs.json", "pairs.tsv", "--save", "result.json"],
                cwd=root, capture_output=True, check=True,
            )
            rows = json.loads((root / "result.json").read_text(encoding="utf-8"))["rows"]
            self.assertEqual(
                [(r["before"], r["left"], r["failed"]) for r in rows],
                [(1, 1, False), (2, 2, False)],
            )


if __name__ == "__main__":
    unittest.main()
