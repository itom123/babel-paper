from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from . import places, strokes, words
from .strokes import Ink, Reading

APPLICATION, VERSION = 0x42504E31, 1
SPACE = uuid.UUID("98d7b7d4-99b8-4afc-a2fc-2b088fad2b32")
KINDS = ("typed", "highlight", "ink")
METHODS = ("program", "offline", "person")
MOST_HITS = 100
MOST_READING = 100_000
LABEL = re.compile(r"\w[\w .+()/-]{0,79}")
LANGUAGE = re.compile(r"[\w+-]{0,40}")
NO_ACCOUNT = {"*", "all", "anonymous", "anyone", "everybody", "everyone", "false", "guest", "nobody", "none", "null", "public", "true", "undefined", "world"}
KEPT = ("documents", "pages", "inks", "revisions", "transcripts", "handouts", "passages", "shares", "shared_passages", "exports", "exported_pages")
SCHEMA = (
    "CREATE TABLE facts(name TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID",
    "CREATE TABLE documents(key INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, owner TEXT NOT NULL, source TEXT NOT NULL, title TEXT NOT NULL, "
    "folder TEXT NOT NULL, kind TEXT NOT NULL, modified_ms INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN ('present','trashed','missing')), "
    "first_seen TEXT NOT NULL, changed_at TEXT NOT NULL)",
    "CREATE INDEX documents_owner ON documents(owner, source)",
    "CREATE TABLE pages(key INTEGER PRIMARY KEY, document INTEGER NOT NULL REFERENCES documents(key), id TEXT NOT NULL, number INTEGER, "
    "source_page INTEGER, signature TEXT NOT NULL DEFAULT '', newest INTEGER REFERENCES revisions(key), revision INTEGER REFERENCES revisions(key), "
    "UNIQUE(document, id))",
    "CREATE INDEX pages_revision ON pages(revision)",
    "CREATE TABLE inks(key INTEGER PRIMARY KEY, owner TEXT NOT NULL, digest TEXT NOT NULL, strokes BLOB NOT NULL, failures INTEGER NOT NULL DEFAULT 0, "
    "UNIQUE(owner, digest))",
    "CREATE TABLE revisions(key INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, page INTEGER NOT NULL REFERENCES pages(key), digest TEXT NOT NULL, "
    "format TEXT NOT NULL, reader TEXT NOT NULL, tried TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('read','partial','pending')), "
    "reason TEXT NOT NULL, ink INTEGER REFERENCES inks(key), marks INTEGER NOT NULL, hidden INTEGER NOT NULL, lost INTEGER NOT NULL, "
    "first_seen TEXT NOT NULL, UNIQUE(page, digest))",
    "CREATE INDEX revisions_ink ON revisions(ink)",
    "CREATE TABLE transcripts(key INTEGER PRIMARY KEY, ink INTEGER NOT NULL REFERENCES inks(key), text TEXT NOT NULL, "
    "method TEXT NOT NULL CHECK(method IN ('program','offline','person')), engine TEXT NOT NULL, engine_version TEXT NOT NULL, language TEXT NOT NULL, "
    "confidence REAL, input_sha256 TEXT NOT NULL, made_at TEXT NOT NULL, stored_at TEXT NOT NULL)",
    "CREATE INDEX transcripts_ink ON transcripts(ink)",
    "CREATE TABLE handouts(ink INTEGER NOT NULL REFERENCES inks(key), input_sha256 TEXT NOT NULL, made_at TEXT NOT NULL, PRIMARY KEY(ink, input_sha256)) "
    "WITHOUT ROWID",
    "CREATE TABLE passages(key INTEGER PRIMARY KEY, note TEXT NOT NULL, revision INTEGER NOT NULL REFERENCES revisions(key), "
    "kind TEXT NOT NULL CHECK(kind IN ('typed','highlight','ink')), position INTEGER NOT NULL, text TEXT NOT NULL, style TEXT NOT NULL, "
    "colour TEXT NOT NULL, boxes TEXT NOT NULL, transcript INTEGER REFERENCES transcripts(key), is_current INTEGER NOT NULL DEFAULT 1)",
    "CREATE UNIQUE INDEX passages_now ON passages(revision, note) WHERE is_current",
    "CREATE INDEX passages_note ON passages(note)",
    "CREATE TABLE shares(key INTEGER PRIMARY KEY, revision INTEGER NOT NULL REFERENCES revisions(key), page INTEGER NOT NULL REFERENCES pages(key), "
    "reader TEXT NOT NULL, title TEXT NOT NULL, number INTEGER NOT NULL, shared_at TEXT NOT NULL, withdrawn_at TEXT)",
    "CREATE UNIQUE INDEX shares_now ON shares(page, reader) WHERE withdrawn_at IS NULL",
    "CREATE TABLE shared_passages(passage INTEGER NOT NULL REFERENCES passages(key), share INTEGER NOT NULL REFERENCES shares(key), "
    "PRIMARY KEY(passage, share)) WITHOUT ROWID",
    "CREATE TABLE exports(key INTEGER PRIMARY KEY, document INTEGER NOT NULL REFERENCES documents(key), folder TEXT NOT NULL, path TEXT, "
    "started_at TEXT NOT NULL, stopped_at TEXT)",
    "CREATE UNIQUE INDEX exports_now ON exports(document) WHERE stopped_at IS NULL",
    "CREATE TABLE exported_pages(export INTEGER NOT NULL REFERENCES exports(key), page INTEGER NOT NULL REFERENCES pages(key), "
    "PRIMARY KEY(export, page)) WITHOUT ROWID",
    *(f"CREATE TRIGGER {table}_kept BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT, 'notes are not deleted'); END" for table in KEPT),
    "CREATE TRIGGER passages_fixed BEFORE UPDATE OF note, revision, kind, position, text, style, colour, boxes, transcript ON passages "
    "BEGIN SELECT RAISE(ABORT, 'the text of a revision does not change'); END",
    "CREATE TRIGGER transcripts_fixed BEFORE UPDATE ON transcripts BEGIN SELECT RAISE(ABORT, 'a reading does not change'); END",
    "CREATE TRIGGER shares_fixed BEFORE UPDATE OF revision, page, reader, title, number, shared_at ON shares "
    "BEGIN SELECT RAISE(ABORT, 'a share does not change'); END",
)
SEARCH = "CREATE VIRTUAL TABLE search USING fts5(words, content='', tokenize='ascii')"
JOINED = (
    "JOIN revisions r ON r.key = p.revision JOIN pages g ON g.key = r.page JOIN documents d ON d.key = g.document "
    "LEFT JOIN transcripts t ON t.key = p.transcript LEFT JOIN shares s ON d.owner <> :viewer AND s.reader = :viewer AND s.withdrawn_at IS NULL "
    "AND s.key IN (SELECT share FROM shared_passages WHERE passage = p.key) "
)
ON_TABLET = "d.state = 'present' AND g.number IS NOT NULL"
MAY_SEE = f"(d.owner = :viewer OR s.key IS NOT NULL AND {ON_TABLET})"
IS_NOW = f"(d.owner <> :viewer OR p.is_current AND g.revision = p.revision AND {ON_TABLET})"
COLUMNS = (
    "p.note AS note_id, r.id AS revision_id, d.id AS document_id, g.id AS page_id, p.kind, CASE WHEN d.owner = :viewer THEN d.title ELSE s.title END AS title, "
    "CASE WHEN d.owner = :viewer THEN g.number ELSE s.number END AS number, g.source_page, p.text, p.style, p.colour, p.boxes, "
    "CASE WHEN t.key IS NULL THEN 'tablet' WHEN t.method = 'person' THEN 'person' ELSE 'machine' END AS origin, d.owner = :viewer AS is_owner"
)


