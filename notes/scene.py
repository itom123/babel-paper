from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

from . import typeset, words

HIGHLIGHTERS = {5, 18, 23}
ERASER = 6
AREA_ERASER = 8
CELL = 4.0
FARTHEST = 50_000.0
MOST_LETTERS = 1_000_000
MOST_RUBBED = 100.0
MOST_CELLS, MOST_STEPS = 1_500_000, 9_000_000
TOP_ANCHOR = (0, 0xFFFFFFFFFFFE)
END_ANCHOR = (0, 0xFFFFFFFFFFFF)
OLD_PAPER = (1404, 1872)
STYLES = {0: "plain", 1: "plain", 2: "heading", 3: "bold", 4: "bullet", 5: "bullet2", 6: "checkbox", 7: "checked", 10: "number", 11: "number2"}
COLOURS = {
    0: "black", 1: "grey", 2: "white", 3: "yellow", 4: "green", 5: "pink", 6: "blue", 7: "red", 8: "grey",
    9: "highlight", 10: "green", 11: "cyan", 12: "magenta", 13: "yellow", 14: "blue", 15: "orange", 16: "grey",
}
PAINT = {
    0: "#000000", 1: "#909090", 2: "#ffffff", 3: "#fbf719", 4: "#a1d87d", 5: "#ffc0cb", 6: "#4e69c9", 7: "#b33e39", 8: "#7d7d7d",
    9: "#ffed75", 10: "#a1d87d", 11: "#8bd0e5", 12: "#b782cd", 13: "#f7e851", 14: "#beeafe", 15: "#ffc38c", 16: "#c7c7c6",
}
OWN_COLOUR = 9
Id = tuple[int, int]


class Unreadable(Exception):
    pass


class Paragraph(NamedTuple):
    item: str
    style: str
    text: str


class Highlight(NamedTuple):
    item: str
    text: str
    colour: str
    boxes: tuple[tuple[float, float, float, float], ...]
    start: int | None = None
    length: int = 0


class Picture(NamedTuple):
    name: str
    corners: tuple[tuple[float, float], ...]
    part: tuple[float, float, float, float]

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        (left, top), (over_x, over_y), (down_x, down_y) = self.corners
        across, along = (left, over_x, down_x, over_x + down_x - left), (top, over_y, down_y, over_y + down_y - top)
        return min(across), min(along), max(across), max(along)


class Drawn(NamedTuple):
    tool: int
    width: float
    points: tuple[tuple[float, float], ...]
    right: float = 0.0
    down: float = 0.0
    paint: str = PAINT[0]
    widths: tuple[float, ...] = ()


@dataclass
class Scene:
    format: str
    reader: str
    typed: list[Paragraph] = field(default_factory=list)
    highlights: list[Highlight] = field(default_factory=list)
    pictures: list[Picture] = field(default_factory=list)
    drawn: list[Drawn] = field(default_factory=list)
    shown: list[Drawn] = field(default_factory=list)
    marks: int = 0
    hidden: int = 0
    lost: int = 0
    rows: list[typeset.Row] = field(default_factory=list)
    paper: tuple[int, int] = OLD_PAPER


class Line(NamedTuple):
    start: Id
    style: str
    text: str
    letters: list[Id]
    at: Sequence[int] = ()


def name_of(item: Id) -> str:
    return f"{item[0]}:{item[1]}"


def is_given(number: int, rgba: tuple[int, int, int, int] | None) -> bool:
    return bool(rgba) and (number == OWN_COLOUR or any(rgba[:3]))


