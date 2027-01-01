import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / "agent-shared/bin/memory-sqlite"


class MemoryCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, db, *args, text="", project="demo", ok=True):
        result = subprocess.run(
            [sys.executable, "-B", CLI, "--db", self.root / db, *(["--project", project] if project else []), *args],
            input=text, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        if ok:
            return json.loads(result.stdout)

    def test_doctor_uses_storage_directory_without_touching_db(self):
        self.assertTrue(self.cli("a", "doctor")["ok"])
        self.assertFalse((self.root / "a").exists())
        (self.root / "blocked").write_text("file")
        self.cli("blocked/a", "doctor", ok=False)

    def test_merge_preserves_divergence_until_explicit_resolution(self):
        packet = self.root / "snapshot.zst"
        self.cli("a", "decide", "style", text="元")
        self.cli("a", "export", packet)
        self.cli("b", "merge", packet)
        self.cli("a", "decide", "style", text="一")
        self.cli("b", "decide", "style", text="二")
        other = self.root / "other.zst"
        self.cli("b", "export", other)
        self.cli("a", "merge", other, project="private", ok=False)
        self.assertEqual(self.cli("a", "merge", other)["added"], 1)
        self.assertEqual(self.cli("a", "merge", other)["added"], 0)
        versions = self.cli("a", "heads", "style")
        self.assertEqual(len({r["source"] for r in versions}), 2)
        self.assertEqual({r["body"] for r in versions}, {"一", "二"})
        self.cli("a", "decide", "style", text="三", ok=False)
        self.cli("a", "decide", "style", "--resolve", *[r["id"] for r in versions], text="三")
        self.assertEqual([r["body"] for r in self.cli("a", "heads", "style")], ["三"])

    def test_project_scoped_search_and_atomic_merge(self):
        note = self.root / "sample.md"
        note.write_text("過去の判断", encoding="utf-8")
        self.cli("a", "ingest", "note", "test", note)
        self.assertEqual(self.cli("a", "search", "判断")[0]["body"], "過去の判断")
        self.assertEqual(self.cli("a", "ingest", "note", "test", note)["added"], 0)
        self.assertEqual(self.cli("a", "search", "判断", project="other"), [])
        packet = self.root / "export"
        self.cli("a", "export", packet)
        packet.write_bytes(packet.read_bytes()[:-8])
        self.cli("b", "merge", packet, ok=False)
        self.assertEqual(self.cli("b", "search", "判断"), [])

    def test_exchange_retries_and_isolates_projects(self):
        a = self.root / "a.md"
        a.write_text("経緯を記録", encoding="utf-8")
        share = self.root / "transfer"
        self.cli("a", "ingest", "note", "a", a)
        self.cli("a", "decide", "private", text="共有対象外", project="local")
        self.assertEqual(self.cli("a", "sync", share), {"added": 0, "exported": 1})
        self.cli("b", "decide", "style", text="選択")
        self.assertEqual(self.cli("b", "sync", share), {"added": 1, "exported": 1})
        self.assertEqual([p.name for p in share.glob("*/*.zst")], ["latest.zst"])
        latest = next(share.glob("*/latest.zst"))
        modified = latest.stat().st_mtime_ns
        self.assertEqual(self.cli("b", "sync", share), {"added": 0, "exported": 0})
        self.assertEqual(latest.stat().st_mtime_ns, modified)
        self.assertEqual(self.cli("c", "merge", latest)["added"], 2)
        self.assertEqual(len(self.cli("b", "search", "経緯")), 1)
        self.assertEqual(self.cli("b", "search", "共有対象外", project="local"), [])

    def test_exchange_imports_legacy_packets_without_overwriting_them(self):
        import hashlib
        folder = self.root / hashlib.sha256(b"demo").hexdigest()
        folder.mkdir()
        old = folder / ("0000000000000001-" + "a" * 32 + ".zst")
        self.cli("a", "decide", "style", text="選択")
        self.cli("a", "export", old)
        original = old.read_bytes()
        self.assertEqual(self.cli("b", "sync", self.root), {"added": 1, "exported": 0})
        latest = folder / "latest.zst"
        self.assertTrue(latest.is_file())
        self.assertEqual(old.read_bytes(), original)
        self.assertEqual(self.cli("c", "merge", latest)["added"], 1)

    def test_exchange_serializes_concurrent_publishers(self):
        from concurrent.futures import ThreadPoolExecutor
        for name in ("a", "b"):
            self.cli(name, "decide", "style", text=name)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda name: self.cli(name, "sync", self.root), ("a", "b")))
        self.assertEqual(sorted(r["added"] for r in results), [0, 1])
        self.assertEqual([p.name for p in self.root.glob("*/*.zst")], ["latest.zst"])
        self.assertEqual(self.cli("c", "sync", self.root), {"added": 2, "exported": 0})

    def test_exchange_rejects_truncated_snapshot_before_publishing(self):
        self.cli("a", "decide", "style", text="選択")
        self.cli("a", "sync", self.root)
        packet = next(self.root.glob("*/*.zst"))
        truncated = packet.read_bytes()[:-8]
        packet.write_bytes(truncated)
        self.cli("b", "decide", "color", text="藍")
        self.cli("b", "sync", self.root, ok=False)
        self.assertEqual(packet.read_bytes(), truncated)
        self.assertEqual(self.cli("b", "heads", "style"), [])

    def test_collect_and_lookup_history(self):
        path = self.root / "plans"
        path.mkdir()
        (path / "choice.md").write_text("同期設計の経緯", encoding="utf-8")
        config = self.root / "inputs.json"
        config.write_text(json.dumps({"project": "demo", "sources": [
            {"format": "note", "name": "plans", "path": str(path)}
        ]}), encoding="utf-8")
        self.assertEqual(self.cli("a", "collect", config)["added"], 1)
        self.assertEqual(self.cli("a", "collect", config)["added"], 0)
        self.cli("a", "collect", config, project="other", ok=False)
        self.assertIn("同期設計の経緯", self.cli("a", "recall", text="同期設計の続きを")[0]["body"])

    def test_multiple_history_names_are_only_for_search(self):
        for project in ("before", "after", "other"):
            self.cli("a", "decide", "style", text="choice " + project, project=project)
        for options in ((), ("--all",)):
            hits = self.cli("a", "--project", "after", "search", "choice", *options, project="before")
            self.assertCountEqual([row["body"] for row in hits], ["choice before", "choice after"])
        packet = self.root / "export"
        self.cli("a", "--project", "after", "export", packet, project="before", ok=False)
        self.assertFalse(packet.exists())

    def test_history_requires_explicit_recall_even_with_a_configured_database(self):
        import os
        note = self.root / "plan.md"
        note.write_text("作業資料の根拠", encoding="utf-8")
        self.cli("a", "ingest", "note", "plans", note)
        env = {**os.environ, "HOME": str(self.root), "USERPROFILE": str(self.root)}
        revision = json.loads(subprocess.check_output([sys.executable, CLI, "init"], env=env))["revision"]
        patch = self.root / "patch"
        projects = {"projects/demo.md": "# Demo", "projects/other.md": "# Other"}
        patch.write_text(json.dumps({"base": revision, "changes": projects}), encoding="utf-8")
        subprocess.run([sys.executable, CLI, "patch", revision, patch, "Add projects", *projects],
                       env=env, capture_output=True, check=True)
        script = CLI.parents[1] / "hooks/lib/search-memory.py"

        def context(project, db):
            cwd = self.root / "ghq" / project
            cwd.mkdir(parents=True, exist_ok=True)
            result = subprocess.run(
                [sys.executable, "-B", script, "--hook", "lookup", cwd],
                env={**env, "AGENT_HISTORY_DB": db}, input='{"prompt":"作業資料"}',
                capture_output=True, encoding="utf-8", check=True)
            return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

        self.assertNotIn("作業資料の根拠", context("demo", ""))
        self.assertNotIn("作業資料の根拠", context("other", str(self.root / "a")))
        self.assertNotIn("作業資料の根拠", context("demo", str(self.root / "a")))
        self.assertIn("作業資料の根拠", self.cli("a", "recall", text="作業資料")[0]["body"])

    def test_automatic_lookup_returns_personal_candidates_without_starting_history_search(self):
        import os
        import shutil
        env = {**os.environ, "HOME": str(self.root), "USERPROFILE": str(self.root)}
        subprocess.run([sys.executable, CLI, "init"], env=env, capture_output=True, check=True)
        script = self.root / "hooks/lib/search-memory.py"
        shutil.copytree(CLI.parents[1] / "hooks/lib", script.parent)
        history = self.root / "bin/memory-sqlite"
        history.parent.mkdir()
        history.write_text("from pathlib import Path\nPath(__file__).with_suffix('.called').touch()\nprint('[]')\n",
                           encoding="utf-8")
        self.cli("a", "decide", "style", text="CORE")
        subprocess.run(["git", "init", "-q"], cwd=self.root, env=env, check=True)
        subprocess.run(["git", "config", "--local", "agentMemory.projectId", "demo"],
                       cwd=self.root, env=env, check=True)
        result = subprocess.run(
            [sys.executable, "-B", script, "--hook", "lookup", self.root],
            env={**env, "AGENT_HISTORY_DB": str(self.root / "a")}, input='{"prompt":"CORE"}',
            capture_output=True, encoding="utf-8", check=True)
        context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("CORE.md", context)
        self.assertFalse(history.with_suffix(".called").exists())

    def test_backup_can_be_read_without_original(self):
        self.cli("a", "decide", "color", text="藍")
        self.cli("a", "backup", self.root / "copy", project=None)
        self.cli("a", "decide", "color", text="赤")
        self.cli("a", "backup", self.root / "copy", project=None, ok=False)
        self.assertEqual(self.cli("copy", "heads", "color")[0]["body"], "藍")

    def test_watch_notices_new_notes(self):
        bad = self.root / "incomplete.jsonl"
        bad.write_text("{", encoding="utf-8")
        root = self.root / "docs"
        root.mkdir()
        config = self.root / "inputs.json"
        config.write_text(json.dumps({"project": "demo", "sources": [
            {"format": "claude", "name": "partial", "path": str(bad)},
            {"format": "note", "name": "plans", "path": str(root)}
        ]}), encoding="utf-8")
        exchange = self.root / "exchange"
        process = subprocess.Popen([sys.executable, CLI, "--db", self.root / "a", "--project",
                                    "demo", "watch", config, "--interval", "1", "--exchange", exchange],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        try:
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                try:
                    self.assertEqual(json.loads(pool.submit(process.stdout.readline).result(8))["added"], 0)
                    (root / "next.md").write_text("次回", encoding="utf-8")
                    self.assertEqual(json.loads(pool.submit(process.stdout.readline).result(8))["added"], 1)
                finally:
                    if process.poll() is None:
                        process.terminate()
        finally:
            process.communicate(timeout=5)
        self.assertEqual(len(self.cli("a", "search", "次回")), 1)
        self.assertEqual(self.cli("b", "sync", exchange)["added"], 1)

    def test_source_name_does_not_collide_with_relative_path(self):
        root = self.root / "sessions"
        root.mkdir()
        other = self.root / "other.jsonl"
        for file, value in [(root / "a.jsonl", "一件目"), (other, "二件目")]:
            file.write_text(json.dumps({"type": "user", "message": {"content": value}}), encoding="utf-8")
        config = self.root / "inputs.json"
        config.write_text(json.dumps({"project": "demo", "sources": [
            {"format": "claude", "name": "pc", "path": str(root)},
            {"format": "claude", "name": "pc/a.jsonl", "path": str(other)}
        ]}), encoding="utf-8")
        self.assertEqual(self.cli("a", "collect", config)["added"], 2)
        self.assertEqual(len({r["source"] for r in self.cli("a", "search", "件目")}), 2)

    def test_hiragana_recall(self):
        self.cli("a", "decide", "writing", text="わかりやすく")
        self.assertEqual([r["body"] for r in self.cli("a", "recall", text="わかりやすく")], ["わかりやすく"])

    def test_mixed_log_omits_sensitive_record_only(self):
        path = self.root / "session.jsonl"
        path.write_text("".join(json.dumps({"type": "user", "message": {"content": line}}) + "\n"
                                for line in ["最初", "token = tokens[index]", "最後"]), encoding="utf-8")
        result = self.cli("a", "ingest", "claude", "example", path)
        self.assertEqual((result["added"], result["skipped"]), (2, 1))
        self.assertEqual(self.cli("a", "search", "--all", "tokens"), [])
        self.assertEqual(len(self.cli("a", "search", "最")), 2)

    def test_recall_keeps_updated_note_alongside_conversation(self):
        path = self.root / "plan.md"
        for value in ("同期設計の初版", "同期設計の修正", "同期設計の追記"):
            path.write_text(value, encoding="utf-8")
            self.cli("a", "ingest", "note", "plan", path)
        for n in range(3):
            self.cli("a", "decide", str(n), text="同期設計")
        rows = self.cli("a", "recall", text="同期設計")
        self.assertEqual([r["body"] for r in rows], ["同期設計の追記", "同期設計", "同期設計"])

    def test_collect_identifies_invalid_file_without_its_content(self):
        (self.root / "bad.jsonl").write_text("private text\n", encoding="utf-8")
        config = self.root / "config.json"
        config.write_text(json.dumps({"project": "demo", "sources": [
            {"format": "claude", "name": "sessions", "path": str(self.root)}
        ]}), encoding="utf-8")
        r = subprocess.run([sys.executable, CLI, "--db", self.root / "a", "--project", "demo",
                            "collect", config], encoding="utf-8", capture_output=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("bad.jsonl", r.stderr)
        self.assertIn("1 行目", r.stderr)
        self.assertNotIn("private text", r.stderr)

    def test_secret_is_not_stored(self):
        self.cli("a", "decide", "example", text="password=" + "x" * 16, ok=False)
        self.cli("a", "decide", "example", text="password=" + "短い見本", ok=False)
        self.assertEqual(self.cli("a", "heads", "example"), [])


if __name__ == "__main__":
    unittest.main()
