from __future__ import annotations

import contextlib
import heapq
import json
import re
import struct
from collections import defaultdict
from typing import NamedTuple

from .scene import END_ANCHOR, MOST_LETTERS, STYLES, Drawn, Highlight, Id, Line, Picture, Scene, Unreadable, colour_of, drawn, name_of, on_page, paint_of, set_text

NAME = "builtin 3"
HEADER = re.compile(rb"reMarkable \.lines file, version=(\d+) *\Z")
HEADER_BYTES = 43
OLD_LEFT = -702.0
MOST_DEEP = 32
MOST_PAPER = 10_000
LEVEL = 2
START: Id = (0, 0)
ROOT: Id = (0, 1)
AN_ID, A_BLOCK, SIZES = 15, 12, (8, 4, 1)
NODE, GLYPH, GROUP, LINE, WRITTEN, TEXT, ABOUT, FILES, PICTURE = 2, 3, 4, 5, 6, 7, 13, 14, 15
INSIDE = {GLYPH: 1, GROUP: 2, LINE: 3, PICTURE: 7}
PICTURE_NAME = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.(?:png|jpe?g)")
A_KEY = 16
SKIPPED = {0x00, 0x01, 0x08, 0x09, 0x0A}
POINTS = {1: "<6f", 2: "<ffHHBB"}
BROKEN = (Unreadable, ArithmeticError, LookupError, TypeError, ValueError, struct.error)


class Cursor:
    __slots__ = ("at", "data")

    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def __bool__(self) -> bool:
        return self.at < len(self.data)

    def take(self, size: int) -> bytes:
        found = self.data[self.at:self.at + size]
        if len(found) != size:
            raise Unreadable("the file is cut short")
        self.at += size
        return found

    def unpack(self, layout: str) -> tuple:
        return struct.unpack(layout, self.take(struct.calcsize(layout)))

    def number(self) -> int:
        return self.unpack("<I")[0]

    def short(self) -> int:
        value = shift = 0
        while shift < 70:
            byte = self.take(1)[0]
            value |= (byte & 127) << shift
            if byte < 128:
                return value
            shift += 7
        raise Unreadable("a number is too long")

    def identity(self) -> Id:
        return self.take(1)[0], self.short()

    def field(self) -> tuple[int, object]:
        tag = self.short()
        kind = tag & 15
        if kind == AN_ID:
            return tag >> 4, self.identity()
        if kind == A_BLOCK:
            return tag >> 4, self.take(self.number())
        if kind in SIZES:
            return tag >> 4, self.take(kind)
        raise Unreadable("an unknown kind of value")

    def fields(self) -> dict[int, object]:
        found: dict[int, object] = {}
        while self:
            index, value = self.field()
            found.setdefault(index, value)
        return found


class Node(NamedTuple):
    is_visible: bool = True
    anchor: Id | None = None
    right: float = 0.0


class Item(NamedTuple):
    left: Id
    right: Id
    kind: int
    version: int
    value: bytes | None


def whole(raw: bytes) -> int:
    return int.from_bytes(raw, "little")


def real(raw: bytes) -> float:
    return struct.unpack("<d" if len(raw) == 8 else "<f", raw)[0]


def newest(raw: bytes) -> object:
    return Cursor(raw).fields()[2]


def string(raw: bytes) -> tuple[str, int | None]:
    cursor = Cursor(raw)
    size = cursor.short()
    cursor.take(1)
    said = cursor.take(size).decode("utf-8")
    style = cursor.fields().get(2)
    return said, None if style is None else whole(style)


def in_order(items: dict[Id, tuple[Id, Id]]) -> list[Id]:
    waiting = dict.fromkeys(items, 0)
    after = defaultdict(list)
    for item, (left, right) in items.items():
        if left in items:
            after[left].append(item)
            waiting[item] += 1
        if right in items:
            after[item].append(right)
            waiting[right] += 1
    ready = [(-item[0], item[1]) for item, count in waiting.items() if not count]
    heapq.heapify(ready)
    found = []
    while ready:
        maker, number = heapq.heappop(ready)
        found.append((-maker, number))
        for item in after[found[-1]]:
            waiting[item] -= 1
            if not waiting[item]:
                heapq.heappush(ready, (-item[0], item[1]))
    if len(found) < len(items):
        raise Unreadable("the order of the items is not clear")
    return found


def style_of(raw: bytes) -> str:
    said = Cursor(raw).fields()
    style = STYLES.get(whole(said[1]), "plain")
    if style == "bold" and 2 in said and whole(said[2]) == LEVEL:
        return "subheading"
    return style


