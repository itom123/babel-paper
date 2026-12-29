import json
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Iterable, Mapping, NamedTuple

from library.search import words
from library.vault import Book, Vault

VERSION = 1
ORIGINALS = """
SELECT o.sha256, o.document FROM originals o JOIN latest l
  ON l.document=o.document AND l.kind=o.kind AND l.size=o.size AND l.changed_ns=o.changed_ns
WHERE o.is_whole=1 ORDER BY o.sha256, o.document
"""


class Catalogue(NamedTuple):
    text: str
    books: int
    on_tablet: int
    same_file: int


def originals(ledger: Path) -> dict[str, list[str]]:
    connection = sqlite3.connect(f"{ledger.resolve().as_uri()}?mode=ro", uri=True)
    try:
        found = defaultdict(list)
        for digest, document in connection.execute(ORIGINALS):
            found[digest].append(document)
        return dict(found)
    finally:
        connection.close()


def key_of(book: Book) -> str:
    each = [word for text in (book.title, book.subtitle, *book.authors) for word in words(text).each]
    return f" {' '.join(each)} "


def catalogue(books: Iterable[Book], sums: Mapping[str, str], tablet: Mapping[str, list[str]]) -> Catalogue:
    rows, same = [], 0
    for book in sorted(books, key=lambda one: (words(one.title).each, one.id)):
        documents = tablet.get(sums.get(book.id, ""), [])
        same += len(documents) > 1
        rows.append([book.title, ", ".join(book.authors), book.year, documents, key_of(book)])
    text = json.dumps({"version": VERSION, "books": rows}, ensure_ascii=False, separators=(",", ":"))
    return Catalogue(text, len(rows), sum(bool(row[3]) for row in rows), same)


def make(vault: Vault, ledger: Path) -> Catalogue:
    return catalogue(vault.books(), vault.sums(), originals(ledger))
