from contextlib import closing
from pathlib import Path
from random import Random
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

BIN = Path(__file__).resolve().parents[1] / "agent-shared/bin"
sys.path.insert(0, str(BIN))
import memory_store as store


class HistoryPacking(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "history.sqlite3"
        self.db = self.enterContext(closing(store.connect(self.path)))
        import memory_pack
        memory_pack.enable(self.db)
        rng = Random(62)
        parts = [rng.randbytes(200).hex() for _ in range(30)]
        self.rows = [dict(project="demo", kind="tool" if i % 2 else "assistant", id=str(i),
                          source="source", time=f"{i:05}", key="", parents=[],
                          body=f"環境設定 {i} " + " ".join(rng.sample(parts, 3))) for i in range(620)]
        with self.db:
            for row in self.rows:
                store.put(self.db, row)

    def size(self):
        return self.db.execute("SELECT sum(length(compressed)) FROM bodies").fetchone()[0]

    def test_offline_replay_after_backup_and_duplicate(self):
        import memory_pack
        before = self.size()
        memory_pack.pack(self.db, finish=True)
        self.assertLess(self.size(), before * 0.7)
        self.assertEqual(list(store.records(self.db, "demo")), self.rows)
        with self.db:
            self.assertFalse(store.put(self.db, self.rows[0]))
            repeated = self.rows[1] | dict(id="repeat", time="99999", kind="assistant")
            store.put(self.db, repeated)
        memory_pack.pack(self.db, finish=True)
        with closing(store.connect(self.path.with_name("restored.db"))) as db:
            self.db.backup(db)
            self.assertEqual(store.search(db, "demo", "環境設定", 2), [repeated, self.rows[-2]])
            self.assertEqual(store.search(db, "demo", "環境設定", 10, include_all=True), self.rows[:10])
            self.assertEqual(list(store.records(db, "demo")), self.rows + [repeated])
            self.assertEqual(db.execute("pragma foreign_key_check").fetchall(), [])

    def test_batch_boundary_keeps_dictionary_needed_by_later_rows(self):
        import memory_pack
        memory_pack.pack(self.db, finish=True)
        text = Random(9).randbytes(12000).hex()
        additions = [self.rows[0] | dict(project="boundary", id=f"next{i}", body=text + str(i))
                     for i in range(4)]
        with self.db:
            for row in additions:
                store.put(self.db, row)
        with patch.object(memory_pack, "BATCH", 2):
            for _ in range(2):
                memory_pack.pack(self.db)
                self.assertEqual(list(store.records(self.db, "boundary")), additions)
                self.assertEqual(self.db.execute("pragma foreign_key_check").fetchall(), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM dictionary_uses WHERE dictionary<0").fetchone()[0],
                         len(self.rows) + 3)

    def test_interrupted_packing_keeps_readable_rows_and_retries(self):
        import memory_pack
        self.db.execute("""CREATE TEMP TRIGGER interrupt BEFORE INSERT ON dictionary_uses
                           WHEN NEW.dictionary<0 BEGIN SELECT RAISE(ABORT,'interrupt'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            memory_pack.pack(self.db, finish=True)
        self.assertEqual(list(store.records(self.db, "demo")), self.rows)
        self.db.execute("DROP TRIGGER interrupt")
        memory_pack.pack(self.db, finish=True)
        self.assertEqual(list(store.records(self.db, "demo")), self.rows)

    def test_shared_dictionary_damage_does_not_hide_records(self):
        import memory_pack
        memory_pack.pack(self.db, finish=True)
        number, data = self.db.execute("SELECT number,compressed FROM bodies WHERE number<0 LIMIT 1").fetchone()
        with self.db:
            self.db.execute("UPDATE bodies SET compressed=? WHERE number=?", (bytes(512) + data[512:], number))
        self.assertEqual(list(store.records(self.db, "demo")), self.rows)
        self.assertEqual(store.search(self.db, "demo", "環境設定", 1), [self.rows[-2]])

    def test_a_dictionary_cannot_be_reused_as_an_event_body(self):
        import memory_pack
        from compression import zstd
        memory_pack.pack(self.db, finish=True)
        number, data = self.db.execute("SELECT number,compressed FROM bodies WHERE number<0 LIMIT 1").fetchone()
        text = zstd.decompress(data).decode(errors="replace")
        row = self.rows[0] | dict(id="pasted", body=text)
        with self.db:
            store.put(self.db, row)
            self.db.execute("UPDATE bodies SET compressed=? WHERE number=?", (bytes(512) + data[512:], number))
        self.assertEqual(list(store.records(self.db, "demo", ids=["pasted"])), [row])

    def test_damaged_redundancy_does_not_hide_an_intact_dictionary(self):
        import memory_pack
        memory_pack.pack(self.db, finish=True)
        with self.db:
            self.db.execute("UPDATE dictionary_protection SET protection=x'00'")
        self.assertEqual(list(store.records(self.db, "demo")), self.rows)

    def test_reordered_history_does_not_repeatedly_expand_the_same_dictionaries(self):
        import memory_pack
        items = [self.rows[0] | dict(id=f"src{i}", body=f"find common data {i}") for i in range(4096)]
        with self.db:
            for row in items:
                store.put(self.db, row)
        with patch.object(memory_pack, "FRAME_BYTES", 4096):
            memory_pack.pack(self.db, finish=True)
        Random(62).shuffle(items)
        copies = [row | dict(id="copy" + row["id"], project="copy") for row in items]
        with self.db:
            for row in copies:
                store.put(self.db, row)
        with patch.object(store, "dictionary", wraps=store.dictionary) as loads:
            self.assertEqual(store.search(self.db, "copy", "find common data__absent", 1, include_all=True), [])
            self.assertLessEqual(loads.call_count, 2 * len(set(call.args[1] for call in loads.call_args_list)))
        with patch.object(store, "dictionary", wraps=store.dictionary) as loads:
            self.assertEqual(store.search(self.db, "copy", "find common data", 1000, include_all=True), copies[:1000])
            self.assertLessEqual(loads.call_count, 3 * len(set(call.args[1] for call in loads.call_args_list)))

    def test_export_reads_the_same_dictionary_when_packing_finishes_at_the_last_row(self):
        import memory_pack
        text = Random(42).randbytes(12000).hex()
        pair = [self.rows[0] | dict(project="pair", kind="user", id=f"part{i}", body=text + str(i))
                for i in range(2)]
        with self.db:
            for row in pair:
                store.put(self.db, row)
        packed = []
        def on_read(sql):
            if "SELECT compressed,digest FROM bodies" in sql and not packed:
                memory_pack.pack(self.db, finish=True)
                packed.append(True)
        with closing(store.connect(self.path)) as reader:
            reader.set_trace_callback(on_read)
            self.assertEqual(list(store.records(reader, "pair")), pair)
            self.assertTrue(packed)
            self.assertFalse(reader.in_transaction)
            self.assertEqual(list(store.records(reader, "pair")), pair)


if __name__ == "__main__":
    unittest.main()
