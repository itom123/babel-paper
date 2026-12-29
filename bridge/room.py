from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from datetime import date
from pathlib import Path

from .identity import LINE, MOST_STEPS, ask_library, bootstrap_owner

NEW = "0 New, not judged yet"
REASONS = "Why these are here.txt"
MOST_NAME = 100
FILES = (
    "SELECT k.document, k.kind, k.sha256 FROM latest l JOIN known_files k USING (document, kind, size, changed_ns) WHERE k.is_whole=1 "
    "UNION SELECT document, kind, sha256 FROM listed ORDER BY 1"
)


def named(title: str, taken: Callable[[str], bool], kind: str) -> str:
    plain = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", title)
    plain = " ".join(re.sub(rf"\.{kind}$", "", plain, flags=re.I).split())[:MOST_NAME].strip(" .") or "Untitled"
    count, name = 1, f"{plain}.{kind}"
    while taken(name):
        count += 1
        name = f"{plain} ({count}).{kind}"
    return name


def title_of(mirror: Path, document: str) -> str:
    try:
        return str(json.loads((mirror / f"{document}.metadata").read_text(encoding="utf-8")).get("visibleName") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def sum_of(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def left_out(conn: sqlite3.Connection) -> dict[str, str]:
    return {row[0]: row[1] or "" for row in conn.execute("SELECT id, reason FROM remarkable_documents WHERE status='left_out'")}


def has(conn: sqlite3.Connection, owner: int, sha256: str) -> bool:
    return any(row[2] for row in conn.execute(LINE, {"sha256": sha256, "most": MOST_STEPS, "owner": owner}))


def fill(room: Path, seen: Path, ledger: Path, database: Path, sources: Sequence[Path], mirror: Path) -> int:
    owner = ask_library(database, bootstrap_owner)
    reasons = ask_library(database, left_out)
    if owner is None or not reasons:
        return 0
    known = set(json.loads(seen.read_text(encoding="ascii"))) if seen.is_file() else set()
    with closing(sqlite3.connect(f"{ledger.resolve().as_uri()}?mode=ro", uri=True)) as conn:
        files = [row for row in conn.execute(FILES) if row[0] in reasons and row[2] not in known]
    brought = 0
    for document, kind, sha256 in files:
        source = next((path for root in sources if (path := root / f"{document}.{kind}").is_file()), None)
        if sha256 in known or source is None or ask_library(database, lambda conn, sha256=sha256: has(conn, owner.account, sha256)):
            continue
        place = room / NEW
        place.mkdir(parents=True, exist_ok=True)
        title = title_of(mirror, document) or document
        target = place / named(title, lambda name, place=place: (place / name).exists(), kind)
        made = target.with_name(f".{document}.arriving")
        shutil.copyfile(source, made)
        if sum_of(made) != sha256:
            made.unlink()
            continue
        os.replace(made, target)
        with (place / REASONS).open("a", encoding="utf-8") as out:
            out.write(f"{date.today().isoformat()}  {target.name}  -  {reasons[document] or 'the library could not tell what it is'}\n")
        known.add(sha256)
        kept = seen.with_name(f".{seen.name}.new")
        kept.write_text(json.dumps(sorted(known)), encoding="ascii")
        os.replace(kept, seen)
        brought += 1
    return brought
