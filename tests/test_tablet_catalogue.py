import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from library.search import words
from library.tablet import catalogue, originals
from library.vault import Book

DAY = datetime(2026, 1, 1, tzinfo=timezone.utc)
ONE, TWO = "a" * 64, "b" * 64


def book(name, title, *authors, year=""):
    return Book(name, title, "", authors, "", year, "", "", "", (), "a private remark", f"{name}.pdf", "pdf", 1, DAY, DAY)


class Exported(unittest.TestCase):
    def test_only_the_exact_file_is_linked(self):
        books = [book("2", "Orchard", "Priya Raman", year="1999"), book("1", "Harbour"), book("3", "Meadow")]
        made = catalogue(books, {"1": ONE, "2": TWO}, {ONE: ["first", "second"]})
        rows = json.loads(made.text)["books"]
        self.assertEqual([(row[0], row[3]) for row in rows], [("Harbour", ["first", "second"]), ("Meadow", []), ("Orchard", [])])
        self.assertEqual((made.books, made.on_tablet, made.same_file), (3, 1, 1))

    def test_no_file_name_sum_or_remark_leaves_the_computer(self):
        text = catalogue([book("1", "Harbour", "Ines Varga")], {"1": ONE}, {}).text
        for private in ("a private remark", ONE, "1.pdf"):
            self.assertNotIn(private, text)

    def test_the_search_key_has_the_folded_words(self):
        row = json.loads(catalogue([book("1", "Éléments du français", "山田 花子")], {}, {}).text)["books"][0]
        self.assertEqual(row[4], f" {' '.join((*words(row[0]).each, *words(row[1]).each))} ")
        self.assertIn(" elements ", row[4])

    def test_only_whole_current_originals_count(self):
        with tempfile.TemporaryDirectory() as temp:
            ledger = Path(temp) / "identity.sqlite3"
            connection = sqlite3.connect(ledger)
            connection.executescript("""
                CREATE TABLE originals(document, kind, size, changed_ns, sha256, is_whole);
                CREATE TABLE latest(document, kind, size, changed_ns);
            """)
            connection.executemany("INSERT INTO originals VALUES(?,'pdf',1,?,?,?)", [("now", 2, ONE, 1), ("now", 1, TWO, 1), ("part", 1, TWO, 0)])
            connection.executemany("INSERT INTO latest VALUES(?,'pdf',1,?)", [("now", 2), ("part", 1)])
            connection.commit()
            connection.close()
            self.assertEqual(originals(ledger), {ONE: ["now"]})
