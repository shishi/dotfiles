from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent-shared/bin"))
from memory_store import connect, heads, put, records, search


NOTE = dict(id="a", project="demo", kind="note", source="file", body="日本語の記録",
            time="", key="", parents=[])
DECISION = NOTE | dict(kind="decision", key="language")
TODAY = "2026-12-25T00:00:00.000000+00:00"
YESTERDAY = "2026-12-24T23:59:59.999999+00:00"


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "mem.db"
        self.db = self.enterContext(closing(connect(self.path)))

    def test_replay_retains_distinct_events_with_identical_text(self):
        with self.db:
            self.assertTrue(put(self.db, NOTE))
            self.assertFalse(put(self.db, NOTE))
            self.assertTrue(put(self.db, NOTE | dict(id="b", time=TODAY)))
            put(self.db, NOTE | dict(id="c", project="demo2"))
        with closing(connect(self.path)) as other:
            self.assertEqual(list(records(other, "demo")), [NOTE, NOTE | dict(id="b", time=TODAY)])

    def test_records_by_id_are_returned_in_original_project_order(self):
        with self.db:
            for i in range(3):
                put(self.db, NOTE | dict(id=str(i)))
            put(self.db, NOTE | dict(id="other", project="other"))
        self.assertFalse(list(records(self.db, "demo", ids=[])))
        selected = records(self.db, "demo", ids=["2", "other", "0"])
        self.assertEqual([row["id"] for row in selected], ["0", "2"])

    def test_compact_history_reads_old_and_new_text_after_backup(self):
        import memory_store
        import random
        text = random.Random(1).randbytes(24000).hex()
        original = NOTE | dict(time=YESTERDAY)
        first = NOTE | dict(id="b", time=TODAY, body=text + "日本語の記録")
        second = NOTE | dict(id="c", time=TODAY, body=text + "日本語の記録を追記")
        with self.db:
            put(self.db, original)
        memory_store.enable_compact(self.db)
        memory_store.enable_compact(self.db)
        with self.db:
            put(self.db, first)
            put(self.db, second)
        size = self.db.execute("SELECT sum(length(compressed)) FROM bodies").fetchone()[0]
        self.assertLess(size, len(text))
        with closing(connect(self.path.with_name("copy.db"))) as copy:
            self.db.backup(copy)
            self.assertEqual(list(records(copy, "demo")), [original, first, second])
            self.assertEqual(search(copy, "demo", "日本語", 3), [second, first, original])
            self.assertEqual(search(copy, "demo", "追記", 3), [second])
            self.assertFalse(put(copy, second))
            self.assertEqual(copy.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_history_upgrade_checks_the_original_before_switching_indexes(self):
        from memory_store import _SCHEMA, enable_compact
        from compression import zstd
        db = self.enterContext(closing(sqlite3.connect(self.path.with_name("legacy.db"))))
        db.executescript(_SCHEMA)
        with db:
            put(db, NOTE)
            db.execute("UPDATE bodies SET compressed=?", (zstd.compress(b"wrong"),))
        with self.assertRaises(ValueError):
            enable_compact(db)
        with db:
            db.execute("UPDATE bodies SET compressed=?", (zstd.compress(NOTE["body"].encode()),))
        self.assertEqual(search(db, "demo", "記録", 1), [NOTE])
        enable_compact(db)
        enable_compact(db)
        self.assertEqual(search(db, "demo", "記録", 1), [NOTE])
        self.assertEqual(list(records(db, "demo")), [NOTE])

    def test_upgrade_preserves_timestamps_and_searches_old_and_new_rows(self):
        from memory_store import _APPLICATION_ID
        import hashlib
        from compression import zstd
        path = self.path.with_name("old.db")
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(f"""
                PRAGMA application_id = {_APPLICATION_ID};
                PRAGMA user_version = 2;
                CREATE TABLE events(sequence INTEGER PRIMARY KEY,id TEXT UNIQUE,project,kind,source,body);
                CREATE TABLE bodies(number INTEGER PRIMARY KEY,digest BLOB UNIQUE,compressed BLOB);
                CREATE TABLE decisions(id,key);
                CREATE TABLE event_times(id TEXT PRIMARY KEY,time);
                CREATE INDEX by_body ON events(body, project);
                CREATE VIRTUAL TABLE terms USING fts5(text,content='',tokenize='trigram case_sensitive 1',detail=none);
                INSERT INTO events VALUES(1,'a','demo','note','file',1);
            """)
            raw = NOTE["body"].encode()
            db.execute("INSERT INTO bodies VALUES(1,?,?)", (hashlib.sha256(raw).digest(), zstd.compress(raw)))
            db.execute("INSERT INTO event_times VALUES('a',?)", (YESTERDAY,))
            db.execute("INSERT INTO terms(rowid,text) VALUES(1,?)", ("日本語の記録\n日\x01本\x01語\x01の\x01記\x01録",))
        with closing(connect(path)) as db, db:
            put(db, NOTE | dict(id="b", body="日本語の記録を検索", time=TODAY))
            self.assertEqual(list(records(db, "demo"))[0], NOTE | dict(time=YESTERDAY))
            for term in ["日本", "日本語", "語の記録"]:
                self.assertEqual([r["id"] for r in search(db, "demo", term, 5)], ["b", "a"])

    def test_collision_rolls_back_the_batch(self):
        with self.db:
            put(self.db, NOTE)
        with self.assertRaises(ValueError), self.db:
            put(self.db, NOTE | dict(id="b"))
            put(self.db, NOTE | dict(body="changed"))
        self.assertEqual(list(records(self.db, "demo")), [NOTE])

    def test_digest_match_with_corrupt_data_cannot_change_another_event(self):
        with self.db:
            put(self.db, NOTE)
            put(self.db, NOTE | dict(id="b", body="別の本文"))
            self.db.execute("UPDATE bodies SET compressed = (SELECT compressed FROM bodies ORDER BY number LIMIT 1)")
        with self.assertRaises(ValueError), self.db:
            put(self.db, NOTE | dict(id="c", body="別の本文"))

    def test_index_only_after_first_searchable_event(self):
        with self.db:
            for kind in ("tool", "unknown"):
                put(self.db, NOTE | dict(id=kind, kind=kind))
            self.assertEqual(self.db.execute("SELECT rowid FROM terms WHERE terms MATCH '日本語'").fetchall(), [])
            put(self.db, NOTE)
        self.assertEqual(search(self.db, "demo", "日本語", 10), [NOTE])

    def test_refuse_unrelated_database_before_changing_journal(self):
        path = self.path.with_name("unrelated.db")
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE unrelated (name TEXT NOT NULL)")
        before = path.read_bytes()
        with self.assertRaises(ValueError), closing(connect(path)):
            pass
        self.assertEqual(path.read_bytes(), before)

    def test_decisions_branch_and_reconcile_in_parent_order(self):
        left = DECISION | dict(id="left", time=TODAY, parents=["a"])
        right = DECISION | dict(id="right", time=YESTERDAY, parents=["a"])
        merged = DECISION | dict(id="merge", parents=["right", "left"])
        with self.db:
            for decision in (DECISION, right, left):
                put(self.db, decision)
            self.assertEqual(heads(self.db, "demo", "language"), [left, right])
            put(self.db, merged)
            self.assertEqual(heads(self.db, "demo", "language"), [merged])
        with closing(connect(self.path.with_name("copy.db"))) as copy, copy:
            for record in records(self.db, "demo"):
                put(copy, record)
            self.assertEqual(heads(copy, "demo", "language"), [merged])

    def test_invalid_parent_does_not_leave_a_partial_decision(self):
        with self.db:
            put(self.db, DECISION)
            child = DECISION | dict(id="b", parents=["a"])
            for change in (dict(project="other"), dict(key="other"), dict(parents=["b"]),
                           dict(parents=["a", "absent"]), dict(parents=["a", "a"])):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    put(self.db, child | change)
            self.assertEqual(list(records(self.db, "demo")), [DECISION])
            self.assertEqual(list(records(self.db, "other")), [])

    def test_reject_malformed_records(self):
        for change in (dict(kind="decision"), dict(kind="bad"), dict(key="bad"),
                       dict(parents=["a"]), dict(parents=""), dict(time=None),
                       dict(extra="bad"), dict(kind="decision", key="k", parents=[42])):
            with self.subTest(change=change), self.assertRaises(ValueError), self.db:
                put(self.db, NOTE | change)

    def test_short_search_skips_unrelated_compressed_bodies(self):
        with self.db:
            put(self.db, NOTE)
            put(self.db, NOTE | dict(id="b", body="different"))
            self.db.execute("UPDATE bodies SET compressed = x'00' WHERE number=(SELECT body FROM events WHERE id='b')")
        self.assertEqual(search(self.db, "demo", "記録", 3), [NOTE])

    def test_compact_search_skips_scattered_query_characters(self):
        from memory_store import enable_compact
        enable_compact(self.db)
        match = NOTE | dict(body="Find QQZXexample here")
        with self.db:
            put(self.db, match)
            put(self.db, NOTE | dict(id="b", body="q q z x e x a m p l e " * 36))
            self.db.execute("UPDATE bodies SET compressed = x'00' WHERE number=(SELECT body FROM events WHERE id='b')")
        self.assertEqual(search(self.db, "demo", "qqzxexample", 1), [match])

    def test_long_search_skips_unrelated_text_and_matches_across_blocks(self):
        from memory_store import enable_compact
        enable_compact(self.db)
        from random import Random
        body = "".join(Random(1).choices("設計の検証と導入設定対象に含まれる記憶の総数を数えて数字で状況を知りたい作業履歴保存場所変更日時", k=10000))
        query = "QQZXexample"
        match = NOTE | dict(body=("あ" * 765) + query)
        with self.db:
            put(self.db, match)
            put(self.db, NOTE | dict(id="b", body=body))
            self.db.execute("UPDATE bodies SET compressed = x'00' WHERE number=(SELECT body FROM events WHERE id='b')")
        self.assertEqual(search(self.db, "demo", query, 1), [match])

    def test_search_checks_original_text_before_applying_limit(self):
        body = '月曜の "ABC" と日本語'
        with self.db:
            for change in (dict(id="b", time=TODAY), dict(id="c", time=YESTERDAY), {},
                           dict(id="z", time=TODAY, body='月曜の "abc" と別の日本語'),
                           dict(id="x", time=TODAY, kind="tool"),
                           dict(id="y", time=TODAY, kind="unknown"),
                           dict(id="w", time=TODAY, project="demo2")):
                put(self.db, NOTE | dict(body=body) | change)
        for term, ids in [('"abc" と日本語', ["b", "c"]), ("曜", ["z", "b"]), ("日本", ["z", "b"])]:
            with self.subTest(term=term):
                self.assertEqual([r["id"] for r in search(self.db, "demo", term, 2)], ids)
        self.assertEqual(search(self.db, "demo", "月曜日", 2), [])
        self.assertEqual([r["id"] for r in search(self.db, "demo", body, 9)], ["b", "c", "a"])


if __name__ == "__main__":
    unittest.main()
