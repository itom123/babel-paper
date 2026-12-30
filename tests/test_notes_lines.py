from __future__ import annotations

import json
import random
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notes_made_up import LAYER, TOP_ANCHOR, MadePage, header, named, old_page, outer, writing  # noqa: E402

from notes import lines, readers, typeset  # noqa: E402
from notes.scene import Unreadable, finished  # noqa: E402

BUILTIN = readers.chosen("builtin")


def read(page: MadePage | bytes, **parts: bytes):
    return readers.read_page(BUILTIN, {"ink": page.data() if isinstance(page, MadePage) else page, **parts})


def typed(page: MadePage) -> list[tuple[str, str]]:
    return [(one.style, one.text) for one in read(page).typed]


class TypedText(unittest.TestCase):
    def test_paragraphs_keep_their_style_and_empty_ones_are_left_out(self):
        page = MadePage().text((2, "标题"), "plain", "", (4, "点"), (5, "small"), (6, "to do"), (7, "done"), (3, "bold"), (99, "new style"))
        self.assertEqual(typed(page), [
            ("heading", "标题"), ("plain", "plain"), ("bullet", "点"), ("bullet2", "small"), ("checkbox", "to do"), ("checked", "done"), ("bold", "bold"),
            ("plain", "new style")])

    def test_the_order_comes_from_the_links_and_not_from_the_file(self):
        page = MadePage().letters([((1, 50), (1, 21), (0, 0), 0, "记"), ((1, 20), (0, 0), (0, 0), 0, "手写"), ((1, 30), (1, 21), (1, 50), 0, "笔")])
        self.assertEqual(typed(page), [("plain", "手写笔记")])

    def test_at_the_same_place_the_higher_author_comes_first(self):
        page = MadePage().letters([((1, 20), (0, 0), (0, 0), 0, "AZ"), ((1, 30), (1, 20), (1, 21), 0, "_"), ((2, 9), (1, 20), (1, 21), 0, "12")])
        self.assertEqual(typed(page), [("plain", "A12_Z")])

    def test_deleted_letters_and_format_codes_are_not_text(self):
        page = MadePage().letters([((1, 20), (0, 0), (0, 0), 0, "ab"), ((1, 40), (1, 21), (0, 0), 3, ""), ((1, 50), (1, 42), (0, 0), 0, 1), ((1, 51), (1, 50), (0, 0), 0, "c")])
        self.assertEqual(typed(page), [("plain", "abc")])

    def test_a_paragraph_keeps_its_name_when_its_text_changes(self):
        before = read(MadePage().letters([((1, 20), (0, 0), (0, 0), 0, "one\ntwo")]))
        after = read(MadePage().letters([((1, 20), (0, 0), (0, 0), 0, "one\ntwo"), ((1, 60), (1, 26), (0, 0), 0, " more")]))
        self.assertEqual([one.item for one in before.typed], [one.item for one in after.typed])
        self.assertEqual(after.typed[1].text, "two more")

    def test_a_circle_in_the_order_is_counted_as_lost(self):
        scene = read(MadePage().letters([((1, 20), (1, 30), (0, 0), 0, "a"), ((1, 30), (1, 20), (0, 0), 0, "b")]))
        self.assertEqual((scene.typed, scene.lost), ([], 1))


class Highlights(unittest.TestCase):
    def test_lines_of_one_highlight_are_joined(self):
        page = MadePage().highlight("own operating system,", 100).highlight("named Codex.", 122).highlight("Another one.", 300)
        self.assertEqual([one.text for one in read(page).highlights], ["own operating system, named Codex.", "Another one."])

    def test_chinese_lines_are_joined_without_a_space_and_korean_lines_with_one(self):
        self.assertEqual([one.text for one in read(MadePage().highlight("这是手", 10).highlight("写笔记", 13)).highlights], ["这是手写笔记"])
        self.assertEqual([one.text for one in read(MadePage().highlight("한국어", 10).highlight("문장", 14)).highlights], ["한국어 문장"])

    def test_new_files_have_no_start_and_the_place_decides(self):
        page = MadePage().highlight("second line", top=350).highlight("far away", top=900).highlight("top", top=100)
        self.assertEqual([one.text for one in read(page).highlights], ["top", "second line", "far away"])
        self.assertEqual([one.text for one in read(MadePage().highlight("one", top=300).highlight("two", top=345)).highlights], ["one two"])

    def test_two_colours_are_two_highlights(self):
        page = MadePage().highlight("one", 10, colour=3).highlight("two", 14, colour=4).highlight("three", 18, colour=9, rgba=(255, 237, 117, 255))
        self.assertEqual([(one.text, one.colour) for one in read(page).highlights], [("one", "yellow"), ("two", "green"), ("three", "#ffed75")])

    def test_the_old_list_of_highlights_is_read_for_old_pages_only(self):
        held = json.dumps({"highlights": [[{"text": "旧的 highlight", "start": 5, "length": 12, "color": 4, "rects": [{"x": 10, "y": 20, "width": 30, "height": 40}]}]]}).encode()
        scene = readers.read_page(BUILTIN, {"highlights": held})
        self.assertEqual([(one.text, one.colour, one.boxes[0][:2]) for one in scene.highlights], [("旧的 highlight", "green", (-692.0, 20.0))])
        self.assertEqual(len(read(old_page([[(0, 0), (9, 9)]]), highlights=held).highlights), 1)
        self.assertEqual(read(MadePage(), highlights=held).highlights, [])
        with self.assertRaises(Unreadable):
            readers.read_page(BUILTIN, {"highlights": b"[1]"})


