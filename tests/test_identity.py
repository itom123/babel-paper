from __future__ import annotations

import contextlib
import os
import sqlite3
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_identity_made_up import DAY, LONG_AGO, IdentityCase, Library, digest, epub, pdf, seen  # noqa: E402

from bridge import identity  # noqa: E402
from bridge.identity import Ledger, Owner, Refused, ask_library, bootstrap_owner  # noqa: E402


class Kinds(IdentityCase):
    def test_a_pdf_matches_the_book_of_the_owner_with_the_same_bytes(self):
        name, item = self.pdf("one"), self.library.book(pdf("one"))
        found = self.one(name)
        self.assertEqual(found, (name, "pdf", "identical", digest(pdf("one")), len(pdf("one")), (item,), ""))

    def test_the_same_title_with_other_bytes_is_not_a_match(self):
        name = self.pdf("one")
        self.library.book(pdf("two"))
        self.assertEqual(self.said(name), ("absent", ()))

    def test_an_epub_matches_by_its_own_bytes(self):
        name, item = self.epub("one"), self.library.book(epub("one"), extension="epub")
        self.assertEqual((self.one(name).kind, *self.said(name)), ("epub", "identical", (item,)))

    def test_the_pdf_that_the_tablet_makes_from_an_epub_is_never_opened_or_matched(self):
        name = self.epub("one", generated=pdf("made by the tablet"))
        self.library.book(pdf("made by the tablet"))
        opened, read = [], identity._read
        with mock.patch.object(identity, "_read", side_effect=lambda path, *more: opened.append(path.name) or read(path, *more)):
            found = self.audit()
        self.assertEqual((opened, found.counts["generated_pdfs_ignored"]), ([f"{name}.epub"], 1))
        self.assertEqual((self.one(name, found).verdict, self.one(name, found).sha256), ("absent", digest(epub("one"))))
        self.assertEqual(self.rows("SELECT count(*) FROM originals WHERE sha256=?", digest(pdf("made by the tablet"))), [(0,)])

    def test_a_generated_pdf_does_not_stand_in_for_a_lost_epub(self):
        name = self.epub("one", generated=pdf("made by the tablet"))
        self.library.book(pdf("made by the tablet"))
        (self.tablet.root / f"{name}.epub").unlink()
        self.assertEqual(self.reason(name), ("unsettled", "missing"))

    def test_a_notebook_has_no_original(self):
        name, _ = self.tablet.document("notes")
        self.assertEqual((self.one(name).kind, *self.said(name)), ("notebook", "no_original", ()))

    def test_an_unclear_document_is_never_read(self):
        stray, _ = self.tablet.document("a notebook with a PDF")
        self.file(stray, "pdf", pdf("one"))
        both = self.pdf("one")
        self.file(both, "epub", epub("one"))
        strange, _ = self.tablet.document("another type", kind="docx")
        self.file(strange, "pdf", pdf("one"))
        silent = self.pdf("one")
        (self.tablet.root / f"{silent}.content").unlink()
        self.library.book(pdf("one"))
        with mock.patch.object(identity, "_read", side_effect=AssertionError("an unclear file was opened")):
            found = self.audit()
        self.assertEqual({(one.kind, one.verdict, one.reason) for one in found.identities}, {("unclear", "unsettled", "unclear")})
        self.assertEqual(found.counts["kinds"], {"pdf": 0, "epub": 0, "notebook": 0, "unclear": 4})

    def test_a_link_in_place_of_an_original_is_not_followed(self):
        name, target = self.pdf("one"), self.home / "elsewhere.pdf"
        target.write_bytes(pdf("one"))
        path = self.tablet.root / f"{name}.pdf"
        path.unlink()
        try:
            path.symlink_to(target)
        except OSError:
            self.skipTest("this account cannot make links")
        self.assertEqual(self.reason(name), ("unsettled", "missing"))

    def test_the_trash_is_counted_and_not_read(self):
        self.pdf("one", parent="trash")
        self.pdf("two", parent=self.tablet.folder("Folder", "trash"))
        kept = self.pdf("three")
        found = self.audit()
        self.assertEqual([one.document_id for one in found.identities], [kept])
        self.assertEqual((found.counts["documents"], found.counts["trashed"], found.counts["originals_read"]), (1, 2, 1))


