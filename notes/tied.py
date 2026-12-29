from __future__ import annotations

import statistics
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from .scene import Drawn, Scene

UNITS = 227 / 72
OLD_WIDE, HIGH = 1404, 1872.0
STEP = 8
FINE = 100
AROUND = 80
EM = 1.25
FEW_LINES = 3
APART = (45.0, 30.0)


class Letter(NamedTuple):
    sign: str
    left: float
    right: float


class Line(NamedTuple):
    text: str
    letters: tuple[Letter, ...]
    top: float
    foot: float

    @property
    def high(self) -> float:
        return self.foot - self.top


class Sheet(NamedTuple):
    lines: tuple[Line, ...]
    wide: float
    high: float

    @property
    def text(self) -> str:
        return " ".join(line.text for line in self.lines)


NOTHING = Sheet((), 0.0, HIGH)


class Mark(NamedTuple):
    stroke: Drawn
    left: float
    top: float
    right: float
    foot: float


def lines_of(signs: Sequence[tuple[str, float, float, float, float]]) -> tuple[Line, ...]:
    made: list[list] = []
    for sign, left, top, right, foot in signs:
        middle, last = (top + foot) / 2, made[-1] if made else None
        if last and abs(middle - last[3]) < 0.5 * max(foot - top, last[2] - last[1]) and left > last[0][-1].left - 0.2 * (foot - top):
            if left - last[0][-1].right > 0.14 * (foot - top):
                last[0].append(Letter(" ", last[0][-1].right, left))
            last[0].append(Letter(sign, left, right))
            last[1], last[2] = min(last[1], top), max(last[2], foot)
        else:
            made.append([[Letter(sign, left, right)], top, foot, middle])
    return tuple(Line("".join(letter.sign for letter in letters), tuple(letters), top, foot) for letters, top, foot, _ in made)


class Rendering:
    def __init__(self, path: Path):
        import pypdfium2

        self.pdf, self.known = pypdfium2.PdfDocument(path), {}

    def close(self) -> None:
        self.pdf.close()

    def __len__(self) -> int:
        return len(self.pdf)

    def sheet(self, number: int) -> Sheet:
        if number not in self.known:
            page = self.pdf[number]
            wide, high = page.get_size()
            text, signs = page.get_textpage(), []
            for k in range(text.count_chars()):
                sign = text.get_text_range(k, 1)
                if sign.strip():
                    left, foot, right, top = text.get_charbox(k, loose=True)
                    signs.append((sign, (left - wide / 2) * UNITS, (high - top) * UNITS, (right - wide / 2) * UNITS, (high - foot) * UNITS))
            self.known[number] = Sheet(lines_of(signs), wide * UNITS, high * UNITS)
            text.close()
            page.close()
        return self.known[number]


def marks_of(scene: Scene, high: float) -> list[Mark]:
    found = []
    for one in scene.shown:
        if not one.points:
            continue
        points, widths = [(x + one.right, y + one.down) for x, y in one.points], one.widths
        if scene.format in ("3", "5", ""):
            scale = high / 1872
            points, widths = [((x - OLD_WIDE / 2) * scale, y * scale) for x, y in points], tuple(width * scale for width in widths)
        across, down = [x for x, _ in points], [y for _, y in points]
        found.append(Mark(one._replace(points=tuple(points), widths=widths, right=0.0, down=0.0), min(across), min(down), max(across), max(down)))
    return found


def grouped(marks: Sequence[Mark]) -> list[list[Mark]]:
    groups: list[list[Mark]] = []
    for mark in marks:
        near = [group for group in groups if any(
            mark.left - APART[0] < other.right and mark.right + APART[0] > other.left and mark.top - APART[1] < other.foot and mark.foot + APART[1] > other.top for other in group)]
        groups = [group for group in groups if all(group is not one for one in near)]
        groups.append([one for group in near for one in group] + [mark])
    return groups


def edges(group: Sequence[Mark]) -> tuple[float, float, float, float]:
    return min(one.left for one in group), min(one.top for one in group), max(one.right for one in group), max(one.foot for one in group)


def shared(line: Line, left: float, right: float) -> float:
    return max(0.0, min(right, line.letters[-1].right) - max(left, line.letters[0].left))


