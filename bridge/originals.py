from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import NamedTuple

from notes.snapshot import Snapshot

from .collect import UUID, put
from .identity import KINDS, LINE, MOST_STEPS, Changed, Found, Owner, _is_whole

ROW = re.compile(rf"({UUID}) (pdf|epub) (\d{{1,15}}) (\d{{1,12}}) ([0-9a-f]{{64}})")
MOST_ROWS = 100_000
BLOCK_BYTES = 1024 * 1024
DAY = 24 * 3600
OVER_WIFI = ".over-wifi"
WAITS = ("waiting", "scan", "gone")


class Original(NamedTuple):
    document: str
    kind: str
    size: int
    changed: int
    sha256: str

    @property
    def name(self) -> str:
        return f"{self.document}.{self.kind}"


def listed(text: str) -> dict[str, Original]:
    found = {}
    for line in text.splitlines()[:MOST_ROWS]:
        if (said := ROW.fullmatch(line.strip())) and int(said[4]) <= time.time() + DAY:
            found[said[1]] = Original(said[1], said[2], int(said[3]), int(said[4]), said[5])
    return found


def not_in(snapshot: Path, found: Mapping[str, Original]) -> list[Original]:
    return [one for one in found.values() if not any((snapshot / f"{one.document}.{kind}").is_file() for kind in KINDS)]


def as_found(rows: Iterable[Original]) -> list[Found]:
    return [Found(one.document, one.kind, one.sha256, one.size, one.changed * 10**9, True) for one in rows]


def wanted(conn: sqlite3.Connection, owner: Owner, rows: Iterable[Original]) -> list[Original]:
    status = dict(conn.execute("SELECT id, status FROM remarkable_documents"))
    chosen, sums = [], set()
    for one in sorted(rows):
        if status.get(one.document, "waiting") not in WAITS or one.sha256 in sums:
            continue
        if conn.execute(LINE, {"sha256": one.sha256, "most": MOST_STEPS, "owner": owner.account}).fetchone():
            continue
        sums.add(one.sha256)
        chosen.append(one)
    return chosen


def check(path: Path, one: Original) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(BLOCK_BYTES):
            digest.update(block)
        if stream.tell() != one.size or digest.hexdigest() != one.sha256 or not _is_whole(stream, one.kind, one.size):
            raise Changed


def about(mirror: Snapshot, document: str) -> list[str]:
    names, at = [f"{document}.metadata", f"{document}.content"], document
    while (at := str(mirror.about.get(at, {}).get("parent") or "")) in mirror.about and f"{at}.metadata" not in names:
        names.append(f"{at}.metadata")
    return names[::-1]


def describe(mirror: Snapshot, books: Path, document: str) -> int:
    return sum(put(books / name, (mirror.root / name).read_bytes(), (mirror.root / name).stat().st_mtime_ns) for name in about(mirror, document) if (mirror.root / name).is_file())


def describe_again(mirror: Path, books: Path) -> int:
    held = Snapshot(mirror)
    return sum(describe(held, books, path.stem) for kind in KINDS for path in books.glob(f"*.{kind}") if path.stem in held.about)


def bring(rows: Iterable[Original], mirror: Path, books: Path, pour: Callable[[str, Path], None]) -> dict[str, int]:
    counts, held = Counter(brought=0, there=0, waiting=0), Snapshot(mirror)
    books.mkdir(parents=True, exist_ok=True, mode=0o700)
    for one in rows:
        if one.document not in held.about or held.above(one.document)[1] or not (mirror / f"{one.document}.content").is_file():
            counts["waiting"] += 1
            continue
        place = books / one.name
        if place.is_file() and place.stat().st_size == one.size:
            counts["there"] += 1
        else:
            handle, name = tempfile.mkstemp(dir=books, prefix=".arriving-")
            os.close(handle)
            try:
                pour(one.name, Path(name))
                check(Path(name), one)
                os.replace(name, place)
                counts["brought"] += 1
            except (Changed, OSError):
                counts["waiting"] += 1
                continue
            finally:
                Path(name).unlink(missing_ok=True)
        describe(held, books, one.document)
    return dict(counts)


def tidy(books: Path, snapshot: Path, conn: sqlite3.Connection) -> int:
    done = {row[0] for row in conn.execute("SELECT id FROM remarkable_documents WHERE status IN ('taken','double')")}
    gone = 0
    for path in [path for kind in KINDS for path in books.glob(f"*.{kind}")]:
        if path.stem in done or any((snapshot / f"{path.stem}.{kind}").is_file() for kind in KINDS):
            for name in (path.name, f"{path.stem}.content", f"{path.stem}.metadata", f"{path.stem}{OVER_WIFI}"):
                (books / name).unlink(missing_ok=True)
            gone += 1
    return gone
