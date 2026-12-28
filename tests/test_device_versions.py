from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from device.versions import Relation, compare

SMALLER = [
    ("3.9.0.0", "3.10.0.0"),
    ("1.9", "1.10"),
    ("3", "3.0"),
    ("3.0", "3.0.0"),
    ("3.10.0", "3.10.0-r1"),
    ("3.10.0-r9", "3.10.0-r10"),
    ("3.9.0-r5", "3.10.0"),
    ("0.0.11_pre4", "0.0.11"),
    ("0.0.10", "0.0.11_pre4"),
    ("0.0.11_pre4", "0.0.11_pre10"),
    ("1.0_alpha", "1.0_beta"),
    ("1.0_pre1", "1.0_rc1"),
    ("1.0_rc1", "1.0"),
    ("1.0", "1.0_p1"),
    ("3.2", "3.2_git20260727"),
    ("1.0", "1.0a"),
    ("1.0a", "1.0b"),
    ("1.0a", "1.0.1"),
    ("1.05", "1.1"),
    ("1.01", "1.010"),
    ("1.0", "1.0~abc"),
    ("1.0~abc123-r0", "1.0~abc123-r1"),
    ("2026.07-r0", "2026.07.1-r2"),
    ("3.29.0.153", "3.29.1.0"),
]


class Versions(unittest.TestCase):
    def test_order_is_the_order_of_apk(self) -> None:
        for smaller, larger in SMALLER:
            with self.subTest(smaller=smaller, larger=larger):
                self.assertEqual(compare(smaller, larger), -1)
                self.assertEqual(compare(larger, smaller), 1)
                self.assertEqual(compare(smaller, smaller), 0)

    def test_text_that_is_not_a_version_stops(self) -> None:
        for text in ("", "v1.0", "1..0", "1.0-1", "1.0_new1", "1.0 ", "3.29.1.0-beta", "latest", "\u0663.1"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                compare(text, "1.0")

    def test_relation_reads_each_form(self) -> None:
        for text in ("launcher", "!rmhacks", "librarian>=0.4.0", "!xovi-extensions<18.0.0", "a<=3.30", "a>1", "a=1"):
            with self.subTest(text=text):
                self.assertEqual(str(Relation.parse(text)), text)

    def test_relation_accepts_only_its_range(self) -> None:
        cases = {
            "a>=3.29": {"3.29.0.153": True, "3.29": True, "3.28.0.172": False},
            "a<3.30": {"3.29.1.0": True, "3.30": False, "3.30.0.1": False},
            "a<=1.0": {"1.0": True, "1.0.1": False},
            "a>1.0": {"1.0": False, "1.0.1": True},
            "a=1.0-r1": {"1.0-r1": True, "1.0-r2": False},
            "a": {"0.1": True},
        }
        for text, versions in cases.items():
            for version, answer in versions.items():
                with self.subTest(text=text, version=version):
                    self.assertIs(Relation.parse(text).accepts(version), answer)

    def test_unknown_relation_stops(self) -> None:
        for text in ("", "!", "a~1.0", "a>=", "a>=x", "a b", "a>=1.0<2.0"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                Relation.parse(text)


if __name__ == "__main__":
    unittest.main()
