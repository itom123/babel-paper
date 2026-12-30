from __future__ import annotations

import json
import re
import zlib
from typing import NamedTuple

from .scene import Drawn, Scene

TABLE = (
    "CREATE TABLE IF NOT EXISTS sheets(revision TEXT PRIMARY KEY, owner TEXT NOT NULL, template TEXT NOT NULL, left REAL NOT NULL, top REAL NOT NULL, "
    "wide REAL NOT NULL, high REAL NOT NULL, screen REAL NOT NULL, small BLOB NOT NULL) WITHOUT ROWID"
)
EDGE, FOOT = 24.0, 90.0
NEAR = 5.0
RULES = "pictures 1"
RULED = re.compile(r"P? ?(Lines|Dots|Grid|Margin|Hexagon)\b(?: (small|medium|large|S|M|L)\b)?", re.IGNORECASE)
SIZES = {"s": "small", "m": "medium", "l": "large"}


PICTURES = (
    "CREATE TABLE IF NOT EXISTS pictures(revision TEXT NOT NULL, name TEXT NOT NULL, owner TEXT NOT NULL, data BLOB, PRIMARY KEY(revision, name)) WITHOUT ROWID"
)


class Size(NamedTuple):
    left: float
    top: float
    wide: float
    high: float
    screen: float


def template_of(name: object) -> str:
    found = RULED.match(name) if isinstance(name, str) else None
    if not found:
        return ""
    size = (found[2] or "medium").lower()
    return f"{found[1].lower()} {SIZES.get(size, size)}"


def size_of(scene: Scene) -> Size:
    wide, high = scene.paper
    across, down = [], []
    for one in scene.shown:
        half = one.width / 2
        for x, y in one.points:
            across.append((x + one.right - half, x + one.right + half))
            down.append((y + one.down - half, y + one.down + half))
    for row in scene.rows:
        across.append((row.x, row.x + row.wide))
        down.append((row.y - row.size, row.y))
    for lit in scene.highlights:
        for x, y, box_wide, box_high in lit.boxes:
            across.append((x, x + box_wide))
            down.append((y, y + box_high))
    for left, top, right, bottom in (one.bounds for one in scene.pictures):
        across.append((left, right))
        down.append((top, bottom))
    if not down:
        return Size(-wide / 2, 0.0, float(wide), float(high), float(high))
    left, right = min(one for one, _ in across), max(one for _, one in across)
    top, bottom = min(one for one, _ in down), max(one for _, one in down)
    left = min(-wide / 2, left - EDGE if left < -wide / 2 else left)
    right = max(wide / 2, right + EDGE if right > wide / 2 else right)
    top = min(0.0, top - EDGE if top < 0 else top)
    bottom = max(float(high), bottom + FOOT if bottom > high - EDGE else bottom)
    return Size(*(round(value, 1) for value in (left, top, right - left, bottom - top, high)))


def thinned(one: Drawn) -> list[int]:
    places = [(x + one.right, y + one.down) for x, y in one.points]
    kept = [places[0]]
    for place in places[1:]:
        if abs(place[0] - kept[-1][0]) + abs(place[1] - kept[-1][1]) >= NEAR:
            kept.append(place)
    if len(places) > 1 and kept[-1] != places[-1]:
        kept.append(places[-1])
    moves, last_x, last_y = [], 0, 0
    for x, y in kept:
        now_x, now_y = round(x), round(y)
        moves += [now_x - last_x, now_y - last_y]
        last_x, last_y = now_x, now_y
    return moves


def rows_of(scene: Scene) -> list[list]:
    return [[round(row.x, 1), round(row.y, 1), row.size, row.style, row.text, round(row.wide, 1)] for row in scene.rows]


def lit_of(scene: Scene) -> list[list]:
    return [[one.colour, "", [[round(edge) for edge in box] for box in one.boxes]] for one in scene.highlights if one.boxes]


def pictures_of(scene: Scene) -> list[list]:
    return [[one.name, [round(value, 2) for place in one.corners for value in place], [round(value, 5) for value in one.part]] for one in scene.pictures]


def small(scene: Scene) -> bytes:
    strokes = [[one.tool, one.paint, round(one.width, 1), thinned(one)] for one in scene.shown if one.points]
    said = {"rows": rows_of(scene), "strokes": strokes, "lit": lit_of(scene), "pictures": pictures_of(scene)}
    return zlib.compress(json.dumps(said, ensure_ascii=False, separators=(",", ":")).encode(), 6)
