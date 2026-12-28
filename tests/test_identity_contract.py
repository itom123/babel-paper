from __future__ import annotations

import contextlib
import json
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_identity_made_up import LONG_AGO, SECRETS, IdentityCase, Library, digest, epub, pdf  # noqa: E402

from bridge import identity  # noqa: E402
from bridge.identity import Ledger, Refused, exact_pdf_link  # noqa: E402

LINKS = "SELECT sha256 FROM pdfs WHERE document=? AND owner=?"
REUSE = "SELECT sha256 FROM known_files WHERE document=? AND kind=? AND size=? AND changed_ns=?"


def numbers(said: object) -> list[object]:
    return [one for value in said.values() for one in numbers(value)] if isinstance(said, dict) else [said]


class ReadBySql(IdentityCase):
    def links(self, name: str) -> list[tuple]:
        return self.rows(LINKS, name, str(self.library.owner))

    def test_a_reader_can_recognise_the_ledger(self):
        self.pdf("one")
        self.audit()
        self.assertEqual((self.rows("PRAGMA application_id"), self.rows("PRAGMA user_version")), ([(1112557873,)], [(1,)]))
        self.assertEqual(self.rows("PRAGMA journal_mode"), [("delete",)])
        self.assertEqual([path.name for path in self.path.parent.iterdir()], ["identity.sqlite3"])

    def test_the_columns_of_the_views_are_fixed(self):
        self.pdf("one")
        self.audit()
        columns = {view: [row[1] for row in self.rows(f"PRAGMA table_info({view})")] for view in ("pdfs", "known_files")}
        self.assertEqual(columns, {
            "pdfs": ["document", "owner", "sha256", "size", "checked_at"],
            "known_files": ["document", "kind", "size", "changed_ns", "sha256", "is_whole", "checked_at"],
        })

    def test_the_documentation_shows_the_real_statements(self):
        said = (ROOT / "docs" / "IDENTITY.md").read_text(encoding="utf-8")
        for one in identity.SCHEMA[:5]:
            with self.subTest(one[:30]):
                self.assertIn(f"{one};", said)
        for one in (LINKS, REUSE, str(identity.APPLICATION)):
            self.assertIn(one, said)

    def test_only_a_complete_pdf_of_the_owner_has_a_row(self):
        name, book, broken = self.pdf("one"), self.epub("two"), self.pdf("three")
        notes, _ = self.tablet.document("notes")
        self.file(broken, "pdf", b"%PDF-1.4 no end")
        self.audit()
        self.assertEqual([self.links(one) for one in (name, book, broken, notes)], [[(digest(pdf("one")),)], [], [], []])
        self.assertEqual(self.rows(LINKS, name, "999"), [])
        self.assertEqual(self.rows("SELECT owner, size FROM pdfs"), [(str(self.library.owner), len(pdf("one")))])
        self.file(broken, "pdf", pdf("three"), LONG_AGO + 100)
        self.audit()
        self.assertEqual(self.links(broken), [(digest(pdf("three")),)])

    def test_a_row_goes_when_the_document_goes_and_returns_with_it(self):
        name, _ = self.pdf("one"), self.pdf("two")
        path = self.tablet.root / f"{name}.pdf"
        self.audit()
        there = self.rows("SELECT * FROM pdfs WHERE document=?", name)
        path.unlink()
        self.audit()
        self.assertEqual(self.links(name), [])
        self.file(name, "pdf", pdf("one"))
        self.tablet.describe(name, "in the trash", "trash")
        self.audit()
        self.assertEqual(self.links(name), [])
        self.tablet.describe(name, "back again")
        self.assertEqual(self.audit().counts["originals_read"], 0)
        self.assertEqual(self.rows("SELECT * FROM pdfs WHERE document=?", name), there)

    def test_a_replaced_pdf_never_has_a_row_again(self):
        name = self.pdf("one")
        self.audit()
        self.file(name, "pdf", pdf("two"), LONG_AGO + 100)
        self.audit()
        self.assertEqual(self.links(name), [])
        self.file(name, "pdf", pdf("one"))
        self.audit()
        self.assertEqual(self.links(name), [])

    def test_recovery_finds_pdf_and_epub_originals(self):
        name, book = self.pdf("one"), self.epub("two")
        self.audit()
        for document, kind, data in ((name, "pdf", pdf("one")), (book, "epub", epub("two"))):
            self.assertEqual(self.rows(REUSE, document, kind, len(data), LONG_AGO), [(digest(data),)])
            self.assertEqual(self.rows(REUSE, document, kind, len(data), LONG_AGO + 100), [])
        generated = (self.tablet.root / f"{book}.pdf").stat()
        self.assertEqual(self.rows(REUSE, book, "pdf", generated.st_size, generated.st_mtime_ns), [])

    def test_a_state_with_two_digests_is_not_trusted(self):
        name = self.pdf("one")
        self.audit()
        self.file(name, "pdf", pdf("two"))
        self.audit(full=True)
        self.assertEqual((self.links(name), self.rows(REUSE, name, "pdf", len(pdf("one")), LONG_AGO)), ([], []))
        self.assertEqual(self.rows("SELECT count(*) FROM originals"), [(2,)])

    def test_a_recorded_original_does_not_change(self):
        self.pdf("one")
        self.audit()
        with contextlib.closing(sqlite3.connect(self.path)) as conn:
            for sql in ("UPDATE originals SET is_whole=0", "DELETE FROM originals"):
                with self.subTest(sql), self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(sql)


