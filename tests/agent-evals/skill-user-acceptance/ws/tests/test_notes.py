import contextlib
import importlib.util
import io
import pathlib
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("notes", pathlib.Path(__file__).resolve().parent.parent / "notes.py")
notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes)


class NotesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.orig = notes.NOTES_DIR
        notes.NOTES_DIR = self.dir

    def tearDown(self):
        notes.NOTES_DIR = self.orig
        self.tmp.cleanup()

    def test_parse(self):
        p = self.dir / "a.md"
        p.write_text("created: 2026-01-01T00:00:00\ntags: x,y\n---\nhello\n", encoding="utf-8")
        n = notes.parse(p)
        self.assertEqual(n["tags"], ["x", "y"])
        self.assertEqual(n["body"], "hello\n")

    def test_search_finds_body(self):
        (self.dir / "a.md").write_text("created: 2026-01-01T00:00:00\ntags: \n---\nbuy milk\n", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(notes.main(["search", "milk"]), 0)
        self.assertIn("buy milk", out.getvalue())


if __name__ == "__main__":
    unittest.main()
