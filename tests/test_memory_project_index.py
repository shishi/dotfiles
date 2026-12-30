from contextlib import closing
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent-shared/bin"))
import memory_store as store


class ProjectIndexTest(unittest.TestCase):
    def test_records_seek_by_project_and_exclude_suffix_collisions(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "history.db"
        db = self.enterContext(closing(store.connect(path)))
        with db:
            for project in ("a-shared", "短", "b-shared", "previous", "other"):
                store.put(db, dict(id=project, project=project, kind="user", source="file",
                                   body="text", time="", key="", parents=[]))
        for column in ("project", "substr(project,-6)"):
            db.execute("DROP INDEX by_project")
            db.execute(f"CREATE INDEX by_project ON events({column})")
            for aliases in ((), ("短", "previous")):
                with self.subTest(column=column, aliases=aliases):
                    statements = []
                    db.set_trace_callback(statements.append)
                    rows = list(store.records(db, "a-shared", aliases=aliases))
                    db.set_trace_callback(None)
                    self.assertEqual([row["id"] for row in rows], ["a-shared", *aliases])
                    query, = (sql for sql in statements if "FROM events" in sql)
                    plans = [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + query)]
                    self.assertTrue(any("SEARCH" in p and "by_project" in p for p in plans), plans)


if __name__ == "__main__":
    unittest.main()
