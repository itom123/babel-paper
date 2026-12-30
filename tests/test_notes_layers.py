from __future__ import annotations

import json
import sqlite3
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notes_made_up import OWNER, STRANGER, MadePage, NotesCase, old_page  # noqa: E402

from notes import layers, places, readers, scene, sheets, typeset  # noqa: E402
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

    def test_pages_are_kept_in_their_present_version_only(self):
        name, pages = self.tablet.document("Book", MadePage().write("中"), MadePage().highlight("words"), kind="pdf")
        self.scan()
        self.assertEqual(self.renew(), {"kept": 0, "made": 2, "waiting": 0, "removed": 0})
        self.assertEqual(self.renew(), {"kept": 2, "made": 0, "waiting": 0, "removed": 0})
        before = self.held()
        self.tablet.page(name, pages[0], MadePage().write("木"))
        self.assertEqual(self.renew()["made"], 0)
        self.scan()
        self.assertEqual(self.renew(), {"kept": 1, "made": 1, "waiting": 0, "removed": 1})
        self.assertEqual(len(before.keys() & self.held().keys()), 1)

    def sheets(self) -> list[dict]:
        conn = sqlite3.connect(self.path.with_name(layers.NAME))
        conn.row_factory = sqlite3.Row
        try:
            return [{**dict(row), "small": json.loads(zlib.decompress(row["small"]))} for row in conn.execute("SELECT * FROM sheets ORDER BY high")]
        finally:
            conn.close()

    def test_a_notebook_is_kept_with_the_size_of_each_page_and_a_light_drawing(self):
        long = MadePage().text("typed").stroke([(-900.0, 100.0), (-899.0, 100.0), (0.0, 5000.0)])
        self.tablet.document("Notebook", MadePage().write("大"), long)
        self.scan()
        self.assertEqual(self.renew()["made"], 2)
        plain, tall = self.sheets()
        self.assertEqual([plain[name] for name in ("left", "top", "wide", "high", "screen")], [-702.0, 0.0, 1404.0, 1872.0, 1872.0])
        self.assertEqual((tall["left"], round(tall["left"] + tall["wide"]), round(tall["high"])), (-926.0, 702, 5092))
        self.assertEqual(tall["small"]["strokes"][0][3], [-900, 100, 900, 4900])
        self.assertEqual([row[4] for row in tall["small"]["rows"]], ["typed"])
        self.assertEqual([row[4] for one in self.held().values() for row in one["rows"]], ["typed"])

    def test_the_paper_of_a_page_follows_the_tablet_without_new_ink(self):
        name, pages = self.tablet.document("Notebook", MadePage().write("大"))
        self.scan()
        self.renew()
        self.assertEqual([one["template"] for one in self.sheets()], [""])
        path = self.tablet.root / f"{name}.content"
        said = json.loads(path.read_text(encoding="utf-8"))
        said["cPages"]["pages"][0]["template"] = {"timestamp": "1:2", "value": "P Lines small"}
        path.write_text(json.dumps(said), encoding="utf-8")
        self.assertEqual(self.renew()["kept"], 1)
        self.assertEqual([one["template"] for one in self.sheets()], ["lines small"])

    def test_a_page_that_was_put_into_a_book_is_kept_like_a_page_of_a_notebook(self):
        name, pages = self.tablet.document("Book", MadePage().write("中"), MadePage().write("木"), kind="pdf")
        path = self.tablet.root / f"{name}.content"
        said = json.loads(path.read_text(encoding="utf-8"))
        del said["cPages"]["pages"][1]["redir"]
        path.write_text(json.dumps(said), encoding="utf-8")
        self.scan()
        self.renew()
        self.assertEqual((len(self.held()), len(self.sheets())), (2, 1))

    def test_a_notebook_in_the_bin_of_the_tablet_goes_and_comes_back_with_it(self):
        name, _ = self.tablet.document("Notebook", MadePage().text("harbour"))
        self.scan()
        self.renew()
        self.tablet.describe(name, "Notebook", parent="trash")
        self.scan(keep=layers.KEPT)
        self.assertEqual((self.renew()["removed"], self.sheets(), self.texts("harbour")), (1, [], []))
        self.tablet.describe(name, "Notebook")
        self.scan(keep=layers.KEPT)
        self.assertEqual((self.renew()["made"], len(self.sheets()), self.texts("harbour")), (1, 1, ["harbour"]))

    def test_a_page_that_was_deleted_on_the_tablet_goes(self):
        name, pages = self.tablet.document("Notebook", MadePage().text("harbour"), MadePage().text("lantern"))
        self.scan(keep=layers.KEPT)
        self.renew()
        self.tablet.order(name, pages, gone=(pages[1],))
        self.tablet.describe(name, "Notebook")
        self.scan(keep=layers.KEPT)
        self.assertEqual((self.renew()["removed"], len(self.sheets()), self.texts("lantern")), (1, 1, []))

    def test_new_rules_for_the_rows_draw_the_pages_of_notebooks_again(self):
        self.addCleanup(typeset._pairs.clear)
        self.tablet.document("Notebook", MadePage().text("To write"))
        self.tablet.document("Book", MadePage().write("中"), MadePage().text("To"), kind="pdf")
        self.scan()
        self.assertEqual((self.renew()["made"], self.renew()["made"]), (3, 0))
        self.path.with_name(typeset.PAIRS_NAME).write_text('{"To": -100}', encoding="utf-8")
        before = self.sheets()[0]["small"]["rows"][0][5]
        self.assertEqual((self.renew()["made"], self.renew()["made"]), (2, 0))
        self.assertAlmostEqual(self.sheets()[0]["small"]["rows"][0][5], before - 3.3, 1)

    PNG = b"\x89PNG\r\n\x1a\nmade up"
    FILE = "0a1b2c3d-0000-4000-8000-00000000000a.png"

    def pictures(self) -> list[tuple]:
        conn = sqlite3.connect(self.path.with_name(layers.NAME))
        try:
            return conn.execute("SELECT name, owner, data FROM pictures").fetchall()
        finally:
            conn.close()

    def hang(self, name: str, page: str, data: bytes) -> None:
        folder = self.tablet.root / name / page
        folder.mkdir(exist_ok=True)
        (folder / self.FILE).write_bytes(data)

    def test_a_picture_is_kept_with_its_page_and_may_arrive_later(self):
        name, pages = self.tablet.document("Notebook", MadePage().picture(self.FILE, ((0, 100), (900, 100), (900, 400), (0, 400))).write("大"))
        self.scan()
        self.assertEqual((self.renew()["made"], self.pictures()), (1, [(self.FILE, OWNER, None)]))
        self.hang(name, pages[0], b"<svg/>")
        self.assertNotIn("pictures", self.renew())
        self.hang(name, pages[0], self.PNG)
        self.assertEqual(self.renew(), {"kept": 1, "made": 0, "waiting": 0, "removed": 0, "pictures": 1})
        self.assertEqual(self.pictures(), [(self.FILE, OWNER, self.PNG)])
        said = [[self.FILE, [0, 100, 900, 100, 0, 400], [0, 0, 1, 1]]]
        self.assertEqual((self.sheets()[0]["small"]["pictures"], next(iter(self.held().values()))["pictures"], self.sheets()[0]["wide"]), (said, said, 1626.0))
        self.tablet.page(name, pages[0], MadePage().write("木"))
        self.scan()
        self.renew()
        self.assertEqual(self.pictures(), [])

    def test_the_writing_beside_a_picture_can_be_searched(self):
        self.tablet.document("Notebook", MadePage().picture(self.FILE).text("harbour"))
        self.assertEqual(self.scan().problems, [])
        self.assertEqual(self.texts("harbour"), ["harbour"])

    def test_the_names_of_the_paper_are_short_and_unknown_paper_is_blank(self):
        names = ("Blank", "P Dots S", "P Lines small", "P Grid medium", "P Margin small", "P Hexagon small", "29b7a561-edbb-48fb-b506-36bc19038e18:p", None)
        self.assertEqual([sheets.template_of(name) for name in names], ["", "dots small", "lines small", "grid medium", "margin small", "hexagon small", "", ""])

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
