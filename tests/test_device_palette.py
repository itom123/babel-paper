from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from device import palette
from device.catalog import Profile

BAR = {"across": 0.1, "down": 0}


class Palette(unittest.TestCase):
    def test_entries_have_the_shape_of_the_extension(self) -> None:
        cases = {
            "highlighter": (
                {"highlight": "green", "thickness": 2},
                {
                    "type": "Highlighter",
                    "tool": 18,
                    "rgb": 4278190080,
                    "paletteEnum": 4,
                    "thickness": 2,
                    "capture": False,
                },
            ),
            "pen": ({"pen": "fineliner"}, {"type": "Tool", "tool": 17}),
            "thickness": ({"thickness": 3}, {"type": "Thick", "thickness": 3}),
            "undo": ({"action": "undo"}, {"type": "Undo", "tool": 90, "thickness": 0, "capture": 0}),
            "redo": ({"action": "redo"}, {"type": "Redo", "tool": 91, "thickness": 0, "capture": 0}),
        }
        for name, (tool, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(palette.entry(tool), expected)

    def test_unknown_tools_stop(self) -> None:
        cases = (
            {},
            {"pen": "eraser"},
            {"pen": "highlighter"},
            {"highlight": "yellow"},
            {"highlight": "red", "thickness": 2},
            {"highlight": "yellow", "thickness": 4},
            {"thickness": True},
            {"thickness": "2"},
            {"action": "erase"},
            {"pen": "fineliner", "thickness": 2},
        )
        for tool in cases:
            with self.subTest(tool), self.assertRaises(palette.PaletteError):
                palette.entry(tool)

    def test_bar_is_on_the_screen(self) -> None:
        made = palette.preset([{"action": "undo"}], BAR, {"across": 0.25, "down": 0.5})
        self.assertEqual((made["quickPositionX"], made["quickPositionY"]), (0.9, 1))
        self.assertEqual((made["layersPositionX"], made["layersPositionY"]), (0.75, 0.5))
        for place in ({"across": 1, "down": 0}, {"across": 0, "down": -0.1}):
            with self.subTest(place), self.assertRaises(palette.PaletteError):
                palette.preset([{"action": "undo"}], place, BAR)

    def test_empty_preset_stops(self) -> None:
        with self.assertRaises(palette.PaletteError):
            palette.preset([], BAR, BAR)

    def test_profile_presets_have_their_purpose(self) -> None:
        made = {name: json.loads(data) for name, data in palette.documents(Profile.load().palette).items()}
        kinds = {name: [tool["type"] for tool in item["quickTool"]] for name, item in made.items()}
        self.assertEqual(kinds["quickTool.json"].count("Highlighter"), 4)
        self.assertEqual({"Highlighter", "Tool", "Thick", "Undo", "Redo"}, set(kinds["quickTool2.json"]))
        self.assertEqual(kinds["quickTool3.json"].count("Tool"), 4)
        self.assertNotIn("Highlighter", kinds["quickTool3.json"])
        self.assertTrue(all(item["isfloatQuickActive"] and not item["isLayersActive"] for item in made.values()))


if __name__ == "__main__":
    unittest.main()
