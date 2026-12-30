from __future__ import annotations

import json
import os
import re
import shutil
import time
from collections.abc import Callable, Collection
from pathlib import Path

from notes import places

from . import originals
from .collect import UUID, Local, Tablet, collect, drop_gone, is_wanted, known
from .identity import ask_library, bootstrap_owner

ORIGINALS = "/bin/bash /home/root/babel-library/originals.sh"
IN_LIBRARY = (
    "SELECT d.id FROM remarkable_documents d LEFT JOIN items i ON i.id=d.item_id "
    "WHERE d.status NOT IN ('left_out','gone') AND (d.item_id IS NULL OR i.id IS NOT NULL AND i.deleted_at IS NULL)"
)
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
        self.unsure, self.absent = listing.with_name("over-wifi.json"), listing.with_name("absent.json")

    def notes(self, run: Callable[[str, bytes], bytes] | None) -> dict[str, dict[str, int]]:
        unsure, settled = self.read_unsure()
        before, gone, books, waiting = (set(unsure), set(settled)), set(), self.in_library(), self.read_waiting()
        waited = dict(waiting)
        said = {"windows": collect(Local(self.windows), self.mirror, unsure=unsure)}
        try:
            if (self.inbox / "notes").is_dir():
                said["wifi"] = collect(Local(self.inbox / "notes"), self.mirror, is_tablet=True, unsure=unsure)
            if dropped := self.follow_list(books, waiting):
                gone |= dropped
                said.setdefault("wifi", {})["gone"] = len(dropped)
            if run:
                said["usb"] = collect(Tablet(run), self.mirror, is_first_voice=True, unsure=unsure, settled=settled, gone=gone, books=books, waiting=waiting)
        finally:
            for document in (settled - before[1]) | gone:
                self.drop_notes(document)
            if waiting != waited:
                keep(self.absent, json.dumps(waiting))
            if (unsure, settled) != before:
                self.write_unsure(unsure, settled)
        return said

    def in_library(self) -> set[str]:
        return ask_library(self.database, lambda conn: {row[0] for row in conn.execute(IN_LIBRARY)})

    def read_waiting(self) -> dict[str, float]:
        try:
            said = json.loads(self.absent.read_text(encoding="ascii"))
            return {name: float(when) for name, when in said.items() if re.fullmatch(UUID, name)}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def follow_list(self, books: Collection[str], waiting: dict[str, float]) -> set[str]:
        listing = self.inbox / "documents.txt"
        if not listing.is_file():
            return set()
        there = {line for line in listing.read_text(encoding="ascii", errors="replace").split() if re.fullmatch(UUID, line)}
        return drop_gone(self.mirror, there, listing.stat().st_mtime_ns, books, waiting)

    def drop_notes(self, document: str) -> None:
        for path in self.sent_of(document):
            path.unlink(missing_ok=True)

    def sent_of(self, document: str) -> list[Path]:
        notes = self.inbox / "notes"
        return [
            path for pattern in (f"{document}.*", f"{document}/*", f"{document}/*/*", f"{document}.highlights/*") for path in notes.glob(pattern)
            if path.is_file() and is_wanted(path.relative_to(notes).as_posix())]

    def write_unsure(self, unsure: set[str], settled: set[str]) -> None:
        keep(self.unsure, json.dumps({"unsure": sorted(unsure), "settled": sorted(settled)}))

    def settled(self) -> set[str]:
        return self.read_unsure()[1]

    def is_scanned(self) -> None:
        unsure, settled = self.read_unsure()
        if settled:
            self.write_unsure(unsure, set())

    def read_unsure(self) -> tuple[set[str], set[str]]:
        try:
            said = json.loads(self.unsure.read_text(encoding="ascii"))
            unsure, settled = ({one for one in said[name] if re.fullmatch(UUID, one)} for name in ("unsure", "settled"))
            return unsure, settled
        except (OSError, ValueError, TypeError, KeyError):
            return set(), set()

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
            sent, there, files = known(about), known(self.mirror / about.name), self.sent_of(about.stem)
            if (sent is None or there is not None and there >= sent) and all(path.stat().st_mtime < late for path in files):
                gone += files
        for path in gone:
            path.unlink(missing_ok=True)
        return len(gone)
