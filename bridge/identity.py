from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import time
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO, NamedTuple

from notes import places
from notes.scene import Unreadable
from notes.snapshot import DOCUMENT, Snapshot, read_json

APPLICATION, VERSION = 0x42504931, 1
KINDS = ("pdf", "epub")
VERDICTS = ("identical", "edition", "divergent", "handled", "absent", "unsettled", "no_original")
REASONS = ("unclear", "missing", "arriving", "changed", "unreadable", "unfinished")
BLOCK_BYTES = 1024 * 1024
END_BYTES = 4096
STILL_NS = 5_000_000_000
WAIT_SECONDS = 15
PAUSE_SECONDS = 0.2
MOST_TRIES = 5
MOST_STEPS = 100
LISTED = "CREATE TABLE listed(document TEXT PRIMARY KEY, kind TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL CHECK(length(sha256) = 64), read_at TEXT NOT NULL) WITHOUT ROWID"
PDFS = (
    "CREATE VIEW pdfs AS SELECT k.document, f.value AS owner, k.sha256, k.size, k.checked_at FROM latest l "
    "JOIN known_files k ON k.document = l.document AND k.kind = l.kind AND k.size = l.size AND k.changed_ns = l.changed_ns "
    "JOIN facts f ON f.name = 'account' WHERE k.kind = 'pdf' AND k.is_whole = 1 "
    "AND NOT EXISTS (SELECT 1 FROM originals o WHERE o.document = k.document AND o.is_whole = 1 AND o.sha256 <> k.sha256) "
    "UNION ALL SELECT t.document, f.value, t.sha256, t.size, t.read_at FROM listed t JOIN facts f ON f.name = 'account' "
    "WHERE t.kind = 'pdf' AND NOT EXISTS (SELECT 1 FROM latest l WHERE l.document = t.document) "
    "AND NOT EXISTS (SELECT 1 FROM originals o WHERE o.document = t.document AND o.is_whole = 1 AND o.sha256 <> t.sha256)"
)
SCHEMA = (
    "CREATE TABLE facts(name TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID",
    "CREATE TABLE originals(document TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('pdf','epub')), size INTEGER NOT NULL CHECK(size >= 0), "
    "changed_ns INTEGER NOT NULL, sha256 TEXT NOT NULL CHECK(length(sha256) = 64), is_whole INTEGER NOT NULL CHECK(is_whole IN (0,1)), "
    "read_at TEXT NOT NULL, PRIMARY KEY(document, kind, size, changed_ns, sha256)) WITHOUT ROWID",
    "CREATE TABLE latest(document TEXT PRIMARY KEY, kind TEXT NOT NULL, size INTEGER NOT NULL, changed_ns INTEGER NOT NULL) WITHOUT ROWID",
    "CREATE VIEW known_files AS SELECT document, kind, size, changed_ns, min(sha256) AS sha256, min(is_whole) AS is_whole, min(read_at) AS checked_at "
    "FROM originals GROUP BY document, kind, size, changed_ns HAVING count(*) = 1",
    LISTED,
    PDFS,
    *(
        f"CREATE TRIGGER originals_{verb.lower()} BEFORE {verb} ON originals BEGIN SELECT RAISE(ABORT, 'an original in the ledger does not change'); END"
        for verb in ("UPDATE", "DELETE")
    ),
)
READABLE = {
    "audit_log": {"id", "action", "target_id", "created_at"},
    "users": {"id", "role", "status", "account_scope", "created_at"},
    "product_access": {"user_id", "product", "status"},
    "items": {"id", "owner_id", "deleted_at", "extra"},
    "item_files": {"item_id", "sha256"},
    "file_editions": {"sha256", "next"},
    "page_cuts": {"sha256", "made"},
    "remarkable_documents": {"id", "status", "item_id", "reason"},
}
FUNCTIONS = {"json_extract", "json_valid", "julianday", "min"}
RECORD = "SELECT target_id, created_at FROM audit_log WHERE action='user.bootstrap_admin' ORDER BY id LIMIT 1"
ACCOUNT = """
SELECT u.id FROM users u WHERE u.id=? AND u.role='admin' AND u.status='active' AND julianday(u.created_at)<=julianday(?)
  AND (u.account_scope='library' OR EXISTS (
    SELECT 1 FROM product_access a WHERE a.user_id=u.id AND a.product='library' AND a.status='granted'))
"""
LINE = """
WITH RECURSIVE line(sha256, step) AS (
  SELECT :sha256, 0
  UNION SELECT e.next, step+1 FROM line JOIN file_editions e USING (sha256) WHERE step<:most
  UNION SELECT c.made, step+1 FROM line JOIN page_cuts c USING (sha256) WHERE step<:most AND c.made IS NOT NULL)
SELECT i.id, min(line.step)=0, i.deleted_at IS NULL
FROM line CROSS JOIN item_files f ON f.sha256=line.sha256 CROSS JOIN items i ON i.id=f.item_id
WHERE i.owner_id=:owner GROUP BY i.id ORDER BY i.id
"""
TIES = """
SELECT d.id, i.id FROM remarkable_documents d JOIN items i ON i.id=d.item_id
WHERE d.status IN ('taken','double') AND i.owner_id=:owner AND i.deleted_at IS NULL
UNION SELECT json_extract(i.extra,'$.remarkable_id'), i.id FROM items i
WHERE i.owner_id=:owner AND i.deleted_at IS NULL AND CASE WHEN json_valid(i.extra) THEN json_extract(i.extra,'$.source')='remarkable' ELSE 0 END
"""
SAME_BYTES = """
SELECT i.id FROM items i JOIN item_files f ON f.item_id=i.id
WHERE i.owner_id=:owner AND i.deleted_at IS NULL AND f.sha256=:sha256 AND (f.page_count IS NULL OR f.page_count>=:page) ORDER BY i.id
"""

