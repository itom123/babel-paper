import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from library.search import words
from library.tablet import catalogue, handwriting, originals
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
                CREATE TABLE listed(document, kind, size, sha256, read_at);
                CREATE TABLE latest(document, kind, size, changed_ns);
            """)
            connection.executemany("INSERT INTO originals VALUES(?,'pdf',1,?,?,?)", [("now", 2, ONE, 1), ("now", 1, TWO, 1), ("part", 1, TWO, 0)])
            connection.executemany("INSERT INTO latest VALUES(?,'pdf',1,?)", [("now", 2), ("part", 1)])
            connection.commit()
            connection.close()
            self.assertEqual(originals(ledger), {ONE: ["now"]})

    def test_the_search_section_brings_the_object_that_the_page_does_not_have(self):
        text = (Path(__file__).resolve().parents[1] / "reader/library-search.qmd").read_text(encoding="utf-8")
        head, body = text.split("INSERT {", 1)
        self.assertIn("Library.entryForId", body)
        self.assertIn("IMPORT xofm.libs.library 1.0", head)

    def test_the_books_go_into_the_list_of_the_tablet_and_cover_nothing(self):
        text = (Path(__file__).resolve().parents[1] / "reader/library-search.qmd").read_text(encoding="utf-8")
        self.assertIn("searchListView.footer = babelRows", text)
        self.assertIn("delegate: ContentListItem", text)
        for over in ("z: 2", "listViewHandler", "ListView {"):
            self.assertNotIn(over, text)
        self.assertNotIn("cover\"", text)
        self.assertNotIn("thumbnail:", text)
        edges = text.split("Rectangle {")[1:]
        self.assertEqual(len(edges), 1)
        self.assertIn('id: babelEdge', edges[0])
        self.assertIn('color: "transparent"', edges[0].split("}")[0])
        self.assertIn("babelEdge.parent = usual.parent;", text)
        self.assertIn("fold.visible = Qt.binding(() => babelKind.status !== Image.Ready);", text)

    def test_both_lists_are_renewed_without_the_cable(self):
        text = (Path(__file__).resolve().parents[1] / "reader/library-search.qmd").read_text(encoding="utf-8")
        for name in ("catalogue", "handwriting"):
            self.assertIn(f'read("{name}.json"', text)
            self.assertIn(f'renew("{name}"', text)
        self.assertIn('connection.address + "/api/v2/tablet/" + name', text)

    def test_only_wide_letters_of_current_pages_are_sent(self):
        with tempfile.TemporaryDirectory() as temp:
            index = Path(temp) / "notes.sqlite3"
            connection = sqlite3.connect(index)
            connection.executescript("""
                CREATE TABLE documents(key, id, owner, title, modified_ms, state);
                CREATE TABLE pages(document, number, newest, revision);
                CREATE TABLE revisions(key, ink, state);
                CREATE TABLE inks(key, owner);
                CREATE TABLE ink_candidates(ink, language, text, status);
                INSERT INTO documents VALUES(1,'mine','1','Sketches',5,'present'),(2,'other','2','Private of another',6,'present'),(3,'bin','1','Bin',7,'trashed');
                INSERT INTO pages VALUES(1,4,1,1),(2,1,2,2),(3,1,3,3),(1,NULL,4,4);
                INSERT INTO revisions VALUES(1,1,'read'),(2,2,'read'),(3,3,'read'),(4,4,'read');
                INSERT INTO inks VALUES(1,'1'),(2,'2'),(3,'1'),(4,'1');
                INSERT INTO ink_candidates VALUES(1,'zh-Hans','果 园 plan 一 湖・山边','candidate'),(1,'ko','과수원','candidate'),(1,'en','orchard','candidate'),
                  (1,'ja','果園','retry-1'),(2,'zh-Hans','秘密','candidate'),(3,'zh-Hans','垃圾','candidate'),(4,'zh-Hans','旧页','candidate');
            """)
            connection.commit()
            connection.close()
            self.assertEqual(json.loads(handwriting(index, "1"))["pages"], [["mine", "Sketches", 4, "과수원 果园 一湖 山边"]])
