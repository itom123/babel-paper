from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from . import places
from .index import NoteIndex, NotFound
from .strokes import Reading

FORMAT = "babel-paper-readings/1"
MOST_BYTES = 64 * 1024 * 1024


class Taken(NamedTuple):
    added: int
    same: int
    problems: tuple[tuple[int, str], ...]


def hand_out(index: NoteIndex, owner: str, folder: str | os.PathLike[str], *, document: str | None = None, limit: int = 50) -> int:
    target = places.private(folder)
    held = index.waiting_ink(owner=owner, document=document, limit=limit)
    target.mkdir(parents=True, exist_ok=True)
    for ink in held:
        data = ink.as_json().encode()
        (target / f"{ink.digest}.json").write_bytes(data)
        index.handed_out(owner, ink.digest, hashlib.sha256(data).hexdigest())
    return len(held)


def one_reading(index: NoteIndex, owner: str, said: dict, one: object) -> bool:
    if not isinstance(one, dict) or not all(isinstance(one.get(name), str) for name in ("ink", "input_sha256", "text")):
        raise ValueError("a reading needs ink, input_sha256 and text")
    if not index.was_handed_out(owner, one["ink"], one["input_sha256"]):
        raise ValueError("this ink was not handed out like this")
    made_at = one.get("made_at")
    if made_at is not None and (not isinstance(made_at, str) or datetime.fromisoformat(made_at).tzinfo is None):
        raise ValueError("made_at needs a time with its zone")
    reading = Reading(one["text"], said["engine"], said["engine_version"], one.get("language") or said.get("language") or "", one.get("confidence"), one["input_sha256"])
    return index.add_reading(owner, one["ink"], reading, method="offline", made_at=made_at)


def take_in(index: NoteIndex, owner: str, file: str | os.PathLike[str]) -> Taken:
    path = Path(file)
    if path.stat().st_size > MOST_BYTES:
        raise ValueError("the file is too large")
    said = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(said, dict) or said.get("format") != FORMAT or not isinstance(said.get("readings"), list):
        raise ValueError(f"the file must say its format, {FORMAT}, and hold a list of readings")
    if not all(isinstance(said.get(name), str) for name in ("engine", "engine_version")):
        raise ValueError("the file must name the engine and its version")
    added, problems = 0, []
    for at, one in enumerate(said["readings"]):
        try:
            added += one_reading(index, owner, said, one)
        except (NotFound, TypeError, ValueError) as trouble:
            problems.append((at, str(trouble)))
    return Taken(added, len(said["readings"]) - added - len(problems), tuple(problems))
