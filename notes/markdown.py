from __future__ import annotations

import hashlib
import os
import re
import uuid
from pathlib import Path
from typing import NamedTuple

from . import places, words
from .index import Hit, NoteIndex, NotFound, account, now
from .snapshot import DOCUMENT

BLOCK = re.compile(r"^<!-- babel-page (\S+) ([0-9a-f]{16}) -->\r?\n(.*?)\r?\n<!-- babel-page-end -->", re.M | re.S)
MARKER = re.compile(r"^<!-- babel-page(?:-end)?\b", re.M)
NAMED = re.compile(r"(?m)^babel-note:\s*[\"']?([0-9a-f-]{36})")
MOST_NAME = 100
RESERVED = re.compile(r"(?i)(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)")
LISTS = {"bullet": "- ", "bullet2": "    - ", "checkbox": "- [ ] ", "checked": "- [x] ", "number": "1. ", "number2": "    1. "}


class Written(NamedTuple):
    document_id: str
    state: str
    edited_pages: int = 0


def safe(text: str) -> str:
    text = re.sub(r"([\\`$<])", r"\\\1", text).replace("![", "!\\[").replace("<%", "<\\%")
    return re.sub(r"%(?=%)", r"%\\", text)


def file_name(title: str) -> str:
    kept = "".join(" " if char in '\\/:*?"<>|#^[]%' or not char.isprintable() else char for char in words.one_line(title))
    name = " ".join(kept.split())[:MOST_NAME].strip(" .") or "Untitled"
    return f"_{name}" if RESERVED.match(name) else name


def shown(number: int | None, notes: list[Hit]) -> str:
    said, was_list = f"## Page {number}", False
    for note in notes:
        text, is_list = safe(note.text), note.style in LISTS
        if note.kind == "highlight":
            text = f"> {text}"
        elif note.kind == "ink":
            title = "Handwriting" if note.origin == "person" else "Handwriting, read by a program"
            text = "\n".join([f"> [!note] {title}", *(f"> {line}" for line in text.split("\n"))])
        elif is_list:
            text = LISTS[note.style] + text
        elif note.style in ("heading", "subheading", "bold"):
            text = f"### {text}" if note.style == "heading" else f"**{text}**"
        said += ("\n" if is_list and was_list else "\n\n") + text
        was_list = is_list
    return said


def digest(body: str) -> str:
    return hashlib.sha256(body.replace("\r\n", "\n").encode()).hexdigest()[:16]


def block(page: str, body: str) -> str:
    return f"<!-- babel-page {page} {digest(body)} -->\n{body}\n<!-- babel-page-end -->"


def renewed(text: str, wanted: dict[str, str], before: set[str]) -> tuple[str, int] | None:
    found = list(BLOCK.finditer(text))
    held = {one[1]: one for one in found}
    if len(held) < len(found) or len(MARKER.findall(text)) != 2 * len(found):
        return None
    edits: list[tuple[int, int, str]] = []
    first = next((held[page].start() for page in wanted if page in held), None)
    at, edited = None, 0
    for page, body in wanted.items():
        if one := held.get(page):
            if digest(one[3]) != one[2]:
                edited += 1
            elif one[3].replace("\r\n", "\n") != body:
                edits.append((one.start(), one.end(), block(page, body)))
            at = one.end()
        elif page not in before:
            if at is None and first is not None:
                edits.append((first, first, block(page, body) + "\n\n"))
            else:
                place = len(text) if at is None else at
                edits.append((place, place, "\n\n" + block(page, body)))
    ending = "\r\n" if "\r\n" in text else "\n"
    for start, end, new in reversed(sorted(edits, key=lambda one: one[0])):
        text = text[:start] + new.replace("\n", ending) + text[end:]
    return text, edited


