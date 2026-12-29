import json
import re
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Iterable, Mapping, NamedTuple

from library.search import fold, words
from library.vault import Book, Vault

VERSION = 1
ORIGINALS = """
SELECT o.sha256, o.document FROM originals o JOIN latest l
  ON l.document=o.document AND l.kind=o.kind AND l.size=o.size AND l.changed_ns=o.changed_ns
WHERE o.is_whole=1 UNION SELECT sha256, document FROM listed ORDER BY 1, 2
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


INK = """
SELECT d.id, d.title, g.number, c.text FROM ink_candidates c JOIN inks i ON i.key=c.ink JOIN revisions r ON r.ink=i.key
JOIN pages g ON g.revision=r.key AND g.newest=r.key JOIN documents d ON d.key=g.document
WHERE i.owner=:owner AND d.owner=:owner AND d.state='present' AND g.number IS NOT NULL AND r.state='read'
  AND c.status='candidate' AND c.language IN ('zh-Hans','ja','ko')
ORDER BY d.modified_ms DESC, d.id, g.number, c.language
"""
WIDE = re.compile(r"[\u2e80-\u2fdf\u3040-\u30fa\u30fc-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\U00020000-\U0003ffff]{2,}")


def handwriting(index: Path, owner: str) -> str:
    connection = sqlite3.connect(f"{index.resolve().as_uri()}?mode=ro", uri=True)
    try:
        pages: dict[tuple[str, int], tuple[str, list[str]]] = {}
        for document, title, number, text in connection.execute(INK, {"owner": owner}):
            runs = WIDE.findall("".join(fold(text).split()))
            if runs:
                known = pages.setdefault((document, number), (title, []))[1]
                known += [run for run in runs if run not in known]
    finally:
        connection.close()
    rows = [[document, title, number, " ".join(runs)] for (document, number), (title, runs) in pages.items()]
    return json.dumps({"version": VERSION, "pages": rows}, ensure_ascii=False, separators=(",", ":"))
