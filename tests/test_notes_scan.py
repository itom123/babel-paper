from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notes_made_up import OWNER, READER, MadePage, NotesCase, Tablet, header, new_name, old_page, writing  # noqa: E402

from notes import NoteIndex, WrongPlace, scan, snapshot  # noqa: E402


class Scanning(NotesCase):
    def count(self, table: str) -> int:
        return self.index.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def test_a_notebook_needs_no_pdf_or_epub(self):
        name, _ = self.tablet.document("笔记", MadePage().text("typed words"), old_page(writing("中")))
        self.assertEqual(sorted(path.suffix for path in self.tablet.root.glob(f"{name}.*")), [".content", ".metadata"])
        report = self.scan()
        self.assertEqual((report.documents, report.pages, report.read, report.problems), (1, 2, 2, []))
        self.assertEqual([page["format"] for page in self.index.pages(name, owner=OWNER)], ["6", "5"])
        self.assertEqual(self.texts("typed"), ["typed words"])

    def test_the_snapshot_is_only_read(self):
        self.tablet.document("a", MadePage().text("typed").write("中"), old_page(writing("大")), parent=self.tablet.folder("Folder"))
        before = self.tablet.seen()
        self.scan()
        self.scan(full=True)
        self.assertEqual(self.tablet.seen(), before)

    def test_a_second_scan_reads_nothing_and_writes_nothing(self):
        self.tablet.document("a", MadePage().text("typed").highlight("marked", 4).write("中"), old_page(writing("大")), b"damaged")
        self.scan()
        before = hashlib.sha256(self.path.read_bytes()).hexdigest()
        with mock.patch.object(snapshot.Part, "read", side_effect=AssertionError("a page file was opened")), mock.patch.object(
                snapshot, "read_json", side_effect=lambda path: json.loads(path.read_text(encoding="utf-8"))):
            report = self.scan()
        self.assertEqual((report.read, report.unchanged, len(report.problems)), (0, 3, 1))
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), before)

    def test_a_full_scan_changes_no_text_and_no_names(self):
        self.tablet.document("a", MadePage().text("typed").highlight("marked", 4).write("中"))
        self.scan()
        before = [tuple(row) for row in self.index.conn.execute("SELECT * FROM passages")]
        self.assertEqual(self.scan(full=True).read, 1)
        self.assertEqual([tuple(row) for row in self.index.conn.execute("SELECT * FROM passages")], before)

    def test_only_a_changed_page_is_read_again(self):
        name, pages = self.tablet.document("a", MadePage().text("first"), MadePage().text("second"))
        self.scan()
        self.tablet.page(name, pages[1], MadePage().text("second and more"))
        self.tablet.describe(name, "a")
        report = self.scan()
        self.assertEqual((report.read, report.unchanged), (1, 1))
        self.assertEqual((self.texts("second"), self.texts("first")), (["second and more"], ["first"]))

    def test_names_stay_the_same_in_a_new_index(self):
        name, _ = self.tablet.document("a", MadePage().text("typed").highlight("marked", 4))
        self.scan()
        with NoteIndex(self.home / "other" / "notes.sqlite3", write=True) as other:
            scan(other, self.tablet.root, READER, reader="builtin")
            for word in ("typed", "marked"):
                ours, theirs = self.index.search(word, viewer=OWNER).hits[0], other.search(word, viewer=READER).hits[0]
                self.assertEqual((ours.note_id, ours.revision_id, ours.document_id), (theirs.note_id, theirs.revision_id, name))

    def test_a_note_keeps_its_name_when_its_text_changes_and_the_old_revision_stays(self):
        name, pages = self.tablet.document("a", MadePage().text("draft words"))
        self.scan()
        before = self.index.search("draft", viewer=OWNER).hits[0]
        self.tablet.page(name, pages[0], MadePage().text("final words"))
        self.tablet.describe(name, "a")
        self.scan()
        after = self.index.search("words", viewer=OWNER)
        self.assertEqual((after.total, after.hits[0].text, after.hits[0].note_id), (1, "final words", before.note_id))
        self.assertNotEqual(after.hits[0].revision_id, before.revision_id)
        self.assertEqual([hit.text for hit in self.index.page(before.revision_id, viewer=OWNER)], ["draft words"])
        self.assertEqual(self.index.note(before.note_id, viewer=OWNER).text, "final words")

    def test_nothing_can_be_deleted(self):
        self.tablet.document("a", MadePage().text("typed").write("中"))
        self.scan()
        for table in ("documents", "pages", "revisions", "passages", "inks"):
            with self.subTest(table), self.assertRaises(sqlite3.IntegrityError):
                self.index.conn.execute(f"DELETE FROM {table}")
        with self.assertRaises(sqlite3.IntegrityError):
            self.index.conn.execute("UPDATE passages SET text='changed'")

    def test_a_missing_document_is_marked_and_comes_back(self):
        name, _ = self.tablet.document("a", MadePage().text("typed"))
        self.tablet.document("b", MadePage().text("other"))
        self.scan()
        content = (self.tablet.root / f"{name}.metadata").read_bytes()
        (self.tablet.root / f"{name}.metadata").unlink()
        self.assertEqual(self.scan(part=True).missing, 0)
        self.assertEqual(self.texts("typed"), ["typed"])
        self.assertEqual(self.scan().missing, 1)
        self.assertEqual((self.texts("typed"), self.count("documents")), ([], 2))
        self.assertEqual(self.scan().missing, 0)
        (self.tablet.root / f"{name}.metadata").write_bytes(content)
        self.scan()
        self.assertEqual(self.texts("typed"), ["typed"])

    def test_one_document_that_cannot_be_used_does_not_stop_the_others(self):
        good, _ = self.tablet.document("Good", MadePage().text("kept words"))
        for at, content in enumerate(("[" * 100_000, '{"cPages": {"pages": [{"id": "1", "idx": {"value": "a"}, "redir": {"value": 99999999999999999999}}]}, "fileType": "pdf"}', '{"pages": 5, "cPages": 7}', "nothing")):
            name = f"0000000{at}-0000-0000-0000-000000000000"
            self.tablet.describe(name, "Bad", lastModified="99999999999999999999")
            (self.tablet.root / f"{name}.content").write_text(content, encoding="utf-8")
            (self.tablet.root / name).mkdir()
            (self.tablet.root / name / "1.rm").write_bytes(MadePage().text("other").data())
        self.scan()
        self.assertEqual(self.texts("kept"), ["kept words"])
        self.assertTrue(good)

    def test_another_tablet_does_not_mark_documents_as_missing(self):
        self.tablet.document("a", MadePage().text("first tablet"))
        self.scan()
        other = Tablet(self.home / "second")
        other.document("b", MadePage().text("second tablet"))
        self.assertEqual(scan(self.index, other.root, OWNER, source="second", reader="builtin").missing, 0)
        self.assertEqual(self.index.search("tablet", viewer=OWNER).total, 2)

    def test_an_empty_or_absent_folder_changes_nothing(self):
        self.tablet.document("a", MadePage().text("typed"))
        self.scan()
        (self.home / "empty").mkdir()
        for folder in (self.home / "empty", self.home / "absent"):
            with self.subTest(folder.name), self.assertRaises(FileNotFoundError):
                scan(self.index, folder, OWNER)
        self.assertEqual(self.texts("typed"), ["typed"])

    def test_the_notes_of_a_book_stay_after_the_book_leaves_the_tablet(self):
        book, [page] = self.tablet.document("Book", MadePage().text("beside the harbour"), kind="pdf")
        diary, _ = self.tablet.document("Diary", MadePage().text("beside myself"))
        self.scan(keep=("pdf", "epub"))
        for name, title in ((book, "Book"), (diary, "Diary")):
            self.tablet.describe(name, title, "trash")
        self.scan()
        self.assertEqual(self.texts("harbour"), [])
        report = self.scan(keep=("pdf", "epub"))
        self.assertEqual((report.kept, self.texts("harbour"), self.texts("myself")), (1, ["beside the harbour"], []))
        self.tablet.page(book, page, MadePage().text("beside the harbour, once more"))
        self.scan(keep=("pdf", "epub"))
        self.assertEqual(self.texts("harbour"), ["beside the harbour, once more"])
        for path in self.tablet.root.glob(f"{book}*"):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        self.scan(keep=("pdf", "epub"), part=True)
        self.assertEqual(self.texts("harbour"), ["beside the harbour, once more"])

    def test_a_document_that_is_no_book_of_the_library_goes_with_the_tablet(self):
        book, _ = self.tablet.document("Book", MadePage().text("beside the harbour"), kind="pdf")
        guide, _ = self.tablet.document("Guide", MadePage().text("swipe to the next page"), kind="pdf")
        self.scan(keep=("pdf", "epub"), books={book})
        for name, title in ((book, "Book"), (guide, "Guide")):
            self.tablet.describe(name, title, "trash")
        report = self.scan(keep=("pdf", "epub"), books={book})
        self.assertEqual((report.kept, self.texts("harbour"), self.texts("swipe")), (1, ["beside the harbour"], []))
        self.tablet.describe(guide, "Guide")
        self.scan(keep=("pdf", "epub"), books={book})
        self.assertEqual(self.texts("swipe"), ["swipe to the next page"])

    def test_the_bin_is_not_read(self):
        name, _ = self.tablet.document("a", MadePage().text("typed"))
        held, _ = self.tablet.document("b", MadePage().text("in a folder"), parent=self.tablet.folder("Folder", "trash"))
        self.tablet.document("c", MadePage().text("never seen"), parent="trash")
        self.scan()
        self.assertEqual((self.texts("typed"), self.texts("folder"), self.texts("never")), (["typed"], [], []))
        self.assertNotIn(held, [one["document_id"] for one in self.index.documents(owner=OWNER)])
        self.tablet.describe(name, "a", "trash")
        self.scan()
        self.assertEqual((self.texts("typed"), self.index.documents(owner=OWNER)[0]["state"]), ([], "trashed"))
        self.tablet.describe(name, "a")
        self.scan()
        self.assertEqual(self.texts("typed"), ["typed"])

    def test_an_older_snapshot_does_not_replace_newer_notes(self):
        name, pages = self.tablet.document("Old title", MadePage().text("old words"))
        shutil.copytree(self.tablet.root, self.home / "earlier")
        self.tablet.page(name, pages[0], MadePage().text("new words"))
        self.tablet.describe(name, "New title")
        self.tablet.document("b", MadePage().text("made later"))
        self.scan()
        report = scan(self.index, self.home / "earlier", OWNER, reader="builtin")
        self.assertEqual((report.older, report.missing), (1, 0))
        self.assertEqual([(hit.title, hit.text) for hit in self.index.search("words", viewer=OWNER).hits], [("New title", "new words")])
        self.assertEqual((self.texts("later"), self.count("revisions")), (["made later"], 3))
        scan(self.index, self.home / "earlier", OWNER, reader="builtin", full=True)
        self.assertEqual(self.texts("words"), ["old words"])

    def test_a_page_that_leaves_the_list_leaves_the_search(self):
        name, pages = self.tablet.document("a", MadePage().text("first"), MadePage().text("second"))
        self.scan()
        self.tablet.order(name, pages, gone=(pages[0],))
        self.tablet.describe(name, "a")
        report = self.scan()
        hit = self.index.search("second", viewer=OWNER).hits[0]
        self.assertEqual((self.texts("first"), hit.number, report.unlisted, self.count("pages")), ([], 1, 0, 2))
        self.tablet.page(name, new_name(), MadePage().text("no list names this page"))
        self.assertEqual((self.scan().unlisted, self.texts("names")), (1, []))

    def test_a_deleted_page_leaves_the_search_in_a_part_scan(self):
        for listing in ("cPages", "pages"):
            with self.subTest(listing):
                name, pages = self.tablet.document(listing, MadePage().text(f"{listing}first"), MadePage().text(f"{listing}second"), listing=listing)
                self.scan()
                self.tablet.order(name, pages[1:], listing=listing)
                self.tablet.describe(name, listing)
                self.assertEqual(self.scan(part=True).problems, [])
                self.assertEqual((self.texts(f"{listing}first"), self.texts(f"{listing}second")), ([], [f"{listing}second"]))

    def test_a_listed_page_without_its_file_stays_and_is_reported(self):
        name, pages = self.tablet.document("a", MadePage().text("first"), MadePage().text("second"), None)
        self.assertEqual(self.scan().problems, [])
        held = self.tablet.root / name / f"{pages[0]}.rm"
        data = held.read_bytes()
        held.unlink()
        self.tablet.describe(name, "a")
        for part in (True, False):
            with self.subTest(part=part):
                self.assertEqual([(one.document_id, one.page_id) for one in self.scan(part=part).problems], [(name, pages[0])])
                self.assertEqual((self.texts("first"), self.texts("second")), (["first"], ["second"]))
        held.write_bytes(data)
        self.assertEqual((self.scan().problems, self.texts("first")), ([], ["first"]))

    def test_all_kinds_of_page_lists_are_read(self):
        for listing in ("cPages", "pages", "both"):
            with self.subTest(listing):
                name, pages = self.tablet.document(listing, MadePage().text(f"{listing}first"), MadePage().text(f"{listing}second"), listing=listing)
                self.scan()
                self.assertEqual([(page["page_id"], page["number"]) for page in self.index.pages(name, owner=OWNER)], [(pages[0], 1), (pages[1], 2)])

    def test_a_page_that_only_the_old_list_names_is_kept(self):
        name, pages = self.tablet.document("a", MadePage().text("first"), MadePage().text("second"), MadePage().text("third"), listing="both")
        content = json.loads((self.tablet.root / f"{name}.content").read_text(encoding="utf-8"))
        content["cPages"]["pages"] = [{**content["cPages"]["pages"][1], "deleted": {"timestamp": "1:9", "value": 1}}, content["cPages"]["pages"][2]]
        self.tablet.say(name, "content", content)
        self.scan()
        self.assertEqual([page["page_id"] for page in self.index.pages(name, owner=OWNER)], [pages[2], pages[0]])

    def test_the_order_of_the_pages_comes_from_their_places(self):
        name, pages = self.tablet.document("a", MadePage().text("first"), MadePage().text("second"))
        content = json.loads((self.tablet.root / f"{name}.content").read_text(encoding="utf-8"))
        content["cPages"]["pages"].reverse()
        self.tablet.say(name, "content", content)
        self.scan()
        self.assertEqual([page["page_id"] for page in self.index.pages(name, owner=OWNER)], pages)

    def test_a_document_without_any_page_list_uses_its_files(self):
        for lists in ({}, {"pages": [], "cPages": {}}, {"pages": None, "cPages": {"other": 1}}, {"cPages": {"pages": {"new": "shape"}}}):
            with self.subTest(lists):
                name = new_name()
                self.tablet.describe(name, "very old")
                self.tablet.say(name, "content", {"fileType": "", **lists})
                for page in ("0", "2", "10"):
                    self.tablet.page(name, page, old_page(writing("中")))
                self.assertEqual(self.scan().unlisted, 0)
                self.assertEqual([page["page_id"] for page in self.index.pages(name, owner=OWNER)], ["0", "2", "10"])

    def test_the_page_of_the_pdf_is_known(self):
        for listing in ("cPages", "pages"):
            name, _ = self.tablet.document("paper", None, MadePage().highlight(f"marked {listing}", 3), kind="pdf", listing=listing)
            self.scan()
            hit = self.index.search(listing, viewer=OWNER).hits[0]
            self.assertEqual((hit.number, hit.source_page, hit.kind, hit.colour, hit.document_id), (2, 2, "highlight", "yellow", name))
            self.assertEqual(hit.boxes, ((-500.0, 300.0, 400.0, 50.0),))

    def test_a_page_that_cannot_be_read_waits_and_the_old_text_stays(self):
        name, pages = self.tablet.document("a", MadePage().text("typed"), header(4) + b"rest")
        report = self.scan()
        self.assertEqual([tuple(one) for one in report.problems], [(name, pages[1], "version 4 is not supported")])
        self.tablet.page(name, pages[0], MadePage().text("typed").data()[:-9])
        self.tablet.describe(name, "a")
        self.assertEqual(len(self.scan().problems), 2)
        self.assertEqual(self.texts("typed"), ["typed"])
        self.assertEqual([(page["state"], page["is_newest"]) for page in self.index.pages(name, owner=OWNER)], [("pending", False), ("pending", False)])
        self.assertEqual(sum(one["pages"] for one in self.index.summary(owner=OWNER)["not_fully_read"]), 2)
        self.tablet.page(name, pages[0], MadePage().text("typed again"))
        self.scan()
        self.assertEqual(self.texts("typed"), ["typed again"])

    def test_damaged_lists_are_reported_and_the_other_documents_are_read(self):
        self.tablet.document("good", MadePage().text("typed"))
        names = []
        for ending, said in (("content", "{"), ("content", "[]"), ("metadata", "{")):
            name, _ = self.tablet.document("bad", MadePage().text("never"))
            (self.tablet.root / f"{name}.{ending}").write_text(said, encoding="utf-8")
            names.append(name)
        name, _ = self.tablet.document("bad", MadePage().text("never"))
        content = json.loads((self.tablet.root / f"{name}.content").read_text(encoding="utf-8"))
        content["cPages"]["pages"][0]["id"] = "../../other"
        self.tablet.say(name, "content", content)
        report = self.scan()
        self.assertEqual({one.document_id for one in report.problems}, {*names, name})
        self.assertEqual((report.missing, self.texts("typed"), self.texts("never")), (0, ["typed"], []))

    def test_reports_hold_no_titles_and_no_text(self):
        self.tablet.document("Secret title", MadePage().text("secret words").raw(0x55), b"secret bytes")
        self.assertNotIn("ecret", repr(self.scan()))

    def test_folders_and_titles_are_kept(self):
        inner = self.tablet.folder("内层", self.tablet.folder("Outer"))
        self.tablet.document("  两行\n标题 ", MadePage().text("typed"), parent=inner)
        self.scan()
        held = self.index.documents(owner=OWNER)[0]
        self.assertEqual((held["title"], held["folder"], held["pages"]), ("两行 标题", ["Outer", "内层"], 1))


