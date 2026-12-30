from __future__ import annotations

import hashlib
import json
import zlib
from collections.abc import Sequence
from itertools import accumulate
from typing import NamedTuple

from .scene import Drawn

FORMAT = "babel-paper-ink/1"
UNITS_PER_INCH = 226
STEP = 8
BAND = 4
FLAT_ROW = 14
NEAR_ROW = 45
TALL_ROW = 1.7


class Stroke(NamedTuple):
    tool: int
    width: float
    points: tuple[tuple[float, float], ...]


class Reading(NamedTuple):
    text: str
    engine: str
    engine_version: str
    language: str = ""
    confidence: float | None = None
    input_sha256: str = ""


class Ink(NamedTuple):
    digest: str
    strokes: tuple[Stroke, ...]

    @property
    def rows(self) -> tuple[tuple[Stroke, ...], ...]:
        return rows_of(self.strokes)

    def as_json(self) -> str:
        rows = [[{"tool": one.tool, "width": one.width, "points": one.points} for one in row] for row in self.rows]
        return json.dumps({"format": FORMAT, "ink": self.digest, "units_per_inch": UNITS_PER_INCH, "rows": rows}, separators=(",", ":"))


def pack(drawn: Sequence[Drawn]) -> tuple[str, bytes]:
    shapes, shifts = [], []
    for stroke in drawn:
        moves, last_x, last_y = [], 0, 0
        for x, y in stroke.points:
            now_x, now_y = round(x * STEP), round(y * STEP)
            moves += [now_x - last_x, now_y - last_y]
            last_x, last_y = now_x, now_y
        shapes.append([stroke.tool, round(stroke.width * STEP), moves])
        shifts.append([round(stroke.right * STEP), round(stroke.down * STEP)])
    said = json.dumps(shapes, separators=(",", ":")).encode()
    return hashlib.sha256(said).hexdigest(), zlib.compress(json.dumps([shapes, shifts], separators=(",", ":")).encode())


def places_of(held: bytes) -> list:
    return json.loads(zlib.decompress(held))[1]


def unpack(digest: str, held: bytes) -> Ink:
    shapes, shifts = json.loads(zlib.decompress(held))
    strokes = []
    for (tool, width, moves), (right, down) in zip(shapes, shifts, strict=True):
        points, x, y = [], right, down
        for move_x, move_y in zip(moves[::2], moves[1::2], strict=True):
            x, y = x + move_x, y + move_y
            points.append((x / STEP, y / STEP))
        strokes.append(Stroke(tool, width / STEP, tuple(points)))
    return Ink(digest, tuple(strokes))


def parted(members: list[int], spans: list[tuple[float, float]], tall: float) -> list[list[int]]:
    top, bottom = min(spans[one][0] for one in members), max(spans[one][1] for one in members)
    if len(members) < 2 or bottom - top <= tall:
        return [members]
    changes = [0] * (int((bottom - top) / BAND) + 2)
    for one in members:
        changes[int((spans[one][0] - top) / BAND)] += 1
        changes[int((spans[one][1] - top) / BAND) + 1] -= 1
    cover = list(accumulate(changes[:-1]))
    edge = len(cover) // 5
    inside = cover[edge:len(cover) - edge]
    low = first = edge + inside.index(min(inside))
    while low + 1 < len(cover) - edge and cover[low + 1] == cover[first]:
        low += 1
    low = (first + low) // 2
    if cover[low] > 0.4 * min(max(cover[:low + 1]), max(cover[low:])):
        return [members]
    middle = top + low * BAND
    upper = [one for one in members if sum(spans[one]) / 2 < middle]
    lower = [one for one in members if sum(spans[one]) / 2 >= middle]
    return parted(upper, spans, tall) + parted(lower, spans, tall) if upper and lower else [members]


def rows_of(strokes: Sequence[Stroke]) -> tuple[tuple[Stroke, ...], ...]:
    if not strokes:
        return ()
    spans = [(min(y for _, y in one.points), max(y for _, y in one.points)) for one in strokes]
    heights = sorted(bottom - top for top, bottom in spans)
    usual = max(heights[len(heights) * 4 // 5], FLAT_ROW)
    is_long = [bottom - top > 4 * usual for top, bottom in spans]
    bands: list[list[int]] = []
    reached = 0.0
    for one in sorted((at for at in range(len(strokes)) if not is_long[at]), key=spans.__getitem__):
        if bands and spans[one][0] <= reached:
            bands[-1].append(one)
            reached = max(reached, spans[one][1])
        else:
            bands.append([one])
            reached = spans[one][1]
    rows = [part for band in bands for part in parted(band, spans, TALL_ROW * usual)]
    edges = [[min(spans[one][0] for one in row), max(spans[one][1] for one in row)] for row in rows]
    at = 0
    while at < len(rows) and len(rows) > 1:
        top, bottom = edges[at]
        near = [(edges[to][0] - bottom if to > at else top - edges[to][1], to) for to in (at + 1, at - 1) if 0 <= to < len(rows)]
        gap, to = min(near)
        if bottom - top < FLAT_ROW and gap <= NEAR_ROW:
            rows[to].extend(rows[at])
            edges[to] = [min(top, edges[to][0]), max(bottom, edges[to][1])]
            del rows[at], edges[at]
            at = max(0, at - 1)
        else:
            at += 1
    for one in (at for at in range(len(strokes)) if is_long[at]):
        middle = sum(spans[one]) / 2
        min(zip(rows, edges, strict=True), key=lambda row: abs(sum(row[1]) / 2 - middle))[0].append(one)
    return tuple(tuple(strokes[one] for one in sorted(row)) for row in rows)
