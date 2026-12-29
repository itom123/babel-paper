from __future__ import annotations

import json
import os
import re
import shutil
import time
from collections.abc import Callable
from pathlib import Path

from notes import places

from . import originals
from .collect import NAME, UUID, Local, Tablet, collect, known
from .identity import ask_library, bootstrap_owner

ORIGINALS = "/bin/bash /home/root/babel-library/originals.sh"
OLD_SECONDS = 7 * 24 * 3600


def keep(path: Path, text: str) -> None:
    made = path.with_name(f".{path.name}.new")
    made.write_text(text, encoding="ascii", newline="\n")
    os.replace(made, path)


class Routes:
    def __init__(self, windows: Path, mirror: Path, books: Path, inbox: Path, listing: Path, database: Path):
        for one in (mirror, books, inbox, listing):
            places.apart(one.resolve(), windows.resolve())
        self.windows, self.mirror, self.books, self.inbox, self.listing, self.database = windows, mirror, books, inbox, listing, database
        self.unsure = listing.with_name("over-wifi.json")

    def notes(self, run: Callable[[str, bytes], bytes] | None) -> dict[str, dict[str, int]]:
        unsure = self.read_unsure()
        before = set(unsure)
        said = {"windows": collect(Local(self.windows), self.mirror, unsure=unsure)}
        try:
            if (self.inbox / "notes").is_dir():
                said["wifi"] = collect(Local(self.inbox / "notes"), self.mirror, is_tablet=True, unsure=unsure)
            if run:
                said["usb"] = collect(Tablet(run), self.mirror, is_first_voice=True, unsure=unsure)
        finally:
            if unsure != before:
                keep(self.unsure, json.dumps(sorted(unsure)))
        return said

    def read_unsure(self) -> set[str]:
        try:
            return {one for one in json.loads(self.unsure.read_text(encoding="ascii")) if re.fullmatch(UUID, one)}
        except (OSError, ValueError, TypeError):
            return set()

    def list_originals(self, run: Callable[[str, bytes], bytes] | None) -> list[originals.Original]:
        sent = self.inbox / "originals.txt"
        text = run(ORIGINALS, b"").decode("ascii", "replace") if run else ""
        if not originals.listed(text) and sent.is_file() and (not self.listing.is_file() or sent.stat().st_mtime_ns > self.listing.stat().st_mtime_ns):
            text = sent.read_text(encoding="ascii", errors="replace")
        if found := originals.listed(text):
            keep(self.listing, "".join(f"{one.document} {one.kind} {one.size} {one.changed} {one.sha256}\n" for one in found.values()))
        held = self.listing.read_text(encoding="ascii") if self.listing.is_file() else ""
        return originals.not_in(self.windows, originals.listed(held))

    def bring(self, rows: list[originals.Original], pour: Callable[[str, Path], None] | None) -> dict[str, int]:
        owner = ask_library(self.database, bootstrap_owner)
        if owner is None:
            return {}
        chosen = ask_library(self.database, lambda conn: originals.wanted(conn, owner, rows))

        def fetch(name: str, place: Path) -> None:
            mark = self.books / f"{name.split('.')[0]}{originals.OVER_WIFI}"
            if pour:
                pour(name, place)
                mark.unlink(missing_ok=True)
            elif (self.inbox / "books" / name).is_file():
                mark.touch()
                shutil.copyfile(self.inbox / "books" / name, place)
            else:
                raise FileNotFoundError(name)

        said = originals.bring(chosen, self.mirror, self.books, fetch) if chosen else {}
        if self.books.is_dir():
            said["finished"] = ask_library(self.database, lambda conn: originals.tidy(self.books, self.windows, conn))
            said["described"] = originals.describe_again(self.mirror, self.books)
        return {**said, "clean": self.clean()}

    def clean(self) -> int:
        held = list((self.inbox / "books").glob("*.*"))
        settled = ask_library(self.database, lambda conn: {row[0] for row in conn.execute("SELECT id FROM remarkable_documents WHERE status NOT IN ('waiting','scan','gone')")}) if held else set()
        late = time.time() - OLD_SECONDS
        gone = [path for path in held if path.stem in settled]
        gone += [path for path in (self.inbox / "parts").glob("*") if path.is_file() and path.stat().st_mtime < late]
        notes = self.inbox / "notes"
        for about in notes.glob("*.metadata"):
            sent, there = known(about), known(self.mirror / about.name)
            if about.stat().st_mtime < late and (sent is None or there is not None and there >= sent):
                gone += [path for path in notes.glob(f"{about.stem}*/*") if NAME.fullmatch(path.relative_to(notes).as_posix())]
                gone += [path for path in notes.glob(f"{about.stem}.*") if path.is_file()]
        for path in gone:
            path.unlink(missing_ok=True)
        return len(gone)
