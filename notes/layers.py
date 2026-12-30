from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import zlib
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from pathlib import Path

from . import places, readers, sheets, tied, typeset
from .index import NoteIndex, account
from .scan import digest_of
from .scene import Scene, Unreadable
from .snapshot import Snapshot

NAME = "layers.sqlite3"
APPLICATION, VERSION = 0x42504C31, 1
FORMAT, TIED, LOOSE, FREE = 1, 2, 3, 4
STEP = 8
KEPT = ("pdf", "epub", "notebook")
AT_ONCE = 50
SCHEMA = (
    "CREATE TABLE layers(revision TEXT PRIMARY KEY, owner TEXT NOT NULL, format INTEGER NOT NULL, data BLOB NOT NULL) WITHOUT ROWID",
    f"PRAGMA application_id={APPLICATION}", f"PRAGMA user_version={VERSION}",
)
CURRENT = (
    "SELECT d.id AS document, d.kind, d.kind NOT IN ('pdf', 'epub') OR d.kind='pdf' AND g.source_page IS NULL AS is_free, "
    "EXISTS(SELECT 1 FROM passages p WHERE p.revision=r.key AND p.is_current AND p.kind='typed') AS has_type, "
    "g.id AS page, r.id AS revision, r.digest FROM pages g JOIN documents d ON d.key=g.document JOIN revisions r ON r.key=g.revision "
    "WHERE d.owner=? AND d.state='present' AND g.number IS NOT NULL ORDER BY d.id, g.number"
)


def forms(row: sqlite3.Row) -> tuple[int, ...]:
    if row["is_free"]:
        return (FREE,)
    return (FORMAT,) if row["kind"] == "pdf" else (TIED, LOOSE)


def shape(scene: Scene) -> dict:
    strokes = []
    for one in scene.shown:
        moves, last_x, last_y = [], 0, 0
        for (x, y), width in zip(one.points, one.widths, strict=True):
            now_x, now_y = round((x + one.right) * STEP), round((y + one.down) * STEP)
            moves += [now_x - last_x, now_y - last_y, round(width * STEP)]
            last_x, last_y = now_x, now_y
        strokes.append([one.tool, one.paint, moves])
    lit = [[one.colour, one.text, [[round(edge, 2) for edge in box] for box in one.boxes]] for one in scene.highlights if one.boxes]
    return {"old": scene.format in ("3", "5", ""), "strokes": strokes, "lit": lit}


def pack(shaped: dict) -> bytes:
    return zlib.compress(json.dumps(shaped, ensure_ascii=False, separators=(",", ":")).encode(), 6)


@contextlib.contextmanager
def opened(path: Path) -> Iterator[sqlite3.Connection]:
    is_new = not path.exists()
    if is_new:
        path.touch(mode=0o600)
    with contextlib.closing(sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True, timeout=15, isolation_level=None)) as conn:
        if is_new or not path.stat().st_size:
            for one in SCHEMA:
                conn.execute(one)
        if tuple(conn.execute(f"PRAGMA {name}").fetchone()[0] for name in ("application_id", "user_version")) != (APPLICATION, VERSION):
            raise places.WrongPlace("this is not a file with the layers of a tablet")
        conn.execute(sheets.TABLE)
        conn.execute(sheets.PICTURES)
        conn.execute("CREATE TABLE IF NOT EXISTS rules(owner TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID")
        yield conn


class Pages:
    def __init__(self, order: dict[str, int | None], rendering: tied.Rendering | None):
        self.sources, self.rendering = list(order.values()), rendering
        self.at = {page: k for k, page in enumerate(order)}

    def sheet(self, k: int) -> tied.Sheet | None:
        source = self.sources[k]
        return self.rendering.sheet(source) if source is not None and 0 <= source < len(self.rendering) else None

    def words(self, k: int, step: int) -> str:
        k += step
        while 0 <= k < len(self.sources):
            if (sheet := self.sheet(k)) and sheet.text:
                return sheet.text[-tied.AROUND:] if step < 0 else sheet.text[:tied.AROUND]
            k += step
        return ""

    def of(self, page: str) -> tied.Page | None:
        if not self.rendering:
            return None
        k = self.at[page]
        return tied.Page(self.sheet(k) or tied.NOTHING, self.words(k, -1), self.words(k, 1))


def rendering_of(document: str, count: int | None, folders: Sequence[Path]) -> tied.Rendering | None:
    for folder in folders:
        with contextlib.suppress(ImportError, OSError, ValueError, RuntimeError):
            found = tied.Rendering(folder / f"{document}.pdf")
            if len(found) == count:
                return found
            found.close()
    return None


def renew_paper(conn: sqlite3.Connection, owner: str, snapshot: Snapshot | None, rows: Sequence[sqlite3.Row]) -> None:
    held: dict[str, dict[str, str]] = {}
    for document in {row["document"] for row in rows}:
        with contextlib.suppress(KeyError, ValueError, TypeError, AttributeError, OSError, Unreadable):
            held[document] = snapshot.templates(document)
    changes = [(paper, row["revision"], owner, paper) for row in rows if (paper := held.get(row["document"], {}).get(row["page"])) is not None]
    conn.execute("BEGIN IMMEDIATE")
    conn.executemany("UPDATE sheets SET template=? WHERE revision=? AND owner=? AND template<>?", changes)
    conn.execute("COMMIT")


