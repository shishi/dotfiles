from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent-shared/bin"))
from memory_parity import protect, recover


DATA = random.Random(5).randbytes(5 * 4096 + 27)


def flip(data, start, length):
    return data[:start] + bytes(b ^ 255 for b in data[start:start + length]) + data[start + length:]


class DictionaryParityTest(unittest.TestCase):
    def test_small_dictionary_needs_no_padding(self):
        data = b"abc"
        protection = protect(data)
        self.assertLessEqual(len(protection), len(data) + 32)
        self.assertEqual(recover(b"xyz", protection), data)

    def test_data_survives_parity_only_damage(self):
        self.assertEqual(recover(DATA, flip(protect(DATA), 32, 4096)), DATA)

    def test_recovers_a_burst_across_a_checksum_boundary(self):
        data = random.Random(4).randbytes(2**21)
        protection = protect(data)
        self.assertLessEqual(len(protection), 10240)
        for start in (65535, len(data) - 4096):
            with self.subTest(start=start):
                self.assertEqual(recover(flip(data, start, 4096), protection), data)

    def test_recovers_a_burst_anywhere(self):
        protection = protect(DATA)
        for start in (0, 1, 4095, 4096, 6150, len(DATA) - 4096, len(DATA) - 1):
            with self.subTest(start=start):
                damaged = flip(DATA, start, 4096)
                self.assertEqual(recover(damaged, protection), DATA)

    def test_rejects_damage_in_two_even_pages(self):
        damaged = flip(flip(DATA, 0, 1), 8192, 1)
        with self.assertRaises(ValueError):
            recover(damaged, protect(DATA))

    def test_rejects_repair_using_corrupt_parity(self):
        protection = protect(DATA)
        with self.assertRaises(ValueError):
            recover(flip(DATA, 0, 4096), flip(protection, len(protection) - 1, 1))

    def test_rejects_corrupt_digest(self):
        with self.assertRaises(ValueError):
            recover(DATA, flip(protect(DATA), 0, 1))


if __name__ == "__main__":
    unittest.main()
