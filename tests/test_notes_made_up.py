from __future__ import annotations

import json
import shutil
import struct
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [one for one in (str(HERE.parent), str(HERE)) if one not in sys.path]

OWNER, READER, STRANGER = "1", "2", "3"
LAYER = (0, 11)
TOP_ANCHOR = (0, 0xFFFFFFFFFFFE)
SHAPES = {
    "一": [((12, 50), (88, 50))],
    "十": [((12, 45), (88, 45)), ((50, 5), (50, 95))],
    "大": [((15, 35), (85, 35)), ((50, 5), (48, 45), (15, 95)), ((50, 40), (88, 95))],
    "木": [((12, 32), (88, 32)), ((50, 5), (50, 98)), ((49, 34), (14, 80)), ((51, 34), (88, 80))],
    "中": [((20, 30), (20, 65)), ((20, 30), (80, 30), (80, 65)), ((20, 63), (80, 63)), ((50, 5), (50, 98))],
    "가": [((10, 20), (50, 20), (46, 50), (22, 88)), ((72, 5), (72, 98)), ((72, 48), (94, 48))],
    "나": [((14, 15), (14, 75), (52, 70)), ((72, 5), (72, 98)), ((72, 48), (94, 48))],
    "H": [((15, 5), (15, 95)), ((65, 5), (65, 95)), ((15, 50), (65, 50))],
    "E": [((60, 5), (15, 5), (15, 95), (60, 95)), ((15, 50), (55, 50))],
    "L": [((15, 5), (15, 95), (60, 95))],
    "O": [((40, 5), (20, 15), (12, 50), (20, 85), (40, 95), (60, 85), (68, 50), (60, 15), (40, 5))],
    "T": [((8, 5), (72, 5)), ((40, 5), (40, 95))],
}


def steps(corners: tuple[tuple[float, float], ...], parts: int = 10) -> list[tuple[float, float]]:
    found = []
    for (x, y), (next_x, next_y) in zip(corners, corners[1:]):
        found += [(x + (next_x - x) * at / parts, y + (next_y - y) * at / parts) for at in range(parts)]
    return [*found, corners[-1]]


def writing(text: str, left: float = -600, top: float = 200, size: float = 1.0, across: float = 120, along: float = 170) -> list[list[tuple[float, float]]]:
    found = []
    for row, letters in enumerate(text.split("\n")):
        for column, letter in enumerate(letters):
            found += [
                [(left + (x + column * across) * size, top + (y + row * along) * size) for x, y in steps(corners)]
                for corners in SHAPES.get(letter, [])]
    return found


def short(number: int) -> bytes:
    found = bytearray()
    while number > 127:
        found.append(number & 127 | 128)
        number >>= 7
    return bytes([*found, number])


def item(name: tuple[int, int]) -> bytes:
    return bytes([name[0]]) + short(name[1])


def named(index: int, name: tuple[int, int]) -> bytes:
    return short(index << 4 | 15) + item(name)


def inner(index: int, data: bytes) -> bytes:
    return short(index << 4 | 12) + struct.pack("<I", len(data)) + data


def four(index: int, value: int | float) -> bytes:
    return short(index << 4 | 4) + struct.pack("<f" if isinstance(value, float) else "<I", value)


def eight(index: int, value: float) -> bytes:
    return short(index << 4 | 8) + struct.pack("<d", value)


def single(index: int, value: int) -> bytes:
    return short(index << 4 | 1) + bytes([value])


def string(index: int, text: str, style: int | None = None) -> bytes:
    data = text.encode()
    return inner(index, short(len(data)) + b"\1" + data + (b"" if style is None else four(2, style)))


def outer(kind: int, data: bytes, version: int = 1) -> bytes:
    return struct.pack("<IBBBB", len(data), 0, 1, version, kind) + data


def header(version: int) -> bytes:
    return f"reMarkable .lines file, version={version}".encode().ljust(43)


