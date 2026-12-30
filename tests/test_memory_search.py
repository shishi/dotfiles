from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

BIN = Path(__file__).resolve().parents[1] / "agent-shared/bin"
sys.path.insert(0, str(BIN))
import memory_store as store


class HistorySearchTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "history.db"
        self.db = self.enterContext(closing(store.connect(self.path)))
        store.enable_compact(self.db)

    def add(self, event, time="", kind="user", project="demo", source="file", body="記録"):
        store.put(self.db, dict(id=event, time=time, kind=kind, project=project, source=source,
                                body=body, key="", parents=[]))

    def fill_page(self):
        count, = self.db.execute("SELECT count(*) FROM events").fetchone()
        for i in range(store.PAGE_EVENTS - count % store.PAGE_EVENTS):
            self.add(str(count + i), kind="tool", body="unrelated")

    def test_stale_empty_file_check_cannot_downgrade_an_initialized_database(self):
        from unittest.mock import patch
        import sqlite3
        path = self.path.with_name("concurrent.db")
        connect = sqlite3.connect
        class Contender(sqlite3.Connection):
            started = False

            def execute(self, sql, *args):
                if not self.started and "pragma_page_count" in sql:
                    self.started = True
                    result = super().execute(sql, *args).fetchone()
                    with patch.object(sqlite3, "connect", connect), closing(store.connect(path)) as winner:
                        with winner:
                            store.put(winner, dict(id="first", project="demo", kind="user", source="file",
                                                   body="競合中の記録", key="", time="01", parents=[]))
                    return super().execute("SELECT ?,?,?", result)
                return super().execute(sql, *args)

            def executescript(self, sql):
                cursor = super().executescript(sql)
                if not store.indexed(self):
                    raise AssertionError("既存の索引を使えなくしました")
                return cursor

        with patch.object(sqlite3, "connect", lambda p: connect(p, factory=Contender)), closing(store.connect(path)) as db:
            self.assertEqual([r["id"] for r in store.search(db, "demo", "競合中", 1)], ["first"])

    def test_new_history_is_indexed_without_enabling_collection(self):
        with closing(store.connect(self.path.with_name("custom.db"))) as db:
            self.assertTrue(store.indexed(db))

    def test_concurrent_first_searches_both_return_an_empty_result(self):
        from concurrent.futures import ThreadPoolExecutor
        path = self.path.with_name("new.db")
        command = [sys.executable, "-B", BIN / "memory-sqlite", "--db", path, "--project", "demo", "search", "記録"]
        with ThreadPoolExecutor(2) as pool:
            searches = [pool.submit(subprocess.run, command, capture_output=True) for _ in range(2)]
            for task in searches:
                result = task.result()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), [])

    def test_previous_collector_reuses_an_indexed_body_with_its_own_timestamp(self):
        with self.db:
            self.add("old", "01", body="移行直後の記録")
            self.fill_page()
            self.assertEqual(self.db.execute("PRAGMA user_version").fetchone(), (3,))
            number, = self.db.execute("SELECT body FROM events WHERE id='old'").fetchone()
            seq = self.db.execute("""
                INSERT INTO events(id,project,kind,source,body) VALUES ('repeat','demo','user','file',?)
            """, (number,)).lastrowid
            self.db.execute("INSERT INTO event_clock VALUES (?, '03')", (seq,))
            self.add("new", "02", body="移行直後の追記")
        self.assertEqual([r["id"] for r in store.search(self.db, "demo", "移行直後", 3)], ["repeat", "new", "old"])
        self.fill_page()
        self.assertEqual([r["id"] for r in store.search(self.db, "demo", "移行直後", 3)], ["repeat", "new", "old"])

    def test_all_skips_unrelated_bodies_and_keeps_insertion_order(self):
        with self.db:
            self.fill_page()
            self.add("tool", kind="tool", project="old")
            self.add("unknown", kind="unknown")
            self.add("other", project="other")
            self.add("review", "03", source="codex/auto:1")
            self.add("marker", kind="unknown", source="guardian_review/codex/auto")
            self.add("latest", "04")
            self.db.execute("UPDATE bodies SET compressed=x'00' WHERE number=(SELECT body FROM events WHERE id='0')")
        result = subprocess.run([sys.executable, "-B", BIN / "memory-sqlite", "--db", self.path,
                                 "--project", "demo", "--project", "old", "search", "記録", "--all", "--limit", "4"],
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([r["id"] for r in json.loads(result.stdout)], ["tool", "unknown", "review", "marker"])

    def test_limit_follows_global_time_and_sequence_after_filtering(self):
        with self.db:
            self.add("older", "01")
            self.add("newer", "06")
            self.add("tie", "04", kind="note")
            self.add("ignored", "08", source="codex/auto:1")
            self.add("other", "09", project="other")
            self.fill_page()
            self.add("later", "04", project="old")
            self.add("miss", "07", body="記 録")
            self.fill_page()
            self.add("marker", "10", kind="unknown", source="guardian_review/codex/auto", project="other")
            self.add("tail", "05", kind="assistant")
        hits = store.search(self.db, "demo", "記録", 4, aliases=("demo", "old", "old"))
        self.assertEqual([r["id"] for r in hits], ["newer", "tail", "later", "tie"])
        self.assertFalse(self.db.in_transaction)

    def test_preferred_notes_leave_space_for_conversation(self):
        with self.db:
            self.add("first", "06", kind="note", source="plan")
            self.add("duplicate", "05", kind="note", source=store.material_source("plan"))
            self.add("second", "04", kind="note", source="second")
            self.add("third", "03", kind="note", source="third")
            self.fill_page()
            self.add("conversation", "01")
        hits = store.search(self.db, "demo", "記録", 3, prefer_notes=True)
        self.assertEqual([r["id"] for r in hits], ["first", "conversation", "second"])
        hits = store.search(self.db, "demo", "記録", 3)
        self.assertEqual([r["id"] for r in hits], ["first", "second", "third"])

    def test_search_preserves_callers_uncommitted_rows(self):
        self.add("pending")
        self.assertEqual([r["id"] for r in store.search(self.db, "demo", "記録", 1)], ["pending"])
        self.db.rollback()
        self.assertEqual(store.search(self.db, "demo", "記録", 1), [])

    def test_similar_operations_share_storage_and_round_trip_offline(self):
        from random import Random
        text = Random(2).randbytes(2048).hex()
        bodies = [text + " result " + str(i) for i in range(8)]
        with self.db:
            for i, body in enumerate(bodies):
                self.add(str(i), kind="tool", body=body)
        self.assertLess(self.db.execute("SELECT sum(length(compressed)) FROM bodies").fetchone()[0], len(text))
        with closing(store.connect(self.path.with_name("restored.db"))) as restored:
            self.db.backup(restored)
            hits = store.search(restored, "demo", "result", 8, include_all=True)
            self.assertEqual([r["body"] for r in hits], bodies)
            self.assertEqual(list(store.records(restored, "demo")), hits)

    def test_sealed_text_preserves_unicode_quotes_and_empty_query(self):
        self.add("old", "01", body='Straße\0「意図」"x9B')
        self.fill_page()
        for query in ("", "STRASSE", "ße\0", "意", '」"', '"x9B', "x9b"):
            with self.subTest(query=query):
                hits = store.search(self.db, "demo", query, 1)
                self.assertEqual([row["id"] for row in hits], ["old"])

    def test_latin_triples_skip_scattered_pairs_before_reading_the_body(self):
        self.add("old", body="ab bc cx x9 9a")
        self.fill_page()
        self.db.execute("UPDATE bodies SET compressed=x'00' WHERE number=(SELECT body FROM events WHERE id='old')")
        self.assertFalse(store.search(self.db, "demo", "abcx9a", 2))

    def test_kanji_triples_skip_pairs_from_different_records(self):
        self.add("old", body="環境設定")
        self.fill_page()
        self.add("first", body="今回の環境設計について再確認する。")
        self.add("second", body="接続先の設定ファイルを確認する。")
        self.fill_page()
        self.db.execute("UPDATE bodies SET compressed=x'00' WHERE number=(SELECT body FROM events WHERE id='first')")
        self.assertEqual([r["id"] for r in store.search(self.db, "demo", "環境設定", 3)], ["old"])


if __name__ == "__main__":
    unittest.main()