def under(mark: Mark, sheet: Sheet, high: float) -> int | None:
    if mark.foot - mark.top > 0.8 * high or mark.right - mark.left < 1.1 * high:
        return None
    middle = statistics.median(y for _, y in mark.stroke.points)
    near = [(abs(middle - line.foot + 0.2 * line.high), k) for k, line in enumerate(sheet.lines)
            if line.top < middle < line.foot + 0.5 * high and shared(line, mark.left, mark.right) > 0.6 * (mark.right - mark.left)]
    return min(near)[1] if near else None


def around(group: Sequence[Mark], sheet: Sheet, high: float) -> int | None:
    left, top, right, foot = edges(group)
    if len(group) > 3 or foot - top > 2.2 * high or right - left < 0.8 * high:
        return None
    near = [(abs((top + foot) / 2 - (line.top + line.foot) / 2), k) for k, line in enumerate(sheet.lines) if shared(line, left, right) > 0.5 * (right - left)]
    best = min(near, default=None)
    if best is None or best[0] > 0.5 * high or top > sheet.lines[best[1]].top + 0.35 * high:
        return None
    return best[1] if any(is_closed(one, high) for one in group) else None


def is_closed(mark: Mark, high: float) -> bool:
    (x, y), (u, v) = mark.stroke.points[0], mark.stroke.points[-1]
    return mark.right - mark.left > 0.8 * high and mark.foot - mark.top > 0.6 * high and abs(x - u) < 0.35 * (mark.right - mark.left) + 0.3 * high and abs(y - v) < high


def beside(group: Sequence[Mark], sheet: Sheet, high: float) -> tuple[int, int, int] | None:
    left, top, right, foot = edges(group)
    if len(group) > 2 or foot - top < 1.3 * high or right - left > 1.1 * high:
        return None
    rows = [k for k, line in enumerate(sheet.lines) if line.top + 0.3 * line.high < foot and line.foot - 0.3 * line.high > top]
    if not rows:
        return None
    first, last = min(line.letters[0].left for line in sheet.lines), max(line.letters[-1].right for line in sheet.lines)
    if right < first + 0.8 * high:
        return rows[0], rows[-1], 0
    return (rows[0], rows[-1], 1) if left > last - 0.8 * high else None


def words_at(line: Line, left: float, right: float) -> tuple[int, int]:
    inside = [k for k, one in enumerate(line.letters) if one.sign != " " and (one.left + one.right) / 2 > left and (one.left + one.right) / 2 < right]
    if not inside:
        inside = [min(range(len(line.letters)), key=lambda k: abs((line.letters[k].left + line.letters[k].right - left - right) / 2))]
    first, last = inside[0], inside[-1] + 1
    while first and line.letters[first - 1].sign != " ":
        first -= 1
    while last < len(line.letters) and line.letters[last].sign != " ":
        last += 1
    return first, last


def packed(rows: Sequence[tuple[float, float, float]], unit: int) -> list[int]:
    moves, before = [], (0, 0)
    for x, y, width in rows:
        now = round(x * unit), round(y * unit)
        moves += [now[0] - before[0], now[1] - before[1], max(1, round(width * unit))]
        before = now
    return moves


def strokes(marks: Sequence[Mark], place, unit: int) -> list[list]:
    return [[one.stroke.tool, one.stroke.paint, packed([place(x, y, width) for (x, y), width in zip(one.stroke.points, one.stroke.widths, strict=True)], unit)] for one in marks]