class Matches(IdentityCase):
    def test_two_documents_with_the_same_bytes_stay_two_documents(self):
        names, item = {self.pdf("one"), self.pdf("one")}, self.library.book(pdf("one"))
        found = self.audit()
        self.assertEqual({one.document_id for one in found.identities}, names)
        self.assertEqual({(one.verdict, one.item_ids) for one in found.identities}, {("identical", (item,))})
        self.assertEqual(found.counts["documents_with_shared_bytes"], 2)

    def test_the_same_new_bytes_are_transferred_once(self):
        names, other = {self.pdf("one"), self.pdf("one")}, self.pdf("two")
        found = self.audit()
        transfers = found.transfers()
        self.assertEqual({sha256: set(documents) for sha256, documents in transfers.items()}, {digest(pdf("one")): names, digest(pdf("two")): {other}})
        self.assertEqual((found.counts["verdicts"]["absent"], found.counts["files_to_transfer"]), (3, 2))

    def test_two_books_with_the_same_bytes_stay_two_books(self):
        name, items = self.pdf("one"), sorted(self.library.book(pdf("one")) for _ in range(2))
        self.assertEqual(self.said(name), ("identical", tuple(items)))

    def test_a_book_of_another_member_is_no_match(self):
        name, stranger = self.pdf("one"), self.library.member("reader_two", role="admin")
        self.library.book(pdf("one"), owner=stranger)
        self.library.book(pdf("one"), owner=stranger, visibility="public")
        self.assertEqual(self.said(name), ("absent", ()))

    def test_a_book_in_the_trash_is_not_sent_again(self):
        name, item = self.pdf("one"), self.library.book(pdf("one"))
        self.library.trash(item)
        self.assertEqual(self.said(name), ("handled", ()))

    def test_a_file_that_the_library_changed_is_not_sent_again(self):
        name, item = self.pdf("one"), self.library.book(pdf("one"))
        self.library.exchange(item, pdf("one with a text layer"))
        self.assertEqual(self.said(name), ("edition", (item,)))
        self.library.exchange(item, pdf("one with a text layer and cut pages"))
        self.assertEqual(self.said(name), ("edition", (item,)))
        self.library.trash(item)
        self.assertEqual(self.said(name), ("handled", ()))

    def test_the_older_record_of_cut_pages_counts_too(self):
        name, item = self.pdf("one"), self.library.book(pdf("one cut"))
        self.library.cut(pdf("one"), pdf("one cut"))
        self.assertEqual(self.said(name), ("edition", (item,)))

    def test_a_line_of_editions_never_leads_to_another_member(self):
        name, stranger = self.pdf("one"), self.library.member("reader_two")
        item = self.library.book(pdf("one"), owner=stranger)
        self.library.exchange(item, pdf("two"))
        self.assertEqual(self.said(name), ("absent", ()))

    def test_a_ring_of_editions_comes_to_an_end(self):
        name = self.pdf("one")
        for before, after in (("one", "two"), ("two", "one")):
            self.library.put("file_editions", sha256=digest(pdf(before)), next=digest(pdf(after)))
        self.library.cut(pdf("two"), pdf("one"))
        self.assertEqual(self.said(name), ("absent", ()))

    def test_other_bytes_for_a_document_of_the_intake_are_divergent(self):
        for status in ("taken", "double"):
            with self.subTest(status):
                name, item = self.pdf(f"tablet {status}"), self.library.book(pdf(f"library {status}"))
                self.library.intake(name, status, item)
                self.assertEqual(self.said(name), ("divergent", (item,)))

    def test_a_book_that_names_its_document_is_a_tie_and_not_a_match(self):
        name = self.pdf("tablet")
        item = self.library.book(pdf("library"), extra=self.tie(name))
        self.library.book(pdf("other"), owner=self.library.member("reader_two"), extra=self.tie(name))
        self.library.intake(name, "known")
        self.assertEqual(self.said(name), ("divergent", (item,)))

    def test_a_document_that_the_intake_knows_is_not_new(self):
        names = {}
        for status in ("known", "waiting", "scan", "added", "taken", "double", "left_out", "gone"):
            names[self.pdf(status)] = names[twin := self.pdf(status)] = status
            self.library.intake(twin, status)
        found = self.audit()
        for one in found.identities:
            with self.subTest(names[one.document_id]):
                self.assertEqual((one.verdict, one.item_ids), ("handled", ()))
        self.assertEqual((len(found.identities), found.transfers()), (16, {}))

    def test_the_library_is_asked_again_after_a_transfer(self):
        name = self.pdf("one")
        self.assertEqual(self.said(name), ("absent", ()))
        self.assertEqual(self.said(name), ("absent", ()))
        item = self.library.book(pdf("one"))
        found = self.audit()
        self.assertEqual((self.one(name, found).item_ids, found.transfers(), found.counts["originals_read"]), ((item,), {}, 0))