class ReadByPython(IdentityCase):
    def known(self, name: str) -> str | None:
        with Ledger(self.path) as ledger:
            return ledger.known(self.tablet.root / name)

    def test_the_digest_of_an_original_is_known_until_the_file_changes(self):
        name, book, gone = self.pdf("one"), self.epub("two"), self.pdf("three", parent="trash")
        notes, _ = self.tablet.document("notes")
        self.audit()
        self.assertEqual((self.known(f"{name}.pdf"), self.known(f"{book}.epub")), (digest(pdf("one")), digest(epub("two"))))
        for other in (f"{book}.pdf", f"{gone}.pdf", f"{name}.content", f"{notes}.pdf", f"{name}.PDF", "cover.pdf", name):
            with self.subTest(other.removeprefix(name)):
                self.assertIsNone(self.known(other))
        self.file(name, "pdf", pdf("one"), LONG_AGO + 100)
        self.assertIsNone(self.known(f"{name}.pdf"))
        self.audit()
        self.assertEqual(self.known(f"{name}.pdf"), digest(pdf("one")))

    def test_a_reader_needs_a_ledger_and_cannot_write(self):
        with self.assertRaisesRegex(Refused, "no ledger"):
            Ledger(self.path)
        self.assertFalse(self.path.parent.exists())
        name = self.pdf("one")
        self.audit()
        with Ledger(self.path) as ledger, self.assertRaises(sqlite3.OperationalError):
            ledger.record(identity.Found(name, "pdf", "0" * 64, 1, 1, True))

    def test_the_result_does_not_show_ids_by_accident(self):
        name = self.pdf("one")
        found = self.audit()
        self.assertNotIn(name, repr(found))
        self.assertNotIn(digest(pdf("one")), repr(found))


