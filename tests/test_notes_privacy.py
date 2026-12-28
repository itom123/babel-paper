from __future__ import annotations

import inspect
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notes_made_up import OWNER, READER, STRANGER, MadePage, NotesCase, Tablet  # noqa: E402

from notes import NotAllowed, NoteIndex, NotFound, Reading, scan  # noqa: E402

NO_ONE = (None, "", " ", 1, True, b"1", "public", "Public", "*", "guest", "everyone", "anonymous", "None", "null", " 1", "1 ", "a\nb", "x" * 201)


class Private(NotesCase):
    def setUp(self) -> None:
        super().setUp()
        self.name, self.pages = self.tablet.document("Private title", MadePage().text("typed secret").highlight("marked secret", 4).write("中"), parent=self.tablet.folder("Private folder"))
        self.scan()
        self.first = self.index.search("typed", viewer=OWNER).hits[0]

    def change(self, *texts: str) -> None:
        self.tablet.page(self.name, self.pages[0], MadePage().text(*texts))
        self.tablet.describe(self.name, "Changed title")
        self.scan()

    def test_only_the_owner_sees_new_notes(self):
        self.assertEqual(self.index.search("secret", viewer=OWNER).total, 2)
        for viewer in (READER, STRANGER, "0", "11", "owner"):
            self.assertEqual(self.index.search("secret", viewer=viewer), (0, ()))
            self.assertEqual((self.index.page(self.first.revision_id, viewer=viewer), self.index.note(self.first.note_id, viewer=viewer)), ([], None))
            self.assertEqual((self.index.documents(owner=viewer), self.index.pages(self.name, owner=viewer), self.index.waiting_ink(owner=viewer)), ([], [], []))
            self.assertEqual((self.index.shares(owner=viewer), self.index.summary(owner=viewer)["documents"]), ([], {}))

    def test_a_viewer_is_always_needed(self):
        for one in ("search", "page", "note"):
            self.assertIs(inspect.signature(getattr(NoteIndex, one)).parameters["viewer"].default, inspect.Parameter.empty)
        with self.assertRaises(TypeError):
            self.index.search("secret")
        for viewer in NO_ONE:
            with self.subTest(viewer):
                for ask in (
                    lambda: self.index.search("secret", viewer=viewer), lambda: self.index.page(self.first.revision_id, viewer=viewer),
                    lambda: self.index.note(self.first.note_id, viewer=viewer), lambda: self.index.documents(owner=viewer), lambda: self.index.pages(self.name, owner=viewer),
                    lambda: self.index.waiting_ink(owner=viewer), lambda: self.index.shares(owner=viewer), lambda: self.index.summary(owner=viewer),
                    lambda: self.index.share(OWNER, self.first.revision_id, viewer), lambda: self.index.share(viewer, self.first.revision_id, READER),
                    lambda: scan(self.index, self.tablet.root, viewer),
                ):
                    with self.assertRaises(NotAllowed):
                        ask()

    def test_only_the_owner_can_share(self):
        for owner in (READER, STRANGER):
            with self.assertRaises(NotFound):
                self.index.share(owner, self.first.revision_id, "4")
        with self.assertRaises(NotFound):
            self.index.share(OWNER, "no such revision", READER)
        with self.assertRaises(ValueError):
            self.index.share(OWNER, self.first.revision_id, OWNER)
        self.assertEqual(self.index.search("secret", viewer=READER).total, 0)

    def test_a_share_is_for_one_reader_and_one_revision(self):
        self.assertEqual(self.index.share(OWNER, self.first.revision_id, READER), 2)
        self.assertEqual((self.index.search("secret", viewer=READER).total, self.index.search("secret", viewer=STRANGER).total), (2, 0))
        self.change("typed secret", "added secret")
        self.assertEqual(sorted(self.texts("secret", READER)), ["marked secret", "typed secret"])
        self.assertEqual(self.texts("added", READER), [])
        self.assertEqual({hit.title for hit in self.index.search("secret", viewer=READER).hits}, {"Private title"})
        newest = self.index.search("added", viewer=OWNER).hits[0].revision_id
        self.assertEqual(self.index.page(newest, viewer=READER), [])
        self.assertEqual([(one.is_newest, one.reader, one.notes) for one in self.index.shares(owner=OWNER)], [(False, READER, 2)])

    def test_sharing_a_newer_revision_replaces_the_older_one(self):
        self.index.share(OWNER, self.first.revision_id, READER)
        self.change("typed again")
        self.index.share(OWNER, self.index.search("typed", viewer=OWNER).hits[0].revision_id, READER)
        self.assertEqual((self.texts("typed", READER), self.texts("marked", READER)), (["typed again"], []))
        self.assertEqual(len(self.index.shares(owner=OWNER)), 1)

    def test_a_reader_learns_nothing_more_than_the_shared_text(self):
        self.index.share(OWNER, self.first.revision_id, READER)
        hit = self.index.search("typed", viewer=READER).hits[0]
        self.assertFalse(hit.is_owner)
        self.assertNotIn("Private folder", repr(hit))
        self.assertEqual((self.index.documents(owner=READER), self.index.pages(self.name, owner=READER)), ([], []))
        digest = self.index.waiting_ink(owner=OWNER)[0].digest
        self.assertIsNone(self.index.ink(digest, owner=READER))
        self.assertEqual(self.index.readings(digest, owner=READER), [])
        for act in (lambda: self.index.add_reading(READER, digest, Reading("x", "a", "1")), lambda: self.index.correct_ink(READER, digest, "x"), lambda: self.index.ink_failed(READER, digest)):
            with self.assertRaises(NotFound):
                act()

    def test_text_that_comes_after_the_share_stays_private(self):
        self.index.share(OWNER, self.first.revision_id, READER)
        digest = self.index.waiting_ink(owner=OWNER)[0].digest
        self.index.add_reading(OWNER, digest, Reading("handwritten secret", "made-up", "1"))
        self.assertEqual((self.texts("handwritten"), self.texts("handwritten", READER)), (["handwritten secret"], []))
        self.assertEqual(self.index.share(OWNER, self.first.revision_id, READER), 3)
        self.assertEqual(self.texts("handwritten", READER), ["handwritten secret"])
        self.index.correct_ink(OWNER, digest, "corrected secret")
        self.assertEqual((self.texts("corrected", READER), self.texts("handwritten", READER)), ([], ["handwritten secret"]))

    def test_a_share_can_be_withdrawn(self):
        self.index.share(OWNER, self.first.revision_id, READER)
        with self.assertRaises(NotFound):
            self.index.withdraw(READER, self.first.revision_id, READER)
        self.assertTrue(self.index.withdraw(OWNER, self.first.revision_id, READER))
        self.assertFalse(self.index.withdraw(OWNER, self.first.revision_id, READER))
        self.assertEqual((self.index.search("secret", viewer=READER).total, self.index.shares(owner=OWNER)), (0, []))
        self.assertEqual(self.index.conn.execute("SELECT count(*) FROM shares WHERE withdrawn_at IS NOT NULL").fetchone()[0], 1)

    def test_a_share_ends_when_the_note_leaves_the_tablet(self):
        self.index.share(OWNER, self.first.revision_id, READER)
        self.tablet.describe(self.name, "Private title", "trash")
        self.scan()
        self.assertEqual((self.index.search("secret", viewer=READER).total, self.index.page(self.first.revision_id, viewer=READER)), (0, []))
        self.assertEqual(len(self.index.page(self.first.revision_id, viewer=OWNER)), 2)
        with self.assertRaises(NotFound):
            self.index.share(OWNER, self.first.revision_id, STRANGER)

    def test_a_document_stays_with_its_first_owner(self):
        report = self.scan(READER)
        self.assertEqual([one.reason for one in report.problems], ["the document belongs to another account"])
        self.assertEqual((self.index.search("secret", viewer=READER).total, report.pages, report.missing), (0, 0, 0))
        self.assertEqual(self.index.search("secret", viewer=OWNER).total, 2)

    def test_two_owners_in_one_index_do_not_meet(self):
        other = Tablet(self.home / "other")
        other.document("Theirs", MadePage().text("their secret").write("中"))
        scan(self.index, other.root, READER, reader="builtin")
        self.assertEqual((self.texts("their", OWNER), self.texts("their", READER), self.texts("typed", READER)), ([], ["their secret"], []))
        ours, theirs = self.index.waiting_ink(owner=OWNER)[0], self.index.waiting_ink(owner=READER)[0]
        self.assertEqual(ours.digest, theirs.digest)
        self.index.add_reading(OWNER, ours.digest, Reading("our reading", "made-up", "1"))
        self.assertEqual((self.texts("reading", OWNER), self.texts("reading", READER), len(self.index.waiting_ink(owner=READER))), (["our reading"], [], 1))

    def test_an_index_that_is_open_for_reading_cannot_change(self):
        with NoteIndex(self.path) as index:
            self.assertEqual(index.search("secret", viewer=OWNER).total, 2)
            for act in (lambda: index.share(OWNER, self.first.revision_id, READER), lambda: scan(index, self.tablet.root, OWNER), lambda: index.correct_ink(OWNER, "x", "y")):
                with self.assertRaises(NotAllowed):
                    act()
            with self.assertRaises(sqlite3.OperationalError):
                index.conn.execute("UPDATE documents SET owner='2'")


if __name__ == "__main__":
    unittest.main()