class Changes(IdentityCase):
    def during_the_read(self, act):
        read = identity._read

        def reads(path, *more):
            found = read(path, *more)
            act(path)
            return found

        return mock.patch.object(identity, "_read", side_effect=reads)

    def test_a_second_audit_reads_no_original_and_writes_nothing(self):
        self.pdf("one")
        self.epub("two")
        first, before = self.audit(), seen(self.path.parent)
        with mock.patch.object(identity, "_read", side_effect=AssertionError("an original was read again")):
            second = self.audit()
        self.assertEqual((second.identities, seen(self.path.parent)), (first.identities, before))
        self.assertEqual((first.counts["originals_read"], second.counts["originals_read"], second.counts["originals_reused"]), (2, 0, 2))

    def test_only_a_changed_time_is_read_again_and_both_states_are_kept(self):
        name = self.pdf("one")
        self.pdf("two")
        self.audit()
        path = self.tablet.root / f"{name}.pdf"
        os.utime(path, ns=(LONG_AGO + 100, LONG_AGO + 100))
        found = self.audit()
        self.assertEqual((found.counts["originals_read"], found.counts["originals_reused"], self.one(name, found).verdict), (1, 1, "absent"))
        os.utime(path, ns=(LONG_AGO, LONG_AGO))
        self.assertEqual(self.audit().counts["originals_read"], 0)

    def test_a_copy_of_the_snapshot_needs_no_new_read(self):
        name = self.pdf("one")
        self.audit()
        copy = self.home / "copy"
        copy.mkdir()
        for path in self.tablet.root.iterdir():
            (copy / path.name).write_bytes(path.read_bytes())
            os.utime(copy / path.name, ns=(path.stat().st_mtime_ns,) * 2)
        found = identity.audit(copy, self.library.database, self.path)
        self.assertEqual((found.counts["originals_read"], self.one(name, found).sha256), (0, digest(pdf("one"))))

    def test_a_file_that_grows_during_the_read_is_not_recorded(self):
        name, check = self.pdf("one"), identity._is_whole

        def grows(stream, *more):
            with open(self.tablet.root / f"{name}.pdf", "ab") as writer:
                writer.write(b"more")
            return check(stream, *more)

        with mock.patch.object(identity, "_is_whole", side_effect=grows):
            self.assertEqual(self.reason(name), ("unsettled", "changed"))
        self.assertEqual(self.rows("SELECT * FROM originals UNION ALL SELECT *, 0, 0, 0 FROM latest"), [])
        self.file(name, "pdf", pdf("one"), LONG_AGO + 100)
        self.assertEqual(self.said(name), ("absent", ()))

    def test_a_read_refuses_another_state_than_the_one_that_was_asked_for(self):
        path, size = self.tablet.root / f"{self.pdf('one')}.pdf", len(pdf("one"))
        self.assertEqual(identity._read(path, "pdf", size, LONG_AGO), (digest(pdf("one")), True))
        for other in ((size + 1, LONG_AGO), (size, LONG_AGO + 100)):
            with self.subTest(other), self.assertRaises(identity.Changed):
                identity._read(path, "pdf", *other)

    def test_a_file_that_is_exchanged_during_the_read_is_not_recorded(self):
        name = self.pdf("one")

        def exchange(path):
            other = path.with_name("other")
            other.write_bytes(pdf("two"))
            os.utime(other, ns=(LONG_AGO, LONG_AGO))
            os.replace(other, path)

        with self.during_the_read(exchange):
            self.assertEqual(self.reason(name), ("unsettled", "changed"))
        self.assertEqual(self.one(name).sha256, digest(pdf("two")))

    def test_a_type_that_changes_during_the_read_is_not_recorded(self):
        name = self.pdf("one")
        with self.during_the_read(lambda path: self.tablet.order(name, [], "epub")):
            self.assertEqual(self.reason(name), ("unsettled", "changed"))
        self.assertEqual(self.reason(name), ("unsettled", "missing"))

    def test_a_file_that_is_still_arriving_waits(self):
        name = self.pdf("one")
        path = self.file(name, "pdf", pdf("one"), time.time_ns())
        with mock.patch.object(identity, "_read", side_effect=AssertionError("a file was read too early")):
            self.assertEqual(self.reason(name), ("unsettled", "arriving"))
        os.utime(path, ns=(LONG_AGO, LONG_AGO))
        self.assertEqual(self.said(name), ("absent", ()))

    def test_an_interrupted_audit_continues_where_it_was(self):
        names, read, done = {self.pdf(str(number)) for number in range(5)}, identity._read, []

        def stops(path, *more):
            if len(done) == 2:
                raise KeyboardInterrupt
            done.append(path.stem)
            return read(path, *more)

        with mock.patch.object(identity, "_read", side_effect=stops), self.assertRaises(KeyboardInterrupt):
            self.audit()
        self.assertEqual({row[0] for row in self.rows("SELECT document FROM originals")}, set(done))
        found = self.audit()
        self.assertEqual((found.counts["originals_reused"], found.counts["originals_read"]), (2, 3))
        self.assertEqual({one.document_id for one in found.identities if one.verdict == "absent"}, names)

    def test_a_file_that_cannot_be_opened_is_tried_again(self):
        broken, good = self.pdf("one"), self.pdf("two")
        read = identity._read

        def fails(path, *more):
            if path.stem == broken:
                raise PermissionError(13, "in use", str(path))
            return read(path, *more)

        with mock.patch.object(identity, "_read", side_effect=fails):
            found = self.audit()
        self.assertEqual((self.one(broken, found).reason, self.one(good, found).verdict), ("unreadable", "absent"))
        self.assertEqual(self.audit().counts["originals_read"], 1)

    def test_an_unfinished_file_waits_until_it_is_complete(self):
        for kind, make, data in (("pdf", self.pdf, pdf("one")), ("epub", self.epub, epub("one"))):
            with self.subTest(kind):
                name = make("one")
                self.file(name, kind, data[:-8])
                self.assertEqual(self.reason(name), ("unsettled", "unfinished"))
                self.assertEqual(self.audit().counts["originals_read"], 0)
                self.file(name, kind, data, LONG_AGO + 100)
                self.assertEqual(self.said(name), ("absent", ()))

    def test_an_unfinished_file_that_the_library_has_is_still_identical(self):
        name = self.pdf("one")
        self.file(name, "pdf", b"%PDF-1.4 no end")
        item = self.library.book(b"%PDF-1.4 no end")
        self.assertEqual(self.said(name), ("identical", (item,)))

    def test_a_replaced_original_is_divergent(self):
        name = self.pdf("one")
        self.audit()
        self.file(name, "pdf", pdf("another"), LONG_AGO + 100)
        found = self.audit()
        self.assertEqual((self.one(name, found).verdict, self.one(name, found).sha256, found.transfers()), ("divergent", digest(pdf("another")), {}))

    def test_a_full_audit_finds_bytes_that_changed_without_a_new_time(self):
        name = self.pdf("one")
        self.audit()
        self.file(name, "pdf", pdf("two"))
        self.assertEqual(self.said(name), ("absent", ()))
        self.assertEqual(self.one(name, self.audit(full=True)).verdict, "divergent")
        found = self.audit()
        self.assertEqual((found.counts["originals_read"], self.one(name, found).verdict, self.one(name, found).sha256), (1, "divergent", digest(pdf("two"))))

    def test_a_file_of_many_blocks_has_the_right_digest(self):
        name = self.pdf("one " * 1000)
        with mock.patch.object(identity, "BLOCK_BYTES", 7):
            self.assertEqual(self.one(name).sha256, digest(pdf("one " * 1000)))


