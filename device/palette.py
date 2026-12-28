from __future__ import annotations

import json

PENS = {
    "paintbrush": 12,
    "mechanical-pencil": 13,
    "pencil": 14,
    "ballpoint": 15,
    "marker": 16,
    "fineliner": 17,
    "calligraphy": 21,
}
HIGHLIGHTER = 18
HIGHLIGHTS = {"yellow": 3, "green": 4, "pink": 5, "blue": 14, "orange": 15, "grey": 16}
PALETTE_RGB = 4278190080
THICKNESSES = (1, 2, 3)
ACTIONS = {"undo": ("Undo", 90), "redo": ("Redo", 91)}


class PaletteError(ValueError):
    pass


def pick(table: dict, name: object, kind: str) -> object:
    if name not in table:
        raise PaletteError(f"{name!r} is not a {kind}. Use one of: {', '.join(table)}")
    return table[name]


def thickness(tool: dict) -> int:
    value = tool["thickness"]
    if isinstance(value, bool) or value not in THICKNESSES:
        raise PaletteError(f"{value!r} is not a thickness. Use 1, 2 or 3")
    return value


def entry(tool: dict) -> dict:
    keys = set(tool)
    if keys == {"highlight", "thickness"}:
        return {
            "type": "Highlighter",
            "tool": HIGHLIGHTER,
            "rgb": PALETTE_RGB,
            "paletteEnum": pick(HIGHLIGHTS, tool["highlight"], "highlighter colour"),
            "thickness": thickness(tool),
            "capture": False,
        }
    if keys == {"pen"}:
        return {"type": "Tool", "tool": pick(PENS, tool["pen"], "pen")}
    if keys == {"thickness"}:
        return {"type": "Thick", "thickness": thickness(tool)}
    if keys == {"action"}:
        label, number = pick(ACTIONS, tool["action"], "palette action")
        return {"type": label, "tool": number, "thickness": 0, "capture": 0}
    raise PaletteError(f"{tool} is not a palette tool")


def position(place: dict) -> tuple[float, float]:
    if not all(0 <= place[name] < 1 for name in ("across", "down")):
        raise PaletteError("the palette position is outside the screen")
    return round(1 - place["across"], 4), round(1 - place["down"], 4)


def preset(tools: list[dict], bar: dict, layers: dict) -> dict:
    if not tools:
        raise PaletteError("a preset needs one tool or more")
    (bar_x, bar_y), (layers_x, layers_y) = position(bar), position(layers)
    return {
        "quickTool": [entry(tool) for tool in tools],
        "isfloatQuickActive": True,
        "isLayersActive": False,
        "layersPositionX": layers_x,
        "layersPositionY": layers_y,
        "quickPositionX": bar_x,
        "quickPositionY": bar_y,
    }


def documents(palette: dict) -> dict[str, bytes]:
    return {
        item["file"]: (json.dumps(preset(item["tools"], palette["bar"], palette["layers"]), indent=2) + "\n").encode()
        for item in palette["presets"].values()
    }