class Page:
    def __init__(self, sheet: Sheet, before: str = "", after: str = ""):
        self.sheet, self.outside = sheet, (before, after)
        self.high = statistics.median(line.high for line in sheet.lines) if sheet.lines else 60.0
        self.starts, at = [], 0
        for line in sheet.lines:
            self.starts.append(at)
            at += len(line.text) + 1

    def said(self, first: int, last: int) -> dict[str, str]:
        text = self.sheet.text
        return {"t": text[first:last], "b": f"{self.outside[0]} {text[:first]}"[-AROUND:], "a": f"{text[last:]} {self.outside[1]}"[:AROUND]}

    def words(self, k: int, first: int, last: int) -> dict[str, str]:
        return self.said(self.starts[k] + first, self.starts[k] + last)

    def on(self, k: int, group: Sequence[Mark]) -> dict:
        line = self.sheet.lines[k]
        left, _, right, _ = edges(group)
        first, last = words_at(line, left, right)
        letters, em = line.letters[first:last], line.high / EM
        base, letter = line.foot - 0.25 * em, em / 2

        def place(x: float, y: float, width: float) -> tuple[float, float, float]:
            if x < letters[0].left:
                at = (x - letters[0].left) / letter
            elif x > letters[-1].right:
                at = len(letters) + (x - letters[-1].right) / letter
            else:
                j = next(j for j, one in enumerate(letters) if x <= one.right)
                at = j + max(0.0, x - letters[j].left) / max(0.1, letters[j].right - letters[j].left)
            return at, (y - base) / em, width / em

        return {"k": "on", **self.words(k, first, last), "s": strokes(group, place, FINE)}

    def by(self, first: int, last: int, side: int, group: Sequence[Mark]) -> dict:
        lines = self.sheet.lines[first:last + 1]
        top, foot, em = lines[0].top, lines[-1].foot, self.high / EM
        edge = max(line.letters[-1].right for line in self.sheet.lines) if side else min(line.letters[0].left for line in self.sheet.lines)
        return {"k": "by", **self.said(self.starts[first], self.starts[last] + len(lines[-1].text)), "e": side,
                "s": strokes(group, lambda x, y, width: ((x - edge) / em, (y - top) / max(1.0, foot - top), width / em), FINE)}

    def note(self, group: Sequence[Mark]) -> dict:
        left, top, right, foot = edges(group)
        middle = min(top + self.high, (top + foot) / 2)
        k = min(range(len(self.sheet.lines)), key=lambda k: abs((self.sheet.lines[k].top + self.sheet.lines[k].foot) / 2 - middle)) if self.sheet.lines else None
        words = self.words(k, 0, len(self.sheet.lines[k].text)) if k is not None else {"t": "", "b": self.outside[0][-AROUND:], "a": self.outside[1][:AROUND]}
        return {"k": "note", **words, "w": round(right - left), "h": round(foot - top), "s": strokes(group, lambda x, y, width: (x - left, y - top, width), STEP)}

    def tied(self, marks: Sequence[Mark]) -> list[dict]:
        made, rest = [], []
        for mark in marks if len(self.sheet.lines) >= FEW_LINES else ():
            k = under(mark, self.sheet, self.high)
            if k is None:
                rest.append(mark)
            else:
                made.append((self.sheet.lines[k].top, self.on(k, [mark])))
        if len(self.sheet.lines) < FEW_LINES:
            rest = list(marks)
        for group in grouped(rest):
            top = edges(group)[1]
            if len(self.sheet.lines) >= FEW_LINES:
                if (k := around(group, self.sheet, self.high)) is not None:
                    made.append((top, self.on(k, group)))
                    continue
                if found := beside(group, self.sheet, self.high):
                    made.append((top, self.by(*found, group)))
                    continue
            made.append((top, self.note(group)))
        return [note for _, note in sorted(made, key=lambda one: one[0])]

    def lit(self, text: str, boxes: Sequence[Sequence[float]]) -> dict[str, str]:
        rows = [k for k, line in enumerate(self.sheet.lines) for x, y, wide, high in boxes if line.top < y + high / 2 < line.foot and shared(line, x, x + wide)]
        if not rows:
            return {"t": text, "b": "", "a": ""}
        (x, y, wide, high), (u, v, broad, _) = min(boxes, key=lambda box: (round(box[1] / 10), box[0])), max(boxes, key=lambda box: (round(box[1] / 10), box[0]))
        first, last = words_at(self.sheet.lines[min(rows)], x, x + wide)[0], words_at(self.sheet.lines[max(rows)], u, u + broad)[1]
        found = self.said(self.starts[min(rows)] + first, self.starts[max(rows)] + last)
        return {"t": text, "b": found["b"], "a": found["a"]}


def shape(scene: Scene, page: Page | None) -> dict:
    page = page or Page(NOTHING)
    lit = [{"k": "lit", "c": one.colour, **page.lit(one.text, one.boxes)} for one in scene.highlights if one.text.strip()]
    return {"notes": lit + page.tied(marks_of(scene, page.sheet.high))}