class MadePage:
    def __init__(self):
        self.count = 40
        self.nodes = [((0, 1), "", True, None, 0.0)]
        self.links = []
        self.blocks = []
        self.words = b""
        self.last = {}
        self.layer(LAYER)

    def name(self) -> tuple[int, int]:
        self.count += 1
        return 1, self.count

    def layer(self, name: tuple[int, int], is_visible: bool = True, parent: tuple[int, int] = (0, 1), anchor: tuple[int, int] | None = None, right: float = 0.0) -> MadePage:
        self.nodes.append((name, "Layer", is_visible, anchor, right))
        self.links.append(self.placed(4, parent, inner(6, b"\2" + named(2, name))))
        return self

    def placed(self, kind: int, parent: tuple[int, int], value: bytes, version: int = 1, name: tuple[int, int] | None = None, gone: int = 0) -> bytes:
        name = name or self.name()
        before = self.last.get(parent, (0, 0))
        self.last[parent] = name
        return outer(kind, named(1, parent) + named(2, name) + named(3, before) + named(4, (0, 0)) + four(5, gone) + value, version)

    def text(self, *paragraphs: str | tuple[int, str]) -> MadePage:
        said = [one if isinstance(one, tuple) else (1, one) for one in paragraphs]
        first, whole, styles = 1000, "\n".join(text for _, text in said), {}
        at = -1
        for style, text in said:
            styles[(0, 0) if at < 0 else (1, first + at)] = style
            at += len(text) + 1
        return self.letters([((1, first), (0, 0), (0, 0), 0, whole)], styles)

    def letters(self, items: list[tuple], styles: dict[tuple[int, int], int] | None = None) -> MadePage:
        said = short(len(items))
        for name, left, right, gone, value in items:
            shown = b"" if value in ("", None) else string(6, "", value) if isinstance(value, int) else string(6, value)
            said += inner(0, named(2, name) + named(3, left) + named(4, right) + four(5, gone) + shown)
        formats = short(len(styles or {}))
        for name, style in (styles or {}).items():
            formats += item(name) + named(1, (1, 1)) + inner(2, bytes([17, style]))
        body = inner(2, inner(1, inner(1, said)) + inner(2, inner(1, formats))) + inner(3, struct.pack("<dd", -468.0, 234.0)) + four(4, 936.0)
        self.words = outer(7, named(1, (0, 0)) + body)
        return self

    def highlight(
        self, text: str, start: int | None = None, colour: int = 3, rgba: tuple[int, int, int, int] | None = None, top: float = 300.0, layer: tuple[int, int] = LAYER,
    ) -> MadePage:
        value = b"\1" + (four(2, start) + four(3, len(text)) if start is not None else b"") + four(4, colour) + string(5, text)
        value += inner(6, short(1) + struct.pack("<4d", -500.0, top, 400.0, 50.0))
        if rgba:
            red, green, blue, alpha = rgba
            value += short(10 << 4 | 4) + bytes([blue, green, red, alpha])
        self.blocks.append(self.placed(3, layer, inner(6, value)))
        return self

    def stroke(self, points: list[tuple[float, float]], tool: int = 17, colour: int = 0, width: float = 4.0, layer: tuple[int, int] = LAYER, is_gone: bool = False) -> MadePage:
        if is_gone:
            self.blocks.append(self.placed(5, layer, b"", 2, gone=1))
            return self
        dots = b"".join(struct.pack("<ffHHBB", x, y, 10, round(width * 4), 0, 100) for x, y in points)
        value = b"\3" + four(1, tool) + four(2, colour) + eight(3, 2.0) + four(4, 0.0) + inner(5, dots) + named(6, (0, 1))
        self.blocks.append(self.placed(5, layer, inner(6, value), 2))
        return self

    def picture(self, file: str, corners=((0, 0), (40, 0), (40, 40), (0, 40)), part=(0.0, 0.0, 1.0, 1.0), layer: tuple[int, int] = LAYER, is_listed: bool = True) -> MadePage:
        key, (left, top, right, bottom) = uuid.uuid4().bytes, part
        if is_listed:
            entry = key + inner(1, named(1, (1, 5)) + string(2, file)) + inner(2, named(1, (0, 0)) + inner(2, b"\x11\0"))
            self.blocks.append(outer(14, inner(1, short(1) + inner(0, entry)), 3))
        spots = ((left, top), (right, top), (right, bottom), (left, bottom))
        numbers = [value for corner, spot in zip(corners, spots, strict=True) for value in (*corner, *spot)]
        value = b"\7" + inner(1, named(1, (1, 6)) + inner(2, key)) + named(2, (1, 7)) + inner(3, short(16) + struct.pack("<16f", *numbers))
        value += inner(4, short(6) + struct.pack("<6I", 0, 1, 2, 2, 3, 0))
        self.blocks.append(self.placed(15, layer, inner(6, value), 2))
        return self

    def write(self, text: str, **more) -> MadePage:
        for points in writing(text, **more):
            self.stroke(points)
        return self

    def raw(self, kind: int, data: bytes = b"") -> MadePage:
        self.blocks.append(outer(kind, data))
        return self

    def data(self) -> bytes:
        said = [outer(0x09, short(1) + inner(0, short(16) + uuid.UUID(int=1).bytes_le + struct.pack("<H", 1)))]
        said.append(outer(0x00, named(1, (1, 1)) + single(2, 1) + single(3, 0)))
        said.append(outer(0x0A, four(1, 1) + four(2, 0) + four(3, 1) + four(4, 1) + four(5, 0)))
        said += [outer(0x01, named(1, name) + named(2, (0, 0)) + single(3, 1) + inner(4, named(1, (0, 1)))) for name, *_ in self.nodes[1:]]
        said.append(self.words)
        for name, label, is_visible, anchor, right in self.nodes:
            body = named(1, name) + inner(2, named(1, (0, 0)) + string(2, label)) + inner(3, named(1, (0, 0)) + single(2, is_visible))
            if anchor:
                body += inner(7, named(1, (1, 2)) + named(2, anchor)) + inner(8, named(1, (0, 0)) + single(2, 1))
                body += inner(9, named(1, (0, 0)) + four(2, 0.0)) + inner(10, named(1, (0, 0)) + four(2, right))
            said.append(outer(0x02, body, 2))
        return header(6) + b"".join([*said, *self.links, *self.blocks])