class NotAllowed(PermissionError):
    pass


class NotFound(LookupError):
    pass


class NotAnIndex(ValueError):
    pass


class Passage(NamedTuple):
    note: str
    kind: str
    position: int
    text: str
    style: str = ""
    colour: str = ""
    boxes: str = "[]"
    transcript: int | None = None


class Hit(NamedTuple):
    note_id: str
    revision_id: str
    document_id: str
    page_id: str
    kind: str
    title: str
    number: int | None
    source_page: int | None
    text: str
    style: str
    colour: str
    boxes: tuple[tuple[float, ...], ...]
    origin: str
    is_owner: bool
    snippet: str = ""
    marks: tuple[tuple[int, int], ...] = ()


class Found(NamedTuple):
    total: int
    hits: tuple[Hit, ...]


class Share(NamedTuple):
    revision_id: str
    document_id: str
    page_id: str
    title: str
    number: int
    reader: str
    notes: int
    shared_at: str
    is_newest: bool


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def stable(*parts: str) -> str:
    return str(uuid.uuid5(SPACE, "\n".join(parts)))


def account(name: object) -> str:
    if not isinstance(name, str) or not 0 < len(name) <= 200 or name != name.strip() or not name.isprintable() or name.casefold() in NO_ACCOUNT:
        raise NotAllowed("a signed-in account is needed")
    return name


