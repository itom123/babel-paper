from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path

from . import markdown, offline
from .index import KINDS, NoteIndex, NotFound
from .readers import CHOICES
from .scan import scan

INDEX, OWNER = "BABEL_NOTES_INDEX", "BABEL_NOTES_OWNER"
READS = {"status", "documents", "pages", "search", "shares"}


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="python -m notes", description="Keep reMarkable notes in a private index on this computer.")
    top.add_argument("--index", default=os.environ.get(INDEX), help=f"the index file (or {INDEX})")
    top.add_argument("--owner", default=os.environ.get(OWNER), help=f"the account that owns the notes (or {OWNER})")
    does = top.add_subparsers(dest="does", required=True)
    one = does.add_parser("scan", help="read a snapshot folder of a tablet")
    one.add_argument("folder")
    one.add_argument("--source", default="tablet", help="a name for the tablet")
    one.add_argument("--reader", choices=CHOICES, default="auto")
    one.add_argument("--full", action="store_true", help="read all pages again and take this folder as the truth")
    one.add_argument("--part", action="store_true", help="the folder holds only some documents: mark none as missing")
    does.add_parser("status", help="count documents, pages and ink")
    does.add_parser("documents", help="list the documents")
    one = does.add_parser("pages", help="list the pages of a document with their revisions")
    one.add_argument("document")
    one = does.add_parser("search", help="find notes that hold all the words")
    one.add_argument("words", nargs="+")
    one.add_argument("--kind", action="append", choices=KINDS, default=[])
    one.add_argument("--document")
    one.add_argument("--limit", type=int, default=20)
    one.add_argument("--offset", type=int, default=0)
    one.add_argument("--viewer", help="search as this account, to check what it can see")
    for name, about in (("share", "let one account read one revision"), ("withdraw", "end the share of a page")):
        one = does.add_parser(name, help=about)
        one.add_argument("revision")
        one.add_argument("reader")
    does.add_parser("shares", help="list what is shared")
    inks = does.add_parser("ink", help="read handwriting offline").add_subparsers(dest="ink", required=True)
    one = inks.add_parser("out", help="write waiting ink to a private folder")
    one.add_argument("folder")
    one.add_argument("--document")
    one.add_argument("--limit", type=int, default=50)
    one = inks.add_parser("in", help="take in the readings of an offline program")
    one.add_argument("file")
    one = inks.add_parser("write", help="give your own text for the ink of a page, from standard input")
    one.add_argument("digest")
    exports = does.add_parser("export", help="write chosen documents to a Markdown folder").add_subparsers(dest="export", required=True)
    one = exports.add_parser("on", help="choose a document and its folder")
    one.add_argument("document")
    one.add_argument("folder")
    one = exports.add_parser("off", help="stop the export of a document; its file stays")
    one.add_argument("document")
    exports.add_parser("run", help="write the chosen documents")
    return top


def work(index: NoteIndex, said: argparse.Namespace) -> object:
    owner = said.owner
    match said.does:
        case "scan":
            report = asdict(scan(index, said.folder, owner, source=said.source, full=said.full, part=said.part, reader=said.reader))
            return {**report, "problems": [one._asdict() for one in report["problems"]]}
        case "status":
            return index.summary(owner=owner)
        case "documents":
            return index.documents(owner=owner)
        case "pages":
            return index.pages(said.document, owner=owner)
        case "search":
            viewer = owner if said.viewer is None else said.viewer
            found = index.search(" ".join(said.words), viewer=viewer, kinds=said.kind, document=said.document, limit=said.limit, offset=said.offset)
            return {"total": found.total, "hits": [hit._asdict() for hit in found.hits]}
        case "share":
            return {"shared_notes": index.share(owner, said.revision, said.reader)}
        case "withdraw":
            return {"withdrawn": index.withdraw(owner, said.revision, said.reader)}
        case "shares":
            return [one._asdict() for one in index.shares(owner=owner)]
        case "ink":
            if said.ink == "out":
                return {"handed_out": offline.hand_out(index, owner, said.folder, document=said.document, limit=said.limit)}
            if said.ink == "in":
                return offline.take_in(index, owner, said.file)._asdict()
            return {"changed": index.correct_ink(owner, said.digest, sys.stdin.read())}
    if said.export == "on":
        markdown.turn_on(index, owner, said.document, said.folder)
        return {"export": "on"}
    if said.export == "off":
        return {"stopped": markdown.turn_off(index, owner, said.document)}
    return [one._asdict() for one in markdown.export(index, owner)]


def main(words: list[str] | None = None) -> int:
    top = parser()
    said = top.parse_args(words)
    for name in ("index", "owner"):
        if not getattr(said, name):
            top.error(f"--{name} is needed")
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    if said.does != "scan" and not Path(said.index).exists():
        print("there is no notes index here: scan first", file=sys.stderr)
        return 1
    try:
        with NoteIndex(said.index, write=said.does not in READS) as index:
            print(json.dumps(work(index, said), ensure_ascii=False, indent=1))
    except (NotFound, OSError, ValueError, sqlite3.OperationalError) as trouble:
        print(trouble, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
