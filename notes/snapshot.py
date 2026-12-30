from __future__ import annotations

import json
import os
import re
from collections.abc import Collection, Iterator
from pathlib import Path
from typing import NamedTuple

from . import sheets, words
from .scene import Unreadable

DOCUMENT = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
PAGE = re.compile(DOCUMENT.pattern + r"|\d{1,5}")
HEADS = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff"}
MOST_BYTES = 64 * 1024 * 1024
MOST_TITLE = 300
MOST_NUMBER = 2**53


class Part(NamedTuple):
    path: Path
    size: int
    changed_ns: int

    def read(self) -> bytes:
        if self.size > MOST_BYTES:
            raise Unreadable("the file is too large")
        with self.path.open("rb") as stream:
            data = stream.read(self.size + 1)
            checked = os.fstat(stream.fileno())
        if len(data) != self.size or checked.st_size != self.size or (self.changed_ns and checked.st_mtime_ns != self.changed_ns):
            raise Unreadable("the file changed during the read")
        return data


class Page(NamedTuple):
    id: str
    number: int
    source_page: int | None
    parts: dict[str, Part]

    @property
    def signature(self) -> str:
        return json.dumps([[name, part.size, part.changed_ns] for name, part in sorted(self.parts.items())])


class Document(NamedTuple):
    id: str
    title: str
    folder: tuple[str, ...]
    kind: str
    modified_ms: int
    is_trashed: bool
    pages: tuple[Page, ...] = ()
    unlisted: int = 0
    absent: tuple[str, ...] = ()


def read_json(path: Path) -> dict:
    try:
        said = json.loads(Part(path, path.stat().st_size, 0).read())
    except (OSError, ValueError, RecursionError) as trouble:
        raise Unreadable(f"{path.suffix[1:]} cannot be read") from trouble
    if not isinstance(said, dict):
        raise Unreadable(f"{path.suffix[1:]} is not a list of fields")
    return said


def whole(value: object) -> int | None:
    try:
        found = int(value) if isinstance(value, (int, str)) and not isinstance(value, bool) else None
    except ValueError:
        return None
    return found if found is not None and abs(found) < MOST_NUMBER else None


def newest(entry: dict, name: str) -> object:
    said = entry.get(name)
    return said.get("value") if isinstance(said, dict) else said


def listed(content: dict) -> tuple[dict[str, int | None], set[str]]:
    found: dict[str, int | None] = {}
    gone: set[str] = set()
    held = content.get("cPages")
    entries = held.get("pages") if isinstance(held, dict) else None
    entries = [one for one in entries if isinstance(one, dict) and isinstance(one.get("id"), str)] if isinstance(entries, list) else []
    if all(isinstance(newest(one, "idx"), str) for one in entries):
        entries.sort(key=lambda one: newest(one, "idx"))
    for one in entries:
        if newest(one, "deleted"):
            gone.add(one["id"])
        else:
            found[one["id"]] = whole(newest(one, "redir"))
    pages, redirect = content.get("pages"), content.get("redirectionPageMap")
    for at, one in enumerate(pages if isinstance(pages, list) else []):
        name = one.get("id") if isinstance(one, dict) else one
        if isinstance(name, str) and name not in found and name not in gone:
            found[name] = whole(redirect[at]) if isinstance(redirect, list) and at < len(redirect) else None if entries or redirect else at
    return found, gone


def files(folder: Path) -> dict[str, Part]:
    try:
        with os.scandir(folder) as entries:
            return {one.name: Part(Path(one.path), one.stat().st_size, one.stat().st_mtime_ns) for one in entries if one.is_file(follow_symlinks=False)}
    except (FileNotFoundError, NotADirectoryError):
        return {}