class Places(IdentityCase):
    def test_the_snapshot_and_a_closed_library_stay_as_they_are(self):
        self.pdf("one")
        self.epub("two")
        self.library.book(pdf("one"))
        before = seen(self.tablet.root), seen(self.library.folder)
        self.assertEqual(list(before[1]), ["user library.sqlite3"])
        self.audit()
        self.audit(full=True)
        self.assertEqual((seen(self.tablet.root), seen(self.library.folder)), before)

    def test_a_library_that_runs_is_read_with_its_latest_books(self):
        name = self.pdf("one")
        with contextlib.closing(sqlite3.connect(self.library.database)) as running:
            item = self.library.book(pdf("one"))
            running.execute("SELECT count(*) FROM items").fetchone()
            before = seen(self.library.folder)
            self.assertIn("user library.sqlite3-wal", before)
            self.assertEqual(self.said(name), ("identical", (item,)))
            after = seen(self.library.folder)
        for file in ("user library.sqlite3", "user library.sqlite3-wal"):
            self.assertEqual(after[file], before[file])
        self.assertEqual(after.keys(), before.keys())

    def test_a_library_that_changes_during_the_read_is_read_again(self):
        counts = []

        def work(conn):
            counts.append(conn.execute("SELECT count(id) FROM items").fetchone()[0])
            if len(counts) == 1:
                self.library.book(pdf("one"))
            return counts[-1]

        with mock.patch.object(identity, "FUNCTIONS", {*identity.FUNCTIONS, "count"}), mock.patch.object(identity, "PAUSE_SECONDS", 0):
            self.assertEqual((ask_library(self.library.database, work), counts), (1, [0, 1]))

    def test_a_write_log_without_its_index_is_refused_and_left_alone(self):
        self.pdf("one")
        Path(f"{self.library.database}-wal").write_bytes(b"left over")
        before = seen(self.library.folder)
        with mock.patch.object(identity, "PAUSE_SECONDS", 0), self.assertRaisesRegex(Refused, "not at rest"):
            self.audit()
        self.assertEqual((seen(self.library.folder), self.path.exists()), (before, False))

    def test_the_library_can_be_in_a_git_checkout_and_the_ledger_cannot(self):
        name = self.pdf("one")
        (self.library.folder / ".git").mkdir()
        self.assertEqual(self.said(name), ("absent", ()))
        (self.home / "checkout" / ".git").mkdir(parents=True)
        self.path = self.home / "checkout" / "deep" / "identity.sqlite3"
        with self.assertRaisesRegex(Refused, "Git"):
            self.audit()
        with self.assertRaisesRegex(Refused, "Git"):
            Ledger(self.path)
        self.assertFalse(self.path.parent.exists())

    def test_the_ledger_stays_out_of_the_snapshot_and_the_library_folder(self):
        self.pdf("one")
        for path in (self.tablet.root / "identity.sqlite3", self.library.folder / "identity.sqlite3", self.library.database):
            with self.subTest(path.name):
                self.path, before = path, (seen(self.tablet.root), seen(self.library.folder))
                with self.assertRaisesRegex(Refused, "outside"):
                    self.audit()
                self.assertEqual((seen(self.tablet.root), seen(self.library.folder)), before)

    def test_another_file_is_never_taken_as_a_ledger(self):
        self.pdf("one")
        self.path.parent.mkdir()
        self.audit()
        newer = self.path.read_bytes()
        newer = newer[:60] + (2).to_bytes(4) + newer[64:]
        for data in (b"my notes", self.library.database.read_bytes(), newer):
            with self.subTest(data[:15]):
                self.path.write_bytes(data)
                before = seen(self.path.parent)
                with self.assertRaisesRegex(Refused, "not a ledger"):
                    self.audit()
                self.assertEqual(seen(self.path.parent), before)

    def test_a_refused_audit_makes_no_ledger(self):
        with self.assertRaisesRegex(Refused, "no tablet documents"):
            self.audit()
        self.pdf("one")
        self.library.change("DELETE FROM audit_log")
        with self.assertRaisesRegex(Refused, "no active bootstrap owner"):
            self.audit()
        self.library.database.unlink()
        with self.assertRaisesRegex(Refused, "cannot be opened"):
            self.audit()
        self.library.database.write_bytes(b"this is not a database at all")
        with self.assertRaisesRegex(Refused, "cannot be read"):
            self.audit()
        self.assertFalse(self.path.parent.exists())

    def test_a_ledger_serves_the_owner_of_one_library(self):
        self.pdf("one")
        self.audit()
        before = seen(self.path.parent)
        self.library = Library(self.home / "second library", day=2)
        with self.assertRaisesRegex(Refused, "another library"):
            self.audit()
        self.assertEqual(seen(self.path.parent), before)