def old_page(strokes: list[list[tuple[float, float]]], version: int = 5, tool: int = 2, width: float = 3.0, layers: int = 1) -> bytes:
    said = struct.pack("<I", layers)
    for _ in range(layers):
        said += struct.pack("<I", len(strokes))
        for points in strokes:
            pen, points = points if isinstance(points, tuple) else (tool, points)
            said += struct.pack("<IIIf", pen, 0, 0, 2.0) + (struct.pack("<I", 0) if version == 5 else b"") + struct.pack("<I", len(points))
            said += b"".join(struct.pack("<6f", x + 702, y, 1.0, 0.0, 40.0 if pen == 6 else width, 0.5) for x, y in points)
    return header(version) + said


def new_name() -> str:
    return str(uuid.uuid4())


class Tablet:
    def __init__(self, root: Path):
        self.root = root
        self.clock = 1_700_000_000_000
        root.mkdir(parents=True, exist_ok=True)

    def say(self, name: str, ending: str, said: object) -> None:
        (self.root / f"{name}.{ending}").write_text(json.dumps(said, ensure_ascii=False), encoding="utf-8")

    def folder(self, title: str, parent: str = "") -> str:
        name = new_name()
        self.say(name, "metadata", {"visibleName": title, "parent": parent, "type": "CollectionType", "lastModified": "1"})
        return name

    def describe(self, name: str, title: str, parent: str = "", **more) -> None:
        self.clock += 1000
        self.say(name, "metadata", {"visibleName": title, "parent": parent, "type": "DocumentType", "lastModified": str(self.clock), **more})

    def document(self, title: str, *pages: MadePage | bytes | None, parent: str = "", kind: str = "notebook", listing: str = "cPages", name: str | None = None) -> tuple[str, list[str]]:
        name = name or new_name()
        names = [new_name() for _ in pages]
        self.describe(name, title, parent)
        self.order(name, names, kind, listing)
        for page, data in zip(names, pages, strict=True):
            if data is not None:
                self.page(name, page, data)
        return name, names

    def order(self, name: str, pages: list[str], kind: str = "notebook", listing: str = "cPages", gone: tuple[str, ...] = ()) -> None:
        said: dict = {"fileType": kind, "formatVersion": 2 if listing != "pages" else 1}
        if listing in ("cPages", "both"):
            said["cPages"] = {"pages": [
                {"id": page, "idx": {"timestamp": "1:2", "value": f"b{at:04d}"}, "redir": {"timestamp": "0:0", "value": at}, **({"deleted": {"timestamp": "1:9", "value": 1}} if page in gone else {})}
                for at, page in enumerate(pages)]}
        if listing in ("pages", "both"):
            said["pages"] = list(pages)
        self.say(name, "content", said)

    def page(self, name: str, page: str, data: MadePage | bytes) -> None:
        (self.root / name).mkdir(exist_ok=True)
        (self.root / name / f"{page}.rm").write_bytes(data.data() if isinstance(data, MadePage) else data)

    def seen(self) -> dict[str, tuple[int, int, bytes]]:
        return {
            str(path.relative_to(self.root)): (path.stat().st_size, path.stat().st_mtime_ns, path.read_bytes())
            for path in sorted(self.root.rglob("*")) if path.is_file()}


class NotesCase(unittest.TestCase):
    def setUp(self) -> None:
        from notes import NoteIndex

        self.home = Path(tempfile.mkdtemp(prefix="babel-notes-test-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.tablet = Tablet(self.home / "tablet")
        self.path = self.home / "private" / "notes.sqlite3"
        self.index = NoteIndex(self.path, write=True)
        self.addCleanup(self.index.close)

    def scan(self, owner: str = OWNER, **more):
        from notes import scan

        return scan(self.index, self.tablet.root, owner, **{"reader": "builtin", **more})

    def texts(self, query: str, viewer: str = OWNER, **more) -> list[str]:
        return [hit.text for hit in self.index.search(query, viewer=viewer, **more).hits]


class MadeUp(unittest.TestCase):
    def test_the_made_up_page_is_a_version_6_file(self):
        data = MadePage().text("a").data()
        self.assertTrue(data.startswith(b"reMarkable .lines file, version=6          "))
        self.assertEqual(len(header(5)), 43)


if __name__ == "__main__":
    unittest.main()