def hit_of(row: sqlite3.Row, wanted: Sequence[str] = ()) -> Hit:
    said = dict(row)
    shown, marks = words.snippet(said["text"], list(wanted)) if wanted else ("", ())
    boxes = tuple(tuple(box) for box in json.loads(said.pop("boxes")))
    return Hit(**{**said, "is_owner": bool(said["is_owner"])}, boxes=boxes, snippet=shown, marks=marks)


class NoteIndex:
    def __init__(self, path: str | os.PathLike[str], write: bool = False):
        self.path = places.private(path)
        self.can_write = write
        is_new = not self.path.exists() or not self.path.stat().st_size
        if is_new and not write:
            raise FileNotFoundError("there is no notes index here")
        if is_new:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.touch(mode=0o600)
        self.conn = sqlite3.connect(f"{self.path.as_uri()}?mode={'rwc' if write else 'ro'}", uri=True, isolation_level=None, timeout=15)
        try:
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys=ON")
            if is_new:
                self._create()
            self._check()
        except sqlite3.DatabaseError as trouble:
            self.conn.close()
            if isinstance(trouble, sqlite3.OperationalError):
                raise
            raise NotAnIndex("this file is not a notes index") from trouble
        except BaseException:
            self.conn.close()
            raise

    def __enter__(self) -> NoteIndex:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self.conn.close()

    def _create(self) -> None:
        with self.writing():
            if self.conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
                return
            for statement in (*SCHEMA, SEARCH):
                self.conn.execute(statement)
            self.conn.execute("INSERT INTO facts VALUES('folding', ?)", (words.FOLDING,))
            self.conn.execute(f"PRAGMA application_id={APPLICATION}")
            self.conn.execute(f"PRAGMA user_version={VERSION}")

    def _check(self) -> None:
        if (self.conn.execute("PRAGMA application_id").fetchone()[0], self.conn.execute("PRAGMA user_version").fetchone()[0]) != (APPLICATION, VERSION):
            raise NotAnIndex("this file is not a notes index of this version")
        if self.conn.execute("SELECT value FROM facts WHERE name='folding'").fetchone()[0] != words.FOLDING:
            if not self.can_write:
                raise NotAnIndex("the search words are out of date: scan once to renew them")
            self._renew_words()
        if not self.can_write:
            self.conn.execute("PRAGMA query_only=ON")

    def _renew_words(self) -> None:
        with self.writing():
            self.conn.execute("DROP TABLE search")
            self.conn.execute(SEARCH)
            for row in self.conn.execute("SELECT key, text FROM passages").fetchall():
                self.conn.execute("INSERT INTO search(rowid, words) VALUES(?,?)", (row["key"], words.tokens(row["text"])))
            self.conn.execute("UPDATE facts SET value=? WHERE name='folding'", (words.FOLDING,))

    @contextlib.contextmanager
    def writing(self) -> Iterator[sqlite3.Connection]:
        if not self.can_write:
            raise NotAllowed("this index is open for reading only")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    def settle(self, revision: int, kinds: Sequence[str], wanted: Sequence[Passage]) -> None:
        rows = self.conn.execute("SELECT * FROM passages WHERE revision=? AND is_current", (revision,)).fetchall()
        held = {row["note"]: row for row in rows if row["kind"] in kinds}
        for passage in wanted:
            old = held.pop(passage.note, None)
            if old and tuple(old[name] for name in Passage._fields) == passage:
                continue
            if old:
                self.conn.execute("UPDATE passages SET is_current=0 WHERE key=?", (old["key"],))
            key = self.conn.execute(
                "INSERT INTO passages(revision, note, kind, position, text, style, colour, boxes, transcript) VALUES(?,?,?,?,?,?,?,?,?)", (revision, *passage)).lastrowid
            self.conn.execute("INSERT INTO search(rowid, words) VALUES(?,?)", (key, words.tokens(passage.text)))
        for row in held.values():
            self.conn.execute("UPDATE passages SET is_current=0 WHERE key=?", (row["key"],))

    def show_ink(self, ink: int, revision: int | None = None) -> None:
        chosen = self.conn.execute("SELECT key, text FROM transcripts WHERE ink=? ORDER BY method='person' DESC, key DESC LIMIT 1", (ink,)).fetchone()
        rows = self.conn.execute(
            "SELECT r.key, d.id AS document, g.id AS page FROM revisions r JOIN pages g ON g.key=r.page JOIN documents d ON d.key=g.document "
            "WHERE r.ink=?1 AND (?2 IS NULL OR r.key=?2)", (ink, revision)).fetchall()
        for row in rows:
            note = stable(row["document"], row["page"], "ink")
            wanted = [Passage(note, "ink", 0, chosen["text"], transcript=chosen["key"])] if chosen and chosen["text"] else []
            self.settle(row["key"], ("ink",), wanted)

    def search(self, query: str, *, viewer: str, kinds: Sequence[str] = (), document: str | None = None, limit: int = 20, offset: int = 0) -> Found:
        viewer, kinds = account(viewer), tuple(kinds) or KINDS
        if not set(kinds) <= set(KINDS):
            raise ValueError(f"the kinds of notes are {', '.join(KINDS)}")
        if not 1 <= limit <= MOST_HITS or offset < 0:
            raise ValueError(f"a search gives 1 to {MOST_HITS} notes at a time")
        wanted = words.terms(query)
        if not wanted:
            return Found(0, ())
        said = {"viewer": viewer, "words": words.match(wanted), "document": document, "limit": limit, "offset": offset, "kinds": json.dumps(kinds)}
        rest = (
            f"FROM search JOIN passages p ON p.key = search.rowid {JOINED} WHERE search MATCH :words AND {MAY_SEE} AND {IS_NOW} "
            "AND p.kind IN (SELECT value FROM json_each(:kinds)) AND (:document IS NULL OR d.id = :document)")
        total = self.conn.execute(f"SELECT count(*) {rest}", said).fetchone()[0]
        rows = self.conn.execute(f"SELECT {COLUMNS} {rest} ORDER BY bm25(search), d.modified_ms DESC, p.note LIMIT :limit OFFSET :offset", said)
        return Found(total, tuple(hit_of(row, wanted) for row in rows))

    def _notes(self, viewer: str, which: str, value: str) -> list[Hit]:
        rows = self.conn.execute(
            f"SELECT {COLUMNS} FROM passages p {JOINED} WHERE {which} AND {MAY_SEE} AND (d.owner <> :viewer OR p.is_current) "
            "ORDER BY p.kind = 'ink', p.kind = 'highlight', p.position", {"viewer": account(viewer), "value": value})
        return [hit_of(row) for row in rows]

    def page(self, revision_id: str, *, viewer: str) -> list[Hit]:
        return self._notes(viewer, "r.id = :value", revision_id)

    def note(self, note_id: str, *, viewer: str) -> Hit | None:
        return next(iter(self._notes(viewer, f"p.note = :value AND {IS_NOW}", note_id)), None)

    def documents(self, *, owner: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT d.id AS document_id, d.title, d.folder, d.kind, d.state, d.modified_ms, count(g.revision) AS pages FROM documents d "
            "LEFT JOIN pages g ON g.document=d.key AND g.number IS NOT NULL WHERE d.owner=? GROUP BY d.key ORDER BY d.modified_ms DESC, d.id", (account(owner),))
        return [{**dict(row), "folder": json.loads(row["folder"])} for row in rows]

    def pages(self, document_id: str, *, owner: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT g.id AS page_id, g.number, g.source_page, r.id AS revision_id, n.format, n.state, n.reason, n.reader, n.lost, n.hidden, n.marks, "
            "g.newest IS g.revision AS is_newest, i.digest AS ink FROM pages g JOIN documents d ON d.key=g.document LEFT JOIN revisions r ON r.key=g.revision "
            "LEFT JOIN revisions n ON n.key=g.newest LEFT JOIN inks i ON i.key=r.ink WHERE d.id=? AND d.owner=? AND g.number IS NOT NULL ORDER BY g.number",
            (document_id, account(owner)))
        return [{**dict(row), "is_newest": bool(row["is_newest"])} for row in rows]

    def summary(self, *, owner: str) -> dict:
        owner = account(owner)
        states = dict(self.conn.execute("SELECT state, count(*) FROM documents WHERE owner=? GROUP BY state", (owner,)).fetchall())
        rest = f"FROM pages g JOIN documents d ON d.key=g.document JOIN revisions n ON n.key=g.newest WHERE d.owner=? AND {ON_TABLET}"
        formats = self.conn.execute(f"SELECT n.format, n.state, count(*) AS pages, sum(n.marks > 0) AS with_marks {rest} GROUP BY n.format, n.state", (owner,))
        reasons = self.conn.execute(f"SELECT n.reason, count(*) AS pages {rest} AND n.state <> 'read' GROUP BY n.reason ORDER BY 2 DESC", (owner,))
        ink = self.conn.execute(
            "SELECT count(*), coalesce(sum(EXISTS(SELECT 1 FROM transcripts t WHERE t.ink=x.ink)), 0) FROM "
            "(SELECT DISTINCT r.ink FROM revisions r JOIN pages g ON g.revision=r.key JOIN documents d ON d.key=g.document "
            f"WHERE d.owner=? AND r.ink IS NOT NULL AND {ON_TABLET}) x",
            (owner,)).fetchone()
        return {
            "documents": states, "pages": [dict(row) for row in formats], "not_fully_read": [dict(row) for row in reasons],
            "ink": {"pages": ink[0], "read": ink[1]}, "shares": len(self.shares(owner=owner)),
        }

    def share(self, owner: str, revision_id: str, reader: str) -> int:
        owner, reader = account(owner), account(reader)
        if owner == reader:
            raise ValueError("the owner can read these notes already")
        with self.writing() as conn:
            row = conn.execute(
                f"SELECT r.key, r.page, d.title, g.number FROM revisions r JOIN pages g ON g.key=r.page JOIN documents d ON d.key=g.document "
                f"WHERE r.id=? AND d.owner=? AND {ON_TABLET}", (revision_id, owner)).fetchone()
            if row is None:
                raise NotFound("this account has no such revision on the tablet")
            held = conn.execute("SELECT key FROM passages WHERE revision=? AND is_current", (row["key"],)).fetchall()
            if not held:
                raise ValueError("this revision has no text to share")
            self._withdraw(row["page"], reader)
            share = conn.execute(
                "INSERT INTO shares(revision, page, reader, title, number, shared_at) VALUES(?,?,?,?,?,?)",
                (row["key"], row["page"], reader, row["title"], row["number"], now())).lastrowid
            conn.executemany("INSERT INTO shared_passages(passage, share) VALUES(?,?)", [(one["key"], share) for one in held])
        return len(held)

    def _withdraw(self, page: int, reader: str) -> bool:
        return bool(self.conn.execute("UPDATE shares SET withdrawn_at=? WHERE page=? AND reader=? AND withdrawn_at IS NULL", (now(), page, reader)).rowcount)

    def withdraw(self, owner: str, revision_id: str, reader: str) -> bool:
        owner = account(owner)
        with self.writing() as conn:
            row = conn.execute(
                "SELECT r.page FROM revisions r JOIN pages g ON g.key=r.page JOIN documents d ON d.key=g.document WHERE r.id=? AND d.owner=?", (revision_id, owner)).fetchone()
            if row is None:
                raise NotFound("this account has no such revision")
            return self._withdraw(row["page"], reader)

    def shares(self, *, owner: str) -> list[Share]:
        rows = self.conn.execute(
            "SELECT r.id AS revision_id, d.id AS document_id, g.id AS page_id, s.title, s.number, s.reader, "
            "(SELECT count(*) FROM shared_passages x WHERE x.share=s.key) AS notes, s.shared_at, g.revision = s.revision AS is_newest FROM shares s "
            "JOIN revisions r ON r.key=s.revision JOIN pages g ON g.key=s.page JOIN documents d ON d.key=g.document "
            "WHERE d.owner=? AND s.withdrawn_at IS NULL ORDER BY s.key", (account(owner),))
        return [Share(**{**dict(row), "is_newest": bool(row["is_newest"])}) for row in rows]

    def keep_ink(self, owner: str, digest: str, held: bytes) -> int:
        row = self.conn.execute("SELECT key, strokes FROM inks WHERE owner=? AND digest=?", (owner, digest)).fetchone()
        if row is None:
            return self.conn.execute("INSERT INTO inks(owner, digest, strokes) VALUES(?,?,?)", (owner, digest, held)).lastrowid
        if strokes.places_of(row["strokes"]) != strokes.places_of(held):
            self.conn.execute("UPDATE inks SET strokes=?, failures=0 WHERE key=?", (held, row["key"]))
            if self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ink_candidates'").fetchone():
                self.conn.execute("UPDATE ink_candidates SET status='moved' WHERE ink=?", (row["key"],))
        return row["key"]

    def waiting_ink(self, *, owner: str, document: str | None = None, limit: int = 50) -> list[Ink]:
        rows = self.conn.execute(
            "SELECT i.digest, i.strokes FROM inks i JOIN revisions r ON r.ink=i.key JOIN pages g ON g.revision=r.key JOIN documents d ON d.key=g.document "
            f"WHERE d.owner=?1 AND {ON_TABLET} AND (?2 IS NULL OR d.id=?2) AND NOT EXISTS(SELECT 1 FROM transcripts t WHERE t.ink=i.key) "
            "GROUP BY i.key ORDER BY i.failures, max(d.modified_ms) DESC, min(g.number) LIMIT ?3", (account(owner), document, limit))
        return [strokes.unpack(row["digest"], row["strokes"]) for row in rows]

    def ink(self, digest: str, *, owner: str) -> Ink | None:
        row = self.conn.execute("SELECT digest, strokes FROM inks WHERE owner=? AND digest=?", (account(owner), digest)).fetchone()
        return strokes.unpack(row["digest"], row["strokes"]) if row else None

    def _ink_key(self, owner: str, digest: str) -> int:
        row = self.conn.execute("SELECT key FROM inks WHERE owner=? AND digest=?", (account(owner), digest)).fetchone()
        if row is None:
            raise NotFound("this account has no such ink")
        return row["key"]

    def ink_failed(self, owner: str, digest: str) -> None:
        with self.writing() as conn:
            conn.execute("UPDATE inks SET failures=failures+1 WHERE key=?", (self._ink_key(owner, digest),))

    def handed_out(self, owner: str, digest: str, input_sha256: str) -> None:
        with self.writing() as conn:
            conn.execute("INSERT INTO handouts VALUES(?,?,?) ON CONFLICT DO NOTHING", (self._ink_key(owner, digest), input_sha256, now()))

    def was_handed_out(self, owner: str, digest: str, input_sha256: str) -> bool:
        return self.conn.execute("SELECT 1 FROM handouts WHERE ink=? AND input_sha256=?", (self._ink_key(owner, digest), input_sha256)).fetchone() is not None

    def add_reading(self, owner: str, digest: str, reading: Reading, *, method: str = "program", made_at: str | None = None) -> bool:
        text = words.clean(reading.text)
        is_sure = reading.confidence is None or isinstance(reading.confidence, (int, float)) and 0 <= reading.confidence <= 1
        if method not in METHODS or len(text) > MOST_READING or not is_sure:
            raise ValueError("this reading is not complete")
        if not (LABEL.fullmatch(reading.engine) and LABEL.fullmatch(reading.engine_version) and LANGUAGE.fullmatch(reading.language)):
            raise ValueError("a reading must name its engine and the version of the engine")
        made_at = datetime.fromisoformat(made_at).astimezone(UTC).isoformat(timespec="seconds") if made_at else now()
        said = (text, method, reading.engine, reading.engine_version, reading.language, reading.confidence, reading.input_sha256)
        with self.writing() as conn:
            ink = self._ink_key(owner, digest)
            last = conn.execute(
                "SELECT text, method, engine, engine_version, language, confidence, input_sha256 FROM transcripts WHERE ink=? ORDER BY key DESC LIMIT 1", (ink,)).fetchone()
            if last and tuple(last) == said:
                return False
            conn.execute(
                "INSERT INTO transcripts(ink, text, method, engine, engine_version, language, confidence, input_sha256, made_at, stored_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ink, *said, made_at, now()))
            self.show_ink(ink)
        return True

    def correct_ink(self, owner: str, digest: str, text: str) -> bool:
        return self.add_reading(owner, digest, Reading(text, "person", "1"), method="person")

    def readings(self, digest: str, *, owner: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT t.* FROM transcripts t JOIN inks i ON i.key=t.ink WHERE i.owner=? AND i.digest=? ORDER BY t.key", (account(owner), digest))
        return [{name: row[name] for name in row.keys() if name not in ("key", "ink")} for row in rows]
