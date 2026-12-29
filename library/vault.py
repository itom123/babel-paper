import contextlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path, PurePath
from typing import Iterator, NamedTuple

from library.settings import Settings

TYPES = {
    "epub": "application/epub+zip",
    "pdf": "application/pdf",
    "mobi": "application/x-mobipocket-ebook",
    "azw3": "application/vnd.amazon.mobi8-ebook",
    "fb2": "application/x-fictionbook+xml",
    "djvu": "image/vnd.djvu",
    "txt": "text/plain",
}
READABLE = {
    "users": {"id", "username", "status", "account_scope"},
    "product_access": {"user_id", "product", "status"},
    "items": {
        "id", "owner_id", "title", "subtitle", "authors", "language", "year", "publisher", "isbn", "journal_name",
        "keywords", "subjects", "description", "abstract", "visibility", "created_at", "updated_at", "deleted_at",
    },
    "item_files": {"item_id", "storage_key", "original_filename", "extension", "size_bytes", "sha256"},
    "kept_books": {"user_id", "item_id", "details", "kept_at"},
}
OWNER = """
SELECT u.id FROM users u WHERE u.username=? AND u.status='active' AND (u.account_scope='library' OR EXISTS (
  SELECT 1 FROM product_access a WHERE a.user_id=u.id AND a.product='library' AND a.status='granted'))
"""
VAULT = """
FROM items i JOIN item_files f ON f.item_id=i.id LEFT JOIN kept_books k ON k.item_id=i.id AND k.user_id=:owner
WHERE i.deleted_at IS NULL AND (i.owner_id=:owner OR i.visibility='public' AND k.item_id IS NOT NULL)
"""
BOOKS = f"""
SELECT i.id, i.owner_id, i.title, i.subtitle, i.authors, i.language, i.year, i.publisher, i.isbn, i.journal_name AS journalName,
  i.keywords, i.subjects, i.description, i.abstract, i.visibility, i.created_at, i.updated_at,
  f.storage_key, f.original_filename, f.extension, f.size_bytes, f.sha256, k.details, k.kept_at {VAULT}
"""
SUMS = f"SELECT i.id, f.sha256 {VAULT}"
STORED = f"SELECT f.storage_key, f.original_filename, f.extension {VAULT} AND i.id=:item"
LISTS = ("authors", "keywords", "subjects")
OWN_WORDS = ("title", "subtitle", *LISTS, "language", "year", "publisher", "isbn", "journalName", "description", "abstract")
ROOM = "reading-room/"
WAIT_SECONDS = 5
EARLIEST = datetime(1970, 1, 1, tzinfo=timezone.utc)


class Refused(Exception):
    pass


class Book(NamedTuple):
    id: str
    title: str
    subtitle: str
    authors: tuple[str, ...]
    language: str
    year: str
    publisher: str
    isbn: str
    journal: str
    topics: tuple[str, ...]
    about: str
    file_name: str
    extension: str
    size: int
    added: datetime
    changed: datetime


class Stored(NamedTuple):
    path: str
    name: str
    extension: str


def _allow(action: int, table: str | None, column: str | None, *_) -> int:
    is_reading = action == sqlite3.SQLITE_READ and table in READABLE and (not column or column in READABLE[table])
    return sqlite3.SQLITE_OK if action == sqlite3.SQLITE_SELECT or is_reading else sqlite3.SQLITE_DENY


def _moment(value: str | None) -> datetime:
    try:
        said = datetime.fromisoformat(value or "")
    except ValueError:
        return EARLIEST
    return said if said.tzinfo else said.replace(tzinfo=timezone.utc)


def _whole(path: str | PurePath) -> str:
    full = os.path.abspath(path)
    return f"\\\\?\\{full}" if os.name == "nt" and not full.startswith("\\\\") else full


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _texts(value) -> tuple[str, ...]:
    said = json.loads(value) if isinstance(value, str) else value
    return tuple(text for text in map(_text, said or ()) if text)


class Vault:
    def __init__(self, settings: Settings):
        self._settings = settings

    @contextlib.contextmanager
    def _open(self) -> Iterator[tuple[sqlite3.Connection, int]]:
        connection = sqlite3.connect(f"{self._settings.database.as_uri()}?mode=ro", uri=True, timeout=WAIT_SECONDS, isolation_level=None)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only=ON")
            connection.set_authorizer(_allow)
            owner = connection.execute(OWNER, (self._settings.owner,)).fetchone()
            if not owner:
                raise Refused
            yield connection, owner["id"]
        finally:
            connection.close()

    def check(self) -> None:
        with self._open():
            pass

    def books(self) -> list[Book]:
        with self._open() as (connection, owner):
            rows = connection.execute(BOOKS, {"owner": owner}).fetchall()
        first: dict[str, sqlite3.Row] = {}
        for row in sorted(rows, key=lambda row: (row["owner_id"] != owner, row["visibility"] != "public", row["created_at"], row["id"])):
            if row["extension"].lower() in TYPES and self._root(row["storage_key"]):
                first.setdefault(row["sha256"], row)
        return [_book(row, row["owner_id"] != owner) for row in first.values()]

    def sums(self) -> dict[str, str]:
        with self._open() as (connection, owner):
            return dict(connection.execute(SUMS, {"owner": owner}).fetchall())

    def file(self, item_id: str) -> Stored | None:
        with self._open() as (connection, owner):
            row = connection.execute(STORED, {"owner": owner, "item": item_id}).fetchone()
        extension = row["extension"].lower() if row else ""
        path = self._path(row["storage_key"]) if extension in TYPES else None
        return Stored(path, row["original_filename"], extension) if path else None

    def _root(self, key: str) -> Path | None:
        return self._settings.reading_room if key.startswith(ROOM) else self._settings.vault

    def _path(self, key: str) -> str | None:
        root = self._root(key)
        if root is None:
            return None
        home = os.path.realpath(_whole(root))
        path = os.path.realpath(_whole(os.path.join(root, key.removeprefix(ROOM))))
        return path if PurePath(path).is_relative_to(home) and os.path.isfile(path) else None


def _book(row: sqlite3.Row, is_kept: bool) -> Book:
    own = json.loads(row["details"]) if is_kept else {}
    said = {name: own.get(name, row[name]) for name in OWN_WORDS}
    authors, keywords, subjects = (_texts(said[name]) for name in LISTS)
    return Book(
        row["id"],
        _text(said["title"]) or PurePath(row["original_filename"]).stem or "Untitled",
        _text(said["subtitle"]),
        authors,
        _text(said["language"]),
        _text(said["year"]),
        _text(said["publisher"]),
        _text(said["isbn"]),
        _text(said["journalName"]),
        (*keywords, *subjects),
        _text(said["description"]) or _text(said["abstract"]),
        row["original_filename"],
        row["extension"].lower(),
        row["size_bytes"],
        _moment(row["kept_at"] if is_kept else row["created_at"]),
        _moment(row["updated_at"]),
    )
