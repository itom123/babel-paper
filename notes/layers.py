from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import zlib
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path

from . import places, readers
from .index import NoteIndex, account
from .scan import digest_of
from .scene import Scene, Unreadable
from .snapshot import Snapshot

NAME = "layers.sqlite3"
APPLICATION, VERSION = 0x42504C31, 1
FORMAT = 1
STEP = 8
AT_ONCE = 50
SCHEMA = (
    "CREATE TABLE layers(revision TEXT PRIMARY KEY, owner TEXT NOT NULL, format INTEGER NOT NULL, data BLOB NOT NULL) WITHOUT ROWID",
    f"PRAGMA application_id={APPLICATION}", f"PRAGMA user_version={VERSION}",
)
CURRENT = (
    "SELECT d.id AS document, g.id AS page, r.id AS revision, r.digest FROM pages g JOIN documents d ON d.key=g.document JOIN revisions r ON r.key=g.revision "
    "WHERE d.owner=? AND d.kind='pdf' AND d.state='present' AND g.number IS NOT NULL AND g.source_page IS NOT NULL ORDER BY d.id, g.number"
)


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


def pack(scene: Scene) -> bytes:
    return zlib.compress(json.dumps(shape(scene), ensure_ascii=False, separators=(",", ":")).encode(), 6)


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
        yield conn


def renew(index: NoteIndex, folder: str | os.PathLike[str], owner: str) -> dict[str, int]:
    owner, root, counts = account(owner), places.local(folder), Counter(kept=0, made=0, waiting=0, removed=0)
    wanted = defaultdict(list)
    current = index.conn.execute(CURRENT, (owner,)).fetchall()
    with opened(index.path.with_name(NAME)) as conn:
        there = {row[0]: row[1] for row in conn.execute("SELECT revision, format FROM layers WHERE owner=?", (owner,))}
        for row in current:
            if there.get(row["revision"]) == FORMAT:
                counts["kept"] += 1
            else:
                wanted[row["document"]].append(row)
        made, reader, snapshot = [], readers.chosen(), Snapshot(root) if wanted else None

        def write() -> None:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany("INSERT OR REPLACE INTO layers VALUES(?,?,?,?)", made)
            conn.execute("COMMIT")
            counts["made"] += len(made)
            made.clear()

        for document, rows in wanted.items():
            try:
                held = {page.id: page for page in snapshot.document(document).pages}
            except (KeyError, ValueError, TypeError, AttributeError, OSError, RecursionError, Unreadable):
                counts["waiting"] += len(rows)
                continue
            for row in rows:
                try:
                    data = {name: part.read() for name, part in held[row["page"]].parts.items()}
                    if digest_of(data) != row["digest"]:
                        raise Unreadable("the page is another version now")
                    made.append((row["revision"], owner, FORMAT, pack(readers.read_page(reader, data))))
                except (KeyError, OSError, ValueError, TypeError, ArithmeticError, RecursionError, Unreadable):
                    counts["waiting"] += 1
            if len(made) >= AT_ONCE:
                write()
        if made:
            write()
        gone = there.keys() - {row["revision"] for row in current}
        if gone:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany("DELETE FROM layers WHERE revision=? AND owner=?", [(one, owner) for one in gone])
            conn.execute("COMMIT")
        counts["removed"] = len(gone)
    return dict(counts)