class Pictures(unittest.TestCase):
    FILE = "0a1b2c3d-0000-4000-8000-00000000000a.png"

    def test_a_picture_has_its_file_its_corners_and_its_part(self):
        page = MadePage().picture(self.FILE, ((10, 20), (110, 20), (110, 70), (10, 70)), (0.25, 0.0, 0.75, 1.0)).stroke([(0, 0), (1, 1)])
        scene = read(page)
        self.assertEqual((scene.lost, len(scene.drawn)), (0, 1))
        self.assertEqual(scene.pictures, [(self.FILE, ((10, 20), (110, 20), (10, 70)), (0.25, 0.0, 0.75, 1.0))])
        self.assertEqual(scene.pictures[0].bounds, (10, 20, 110, 70))

    def test_a_picture_beside_text_goes_with_its_row_and_a_turned_one_keeps_its_corners(self):
        page = MadePage().text("first", "second").layer((1, 7), parent=LAYER, anchor=(1, 1008), right=-464.0).picture(self.FILE, layer=(1, 7))
        page.stroke([(0, 0)], layer=(1, 7)).picture(self.FILE, ((100, 0), (100, 50), (0, 50), (0, 0)))
        beside, turned = sorted(read(page).pictures, key=lambda one: one.corners[0][0])
        self.assertEqual(beside.corners[0], (-464.0, read(page).drawn[0].down))
        self.assertEqual((turned.corners, turned.bounds), (((100, 0), (100, 50), (0, 0)), (0, 0, 100, 50)))

    def test_a_picture_that_was_removed_or_is_on_a_hidden_layer_is_not_shown(self):
        page = MadePage().layer((0, 12), is_visible=False).picture(self.FILE, layer=(0, 12))
        page.blocks.append(page.placed(15, LAYER, b"", 2, gone=1))
        scene = read(page)
        self.assertEqual((scene.pictures, scene.hidden, scene.lost), ([], 1, 0))

    def test_a_picture_without_a_known_file_is_counted_as_lost(self):
        for page in (MadePage().picture(self.FILE, is_listed=False), MadePage().picture("../away.png"), MadePage().picture(self.FILE, part=(0.5, 0.0, 0.5, 1.0)), MadePage().picture(self.FILE, ((float("nan"), 0),) * 4)):
            scene = read(page.stroke([(0, 0), (1, 1)]))
            self.assertEqual((scene.pictures, scene.lost, len(scene.drawn)), ([], 1, 1))