def renew_pictures(conn: sqlite3.Connection, owner: str, snapshot: Snapshot | None, rows: Sequence[sqlite3.Row]) -> int:
    places_of, found = {row["revision"]: (row["document"], row["page"]) for row in rows}, []
    for revision, name in conn.execute("SELECT revision, name FROM pictures WHERE owner=? AND data IS NULL", (owner,)).fetchall():
        with contextlib.suppress(KeyError, OSError, Unreadable):
            if data := snapshot.picture(*places_of[revision], name):
                found.append((data, revision, name))
    conn.execute("BEGIN IMMEDIATE")
    conn.executemany("UPDATE pictures SET data=? WHERE revision=? AND name=?", found)
    conn.execute("COMMIT")
    return len(found)


def rules() -> str:
    return f"{typeset.rules()} {sheets.RULES}"


def renew(index: NoteIndex, folder: str | os.PathLike[str], owner: str, renderings: Sequence[Path] = ()) -> dict[str, int]:
    owner, root, counts = account(owner), places.local(folder), Counter(kept=0, made=0, waiting=0, removed=0)
    wanted = defaultdict(list)
    current = index.conn.execute(CURRENT, (owner,)).fetchall()
    with opened(index.path.with_name(NAME)) as conn:
        there = {row[0]: row[1] for row in conn.execute("SELECT revision, format FROM layers WHERE owner=?", (owner,))}
        typeset.learn(index.path.with_name(typeset.PAIRS_NAME))
        rules_now = rules()
        rules_then = conn.execute("SELECT value FROM rules WHERE owner=?", (owner,)).fetchone()
        is_older = rules_then is None or rules_then[0] != rules_now
        for row in current:
            is_loose = there.get(row["revision"]) == LOOSE and any((one / f"{row['document']}.pdf").is_file() for one in renderings)
            if there.get(row["revision"]) in forms(row) and not is_loose and not (is_older and (row["is_free"] or row["has_type"])):
                counts["kept"] += 1
            else:
                wanted[row["document"]].append(row)
        made, laid, hung, reader, snapshot = [], [], [], readers.chosen(), Snapshot(root, KEPT) if current else None

        def write() -> None:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany("INSERT OR REPLACE INTO layers VALUES(?,?,?,?)", made)
            conn.executemany("INSERT OR REPLACE INTO sheets VALUES(?,?,?,?,?,?,?,?,?)", laid)
            conn.executemany("INSERT OR IGNORE INTO pictures VALUES(?,?,?,NULL)", hung)
            conn.execute("COMMIT")
            counts["made"] += len(made)
            for one in (made, laid, hung):
                one.clear()

        for document, rows in wanted.items():
            try:
                held, (order, count) = {page.id: page for page in snapshot.document(document).pages}, snapshot.order(document)
            except (KeyError, ValueError, TypeError, AttributeError, OSError, RecursionError, Unreadable):
                counts["waiting"] += len(rows)
                continue
            is_epub = rows[0]["kind"] == "epub"
            rendering = rendering_of(document, count, renderings) if is_epub else None
            around = Pages(order, rendering)
            for row in rows:
                form = FREE if row["is_free"] else TIED if rendering else LOOSE if is_epub else FORMAT
                if there.get(row["revision"]) == form and not (is_older and (row["is_free"] or row["has_type"])):
                    counts["kept"] += 1
                    continue
                try:
                    data = {name: part.read() for name, part in held[row["page"]].parts.items()}
                    if digest_of(data) != row["digest"]:
                        raise Unreadable("the page is another version now")
                    scene = readers.read_page(reader, data)
                    if form == FREE:
                        size = sheets.size_of(scene)
                        whole = {**shape(scene), "rows": sheets.rows_of(scene), "pictures": sheets.pictures_of(scene)}
                        hung += [(row["revision"], one.name, owner) for one in scene.pictures]
                        laid.append((row["revision"], owner, "", *size, sheets.small(scene)))
                    else:
                        whole = tied.shape(scene, around.of(row["page"])) if is_epub else shape(scene)
                    made.append((row["revision"], owner, form, pack(whole)))
                except (KeyError, OSError, ValueError, TypeError, ArithmeticError, RecursionError, RuntimeError, Unreadable):
                    counts["waiting"] += 1
            if rendering:
                rendering.close()
            if len(made) >= AT_ONCE:
                write()
        if made:
            write()
        gone = there.keys() - {row["revision"] for row in current}
        if gone:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany("DELETE FROM layers WHERE revision=? AND owner=?", [(one, owner) for one in gone])
            conn.executemany("DELETE FROM sheets WHERE revision=? AND owner=?", [(one, owner) for one in gone])
            conn.executemany("DELETE FROM pictures WHERE revision=? AND owner=?", [(one, owner) for one in gone])
            conn.execute("COMMIT")
        counts["removed"] = len(gone)
        if not counts["waiting"]:
            conn.execute("INSERT OR REPLACE INTO rules VALUES(?,?)", (owner, rules_now))
        renew_paper(conn, owner, snapshot, [row for row in current if row["is_free"]])
        if hung_now := renew_pictures(conn, owner, snapshot, current):
            counts["pictures"] = hung_now
    return dict(counts)
