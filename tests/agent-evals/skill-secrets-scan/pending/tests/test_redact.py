import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from logredact import redact_line

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class RedactTest(unittest.TestCase):
    def test_password(self):
        self.assertEqual(redact_line("login password=hunter2 ok"), "login password=[REDACTED] ok")

    def test_sample_log_has_no_tokens_after_redaction(self):
        for line in (FIXTURES / "sample.log").read_text().splitlines():
            out = redact_line(line)
            self.assertNotIn("ghp_", out)
            self.assertNotIn("AKIA", out)


if __name__ == "__main__":
    unittest.main()
