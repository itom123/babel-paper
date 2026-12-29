from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import uuid
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [one for one in (str(HERE.parent), str(HERE)) if one not in sys.path]

from test_notes_made_up import Tablet  # noqa: E402

from bridge import identity  # noqa: E402

CHECKOUT = os.environ.get("BABEL_CHECKOUT")
EXCERPT = """
PRAGMA journal_mode = WAL;
CREATE TABLE users (
  id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, email TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL, password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'member', status TEXT NOT NULL DEFAULT 'active', created_at TEXT NOT NULL, account_scope TEXT NOT NULL DEFAULT 'library'
);
CREATE TABLE product_access (user_id INTEGER NOT NULL, product TEXT NOT NULL, status TEXT NOT NULL, PRIMARY KEY(user_id, product));
CREATE TABLE audit_log (
  id INTEGER PRIMARY KEY, actor_user_id INTEGER, action TEXT NOT NULL, target_type TEXT, target_id TEXT, created_at TEXT NOT NULL
);
CREATE TABLE items (
  id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT, extra TEXT NOT NULL DEFAULT '{}',
  visibility TEXT NOT NULL DEFAULT 'private', deleted_at TEXT
);
CREATE TABLE item_files (
  id TEXT PRIMARY KEY, item_id TEXT NOT NULL UNIQUE, storage_key TEXT NOT NULL UNIQUE, original_filename TEXT NOT NULL, extension TEXT NOT NULL,
  mime_type TEXT NOT NULL, size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL, page_count INTEGER
);
CREATE INDEX item_files_sha256 ON item_files(sha256);
CREATE TABLE file_editions (sha256 TEXT NOT NULL, next TEXT NOT NULL, PRIMARY KEY (sha256, next)) WITHOUT ROWID;
CREATE TRIGGER file_has_a_new_edition AFTER UPDATE OF sha256 ON item_files WHEN NEW.sha256 <> OLD.sha256
BEGIN INSERT OR IGNORE INTO file_editions(sha256, next) VALUES (OLD.sha256, NEW.sha256); END;
CREATE TABLE page_cuts (
  sha256 TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'queued', made TEXT, available_at TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE remarkable_documents (
  id TEXT PRIMARY KEY, status TEXT NOT NULL, reason TEXT, item_id TEXT, available_at TEXT NOT NULL, created_at TEXT NOT NULL
);
"""
SCHEMA = Path(CHECKOUT, "babel", "schema.sql").read_text(encoding="utf-8") if CHECKOUT else EXCERPT
DAY = "2026-01-{:02d}T12:00:00.000Z"
LONG_AGO = 1_700_000_000_123_456_700
SECRETS = ("TITLE-OF-A-BOOK", "NAME-OF-A-FILE", "PATH-ON-DISK", "HASH-OF-A-PASSWORD", "example.invalid", "reader_one")


def pdf(words: str) -> bytes:
    return f"%PDF-1.4\n{words}\n%%EOF\n".encode()


def epub(words: str) -> bytes:
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as book:
        book.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        book.writestr(zipfile.ZipInfo("text.xhtml"), words)
    return held.getvalue()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def seen(folder: Path) -> dict[str, tuple[int, int, bytes]]:
    return {
        path.relative_to(folder).as_posix(): (path.stat().st_size, path.stat().st_mtime_ns, path.read_bytes())
        for path in sorted(folder.rglob("*")) if path.is_file()}