class Folder:
    def __init__(self, root: Path):
        self.root = root

    def name_in(self, path: Path) -> str | None:
        with path.open("rb") as stream:
            front = stream.read(4096).decode("utf-8", "replace").lstrip("\ufeff")
        found = NAMED.search(front.split("\n---", 1)[0]) if front.startswith("---") else None
        return found[1] if found else None

    def find(self, known: str | None, document: str, before: set[str]) -> Path | None:
        if known and (self.root / known).is_file():
            path = self.root / known
            name = self.name_in(path)
            if name == document or name is None and any(f"<!-- babel-page {page} ".encode() in path.read_bytes() for page in before):
                return path
        for path in sorted(self.root.rglob("*.md")):
            if not any(part.startswith(".") for part in path.relative_to(self.root).parts) and self.name_in(path) == document:
                return path
        return None

    def make(self, title: str, data: bytes) -> Path | None:
        for count in range(1, 1000):
            path = self.root / (file_name(title) + (f" ({count})" if count > 1 else "") + ".md")
            try:
                with path.open("xb") as stream:
                    stream.write(data)
                return path
            except FileExistsError:
                continue
        return None

    def replace(self, path: Path, old: bytes, new: bytes) -> bool:
        temporary = path.with_name(f".babel-{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("xb") as stream:
                stream.write(new)
                stream.flush()
                os.fsync(stream.fileno())
            if path.read_bytes() != old:
                return False
            os.replace(temporary, path)
            return True
        finally:
            temporary.unlink(missing_ok=True)


def turn_on(index: NoteIndex, owner: str, document_id: str, folder: str | os.PathLike[str]) -> None:
    root = places.private(folder)
    if not root.is_dir():
        raise FileNotFoundError("the folder for the notes is not there")
    if index.path.is_relative_to(root) or any(DOCUMENT.fullmatch(path.stem) for path in root.glob("*.metadata")):
        raise places.WrongPlace("the exported notes must be apart from the index and from the snapshot of the tablet")
    with index.writing() as conn:
        row = conn.execute("SELECT key FROM documents WHERE id=? AND owner=?", (document_id, account(owner))).fetchone()
        if row is None:
            raise NotFound("this account has no such document")
        conn.execute("UPDATE exports SET stopped_at=? WHERE document=? AND stopped_at IS NULL", (now(), row["key"]))
        conn.execute("INSERT INTO exports(document, folder, started_at) VALUES(?,?,?)", (row["key"], str(root), now()))


def turn_off(index: NoteIndex, owner: str, document_id: str) -> bool:
    with index.writing() as conn:
        return bool(conn.execute(
            "UPDATE exports SET stopped_at=? WHERE stopped_at IS NULL AND document=(SELECT key FROM documents WHERE id=? AND owner=?)",
            (now(), document_id, account(owner))).rowcount)


def one_document(index: NoteIndex, owner: str, row: dict) -> Written:
    conn, name, root = index.conn, row["id"], places.private(row["folder"])
    if not root.is_dir():
        return Written(name, "the folder is not there")
    pages = conn.execute(
        "SELECT g.key, g.id, g.number, r.id AS revision FROM pages g JOIN revisions r ON r.key=g.revision WHERE g.document=? AND g.number IS NOT NULL ORDER BY g.number",
        (row["document"],)).fetchall()
    wanted, keys = {}, {}
    for page in pages:
        if notes := index.page(page["revision"], viewer=owner):
            wanted[page["id"]], keys[page["id"]] = shown(page["number"], notes), page["key"]
    before = {one["id"] for one in conn.execute("SELECT g.id FROM exported_pages e JOIN pages g ON g.key=e.page WHERE e.export=?", (row["key"],))}
    folder = Folder(root)
    path = folder.find(row["path"], name, before)
    edited = 0
    if path is None:
        if row["path"]:
            return Written(name, "removed by a person")
        if not wanted:
            return Written(name, "nothing to write")
        blocks = "\n\n".join(block(page, body) for page, body in wanted.items())
        path = folder.make(row["title"], f"---\nbabel-note: {name}\n---\n\n# {safe(row['title'])}\n\n{blocks}\n".encode())
        if path is None:
            return Written(name, "no free file name")
        state = "written"
    else:
        old = path.read_bytes()
        try:
            done = renewed(old.decode("utf-8"), wanted, before)
        except UnicodeDecodeError:
            done = None
        if done is None:
            return Written(name, "the marks in the file are damaged")
        new, edited = done[0].encode("utf-8"), done[1]
        if new != old and not folder.replace(path, old, new):
            return Written(name, "changed by a person just now", edited)
        state = "same" if new == old else "written"
    place = path.relative_to(root).as_posix()
    fresh = [(row["key"], keys[page]) for page in wanted if page not in before]
    if fresh or place != row["path"]:
        with index.writing():
            conn.execute("UPDATE exports SET path=? WHERE key=?", (place, row["key"]))
            conn.executemany("INSERT INTO exported_pages(export, page) VALUES(?,?)", fresh)
    return Written(name, state, edited)


def chosen(index: NoteIndex, owner: str) -> list[dict]:
    rows = index.conn.execute(
        "SELECT e.key, e.document, e.folder, e.path, d.id, d.title, d.state = 'present' AS is_present FROM exports e JOIN documents d ON d.key=e.document "
        "WHERE d.owner=? AND e.stopped_at IS NULL ORDER BY e.key", (account(owner),))
    return [dict(row) for row in rows]


def export(index: NoteIndex, owner: str) -> list[Written]:
    found = []
    for row in chosen(index, owner):
        try:
            found.append(one_document(index, owner, row) if row["is_present"] else Written(row["id"], "not on the tablet now"))
        except places.WrongPlace as trouble:
            found.append(Written(row["id"], str(trouble)))
        except OSError:
            found.append(Written(row["id"], "the file cannot be opened"))
    return found