Stamp = tuple[int, int, int]


class Refused(ValueError):
    pass


class Changed(Exception):
    pass


class Owner(NamedTuple):
    account: int
    bootstrap: str


class Found(NamedTuple):
    document_id: str
    kind: str
    sha256: str | None = None
    size: int | None = None
    changed_ns: int | None = None
    is_whole: bool = False
    reason: str = ""


class Identity(NamedTuple):
    document_id: str
    kind: str
    verdict: str
    sha256: str | None = None
    size: int | None = None
    item_ids: tuple[str, ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class Audit:
    counts: dict
    identities: tuple[Identity, ...] = field(repr=False)

    def transfers(self) -> dict[str, tuple[str, ...]]:
        return _transfers(self.identities)


def _transfers(identities: tuple[Identity, ...]) -> dict[str, tuple[str, ...]]:
    found = defaultdict(list)
    for one in identities:
        if one.verdict == "absent":
            found[one.sha256].append(one.document_id)
    return {sha256: tuple(documents) for sha256, documents in found.items()}


def _local(path: str | os.PathLike[str]) -> Path:
    try:
        return places.local(path)
    except places.WrongPlace:
        raise Refused("the snapshot and the library must be on a local disk") from None


def _private(path: str | os.PathLike[str]) -> Path:
    try:
        return places.private(path)
    except places.WrongPlace:
        raise Refused("the ledger must be on a local disk and outside each Git checkout") from None


def _stamp(path: str | os.PathLike[str]) -> Stamp | None:
    try:
        said = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    return (said.st_size, said.st_mtime_ns, said.st_ino) if stat.S_ISREG(said.st_mode) else None


def _allow(action: int, one: str | None, two: str | None, *_: object) -> int:
    is_fine = (
        action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE)
        or action == sqlite3.SQLITE_READ and one in READABLE and (not two or two in READABLE[one])
        or action == sqlite3.SQLITE_FUNCTION and two in FUNCTIONS
    )
    return sqlite3.SQLITE_OK if is_fine else sqlite3.SQLITE_DENY