class Drawing(unittest.TestCase):
    def test_only_writing_that_the_tablet_shows_is_kept(self):
        page = MadePage().layer((0, 12), is_visible=False)
        page.stroke([(0, 0), (5, 5)]).stroke([(1, 1), (6, 6)], is_gone=True).stroke([(2, 2), (7, 7)], layer=(0, 12)).highlight("hidden", layer=(0, 12))
        page.stroke([(3, 3), (8, 8)], tool=18).stroke([(4, 4), (9, 9)], tool=8)
        scene = read(page)
        self.assertEqual(([stroke.points for stroke in scene.drawn], scene.hidden, scene.marks, scene.lost), ([((0, 0), (5, 5))], 2, 1, 0))
        self.assertEqual(scene.highlights, [])

    def test_ink_beside_text_is_placed_at_its_line(self):
        page = MadePage().text("first", "second").layer((1, 7), parent=LAYER, anchor=TOP_ANCHOR, right=-464.0).layer((1, 8), parent=LAYER, anchor=(1, 1008), right=-464.0)
        page.stroke([(0, 0)], layer=(1, 7)).stroke([(0, 0)], layer=(1, 8))
        top, second = read(page).drawn
        self.assertEqual((top.right, top.down, second.down - top.down), (-464.0, 267.9, 69.5))

    def test_ink_hangs_from_the_row_of_its_letter_and_a_line_break_belongs_to_the_row_before(self):
        words = "word " * 40
        page = MadePage().text((2, "Title"), words, "", "last")
        for number, anchor in enumerate(((1, 1005), (1, 1006), (1, 1006 + 199), (1, 1206), (1, 1208), (0, 0xFFFFFFFFFFFF))):
            page.layer((1, 700 + number), parent=LAYER, anchor=anchor).stroke([(number, 0)], layer=(1, 700 + number))
        title, first, end, after, last, bottom = [round(one.down, 1) for one in read(page).drawn]
        rows = [round(row.y, 1) for row in read(page).rows]
        self.assertEqual((title, first, after), (rows[0], rows[1], end))
        self.assertAlmostEqual(end, rows[1] + 45.6 * (len(rows) - 3), 1)
        self.assertAlmostEqual(last, end + 139.0, 1)
        self.assertEqual(bottom, last)

    def test_a_row_breaks_where_the_letters_end_and_at_a_forced_break(self):
        look = typeset.BODY
        self.assertEqual(typeset.broken("aaa bbb ccc", look.size, typeset.length("aaa bbb") * look.size + 0.1), [(0, 8), (8, 11)])
        self.assertEqual(typeset.broken("aaa bbb ccc", look.size, typeset.length("aaa bbb") * look.size - 0.1), [(0, 4), (4, 11)])
        self.assertEqual(typeset.broken("one\u2028two", look.size, 900.0), [(0, 4), (4, 7)])
        self.assertEqual(typeset.broken("abcdef", look.size, 40.0), [(0, 2), (2, 4), (4, 6)])
        self.assertEqual(typeset.broken("纸笔书", look.size, 70.0), [(0, 2), (2, 3)])

    def test_pairs_of_letters_and_even_digits_change_a_width(self):
        self.addCleanup(typeset._pairs.clear)
        plain = typeset.rules()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / typeset.PAIRS_NAME
            path.write_text('{"To": -40, "bad": 3, "ab": "x"}', encoding="utf-8")
            before = typeset.length("To")
            typeset.learn(path)
            self.assertAlmostEqual(typeset.length("To"), before - 0.04)
            self.assertNotEqual(typeset.rules(), plain)
            typeset.learn(path.with_name("absent.json"))
        self.assertEqual((typeset.length("To"), typeset.rules()), (before, plain))
        self.assertEqual((typeset.length("11"), typeset.length("11", True)), (0.642, 1.12))

    def test_both_kinds_of_subheadings_and_numbered_lists_are_known(self):
        self.assertEqual([lines.style_of(bytes.fromhex(raw)) for raw in ("1103", "110321023403000000", "110521033402000000", "110a", "110b", "11ff")], ["bold", "subheading", "bullet2", "number", "number2", "plain"])
        scene = read(MadePage().text((10, "first"), (10, "second"), (11, "inside"), (10, "third"), "words", (10, "again")))
        self.assertEqual([row.text for row in scene.rows if row.style == "label"], ["1.", "2.", "1.", "3.", "1."])

    def test_letters_that_were_deleted_do_not_move_the_ink(self):
        page = MadePage().letters([((1, 1000), (0, 0), (0, 0), 0, "one"), ((1, 1003), (1, 1002), (0, 0), 60, None), ((1, 1063), (1, 1062), (0, 0), 0, "\ntwo")])
        page.layer((1, 7), parent=LAYER, anchor=(1, 1030)).stroke([(0, 0)], layer=(1, 7))
        scene = read(page)
        self.assertEqual(([row.text for row in scene.rows], scene.drawn[0].down), (["one", "two"], scene.rows[0].y))

    def test_an_unknown_pen_is_still_writing(self):
        self.assertEqual(len(read(MadePage().stroke([(0, 0), (1, 1)], tool=77)).drawn), 1)

    def test_a_block_that_cannot_be_read_is_counted_and_the_rest_is_kept(self):
        page = MadePage().text("kept").raw(0x55, b"new").raw(3, b"\xff").stroke([(float("nan"), 0.0)]).stroke([(0, 0), (1, 1)])
        scene = read(page)
        self.assertEqual((scene.lost, [one.text for one in scene.typed], len(scene.drawn)), (3, ["kept"], 1))

    def test_layers_in_a_circle_do_not_stop_the_program(self):
        page = MadePage().layer((0, 12)).layer((0, 13), parent=(0, 12)).layer((0, 12), parent=(0, 13)).stroke([(0, 0)], layer=(0, 13))
        self.assertGreater(read(page).lost, 0)