class Owners(IdentityCase):
    def owner(self) -> Owner | None:
        return ask_library(self.library.database, bootstrap_owner)

    def test_the_first_bootstrap_record_names_the_owner(self):
        second = self.library.member("reader_two", role="admin")
        self.library.record(second, 2)
        self.assertEqual((self.owner().account, second != self.library.owner), (self.library.owner, True))

    def test_the_owner_needs_an_active_admin_account_with_access(self):
        before = self.owner()
        for change, back in (("status='suspended'", "status='active'"), ("role='member'", "role='admin'"), ("account_scope='shared'", "account_scope='library'")):
            with self.subTest(change):
                self.library.change(f"UPDATE users SET {change}")
                self.assertIsNone(self.owner())
                self.library.change(f"UPDATE users SET {back}")
                self.assertEqual(self.owner(), before)
        self.library.change("UPDATE users SET account_scope='shared'")
        for status, is_open in (("pending", False), ("granted", True)):
            self.library.change("INSERT OR REPLACE INTO product_access(user_id,product,status) VALUES(?,'library',?)", self.library.owner, status)
            self.assertEqual(self.owner(), before if is_open else None)

    def test_a_later_account_with_the_same_number_is_not_the_owner(self):
        self.library.change("DELETE FROM users")
        self.assertIsNone(self.owner())
        self.assertEqual(self.library.member("reader_two", role="admin", created_at=DAY.format(5)), self.library.owner)
        self.assertIsNone(self.owner())

    def test_a_record_without_a_plain_number_names_nobody(self):
        for target in ("", "1 OR 1=1", "-1", "１", "9" * 30):
            with self.subTest(target):
                self.library.change("UPDATE audit_log SET target_id=?", target)
                self.assertIsNone(self.owner())

    def test_only_the_named_columns_can_be_read_and_nothing_can_be_written(self):
        for sql in ("SELECT email FROM users", "SELECT password_hash FROM users", "SELECT title FROM items", "SELECT original_filename FROM item_files",
                    "SELECT storage_key FROM item_files", "SELECT * FROM users", "SELECT name FROM sqlite_schema", "UPDATE users SET role='admin'",
                    "DELETE FROM items", "CREATE TABLE more(a)", "ATTACH 'more' AS more", "PRAGMA query_only=OFF", "SELECT load_extension('more')"):
            with self.subTest(sql), self.assertRaisesRegex(Refused, "cannot be read"):
                ask_library(self.library.database, lambda conn, sql=sql: conn.execute(sql).fetchall())


if __name__ == "__main__":
    unittest.main()
