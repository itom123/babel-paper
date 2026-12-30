from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import NamedTuple

from . import places, readers, strokes, typeset
from .index import NoteIndex, Passage, account, now, stable
from .readers import Reader
from .scene import Scene, Unreadable
from .snapshot import Document, Page, Snapshot


class Problem(NamedTuple):
    document_id: str
    page_id: str
    reason: str


@dataclass
class Report:
    documents: int = 0
    pages: int = 0
    read: int = 0
    unchanged: int = 0
    older: int = 0
    missing: int = 0
    unlisted: int = 0
    kept: int = 0
    problems: list[Problem] = field(default_factory=list)


def digest_of(parts: dict[str, bytes]) -> str:
    return hashlib.sha256(json.dumps([[name, hashlib.sha256(data).hexdigest()] for name, data in sorted(parts.items())]).encode()).hexdigest()


def passages(document: str, page: str, scene: Scene) -> list[Passage]:
    typed = [Passage(stable(document, page, "typed", one.item), "typed", at, one.text, one.style) for at, one in enumerate(scene.typed)]
    return typed + [
        Passage(stable(document, page, "highlight", one.item), "highlight", at, one.text, "", one.colour, json.dumps([[round(edge, 2) for edge in box] for box in one.boxes]))
        for at, one in enumerate(scene.highlights)]