class Tagged:
    def __init__(self, data: bytes):
        self.nodes: dict[Id, Node] = {}
        self.items: dict[Id, dict[Id, Item]] = defaultdict(dict)
        self.places: dict[Id, float] = {}
        self.files: dict[bytes, str] = {}
        self.walked: set[Id] = set()
        self.scene = Scene("6", NAME)
        cursor = Cursor(data)
        while cursor:
            size, _, _, version, kind = cursor.unpack("<IBBBB")
            content = cursor.take(size)
            try:
                self.block(kind, version, content)
            except BROKEN:
                self.scene.lost += 1

    def block(self, kind: int, version: int, content: bytes) -> None:
        if kind in SKIPPED:
            return
        if kind == ABOUT:
            with contextlib.suppress(*BROKEN):
                wide, high = struct.unpack("<II", Cursor(content).fields()[5])
                if 0 < wide < MOST_PAPER and 0 < high < MOST_PAPER:
                    self.scene.paper = wide, high
            return
        said = Cursor(content).fields()
        if kind == TEXT:
            self.text(said)
        elif kind == NODE:
            anchor, right = said.get(7), said.get(10)
            self.nodes[said[1]] = Node(newest(said[3]) != b"\0", anchor and newest(anchor), real(newest(right)) if right else 0.0)
        elif kind == FILES:
            self.files.update(files_in(said[1]))
        elif kind in INSIDE:
            value = said.get(6)
            if value is not None and value[0] != INSIDE[kind]:
                raise Unreadable("an item is not what it says")
            self.items[said[1]][said[2]] = Item(said[3], said[4], kind, version, value and value[1:])
        elif kind != WRITTEN or 6 in said:
            raise Unreadable("an unknown block")

    def text(self, said: dict[int, object]) -> None:
        inside = Cursor(said[2]).fields()
        letters: dict[Id, str | None] = {}
        order: dict[Id, tuple[Id, Id]] = {}
        items = Cursor(Cursor(inside[1]).fields()[1])
        for _ in range(items.short()):
            one = Cursor(items.field()[1]).fields()
            (maker, first), gone = one[2], whole(one[5])
            shown, style = string(one[6]) if 6 in one else ("", None)
            if len(letters) + gone > MOST_LETTERS:
                raise Unreadable("the text is too long")
            parts = [""] * gone if gone else [None] if style is not None else list(shown)
            for place, part in enumerate(parts):
                item = (maker, first + place)
                left = (maker, first + place - 1) if place else one[3]
                right = (maker, first + place + 1) if place < len(parts) - 1 else one[4]
                letters[item], order[item] = part, (left, right)
        styles = {}
        formats = Cursor(Cursor(inside[2]).fields()[1])
        for _ in range(formats.short()):
            item = formats.identity()
            formats.field()
            styles[item] = style_of(formats.field()[1])
        found: list[tuple[Id, list[str], list[Id], list[int]]] = [(START, [], [], [])]
        for item in in_order(order):
            if letters[item] == "\n":
                found.append((item, [], [], []))
            elif letters[item] is not None:
                _, shown, held, spots = found[-1]
                spots.append(len(shown))
                held.append(item)
                if letters[item]:
                    shown.append(letters[item])
        lines = [Line(start, styles.get(start, "plain"), "".join(shown), held, spots) for start, shown, held, spots in found]
        self.places = set_text(self.scene, lines, *struct.unpack("<dd", said[3]), real(said[4]))

    def walk(self, parent: Id, right: float, down: float, is_shown: bool, depth: int = 0) -> None:
        if parent in self.walked or depth > MOST_DEEP:
            raise Unreadable("the layers go round in a circle")
        self.walked.add(parent)
        items = self.items.get(parent, {})
        for name in in_order({name: (item.left, item.right) for name, item in items.items()}):
            item = items[name]
            if item.value is None:
                continue
            try:
                said = Cursor(item.value).fields()
                if item.kind == GROUP:
                    node = self.nodes.get(said[2], Node())
                    lower = self.places.get(node.anchor, self.places.get(END_ANCHOR, 0.0)) if node.anchor else 0.0
                    self.walk(said[2], right + node.right, down + lower, is_shown and node.is_visible, depth + 1)
                elif not is_shown:
                    self.scene.hidden += 1
                elif item.kind == GLYPH:
                    self.scene.highlights.append(glyph(name_of(name), said))
                elif item.kind == PICTURE:
                    self.scene.pictures.append(picture(said, self.files, right, down))
                else:
                    self.scene.drawn.append(line(said, item.version, right, down))
            except BROKEN:
                self.scene.lost += 1

    def read(self) -> Scene:
        self.walk(ROOT, 0.0, 0.0, True)
        return self.scene