class Places(NotesCase):
    def test_the_index_stays_out_of_git_and_out_of_the_snapshot(self):
        (self.home / "code" / ".git").mkdir(parents=True)
        with self.assertRaises(WrongPlace):
            NoteIndex(self.home / "code" / "deep" / "notes.sqlite3", write=True)
        self.assertFalse((self.home / "code" / "deep").exists())
        self.tablet.document("a", MadePage())
        with NoteIndex(self.tablet.root / "notes.sqlite3", write=True) as inside, self.assertRaises(WrongPlace):
            scan(inside, self.tablet.root, OWNER)

    def test_another_database_is_left_alone(self):
        path = self.home / "library.sqlite3"
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE items(title TEXT)")
        conn.commit()
        conn.close()
        before = path.read_bytes()
        for write in (True, False):
            with self.assertRaises(ValueError):
                NoteIndex(path, write=write)
        self.assertEqual(path.read_bytes(), before)
        (self.home / "text.sqlite3").write_text("not a database at all " * 40, encoding="utf-8")
        with self.assertRaises(ValueError):
            NoteIndex(self.home / "text.sqlite3", write=True)

    def test_reading_never_makes_a_file(self):
        with self.assertRaises(FileNotFoundError):
            NoteIndex(self.home / "none" / "notes.sqlite3")
        self.assertFalse((self.home / "none").exists())

    @unittest.skipUnless(sys.platform == "win32", "network names are a Windows matter")
    def test_a_network_folder_is_refused(self):
        with self.assertRaises(WrongPlace):
            NoteIndex("//server/share/notes.sqlite3", write=True)


if __name__ == "__main__":
    unittest.main()