class Scan:
    def __init__(self, index: NoteIndex, owner: str, source: str, reader: Reader, full: bool, sure: Collection[str] = (), keep: Collection[str] = (), books: Collection[str] | None = None):
        self.index, self.conn, self.owner, self.source, self.reader, self.full, self.sure, self.keep, self.books = index, index.conn, owner, source, reader, full, sure, keep, books
        self.report = Report()

    def stays(self, name: str, kind: str) -> bool:
        return kind in self.keep and (self.books is None or name in self.books)

    def document(self, found: Document) -> None:
        self.report.unlisted += found.unlisted
        with self.index.writing():
            row = self.conn.execute("SELECT * FROM documents WHERE id=?", (found.id,)).fetchone()
            if row is None and found.is_trashed:
                return
            if row and row["owner"] != self.owner:
                self.report.problems.append(Problem(found.id, "", "the document belongs to another account"))
                return
            if row and found.is_trashed and self.stays(found.id, found.kind):
                self.report.kept += 1
                found = found._replace(is_trashed=False)
            elif row and found.is_trashed and self.stays(found.id, row["kind"]):
                self.report.kept += 1
                if row["state"] != "present":
                    self.conn.execute("UPDATE documents SET state='present', changed_at=? WHERE key=?", (now(), row["key"]))
                return
            is_older = bool(row) and not self.full and found.id not in self.sure and found.modified_ms < row["modified_ms"]
            state = "trashed" if found.is_trashed else "present"
            if row is None:
                key = self.conn.execute(
                    "INSERT INTO documents(id, owner, source, title, folder, kind, modified_ms, state, first_seen, changed_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (found.id, self.owner, self.source, found.title, json.dumps(found.folder), found.kind, found.modified_ms, state, now(), now())).lastrowid
            else:
                key = row["key"]
            if is_older:
                self.report.older += 1
            elif row:
                said = (self.source, found.title, json.dumps(found.folder), found.kind or row["kind"], found.modified_ms, state)
                if said != tuple(row[name] for name in ("source", "title", "folder", "kind", "modified_ms", "state")):
                    self.conn.execute(
                        "UPDATE documents SET source=?, title=?, folder=?, kind=?, modified_ms=?, state=?, changed_at=? WHERE key=?", (*said, now(), key))
            if found.is_trashed:
                return
            self.report.documents += 1
            for page in found.pages:
                self.page(key, found.id, page, is_older)
            if not is_older:
                self.conn.execute(
                    "UPDATE pages SET number=NULL WHERE document=? AND number IS NOT NULL AND id NOT IN (SELECT value FROM json_each(?))",
                    (key, json.dumps([*(page.id for page in found.pages), *found.absent])))
                self.report.problems += [Problem(found.id, page, "the page is in the list but its file is absent") for page, in self.conn.execute(
                    "SELECT id FROM pages WHERE document=? AND number IS NOT NULL AND id IN (SELECT value FROM json_each(?)) ORDER BY number",
                    (key, json.dumps(found.absent)))]

    def page(self, document: int, name: str, page: Page, is_older: bool) -> None:
        self.report.pages += 1
        row = self.conn.execute(
            "SELECT g.*, n.tried, n.state FROM pages g LEFT JOIN revisions n ON n.key=g.newest WHERE g.document=? AND g.id=?", (document, page.id)).fetchone()
        is_same = bool(row) and row["signature"] == page.signature and row["tried"] == self.reader.name and not self.full
        if is_same and not is_older:
            self.report.unchanged += 1
            if (row["number"], row["source_page"]) != (page.number, page.source_page):
                self.conn.execute("UPDATE pages SET number=?, source_page=? WHERE key=?", (page.number, page.source_page, row["key"]))
            return
        try:
            data = {part: file.read() for part, file in page.parts.items()}
        except (OSError, Unreadable) as trouble:
            reason = str(trouble) if isinstance(trouble, Unreadable) else "the file cannot be opened"
            self.report.problems.append(Problem(name, page.id, reason))
            return
        key = row["key"] if row else self.conn.execute("INSERT INTO pages(document, id) VALUES(?,?)", (document, page.id)).lastrowid
        revision, state = self.revision(key, name, page.id, data)
        if not is_older:
            self.conn.execute(
                "UPDATE pages SET number=?1, source_page=?2, signature=?3, newest=?4, revision=CASE WHEN ?5 THEN revision ELSE ?4 END WHERE key=?6",
                (page.number, page.source_page, page.signature, revision, state == "pending", key))

    def revision(self, page: int, document: str, name: str, data: dict[str, bytes]) -> tuple[int, str]:
        digest = digest_of(data)
        row = self.conn.execute("SELECT key, state, tried FROM revisions WHERE page=? AND digest=?", (page, digest)).fetchone()
        if row and row["tried"] == self.reader.name and not self.full:
            self.report.unchanged += 1
            return row["key"], row["state"]
        self.report.read += 1
        ink, reason = None, ""
        try:
            scene = readers.read_page(self.reader, data)
        except Unreadable as trouble:
            scene, state, reason = Scene("", ""), "pending", str(trouble)
        else:
            state = "partial" if scene.lost else "read"
            reason = "some parts of the page cannot be read" if scene.lost else ""
            if scene.drawn:
                ink_digest, held = strokes.pack(scene.drawn)
                ink = self.index.keep_ink(self.owner, ink_digest, held)
        if row and state == "pending" and row["state"] != "pending":
            self.conn.execute("UPDATE revisions SET tried=? WHERE key=?", (self.reader.name, row["key"]))
            return row["key"], row["state"]
        said = (scene.format, scene.reader, self.reader.name, state, reason, ink, scene.marks, scene.hidden, scene.lost)
        if row:
            key = row["key"]
            self.conn.execute("UPDATE revisions SET format=?, reader=?, tried=?, state=?, reason=?, ink=?, marks=?, hidden=?, lost=? WHERE key=?", (*said, key))
        else:
            key = self.conn.execute(
                "INSERT INTO revisions(format, reader, tried, state, reason, ink, marks, hidden, lost, id, page, digest, first_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (*said, stable(document, name, digest), page, digest, now())).lastrowid
        if state != "pending":
            self.index.settle(key, ("typed", "highlight"), passages(document, name, scene))
            if ink:
                self.index.show_ink(ink, key)
            else:
                self.index.settle(key, ("ink",), [])
        return key, state

    def missing(self, names: list[str]) -> None:
        with self.index.writing():
            self.report.missing = self.conn.execute(
                "UPDATE documents SET state='missing' WHERE owner=? AND source=? AND state<>'missing' AND id NOT IN (SELECT value FROM json_each(?))",
                (self.owner, self.source, json.dumps(names))).rowcount

    def waiting(self) -> None:
        rows = self.conn.execute(
            "SELECT d.id AS document, g.id AS page, n.reason FROM pages g JOIN documents d ON d.key=g.document JOIN revisions n ON n.key=g.newest "
            "WHERE d.owner=? AND d.source=? AND d.state='present' AND g.number IS NOT NULL AND n.state<>'read' ORDER BY d.id, g.number", (self.owner, self.source))
        self.report.problems += [Problem(*row) for row in rows]


def scan(
    index: NoteIndex, folder: str | os.PathLike[str], owner: str, *, source: str = "tablet", full: bool = False, part: bool = False, reader: str = "auto", sure: Collection[str] = (),
    keep: Collection[str] = (), books: Collection[str] | None = None,
) -> Report:
    owner, root = account(owner), places.local(folder)
    if not isinstance(source, str) or not source.strip():
        raise ValueError("the tablet needs a name")
    if index.path.is_relative_to(root):
        raise places.WrongPlace("the index must be apart from the snapshot of the tablet")
    typeset.learn(index.path.with_name(typeset.PAIRS_NAME))
    snapshot = Snapshot(root, keep)
    work = Scan(index, owner, source.strip(), readers.chosen(reader), full, sure, keep, books)
    work.report.problems += [Problem(name, "", reason) for name, reason in snapshot.broken]
    for found in snapshot.documents():
        if isinstance(found, Document):
            try:
                work.document(found)
            except (ValueError, TypeError, ArithmeticError, RecursionError, MemoryError, sqlite3.IntegrityError, sqlite3.DataError, sqlite3.InterfaceError):
                work.report.problems.append(Problem(found.id, "", "the document cannot be used"))
        else:
            work.report.problems.append(Problem(found[0], "", found[1]))
    if not part and not work.report.older:
        work.missing([*snapshot.about, *(name for name, _ in snapshot.broken)])
    work.waiting()
    return work.report
