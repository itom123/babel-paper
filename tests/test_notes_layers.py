from __future__ import annotations

import json
import sqlite3
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notes_made_up import OWNER, STRANGER, MadePage, NotesCase, old_page  # noqa: E402

from notes import layers, places, readers, scene  # noqa: E402
from notes.index import NoteIndex  # noqa: E402

BUILTIN = readers.chosen("builtin")


def shaped(page) -> dict:
    return layers.shape(readers.read_page(BUILTIN, {"ink": page.data() if isinstance(page, MadePage) else page}))


class Shapes(unittest.TestCase):
    def test_a_stroke_keeps_its_pen_colour_width_and_place(self):
        page = MadePage().stroke([(10.5, 20.0), (12.0, 18.0)], tool=17, colour=6, width=2.0).stroke([(0, 0), (9, 0)], tool=18, colour=4, width=30.0)
        self.assertEqual(shaped(page)["strokes"], [[17, "#4e69c9", [84, 160, 16, 12, -16, 16]], [18, "#a1d87d", [0, 0, 240, 72, 0, 240]]])

    def test_a_highlight_keeps_its_words_and_boxes(self):
        said = shaped(MadePage().highlight("marked", top=300.0, colour=9, rgba=(1, 2, 3, 255)))
        self.assertEqual((said["old"], said["lit"]), (False, [["#010203", "marked", [[-500.0, 300.0, 400.0, 50.0]]]]))

    def test_the_name_of_a_colour_counts_when_its_value_is_empty(self):
        for number, name in ((3, "yellow"), (5, "pink"), (8, "grey"), (14, "blue"), (15, "orange"), (16, "grey")):
            page = MadePage().highlight("marked", colour=number, rgba=(0, 0, 0, 255))
            self.assertEqual(shaped(page)["lit"][0][0], name)
        self.assertEqual(shaped(MadePage().highlight("marked", colour=9, rgba=(0, 0, 0, 255)))["lit"][0][0], "#000000")
        self.assertEqual(shaped(MadePage().highlight("marked", colour=3, rgba=(254, 253, 96, 255)))["lit"][0][0], "#fefd60")

    def test_see_through_paint_keeps_how_much_it_covers(self):
        self.assertEqual([scene.paint_of(9, rgba) for rgba in ((33, 30, 28, 64), (199, 199, 198, 255))], ["#211e1c40", "#c7c7c6"])
        self.assertEqual([scene.paint_of(16, None), scene.paint_of(16, (0, 0, 0, 255))], ["#c7c7c6", "#c7c7c6"])

    def test_rubbed_and_hidden_ink_is_not_drawn(self):
        line = [(float(x), 50.0) for x in range(0, 200, 5)]
        rubbed = shaped(old_page([line, (6, [(100.0, 20.0), (100.0, 80.0)])]))
        self.assertEqual((rubbed["old"], [stroke[0] for stroke in rubbed["strokes"]].count(6), len(rubbed["strokes"])), (True, 0, 2))
        hidden = MadePage().layer((0, 12), is_visible=False).stroke([(2, 2), (7, 7)], layer=(0, 12)).stroke([(1, 1)], is_gone=True).stroke([(4, 4), (9, 9)], tool=8)
        self.assertEqual(shaped(hidden)["strokes"], [])


class Kept(NotesCase):
    def renew(self, owner: str = OWNER) -> dict[str, int]:
        with NoteIndex(self.path) as index:
            return layers.renew(index, self.tablet.root, owner)

    def held(self) -> dict[str, dict]:
        conn = sqlite3.connect(self.path.with_name(layers.NAME))
        try:
            return {row[0]: json.loads(zlib.decompress(row[1])) for row in conn.execute("SELECT revision, data FROM layers")}
        finally:
            conn.close()

    def test_only_pages_of_a_pdf_are_kept_and_only_their_present_version(self):
        name, pages = self.tablet.document("Book", MadePage().write("中"), MadePage().highlight("words"), kind="pdf")
        self.tablet.document("Notebook", MadePage().write("大"))
        self.scan()
        self.assertEqual(self.renew(), {"kept": 0, "made": 2, "waiting": 0, "removed": 0})
        self.assertEqual(self.renew(), {"kept": 2, "made": 0, "waiting": 0, "removed": 0})
        before = self.held()
        self.tablet.page(name, pages[0], MadePage().write("木"))
        self.assertEqual(self.renew()["made"], 0)
        self.scan()
        self.assertEqual(self.renew(), {"kept": 1, "made": 1, "waiting": 0, "removed": 1})
        self.assertEqual(len(before.keys() & self.held().keys()), 1)

    def test_a_page_that_changed_after_the_scan_waits(self):
        name, pages = self.tablet.document("Book", MadePage().write("中"), kind="pdf")
        self.scan()
        self.tablet.page(name, pages[0], MadePage().write("木"))
        self.assertEqual(self.renew(), {"kept": 0, "made": 0, "waiting": 1, "removed": 0})

    def test_another_account_and_another_file_are_left_alone(self):
        self.tablet.document("Book", MadePage().write("中"), kind="pdf")
        self.scan()
        self.renew()
        self.assertEqual((self.renew(STRANGER)["removed"], len(self.held())), (0, 1))
        self.path.with_name(layers.NAME).unlink()
        with sqlite3.connect(self.path.with_name(layers.NAME)) as other:
            other.execute("CREATE TABLE layers(x)")
        other.close()
        with self.assertRaises(places.WrongPlace):
            self.renew()


if __name__ == "__main__":
    unittest.main()