def glyph(name: str, said: dict[int, object]) -> Highlight:
    text = string(said[5])[0]
    cursor = Cursor(said[6])
    boxes = on_page(cursor.unpack("<4d") for _ in range(cursor.short()))
    blue, green, red, alpha = said.get(10) or (0, 0, 0, 0)
    start = whole(said[2]) if 2 in said else None
    length = whole(said[3]) if 3 in said else len(text)
    return Highlight(name, text, colour_of(whole(said[4]), (red, green, blue, alpha) if 10 in said else None), boxes, start, length)


def files_in(raw: bytes) -> dict[bytes, str]:
    cursor, found = Cursor(raw), {}
    for _ in range(cursor.short()):
        one = Cursor(cursor.field()[1])
        key = one.take(A_KEY)
        found[key] = string(newest(one.fields()[1]))[0]
    return found


def picture(said: dict[int, object], files: dict[bytes, str], right: float, down: float) -> Picture:
    name = files[newest(said[1])]
    if not PICTURE_NAME.fullmatch(name):
        raise Unreadable("an unknown kind of picture")
    cursor = Cursor(said[3])
    numbers = cursor.unpack(f"<{cursor.short()}f")
    places = {(u, v): (x + right, y + down) for x, y, u, v in zip(*[iter(numbers)] * 4, strict=True)}
    across, along = {u for u, _ in places}, {v for _, v in places}
    part = min(across), min(along), max(across), max(along)
    if not (0 <= part[0] < part[2] <= 1 and 0 <= part[1] < part[3] <= 1):
        raise Unreadable("a picture has no size")
    return Picture(name, on_page((places[part[0], part[1]], places[part[2], part[1]], places[part[0], part[3]])), part)


def line(said: dict[int, object], version: int, right: float, down: float) -> Drawn:
    layout = POINTS[version]
    points, widths = [], []
    for x, y, *more in struct.iter_unpack(layout, said[5]):
        points.append((x, y))
        widths.append(round(more[2] * 4) if version == 1 else more[1])
    blue, green, red, alpha = said.get(8) or (0, 0, 0, 0)
    paint = paint_of(whole(said[2]), (red, green, blue, alpha) if 8 in said else None)
    return drawn(whole(said[1]), (width / 4 for width in widths), points, right, down, paint)


def old_lines(data: bytes, version: int, hidden_layers: frozenset[int]) -> Scene:
    scene, cursor = Scene(str(version), NAME), Cursor(data)
    for layer in range(cursor.number()):
        for _ in range(cursor.number()):
            tool, colour, _, _ = cursor.unpack("<IIIf")
            if version == 5:
                cursor.take(4)
            found = list(struct.iter_unpack("<6f", cursor.take(cursor.number() * 24)))
            if layer in hidden_layers:
                scene.hidden += 1
                continue
            try:
                scene.drawn.append(drawn(tool, (point[4] for point in found), ((x + OLD_LEFT, y) for x, y, *_ in found), paint=paint_of(colour)))
            except Unreadable:
                scene.lost += 1
    scene.lost += bool(cursor)
    return scene


def version_of(data: bytes) -> int:
    found = HEADER.match(data[:HEADER_BYTES])
    if len(data) <= HEADER_BYTES and (found or not data):
        raise Unreadable("the file is cut short")
    if not found:
        raise Unreadable("this is not a tablet page")
    return int(found[1])


def read(data: bytes, hidden_layers: frozenset[int] = frozenset()) -> Scene:
    version = version_of(data)
    if version == 6:
        return Tagged(data[HEADER_BYTES:]).read()
    if version in (3, 5):
        return old_lines(data[HEADER_BYTES:], version, hidden_layers)
    raise Unreadable(f"version {version} is not supported")


def layers_hidden(raw: bytes) -> frozenset[int]:
    try:
        said = json.loads(raw)
    except ValueError:
        raise Unreadable("the list of layers cannot be read") from None
    layers = said.get("layers") if isinstance(said, dict) else None
    return frozenset(at for at, layer in enumerate(layers or []) if isinstance(layer, dict) and layer.get("visible") is False)


def old_highlights(raw: bytes) -> list[Highlight]:
    found: list[Highlight] = []
    try:
        for layer, held in enumerate(json.loads(raw)["highlights"]):
            for one in held:
                start = one.get("start")
                start = start if isinstance(start, int) else None
                name = f"old:{layer}:{len(found) if start is None else start}"
                boxes = on_page((float(box["x"]) + OLD_LEFT, float(box["y"]), float(box["width"]), float(box["height"])) for box in one.get("rects") or [])
                found.append(Highlight(name, str(one["text"]), colour_of(one.get("color", 3)), boxes, start, int(one.get("length") or len(one["text"]))))
    except (AttributeError, KeyError, TypeError, ValueError) as trouble:
        raise Unreadable("the list of highlights cannot be read") from trouble
    return found