class OldPages(unittest.TestCase):
    def test_version_5_and_version_3_ink_is_read(self):
        for version in (5, 3):
            with self.subTest(version):
                scene = read(old_page(writing("中"), version))
                self.assertEqual((scene.format, len(scene.drawn), scene.lost, scene.drawn[0].width), (str(version), 4, 0, 3.0))
                self.assertAlmostEqual(scene.drawn[0].points[0][0], writing("中")[0][0][0], 3)

    def test_the_same_writing_has_the_same_name_in_both_versions(self):
        from notes import strokes

        old, new = read(old_page(writing("中"), tool=2, width=4.0)), read(MadePage().stroke(writing("中")[0], tool=2).stroke(writing("中")[1], tool=2).stroke(
            writing("中")[2], tool=2).stroke(writing("中")[3], tool=2))
        self.assertEqual(strokes.pack(old.drawn)[0], strokes.pack(new.drawn)[0])

    def test_rubbed_out_ink_is_gone(self):
        line = [(float(x), 50.0) for x in range(0, 200, 5)]
        scene = read(old_page([line, (6, [(100.0, 20.0), (100.0, 80.0)])]))
        self.assertEqual(len(scene.drawn), 2)
        self.assertTrue(all(abs(x - 100) > 15 for stroke in scene.drawn for x, _ in stroke.points))
        self.assertEqual(len(read(old_page([(6, [(100.0, 20.0), (100.0, 80.0)]), line])).drawn), 1)

    def test_a_page_that_rubs_out_without_end_is_refused_in_good_time(self):
        far = [(-40_000.0, 0.0), (40_000.0, 40_000.0)] * 5
        with self.assertRaises(Unreadable):
            read(old_page([(6, [(x, y + 500 * at) for x, y in far]) for at in range(20)]))

    def test_a_hidden_layer_of_an_old_page_is_not_read(self):
        layers = json.dumps({"layers": [{"name": "a"}, {"name": "b", "visible": False}]}).encode()
        scene = read(old_page([[(0, 0), (5, 5)]], layers=2), layers=layers)
        self.assertEqual((len(scene.drawn), scene.hidden), (1, 1))

    def test_a_file_that_is_not_whole_is_refused(self):
        whole = MadePage().text("abc").data()
        for data in (b"", b"something else", header(6), header(6)[:33], header(5), header(4) + b"rest", header(7) + b"rest", old_page(writing("中"))[:-5], whole[:-3], header(5) + struct.pack("<II", 1, 2_000_000_000)):
            with self.subTest(data[:40]), self.assertRaises(Unreadable):
                read(data)

    def test_damaged_files_never_stop_the_program(self):
        whole = MadePage().text("abc", (2, "def")).highlight("ghi", 3).stroke([(0, 0), (4, 4)]).data()
        for at in range(43, len(whole)):
            for change in (0x00, 0x0F, 0x7F, 0xFF):
                data = whole[:at] + bytes([change]) + whole[at + 1:]
                try:
                    finished(lines.read(data))
                except Unreadable:
                    pass

    def test_damaged_old_files_never_stop_the_program(self):
        chance = random.Random(5)
        whole = old_page([writing("中")[1], (6, [(-560.0, 230.0), (-540.0, 280.0)]), writing("大")[1]], layers=2)
        for _ in range(1500):
            at, change = chance.randrange(43, len(whole) - 4), bytes(chance.choice((0x00, 0x01, 0x46, 0x7F, 0x80, 0xFF)) for _ in range(4))
            try:
                read(whole[:at] + change + whole[at + 4:])
            except Unreadable:
                pass

    def test_a_layer_file_matters_for_old_pages_only(self):
        self.assertEqual([one.text for one in read(MadePage().text("kept"), layers=b"{").typed], ["kept"])
        with self.assertRaises(Unreadable):
            read(old_page([[(0, 0), (5, 5)]]), layers=b"{")

    def test_two_marks_with_one_name_are_two_highlights(self):
        page = MadePage().layer((0, 12))
        page.count, page.last = 100, {}
        page.highlight("one", 10)
        page.count = 100
        page.highlight("two", 90, layer=(0, 12))
        self.assertEqual([(one.item, one.text) for one in read(page).highlights], [("1:101", "one"), ("1:101+", "two")])

    def test_an_error_in_a_reader_is_about_one_page(self):
        def broken(*_: object) -> None:
            raise KeyError("very private text")

        with self.assertRaises(Unreadable) as raised:
            readers.read_page(readers.Reader("broken", broken), {"ink": MadePage().data()})
        self.assertEqual(str(raised.exception), "the reader stopped with KeyError")

    def test_a_deep_tree_does_not_stop_the_program(self):
        page = MadePage()
        for at in range(100, 3000):
            page.layer((1, at), parent=(1, at - 1) if at > 100 else LAYER)
        page.raw(4, named(1, (9, 9)))
        self.assertGreater(read(page).lost, 0)
        self.assertEqual(outer(1, b"")[:4], b"\0\0\0\0")


if __name__ == "__main__":
    unittest.main()