def _way_in(database: Path) -> str | None:
    with database.open("rb") as stream:
        has_log = stream.read(20)[18:] == b"\2\2"
    log, shared = (os.path.exists(f"{database}{ending}") for ending in ("-wal", "-shm"))
    if has_log and not log:
        return "mode=ro&immutable=1"
    return None if has_log and not shared else "mode=ro"


def ask_library[Answer](database: Path, work: Callable[[sqlite3.Connection], Answer]) -> Answer:
    for attempt in range(MOST_TRIES):
        if attempt:
            time.sleep(PAUSE_SECONDS)
        try:
            before = _stamp(database), _way_in(database)
        except OSError:
            raise Refused("the library database cannot be opened") from None
        if not before[1]:
            continue
        answer, trouble = None, None
        try:
            with contextlib.closing(sqlite3.connect(f"{database.as_uri()}?{before[1]}", uri=True, timeout=WAIT_SECONDS, isolation_level=None)) as conn:
                conn.execute("PRAGMA query_only=ON")
                conn.execute("BEGIN")
                conn.set_authorizer(_allow)
                answer = work(conn)
        except sqlite3.DatabaseError as raised:
            trouble = raised
        if "immutable" in before[1] and before != (_stamp(database), _way_in(database)):
            continue
        if trouble:
            raise Refused("the library database cannot be read") from trouble
        return answer
    raise Refused("the library database is not at rest: start the library, or try again later")


def bootstrap_owner(conn: sqlite3.Connection) -> Owner | None:
    record = conn.execute(RECORD).fetchone()
    if not record or not re.fullmatch(r"[0-9]{1,18}", str(record[0])):
        return None
    account = conn.execute(ACCOUNT, (int(record[0]), record[1])).fetchone()
    return Owner(account[0], hashlib.sha256("\n".join(map(str, record)).encode()).hexdigest()) if account else None


def _is_whole(stream: BinaryIO, kind: str, size: int) -> bool:
    if kind == "epub":
        return zipfile.is_zipfile(stream)
    stream.seek(max(0, size - END_BYTES))
    return b"%%EOF" in stream.read(END_BYTES)


def _read(path: Path, kind: str, size: int, changed_ns: int) -> tuple[str, bool]:
    digest, count, block = hashlib.sha256(), 0, memoryview(bytearray(BLOCK_BYTES))
    with path.open("rb", buffering=0) as stream:
        while got := stream.readinto(block):
            digest.update(block[:got])
            count += got
        is_whole = _is_whole(stream, kind, count)
        said = os.fstat(stream.fileno())
    if (count, said.st_size, said.st_mtime_ns) != (size, size, changed_ns):
        raise Changed
    return digest.hexdigest(), is_whole