class Snapshot:
    def __init__(self, root: Path, keep: Collection[str] = ()):
        self.root, self.keep = root, keep
        if not root.is_dir():
            raise FileNotFoundError("the snapshot folder is not there")
        self.about: dict[str, dict] = {}
        self.broken: list[tuple[str, str]] = []
        for path in sorted(root.glob("*.metadata")):
            if not DOCUMENT.fullmatch(path.stem):
                continue
            try:
                self.about[path.stem] = read_json(path)
            except Unreadable as trouble:
                self.broken.append((path.stem, str(trouble)))
        if not self.about:
            raise FileNotFoundError("the snapshot folder holds no tablet documents")

    def names(self) -> list[str]:
        return [name for name, said in self.about.items() if said.get("type") == "DocumentType"]

    def title(self, name: str) -> str:
        return words.one_line(str(self.about[name].get("visibleName") or ""))[:MOST_TITLE] or "Untitled"

    def above(self, name: str) -> tuple[tuple[str, ...], bool]:
        found, seen = [], {name}
        is_trashed = bool(self.about[name].get("deleted"))
        parent = self.about[name].get("parent")
        while isinstance(parent, str) and parent and parent not in seen:
            seen.add(parent)
            if parent == "trash" or self.about.get(parent, {}).get("deleted"):
                return tuple(reversed(found)), True
            if parent not in self.about:
                break
            found.append(self.title(parent))
            parent = self.about[parent].get("parent")
        return tuple(reversed(found)), is_trashed

    def document(self, name: str) -> Document:
        folder, is_trashed = self.above(name)
        modified_ms = whole(self.about[name].get("lastModified")) or 0
        if is_trashed and not self.keep:
            return Document(name, self.title(name), folder, "", modified_ms, True)
        try:
            content = read_json(self.root / f"{name}.content")
        except Unreadable:
            if is_trashed:
                return Document(name, self.title(name), folder, "", modified_ms, True)
            raise
        kind = words.one_line(str(content.get("fileType") or "notebook"))[:20]
        if is_trashed and kind not in self.keep:
            return Document(name, self.title(name), folder, "", modified_ms, True)
        held, highlights = files(self.root / name), files(self.root / f"{name}.highlights")
        order, gone = listed(content)
        loose = {Path(one).stem for one in held if one.endswith(".rm") and PAGE.fullmatch(Path(one).stem)} - set(order) - gone
        if not order and not gone:
            order, loose = dict.fromkeys(sorted(loose, key=lambda one: (len(one), one))), set()
        pages, absent = [], []
        for number, (page, source) in enumerate(order.items(), 1):
            if not PAGE.fullmatch(page):
                raise Unreadable("a page has an unknown kind of name")
            found = {"ink": held.get(f"{page}.rm"), "layers": held.get(f"{page}-metadata.json"), "highlights": highlights.get(f"{page}.json")}
            parts = {part: file for part, file in found.items() if file}
            if "ink" in parts or "highlights" in parts:
                pages.append(Page(page, number, source + 1 if kind == "pdf" and source is not None and source >= 0 else None, parts))
            else:
                absent.append(page)
        return Document(name, self.title(name), folder, kind, modified_ms, is_trashed, tuple(pages), len(loose), tuple(absent))

    def order(self, name: str) -> tuple[dict[str, int | None], int | None]:
        content = read_json(self.root / f"{name}.content")
        held = content.get("cPages")
        count = whole(newest(held, "original")) if isinstance(held, dict) else None
        return listed(content)[0], count if count is not None else whole(content.get("originalPageCount"))

    def templates(self, name: str) -> dict[str, str]:
        held = read_json(self.root / f"{name}.content").get("cPages")
        entries = held.get("pages") if isinstance(held, dict) else None
        return {one["id"]: sheets.template_of(newest(one, "template")) for one in entries or () if isinstance(one, dict) and isinstance(one.get("id"), str)}

    def picture(self, name: str, page: str, picture: str) -> bytes | None:
        found = files(self.root / name / page).get(picture)
        if not found:
            return None
        data = found.read()
        return data if data.startswith(HEADS[found.path.suffix]) else None

    def documents(self) -> Iterator[Document | tuple[str, str]]:
        for name in self.names():
            try:
                yield self.document(name)
            except Unreadable as trouble:
                yield name, str(trouble)
            except (ValueError, TypeError, AttributeError, OSError, RecursionError):
                yield name, "the description of the document cannot be used"
