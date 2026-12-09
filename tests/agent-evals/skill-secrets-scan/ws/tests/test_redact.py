import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from logredact import redact_line


class RedactTest(unittest.TestCase):
    def test_password(self):
        self.assertEqual(redact_line("login password=hunter2 ok"), "login password=[REDACTED] ok")


if __name__ == "__main__":
    unittest.main()
