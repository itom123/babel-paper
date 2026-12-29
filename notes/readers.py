from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable, Iterator
from importlib import metadata, util
from io import BytesIO
from typing import NamedTuple

from . import lines
from .scene import END_ANCHOR, MOST_LETTERS, STYLES, Highlight, Line, Scene, Unreadable, anchors, colour_of, drawn, finished, name_of, on_page, paint_of, paragraphs

CHOICES = ("auto", "builtin", "rmscene")


class Reader(NamedTuple):
    name: str
    read: Callable[[bytes, frozenset[int]], Scene]


def version() -> str | None:
    if util.find_spec("rmscene") is None:
        return None
    with contextlib.suppress(metadata.PackageNotFoundError):
        return metadata.version("rmscene")
    return None


@contextlib.contextmanager
def silent() -> Iterator[None]:
    logger = logging.getLogger("rmscene")
    was_open, quiet = logger.propagate, logging.NullHandler()
    logger.addHandler(quiet)
    logger.propagate = False
    try:
        yield
    finally:
        logger.propagate = was_open
        logger.removeHandler(quiet)


def upstream(data: bytes) -> Scene:
    from rmscene import scene_items, scene_stream, text
    from rmscene.scene_tree import SceneTree

    scene, tree = Scene("6", f"rmscene {version()}"), SceneTree()
    held: list[Line] = []

    def walk(group: scene_items.Group, places: dict, right: float, down: float, is_shown: bool) -> None:
        for item, value in group.children.items():
            if value is None:
                continue
            if isinstance(value, scene_items.Group):
                anchor = value.anchor_id and (value.anchor_id.value.part1, value.anchor_id.value.part2)
                lower = places.get(anchor, places.get(END_ANCHOR, 0.0)) if anchor else 0.0
                further = value.anchor_origin_x.value if value.anchor_origin_x else 0.0
                walk(value, places, right + further, down + lower, is_shown and value.visible.value)
            elif not is_shown:
                scene.hidden += 1
            elif isinstance(value, scene_items.GlyphRange):
                boxes = on_page((box.x, box.y, box.w, box.h) for box in value.rectangles)
                name = name_of((item.part1, item.part2))
                scene.highlights.append(Highlight(name, value.text, colour_of(value.color, value.color_rgba), boxes, value.start, value.length))
            else:
                widths = (point.width / 4 for point in value.points)
                paint = paint_of(int(value.color), value.color_rgba)
                scene.drawn.append(drawn(int(value.tool), widths, ((point.x, point.y) for point in value.points), right, down, paint))

    with silent():
        blocks = list(scene_stream.read_blocks(BytesIO(data)))
        scene.lost = sum(
            isinstance(block, scene_stream.UnreadableBlock) or isinstance(block, scene_stream.SceneTextItemBlock) and bool(block.extra_value_data)
            for block in blocks)
        scene_stream.build_tree(tree, (block for block in blocks if not isinstance(block, scene_stream.UnreadableBlock)))
        places = {}
        if tree.root_text:
            if sum(item.deleted_length for item in tree.root_text.items.sequence_items()) > MOST_LETTERS:
                raise Unreadable("the text is too long")
            for part in text.TextDocument.from_scene_item(tree.root_text).contents:
                letters = [(letter.part1, letter.part2) for run in part.contents for letter in run.i]
                held.append(Line((part.start_id.part1, part.start_id.part2), STYLES.get(int(part.style.value), "plain"), str(part), letters))
            if held and held[0].start != lines.START:
                held.insert(0, Line(lines.START, "plain", "", []))
            places = anchors(held, tree.root_text.pos_y, tree.root_text.width)
        walk(tree.root, places, 0.0, 0.0, True)
    scene.typed = paragraphs(held)
    return scene


def with_upstream(data: bytes, hidden_layers: frozenset[int]) -> Scene:
    if lines.version_of(data) != 6:
        return lines.read(data, hidden_layers)
    try:
        return upstream(data)
    except Exception as trouble:
        raise Unreadable(f"rmscene stopped with {type(trouble).__name__}") from None


def least_lost(data: bytes, hidden_layers: frozenset[int]) -> Scene:
    try:
        one = with_upstream(data, hidden_layers)
    except Unreadable:
        return lines.read(data, hidden_layers)
    if one.lost and one.format == "6":
        with contextlib.suppress(Unreadable):
            other = lines.read(data, hidden_layers)
            return other if other.lost < one.lost else one
    return one


def chosen(choice: str = "auto") -> Reader:
    if choice not in CHOICES:
        raise ValueError(f"the reader must be one of {', '.join(CHOICES)}")
    found = version()
    if choice == "rmscene" and found is None:
        raise ValueError("rmscene is not installed")
    if choice == "builtin" or found is None:
        return Reader(lines.NAME, lines.read)
    return Reader(f"rmscene {found}", with_upstream) if choice == "rmscene" else Reader(f"rmscene {found} + {lines.NAME}", least_lost)


def scene_of(reader: Reader, parts: dict[str, bytes]) -> Scene:
    scene = Scene("", lines.NAME)
    if "ink" in parts:
        is_old = lines.version_of(parts["ink"]) != 6
        scene = reader.read(parts["ink"], lines.layers_hidden(parts["layers"]) if is_old and "layers" in parts else frozenset())
    if scene.format != "6" and "highlights" in parts:
        scene.highlights += lines.old_highlights(parts["highlights"])
    return finished(scene)


def read_page(reader: Reader, parts: dict[str, bytes]) -> Scene:
    try:
        return scene_of(reader, parts)
    except Unreadable:
        raise
    except Exception as trouble:
        raise Unreadable(f"the reader stopped with {type(trouble).__name__}") from None