class ExactLinks(IdentityCase):
    def link(self, name: object, page: object = 1, member: object = None, row_factory=None) -> dict | None:
        with contextlib.closing(sqlite3.connect(self.library.database)) as conn, Ledger(self.path) as ledger:
            conn.row_factory = row_factory
            return exact_pdf_link(conn, ledger, self.library.owner if member is None else member, name, page)

    def test_a_note_leads_to_the_same_page_of_the_same_file(self):
        name, item = self.pdf("one"), self.library.book(pdf("one"), page_count=3)
        self.audit()
        for row_factory in (None, sqlite3.Row):
            self.assertEqual(self.link(name, 3, row_factory=row_factory), {"itemIds": [item], "page": 3})
        for page in (4, 0, -1, None, True, "1", 1.0):
            with self.subTest(page):
                self.assertIsNone(self.link(name, page))
        self.library.change("UPDATE item_files SET page_count=NULL")
        self.assertEqual(self.link(name, 4)["page"], 4)

    def test_only_the_bootstrap_owner_gets_a_link(self):
        name, _ = self.pdf("one"), self.library.book(pdf("one"))
        admin = self.library.member("reader_two", role="admin")
        self.library.book(pdf("one"), owner=admin)
        self.audit()
        for member in (admin, str(self.library.owner), True, 999):
            with self.subTest(member):
                self.assertIsNone(self.link(name, member=member))
        self.assertIsNotNone(self.link(name))
        self.library.change("UPDATE users SET status='suspended' WHERE id=?", self.library.owner)
        self.assertIsNone(self.link(name))

    def test_pages_of_an_epub_or_a_notebook_never_lead_to_a_book(self):
        name = self.epub("one", generated=pdf("made by the tablet"))
        self.library.book(epub("one"), extension="epub")
        self.library.book(pdf("made by the tablet"))
        notes, _ = self.tablet.document("notes")
        self.assertEqual(self.said(name)[0], "identical")
        for other in (name, notes, "unknown", None, 7):
            with self.subTest(str(type(other))):
                self.assertIsNone(self.link(other))

    def test_the_library_is_checked_for_each_link(self):
        name, item = self.pdf("one"), self.library.book(pdf("one"))
        self.audit()
        self.assertIsNotNone(self.link(name))
        self.library.exchange(item, pdf("one with cut pages"))
        self.assertIsNone(self.link(name))
        self.library.exchange(item, pdf("one"))
        self.assertIsNotNone(self.link(name))
        self.library.trash(item)
        self.assertIsNone(self.link(name))

    def test_two_books_with_the_same_bytes_are_both_named(self):
        name, items = self.pdf("one"), sorted(self.library.book(pdf("one")) for _ in range(2))
        self.audit()
        self.assertEqual(self.link(name), {"itemIds": items, "page": 1})

    def test_a_replaced_original_has_no_exact_pages(self):
        name = self.pdf("one")
        self.audit()
        self.file(name, "pdf", pdf("two"), LONG_AGO + 100)
        self.library.book(pdf("two"))
        self.assertEqual(self.said(name)[0], "identical")
        self.assertIsNone(self.link(name))

    def test_the_ledger_of_another_library_gives_no_link(self):
        name = self.pdf("one")
        self.audit()
        self.library = Library(self.home / "second library", day=2)
        self.library.book(pdf("one"))
        self.assertIsNone(self.link(name))


class Command(IdentityCase):
    def run_it(self, *more: str) -> subprocess.CompletedProcess:
        words = ["--snapshot", str(self.tablet.root), "--database", str(self.library.database), "--ledger", str(self.path), *more]
        return subprocess.run([sys.executable, "-B", "-m", "bridge.identity", *words], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)

    def private(self) -> list[str]:
        items = [row[0] for row in self.library_rows("SELECT id FROM items")]
        documents = [path.stem for path in self.tablet.root.glob("*.metadata")]
        digests = [row[0] for row in self.library_rows("SELECT sha256 FROM item_files")]
        return [*items, *documents, *digests, *SECRETS, self.home.name, "identity.sqlite3"]

    def library_rows(self, sql: str) -> list[tuple]:
        with contextlib.closing(sqlite3.connect(self.library.database)) as conn:
            return conn.execute(sql).fetchall()

    def assert_private(self, *said: str) -> None:
        for secret in self.private():
            for text in said:
                self.assertNotIn(secret, text)

    def test_the_command_prints_counts_only(self):
        self.pdf("one")
        self.epub("two")
        self.pdf("three")
        self.tablet.document("notes")
        self.library.book(pdf("one"))
        done = self.run_it()
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        said = json.loads(done.stdout)
        self.assertEqual({type(one) for one in numbers(said)}, {int})
        self.assertEqual((said["documents"], said["verdicts"]["identical"], said["verdicts"]["absent"], said["files_to_transfer"]), (4, 1, 2, 2))
        self.assert_private(done.stdout)
        again = json.loads(self.run_it("--full").stdout)
        self.assertEqual((said["originals_read"], again["originals_read"], again["originals_reused"]), (3, 3, 0))

    def test_an_error_tells_no_path_and_no_name(self):
        self.pdf("one")
        self.library.book(pdf("one"))
        self.path.parent.mkdir()
        self.path.write_bytes(b"my notes")
        errors = [self.run_it()]
        self.path = self.tablet.root / "identity.sqlite3"
        errors.append(self.run_it())
        self.path = self.home / "private" / "other.sqlite3"
        self.library.change("UPDATE users SET status='suspended'")
        errors.append(self.run_it())
        for done in errors:
            with self.subTest(done.stderr):
                self.assertEqual((done.returncode, done.stdout, len(done.stderr.splitlines())), (1, "", 1))
                self.assert_private(done.stderr)


if __name__ == "__main__":
    unittest.main()
