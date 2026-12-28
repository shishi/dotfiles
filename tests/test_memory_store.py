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