class Ledger:
    def __init__(self, path: str | os.PathLike[str], write: bool = False):
        self.path = _private(path)
        is_new = not self.path.exists() or self.path.is_file() and not self.path.stat().st_size
        if is_new and not write:
            raise Refused("there is no ledger here: run an audit first")
        if is_new:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.touch(mode=0o600)
        elif not self._is_ours():
            raise Refused("this is not a ledger of this version")
        self.conn = sqlite3.connect(f"{self.path.as_uri()}?mode={'rw' if write else 'ro'}", uri=True, timeout=WAIT_SECONDS, isolation_level=None)
        try:
            if is_new:
                self._create()
            elif write:
                self._renew()
            self.owner = self._owner()
        except sqlite3.DatabaseError as trouble:
            self.conn.close()
            raise Refused("the ledger cannot be read: run an audit again") from trouble

    def __enter__(self) -> Ledger:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self.conn.close()

    def known(self, path: str | os.PathLike[str]) -> str | None:
        path = Path(path)
        kind = path.suffix[1:]
        if kind not in KINDS or not DOCUMENT.fullmatch(path.stem):
            return None
        with contextlib.suppress(OSError):
            if stamp := _stamp(path):
                found = self.digest(path.stem, kind, stamp[0], stamp[1])
                return found[0] if found else None
        return None

    def digest(self, document_id: str, kind: str, size: int, changed_ns: int) -> tuple[str, bool] | None:
        row = self.conn.execute(
            "SELECT sha256, is_whole FROM known_files WHERE document=? AND kind=? AND size=? AND changed_ns=?", (document_id, kind, size, changed_ns)).fetchone()
        return (row[0], bool(row[1])) if row else None

    def exact_pdf(self, document_id: str) -> str | None:
        row = self.conn.execute("SELECT sha256 FROM pdfs WHERE document=?", (document_id,)).fetchone()
        return row[0] if row else None

    def bind(self, owner: Owner) -> None:
        if self.owner is None:
            with self._writing():
                self.conn.executemany("INSERT OR IGNORE INTO facts VALUES(?,?)", [("account", str(owner.account)), ("bootstrap", owner.bootstrap)])
            self.owner = self._owner()
        if self.owner != owner:
            raise Refused("the ledger belongs to the owner of another library")

    def record(self, one: Found) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO originals VALUES(?,?,?,?,?,?,?)",
            (one.document_id, one.kind, one.size, one.changed_ns, one.sha256, one.is_whole, datetime.now(UTC).isoformat(timespec="seconds")))

    def show(self, found: list[Found]) -> None:
        now = {(one.document_id, one.kind, one.size, one.changed_ns) for one in found if one.sha256}
        before = set(self.conn.execute("SELECT document, kind, size, changed_ns FROM latest"))
        if now != before:
            with self._writing():
                self.conn.executemany("DELETE FROM latest WHERE document=?", [(row[0],) for row in before - now])
                self.conn.executemany("INSERT OR REPLACE INTO latest VALUES(?,?,?,?)", now - before)

    def is_replaced(self, one: Found) -> bool:
        return self.conn.execute("SELECT 1 FROM originals WHERE document=? AND is_whole=1 AND sha256<>? LIMIT 1", (one.document_id, one.sha256)).fetchone() is not None

    def _is_ours(self) -> bool:
        try:
            with self.path.open("rb") as stream:
                head = stream.read(72)
        except OSError:
            return False
        return (head[:16], head[60:64], head[68:]) == (b"SQLite format 3\0", VERSION.to_bytes(4), APPLICATION.to_bytes(4))

    def _create(self) -> None:
        with self._writing():
            if self.conn.execute("PRAGMA application_id").fetchone()[0] != APPLICATION:
                for one in (*SCHEMA, f"PRAGMA application_id={APPLICATION}", f"PRAGMA user_version={VERSION}"):
                    self.conn.execute(one)

    def _renew(self) -> None:
        there = dict(self.conn.execute("SELECT name, sql FROM sqlite_master WHERE name IN ('listed','pdfs')"))
        if there != {"listed": LISTED, "pdfs": PDFS}:
            with self._writing():
                for one in ("DROP TABLE IF EXISTS listed", LISTED, "DROP VIEW IF EXISTS pdfs", PDFS):
                    self.conn.execute(one)

    def remembered(self) -> list[Found]:
        rows = self.conn.execute(
            "SELECT k.document, k.kind, k.sha256, k.size, k.changed_ns FROM latest l JOIN known_files k USING (document, kind, size, changed_ns) WHERE k.is_whole=1 "
            "UNION ALL SELECT document, kind, sha256, size, 0 FROM listed")
        return [Found(*row, True) for row in rows]

    def list_again(self, found: Iterable[Found]) -> None:
        now = {(one.document_id, one.kind, one.size, one.sha256) for one in found}
        if now != set(self.conn.execute("SELECT document, kind, size, sha256 FROM listed")):
            with self._writing():
                self.conn.execute("DELETE FROM listed")
                self.conn.executemany("INSERT INTO listed VALUES(?,?,?,?,?)", [(*row, datetime.now(UTC).isoformat(timespec="seconds")) for row in now])

    def _owner(self) -> Owner | None:
        said = dict(self.conn.execute("SELECT name, value FROM facts"))
        return Owner(int(said["account"]), said["bootstrap"]) if said else None

    @contextlib.contextmanager
    def _writing(self) -> Iterator[None]:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.conn.execute("COMMIT")
        except BaseException:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise


