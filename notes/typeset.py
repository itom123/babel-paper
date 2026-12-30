from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

LETTERS = {
    0x20: (
        235, 305, 345, 589, 541, 733, 667, 192, 317, 317, 434, 540, 236, 338, 218, 358, 574, 321, 512, 511, 555, 516, 553, 453, 552, 553, 258, 269, 550, 557, 550, 443,
        858, 671, 614, 672, 715, 572, 543, 711, 728, 268, 268, 675, 558, 901, 725, 772, 585, 772, 656, 583, 639, 699, 671, 1000, 643, 602, 614, 340, 358, 340, 550, 483,
        500, 521, 606, 485, 605, 507, 337, 528, 584, 247, 247, 538, 247, 877, 584, 581, 606, 592, 371, 456, 341, 567, 503, 748, 494, 501, 488, 372, 295, 372, 540),
    0xA0: (
        235, 305, 546, 560, 581, 544, 300, 590, 300, 802, 345, 439, 538, 338, 485, 300, 365, 538, 351, 345, 300, 575, 545, 218, 300, 247, 388, 439, 793, 803, 891, 406,
        671, 671, 671, 671, 671, 671, 852, 672, 572, 572, 572, 572, 268, 268, 268, 268, 735, 725, 772, 772, 772, 772, 772, 514, 772, 699, 699, 699, 699, 602, 584, 663,
        521, 521, 521, 521, 521, 521, 766, 485, 507, 507, 507, 507, 247, 247, 247, 247, 557, 584, 581, 581, 581, 581, 581, 540, 581, 567, 567, 567, 567, 501, 606, 501),
    0x2013: (627, 927),
    0x2018: (193, 193, 221),
    0x201C: (356, 356, 383),
    0x2022: (367,),
    0x2026: (664,),
}
WIDTHS = {first + place: width / 1000 for first, widths in LETTERS.items() for place, width in enumerate(widths)}
FULL, USUAL = 0x2E80, 0.55
WIDE_BOX = 1000.0


class Look(NamedTuple):
    size: float
    pitch: float
    first: float
    above: float
    below: float


class Row(NamedTuple):
    x: float
    y: float
    size: float
    style: str
    text: str
    wide: float


BODY = Look(32.5, 45.6, 33.9, 33.9, 35.6)
HEADING = Look(63.5, 76.2, 62.7, 127.7, 37.2)
LARGE, SMALL = Look(45.0, 54.0, 47.3, 78.3, 31.9), Look(37.2, 44.6, 36.9, 54.6, 29.4)
INDENT = {"bullet": 52.0, "checkbox": 52.0, "checked": 52.0, "bullet2": 100.0}


def look_of(style: str, width: float) -> Look:
    if style == "heading":
        return HEADING
    if style == "bold":
        return LARGE if width > WIDE_BOX else SMALL
    return BODY


def wide(letter: str) -> float:
    number = ord(letter)
    return 1.0 if number >= FULL else WIDTHS.get(number, USUAL)


def broken(text: str, size: float, room: float) -> list[tuple[int, int]]:
    found, start, at, across, last = [], 0, 0, 0.0, 0
    while at < len(text):
        letter = text[at]
        step = wide(letter) * size
        if across + step > room and letter != " " and at > start:
            end = last if last > start else at
            found.append((start, end))
            start = at = end
            across = 0.0
            continue
        across += step
        at += 1
        if letter in " -" or ord(letter) >= FULL:
            last = at
    return [*found, (start, len(text))]


def typeset(lines: Sequence, left: float, top: float, width: float) -> tuple[list[Row], dict, float]:
    rows, places, down, before = [], {}, top, None
    for line in lines:
        look, indent = look_of(line.style, width), INDENT.get(line.style, 0.0)
        base = down + (look.first if before is None else look.above)
        places[line.start] = base if before is None else before
        parts = broken(line.text, look.size, max(look.size, width - indent))
        spots = line.at or range(len(line.letters))
        row = 0
        for letter, spot in zip(line.letters, spots, strict=False):
            while row < len(parts) - 1 and spot >= parts[row][1]:
                row += 1
            places[letter] = base + row * look.pitch
        for row, (start, end) in enumerate(parts):
            text = line.text[start:end].rstrip()
            rows.append(Row(left + indent, base + row * look.pitch, look.size, line.style if not row else f"{line.style} more", text, sum(map(wide, text)) * look.size))
        before = base + (len(parts) - 1) * look.pitch
        down = before + look.below
    if not lines:
        return rows, places, top
    return rows, places, before if lines[-1].text else places[lines[-1].start]