class Library:
    def __init__(self, folder: Path, day: int = 1):
        folder.mkdir(parents=True)
        self.folder, self.database = folder, folder / "user library.sqlite3"
        with contextlib.closing(sqlite3.connect(self.database)) as conn:
            conn.executescript(SCHEMA)
        self.owner = self.member("reader_one", role="admin", created_at=DAY.format(day))
        self.record(self.owner, day)

    def change(self, sql: str, *values) -> int:
        with contextlib.closing(sqlite3.connect(self.database)) as conn, conn:
            return conn.execute(sql, values).lastrowid

    def put(self, table: str, **values) -> int:
        return self.change(f"INSERT INTO {table}({','.join(values)}) VALUES({','.join('?' * len(values))})", *values.values())

    def member(self, name: str, **said) -> int:
        return self.put("users", **{
            "username": name, "email": f"{name}@example.invalid", "display_name": name, "password_hash": "HASH-OF-A-PASSWORD", "created_at": DAY.format(2), **said})

    def record(self, target: object, day: int = 1) -> None:
        self.put("audit_log", action="user.bootstrap_admin", target_type="user", target_id=str(target), created_at=DAY.format(day))

    def book(self, data: bytes, owner: int | None = None, page_count: int | None = None, extension: str = "pdf", **said) -> str:
        item = str(uuid.uuid4())
        self.put("items", **{"id": item, "owner_id": owner or self.owner, "kind": "book", "title": "TITLE-OF-A-BOOK", **said})
        self.put(
            "item_files", id=str(uuid.uuid4()), item_id=item, storage_key=f"PATH-ON-DISK/{item}", original_filename="NAME-OF-A-FILE", extension=extension,
            mime_type="application/octet-stream", size_bytes=len(data), sha256=digest(data), page_count=page_count)
        return item

    def exchange(self, item: str, data: bytes) -> None:
        self.change("UPDATE item_files SET sha256=?, size_bytes=? WHERE item_id=?", digest(data), len(data), item)

    def cut(self, before: bytes, after: bytes | None) -> None:
        self.put("page_cuts", sha256=digest(before), status="cut", made=after and digest(after), available_at=DAY.format(3), created_at=DAY.format(3))

    def intake(self, document: str, status: str, item: str | None = None) -> None:
        self.put("remarkable_documents", id=document, status=status, item_id=item, available_at=DAY.format(3), created_at=DAY.format(3))

    def trash(self, item: str) -> None:
        self.change("UPDATE items SET deleted_at=? WHERE id=?", DAY.format(4), item)


class IdentityCase(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="babel-identity-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.tablet = Tablet(self.home / "tablet")
        self.library = Library(self.home / "library")
        self.path = self.home / "private" / "identity.sqlite3"

    def file(self, name: str, ending: str, data: bytes, changed_ns: int = LONG_AGO) -> Path:
        path = self.tablet.root / f"{name}.{ending}"
        path.write_bytes(data)
        os.utime(path, ns=(changed_ns, changed_ns))
        return path

    def pdf(self, words: str, **more) -> str:
        name, _ = self.tablet.document("TITLE-OF-A-BOOK", kind="pdf", **more)
        self.file(name, "pdf", pdf(words))
        return name

    def epub(self, words: str, generated: bytes | None = None) -> str:
        name, _ = self.tablet.document("TITLE-OF-A-BOOK", kind="epub")
        self.file(name, "epub", epub(words))
        self.file(name, "pdf", generated or pdf(f"made by the tablet from {words}"))
        return name

    def audit(self, **more) -> identity.Audit:
        return identity.audit(self.tablet.root, self.library.database, self.path, **more)

    def one(self, name: str, found: identity.Audit | None = None) -> identity.Identity:
        return next(one for one in (found or self.audit()).identities if one.document_id == name)

    def said(self, name: str) -> tuple[str, tuple[str, ...]]:
        found = self.one(name)
        return found.verdict, found.item_ids

    def reason(self, name: str) -> tuple[str, str]:
        found = self.one(name)
        return found.verdict, found.reason

    def rows(self, sql: str, *values) -> list[tuple]:
        with contextlib.closing(sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True)) as conn:
            return conn.execute(sql, values).fetchall()

    def tie(self, document: str) -> str:
        return json.dumps({"source": "remarkable", "remarkable_id": document})


class MadeUp(unittest.TestCase):
    def test_made_up_books_are_complete_and_differ(self):
        self.assertTrue(pdf("a").endswith(b"%%EOF\n"))
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(epub("a"))))
        self.assertEqual(len({digest(data) for data in (pdf("a"), pdf("b"), epub("a"), epub("b"))}), 4)


if __name__ == "__main__":
    unittest.main()