class Scan:
    def __init__(self, root: Path, ledger: Ledger, full: bool):
        self.root, self.ledger, self.full = root, ledger, full
        self.read = self.reused = self.generated = 0

    def document(self, name: str) -> Found:
        kind = "unclear"
        try:
            before = self.stamps(name)
            kind = self.kind(name, before)
            if kind not in KINDS:
                return Found(name, kind, reason="unclear" if kind == "unclear" else "")
            self.generated += kind == "epub" and before["pdf"] is not None
            return self.original(name, kind, before)
        except Changed:
            return Found(name, kind, reason="changed")
        except OSError:
            return Found(name, kind, reason="unreadable")

    def original(self, name: str, kind: str, before: dict[str, Stamp | None]) -> Found:
        if not before[kind]:
            return Found(name, kind, reason="missing")
        size, changed_ns, _ = before[kind]
        known = None if self.full else self.ledger.digest(name, kind, size, changed_ns)
        if not known and abs(time.time_ns() - changed_ns) < STILL_NS:
            return Found(name, kind, reason="arriving")
        sha256, is_whole = known or _read(self.root / f"{name}.{kind}", kind, size, changed_ns)
        if self.stamps(name) != before:
            raise Changed
        found = Found(name, kind, sha256, size, changed_ns, is_whole)
        if known:
            self.reused += 1
        else:
            self.ledger.record(found)
            self.read += 1
        return found

    def stamps(self, name: str) -> dict[str, Stamp | None]:
        return {ending: _stamp(self.root / f"{name}.{ending}") for ending in ("content", *KINDS)}

    def kind(self, name: str, stamps: dict[str, Stamp | None]) -> str:
        try:
            said = read_json(self.root / f"{name}.content").get("fileType") or "notebook"
        except Unreadable:
            return "unclear"
        if said == "epub" or said == "pdf" and not stamps["epub"]:
            return said
        return "notebook" if said == "notebook" and not (stamps["pdf"] or stamps["epub"]) else "unclear"


def _judge(conn: sqlite3.Connection, owner: Owner, found: list[Found], replaced: set[str]) -> tuple[Identity, ...] | None:
    if bootstrap_owner(conn) != owner:
        return None
    ties = defaultdict(set)
    for document, item in conn.execute(TIES, {"owner": owner.account}):
        ties[document].add(item)
    seen = {row[0] for row in conn.execute("SELECT id FROM remarkable_documents")} | ties.keys()
    handled = {one.sha256 for one in found if one.sha256 and one.document_id in seen}

    def verdict(one: Found) -> tuple[str, list[str], str]:
        if one.kind == "notebook":
            return "no_original", [], ""
        if not one.sha256:
            return "unsettled", [], one.reason
        rows = conn.execute(LINE, {"sha256": one.sha256, "most": MOST_STEPS, "owner": owner.account}).fetchall()
        if exact := [item for item, is_exact, is_live in rows if is_exact and is_live]:
            return "identical", exact, ""
        if later := [item for item, _, is_live in rows if is_live]:
            return "edition", later, ""
        if one.document_id in ties or one.document_id in replaced:
            return "divergent", sorted(ties.get(one.document_id, ())), ""
        if rows or one.sha256 in handled:
            return "handled", [], ""
        return ("absent", [], "") if one.is_whole else ("unsettled", [], "unfinished")

    said = [(one, *verdict(one)) for one in found]
    return tuple(Identity(one.document_id, one.kind, name, one.sha256, one.size, tuple(items), reason) for one, name, items, reason in said)


