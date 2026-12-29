from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

from . import originals
from .collect import Local, Tablet, collect
from .identity import ask_library, bootstrap_owner

ORIGINALS = "/bin/bash /home/root/babel-library/originals.sh"


def keep(path: Path, text: str) -> None:
    made = path.with_name(f".{path.name}.new")
    made.write_text(text, encoding="ascii", newline="\n")
    os.replace(made, path)


class Routes:
    def __init__(self, windows: Path, mirror: Path, books: Path, inbox: Path, listing: Path, database: Path):
        self.windows, self.mirror, self.books, self.inbox, self.listing, self.database = windows, mirror, books, inbox, listing, database

    def notes(self, run: Callable[[str, bytes], bytes] | None) -> dict[str, dict[str, int]]:
        said = {"windows": collect(Local(self.windows), self.mirror)}
        if (self.inbox / "notes").is_dir():
            said["wifi"] = collect(Local(self.inbox / "notes"), self.mirror)
        if run:
            said["usb"] = collect(Tablet(run), self.mirror, is_first_voice=True)
        return said

    def list_originals(self, run: Callable[[str, bytes], bytes] | None) -> list[originals.Original]:
        sent = self.inbox / "originals.txt"
        text = run(ORIGINALS, b"").decode("ascii", "replace") if run else ""
        if not originals.listed(text) and sent.is_file() and (not self.listing.is_file() or sent.stat().st_mtime_ns > self.listing.stat().st_mtime_ns):
            text = sent.read_text(encoding="ascii", errors="replace")
        if originals.listed(text):
            keep(self.listing, text)
        held = self.listing.read_text(encoding="ascii") if self.listing.is_file() else ""
        return originals.not_in(self.windows, originals.listed(held))

    def bring(self, rows: list[originals.Original], pour: Callable[[str, Path], None] | None) -> dict[str, int]:
        owner = ask_library(self.database, bootstrap_owner)
        if owner is None:
            return {}
        chosen = ask_library(self.database, lambda conn: originals.wanted(conn, owner, rows))

        def fetch(name: str, place: Path) -> None:
            if (self.inbox / "books" / name).is_file():
                shutil.copyfile(self.inbox / "books" / name, place)
            elif pour:
                pour(name, place)
            else:
                raise FileNotFoundError(name)

        said = originals.bring(chosen, self.mirror, self.books, fetch) if chosen else {}
        if self.books.is_dir():
            said["finished"] = ask_library(self.database, lambda conn: originals.tidy(self.books, self.windows, conn))
        return {**said, "clean": self.clean()}

    def clean(self) -> int:
        held = list((self.inbox / "books").glob("*.*"))
        settled = ask_library(self.database, lambda conn: {row[0] for row in conn.execute("SELECT id FROM remarkable_documents WHERE status NOT IN ('waiting','scan','gone')")}) if held else set()
        gone = [path for path in held if path.stem in settled]
        for path in gone:
            path.unlink()
        return len(gone)
