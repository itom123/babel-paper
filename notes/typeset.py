from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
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
    0x017D: (614, 488),
    0x0303: (0,),
    0x2028: (0,),
    0x2026: (664,),
}
WIDTHS = {first + place: width / 1000 for first, widths in LETTERS.items() for place, width in enumerate(widths)}
FULL, USUAL, DIGIT = 0x2E80, 0.55, 0.56
MARGIN = 4.0
AT_RIGHT, AT_RIGHT_OLD, OLD_WIDE = 5.0, 8.5, 1404
RULES = 4
PAIRS_NAME = "letter-pairs.json"
NUMBERS = ("number", "number2")
LABEL = 38.0
NEW_ROW = "\u2028"


class Look(NamedTuple):
    size: float
    pitch: float
    first: float
    above: float
    below: float
    has_even_digits: bool = False


class Row(NamedTuple):
    x: float
    y: float
    size: float
    style: str
    text: str
    wide: float


BODY = Look(32.6, 45.6, 33.9, 33.9, 35.6, True)
HEADING = Look(63.5, 76.2, 62.7, 127.7, 37.2)
SUBHEADING, BOLD = Look(45.3, 54.0, 47.3, 78.3, 31.9, True), Look(37.2, 44.6, 36.9, 54.6, 29.4)
LOOKS = {"heading": HEADING, "subheading": SUBHEADING, "bold": BOLD}
INDENT = {"bullet": 51.0, "checkbox": 51.0, "checked": 51.0, "number": 51.0, "bullet2": 95.0, "number2": 95.0}


_pairs: dict[str, float] = {}


def learn(path: Path) -> None:
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
        found = {pair: value / 1000 for pair, value in said.items() if len(pair) == 2 and isinstance(value, int)}
    except (OSError, ValueError, AttributeError, TypeError):
        found = {}
    _pairs.clear()
    _pairs.update(found)


def rules() -> str:
    held = hashlib.sha256(json.dumps(sorted(_pairs.items())).encode()).hexdigest()[:12] if _pairs else "no pairs"
    return f"{RULES} {held}"


def wide(letter: str, before: str = "", has_even_digits: bool = False) -> float:
    number = ord(letter)
    if has_even_digits and ("0" <= letter <= "9" or "0" <= before <= "9"):
        return DIGIT if "0" <= letter <= "9" else WIDTHS.get(number, USUAL) if number < FULL else 1.0
    own = 1.0 if number >= FULL else WIDTHS.get(number, USUAL)
    return own + _pairs.get(before + letter, 0.0)


def length(text: str, has_even_digits: bool = False) -> float:
    return sum(wide(letter, before, has_even_digits) for before, letter in zip(("", *text), text, strict=False))


def broken(text: str, size: float, room: float, has_even_digits: bool = False) -> list[tuple[int, int]]:
    found, start, at, across, last = [], 0, 0, 0.0, 0
    while at < len(text):
        letter = text[at]
        if letter == NEW_ROW:
            found.append((start, at + 1))
            start = at = last = at + 1
            across = 0.0
            continue
        step = wide(letter, text[at - 1] if at > start else "", has_even_digits) * size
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


def typeset(lines: Sequence, left: float, top: float, width: float, paper: int = 0) -> tuple[list[Row], dict, float]:
    rows, places, down, before = [], {}, top, None
    counts = dict.fromkeys(NUMBERS, 0)
    room = width - MARGIN - (AT_RIGHT_OLD if paper == OLD_WIDE else AT_RIGHT)
    for line in lines:
        look, indent = LOOKS.get(line.style, BODY), INDENT.get(line.style, 0.0)
        base = down + (look.first if before is None else look.above)
        places[line.start] = base if before is None else before
        parts = broken(line.text, look.size, max(look.size, room - indent), look.has_even_digits)
        spots = line.at or range(len(line.letters))
        row = 0
        for letter, spot in zip(line.letters, spots, strict=False):
            while row < len(parts) - 1 and spot >= parts[row][1]:
                row += 1
            places[letter] = base + row * look.pitch
        if line.style in counts:
            counts[line.style] += 1
            label = f"{counts[line.style]}."
            rows.append(Row(left + MARGIN + indent - LABEL, base, look.size, "label", label, length(label, look.has_even_digits) * look.size))
        if line.style != "number2":
            counts["number2"] = 0
        if line.style not in counts:
            counts["number"] = 0
        for row, (start, end) in enumerate(parts):
            text = line.text[start:end].rstrip()
            rows.append(Row(left + MARGIN + indent, base + row * look.pitch, look.size, line.style if not row else f"{line.style} more", text, length(text, look.has_even_digits) * look.size))
        before = base + (len(parts) - 1) * look.pitch
        down = before + look.below
    if not lines:
        return rows, places, top
    return rows, places, before if lines[-1].text else places[lines[-1].start]