def audit(
    snapshot: str | os.PathLike[str], database: str | os.PathLike[str], ledger: str | os.PathLike[str], *, full: bool = False, also: Iterable[Found] = (), is_kept: bool = False,
) -> Audit:
    root, base, place = _local(snapshot), _local(database), _private(ledger)
    if place.is_relative_to(root) or place.is_relative_to(base.parent):
        raise Refused("the ledger must be outside the snapshot and outside the folder of the library database")
    owner = ask_library(base, bootstrap_owner)
    if owner is None:
        raise Refused("the library has no active bootstrap owner")
    try:
        held = Snapshot(root)
    except FileNotFoundError as trouble:
        raise Refused(str(trouble)) from None
    with Ledger(place, write=True) as kept:
        kept.bind(owner)
        scan = Scan(root, kept, full)
        before = kept.remembered() if is_kept else []
        names = [name for name in held.names() if not held.above(name)[1]]
        found = [scan.document(name) for name in names]
        kept.show(found)
        replaced = {one.document_id for one in found if one.sha256 and kept.is_replaced(one)}
        there = {one.document_id for one in found if one.reason != "missing"}
        listed = {one.document_id: one for one in also if one.sha256 and one.document_id not in there}
        now = there | listed.keys()
        kept.list_again([*listed.values(), *{one.document_id: one for one in before if one.document_id not in now}.values()])
        found = [one for one in found if one.document_id not in listed] + list(listed.values())
    identities = ask_library(base, lambda conn: _judge(conn, owner, found, replaced))
    if identities is None:
        raise Refused("the owner of the library changed during the audit")
    kinds, verdicts, reasons = (Counter(getattr(one, name) for one in identities) for name in ("kind", "verdict", "reason"))
    holders = Counter(one.sha256 for one in identities if one.sha256)
    return Audit({
        "documents": len(identities),
        "trashed": len(held.names()) - len(names),
        "broken_records": len(held.broken),
        "kinds": {name: kinds[name] for name in (*KINDS, "notebook", "unclear")},
        "generated_pdfs_ignored": scan.generated,
        "originals_read": scan.read,
        "originals_reused": scan.reused,
        "verdicts": {name: verdicts[name] for name in VERDICTS},
        "unsettled": {name: reasons[name] for name in REASONS},
        "documents_with_shared_bytes": sum(count for count in holders.values() if count > 1),
        "files_to_transfer": len(_transfers(identities)),
    }, identities)


def exact_pdf_link(conn: sqlite3.Connection, ledger: Ledger, member_id: int, document_id: str, source_page: int | None) -> dict | None:
    if type(member_id) is not int or type(source_page) is not int or source_page < 1 or not isinstance(document_id, str):
        return None
    owner = bootstrap_owner(conn)
    if owner is None or owner.account != member_id or ledger.owner != owner:
        return None
    sha256 = ledger.exact_pdf(document_id)
    items = [row[0] for row in conn.execute(SAME_BYTES, {"owner": owner.account, "sha256": sha256, "page": source_page})] if sha256 else []
    return {"itemIds": items, "page": source_page} if items else None


def main(words: list[str] | None = None) -> int:
    top = argparse.ArgumentParser(
        prog="python -m bridge.identity", allow_abbrev=False,
        description="Compare the PDF and EPUB originals of a reMarkable snapshot with the files of the owner in the Library of Babel. Prints counts only.")
    top.add_argument("--snapshot", required=True, help="the folder with the tablet files; it is only read")
    top.add_argument("--database", required=True, help="the database of the Library of Babel; it is only read")
    top.add_argument("--ledger", required=True, help="the private ledger; the only file that is written")
    top.add_argument("--full", action="store_true", help="read all originals again")
    said = top.parse_args(words)
    try:
        found = audit(said.snapshot, said.database, said.ledger, full=said.full)
    except Refused as trouble:
        print(trouble, file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error) as trouble:
        print(f"the audit stopped: {type(trouble).__name__}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("the audit stopped: the next one continues from here", file=sys.stderr)
        return 130
    print(json.dumps(found.counts, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