def hex_of(rgba: tuple[int, int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgba[:3])


def colour_of(number: int, rgba: tuple[int, int, int, int] | None = None) -> str:
    return hex_of(rgba) if is_given(number, rgba) else COLOURS.get(number, f"colour {number}")


def paint_of(number: int, rgba: tuple[int, int, int, int] | None = None) -> str:
    if not is_given(number, rgba):
        return PAINT.get(number, PAINT[0])
    return hex_of(rgba) + (f"{rgba[3]:02x}" if 0 < rgba[3] < 255 else "")


def on_page(places: Iterable[tuple[float, ...]]) -> tuple[tuple[float, ...], ...]:
    found = tuple(places)
    if not all(math.isfinite(value) and abs(value) < FARTHEST for place in found for value in place):
        raise Unreadable("a mark is not on the page")
    return found


def drawn(tool: int, widths: Iterable[float], points: Iterable[tuple[float, float]], right: float = 0.0, down: float = 0.0, paint: str = PAINT[0]) -> Drawn:
    widths = tuple(widths)
    width = sum(widths) / max(1, len(widths))
    on_page([(width, right, down), widths])
    return Drawn(tool, width, on_page(points), right, down, paint, widths)


def paragraphs(lines: Iterable[Line]) -> list[Paragraph]:
    return [Paragraph(name_of(line.start), line.style, text) for line in lines if (text := words.clean(line.text))]


def set_text(scene: Scene, lines: list[Line], left: float, top: float, width: float) -> dict[Id, float]:
    if not all(math.isfinite(value) and abs(value) < FARTHEST for value in (left, top, width)):
        raise Unreadable("the text is not on the page")
    scene.typed = paragraphs(lines)
    rows, places, end = typeset.typeset(lines, left, top, width, scene.paper[0])
    scene.rows = [row for row in rows if row.text.strip()]
    return {**places, TOP_ANCHOR: rows[0].y if rows else top, END_ANCHOR: end}


def rubbed(stroke: Drawn) -> Iterator[tuple[int, int]]:
    reach = min(max(stroke.width / 2, CELL), MOST_RUBBED)
    cells = math.ceil(reach / CELL)
    ends = [(x + stroke.right, y + stroke.down) for x, y in stroke.points]
    for (x, y), (next_x, next_y) in zip(ends, ends[1:] or ends):
        steps = min(max(1, math.ceil(math.dist((x, y), (next_x, next_y)) / CELL)), 1000)
        for step in range(steps + 1):
            column = round((x + (next_x - x) * step / steps) / CELL)
            row = round((y + (next_y - y) * step / steps) / CELL)
            for across in range(-cells, cells + 1):
                for along in range(-cells, cells + 1):
                    if math.hypot(across, along) * CELL <= reach:
                        yield column + across, row + along


def without_rubbed(strokes: list[Drawn]) -> list[Drawn]:
    if not any(stroke.tool == ERASER for stroke in strokes):
        return strokes
    gone: set[tuple[int, int]] = set()
    steps = 0
    kept: list[Drawn] = []
    for stroke in reversed(strokes):
        if stroke.tool == ERASER:
            for cell in rubbed(stroke):
                gone.add(cell)
                steps += 1
                if steps > MOST_STEPS or len(gone) > MOST_CELLS:
                    raise Unreadable("too much is rubbed out")
            continue
        parts: list[list[tuple[tuple[float, float], float]]] = [[]]
        for (x, y), width in zip(stroke.points, stroke.widths or (stroke.width,) * len(stroke.points), strict=True):
            if (round((x + stroke.right) / CELL), round((y + stroke.down) / CELL)) in gone:
                parts.append([])
            else:
                parts[-1].append(((x, y), width))
        kept += [stroke._replace(points=tuple(point for point, _ in part), widths=tuple(width for _, width in part)) for part in reversed(parts) if part]
    return kept[::-1]


def comes_next(one: Highlight, two: Highlight) -> bool:
    if one.colour != two.colour:
        return False
    if one.start is not None and two.start is not None:
        return 0 <= two.start - one.start - one.length <= 2
    maker, _, number = one.item.rpartition(":")
    if not (one.boxes and two.boxes and number.isdigit()) or two.item != f"{maker}:{int(number) + 1}":
        return False
    return 0 < two.boxes[0][1] - one.boxes[-1][1] <= 2 * one.boxes[-1][3]


def as_one(parts: list[Highlight]) -> Highlight:
    text = ""
    for part in parts:
        text = words.glue(text, part.text)
    return parts[0]._replace(text=text, boxes=tuple(box for part in parts for box in part.boxes))


def whole_highlights(found: list[Highlight]) -> list[Highlight]:
    found = [one._replace(text=text) for one in found if (text := words.one_line(one.text))]
    has_starts = all(one.start is not None for one in found)
    if has_starts:
        found.sort(key=lambda one: one.start)
    groups: list[list[Highlight]] = []
    for one in found:
        if groups and comes_next(groups[-1][-1], one):
            groups[-1].append(one)
        else:
            groups.append([one])
    joined = [as_one(group) for group in groups]
    if not has_starts:
        joined.sort(key=lambda one: (one.boxes[0][1], one.boxes[0][0]) if one.boxes else (math.inf, 0.0))
    seen = Counter()
    named = []
    for one in joined:
        named.append(one._replace(item=one.item + "+" * seen[one.item]))
        seen[one.item] += 1
    return named


def finished(scene: Scene) -> Scene:
    scene.highlights = whole_highlights(scene.highlights)
    scene.marks = sum(stroke.tool in HIGHLIGHTERS for stroke in scene.drawn)
    scene.shown = without_rubbed([stroke for stroke in scene.drawn if stroke.points and stroke.tool != AREA_ERASER])
    scene.drawn = [stroke for stroke in scene.shown if stroke.tool not in HIGHLIGHTERS]
    return scene
