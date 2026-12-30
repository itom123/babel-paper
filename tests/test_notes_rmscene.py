from __future__ import annotations

import importlib.util
import io
import logging
import os
import random
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notes_made_up import LAYER, OWNER, TOP_ANCHOR, MadePage, NotesCase, inner, old_page, outer, writing  # noqa: E402

from notes import lines, readers  # noqa: E402
from notes.scene import Scene, Unreadable, finished  # noqa: E402

HAS_RMSCENE = importlib.util.find_spec("rmscene") is not None
PAGES = os.environ.get("BABEL_NOTES_PAGES", "")
SAME = ("typed", "highlights", "drawn", "marks", "hidden", "lost")


@unittest.skipUnless(HAS_RMSCENE, "rmscene is not installed")
class WithRmscene(NotesCase):
    def same(self, data: bytes) -> None:
        ours, theirs = finished(lines.read(data)), finished(readers.upstream(data))
        for name in SAME:
            self.assertEqual(getattr(ours, name), getattr(theirs, name), name)

    def test_both_readers_agree_on_made_up_pages(self):
        full = MadePage().text((2, "标题"), "naïve", "", (6, "to do")).layer((0, 12), is_visible=False)
        full.layer((1, 7), parent=LAYER, anchor=TOP_ANCHOR, right=-464.0).layer((1, 8), parent=LAYER, anchor=(1, 1005), right=-10.0)
        full.highlight("own operating", 10).highlight("system", 24).highlight("green", 60, 4).highlight("rgba", 90, 9, (1, 2, 3, 255)).highlight("hidden", layer=(0, 12))
        full.stroke([(0, 0), (5, 5)]).stroke([(1, 1)], is_gone=True).stroke([(2, 2), (3, 3)], layer=(1, 7)).stroke([(2, 2), (3, 3)], 18).stroke([(4, 4)], 2, layer=(1, 8))
        for page in (MadePage(), MadePage().text("一\n二"), MadePage().highlight("later", top=700).highlight("first", top=100), full):
            with self.subTest(len(page.blocks)):
                self.same(page.data())

    @unittest.skipUnless(PAGES, "BABEL_NOTES_PAGES names no folder with page files")
    def test_both_readers_agree_on_the_files_of_a_folder(self):
        count = 0
        for path in sorted(Path(PAGES).rglob("*.rm")):
            data = path.read_bytes()
            if lines.version_of(data) == 6:
                count += 1
                ours, theirs = finished(lines.read(data)), finished(readers.upstream(data))
                with self.subTest(path.stem):
                    self.assertTrue(all(getattr(ours, name) == getattr(theirs, name) for name in SAME), "the readers do not agree")
        self.assertGreater(count, 0)

    def test_both_readers_agree_on_text_that_two_people_changed(self):
        chance = random.Random(7)
        for _ in range(60):
            items, known = [((1, 20), (0, 0), (0, 0), 0, "start\nend")], [(1, 20 + at) for at in range(9)]
            for count in range(chance.randrange(1, 12)):
                at = chance.randrange(len(known))
                left, right = known[at], known[at + 1] if at + 1 < len(known) else (0, 0)
                name = (chance.choice((1, 2)), 100 + 10 * count)
                gone = chance.choice((0, 0, 0, 2))
                items.append((name, left, right, gone, "" if gone else chance.choice(("x", "手写", "\n", "ab\ncd", 1, 3))))
            self.same(MadePage().letters(items, {(0, 0): 2, (1, 25): 4}).data())

    def test_the_built_in_reader_reads_what_rmscene_writes(self):
        from rmscene import simple_text_document, write_blocks

        stream = io.BytesIO()
        write_blocks(stream, simple_text_document("手写 notes\nsecond"))
        self.assertEqual([one.text for one in finished(lines.read(stream.getvalue())).typed], ["手写 notes", "second"])
        self.same(stream.getvalue())

    def test_the_reader_that_loses_less_is_used(self):
        page = MadePage().stroke([(0, 0), (1, 1)], tool=77).stroke([(2, 2), (3, 3)]).data()
        self.assertEqual(readers.upstream(page).lost, 1)
        self.assertEqual((readers.chosen("auto").read(page, frozenset()).reader, readers.chosen("auto").read(page, frozenset()).lost), (lines.NAME, 0))
        damaged = MadePage().text("a").data()
        with mock.patch.object(lines, "read", return_value=Scene("6", lines.NAME, lost=2)):
            self.assertTrue(readers.chosen("auto").read(damaged, frozenset()).reader.startswith("rmscene "))
        with mock.patch.object(lines, "read", side_effect=Unreadable("stopped")):
            self.assertTrue(readers.chosen("auto").read(damaged, frozenset()).reader.startswith("rmscene "))

    def test_our_own_reader_comes_first_because_only_it_knows_the_paper_and_all_styles(self):
        page = MadePage().text((2, "Title"), "words").data()
        paper = outer(13, inner(5, struct.pack("<II", 1620, 2160)))
        scene = readers.chosen("auto").read(page + paper, frozenset())
        self.assertEqual((scene.reader, scene.paper), (lines.NAME, (1620, 2160)))

    def test_older_files_need_no_choice(self):
        self.assertEqual(readers.chosen("rmscene").read(old_page(writing("中")), frozenset()).reader, lines.NAME)

    def test_a_part_that_rmscene_drops_is_reported(self):
        name, pages = self.tablet.document("a", MadePage().text("kept").raw(0x55, b"new"))
        report = self.scan(reader="rmscene")
        self.assertEqual([tuple(problem) for problem in report.problems], [(name, pages[0], "some parts of the page cannot be read")])
        self.assertEqual(self.texts("kept"), ["kept"])

    def test_note_text_never_reaches_the_log_of_rmscene(self):
        records = []

        class Keep(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        root, handler = logging.getLogger(), Keep(logging.DEBUG)
        root.addHandler(handler)
        level = root.level
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.setLevel, level)
        self.addCleanup(root.removeHandler, handler)
        readers.upstream(MadePage().text("very private").raw(0x55, b"new").data())
        self.assertEqual(records, [])
        self.assertTrue(logging.getLogger("rmscene").propagate)

    def test_another_reader_gives_the_same_notes_and_keeps_their_names(self):
        self.tablet.document("a", MadePage().text("typed").highlight("marked", 1).write("中"))
        self.scan(reader="builtin")
        before = [hit.note_id for word in ("typed", "marked") for hit in self.index.search(word, viewer=OWNER).hits]
        report = self.scan(reader="rmscene")
        self.assertEqual((report.read, len(before)), (1, 2))
        self.assertEqual([hit.note_id for word in ("typed", "marked") for hit in self.index.search(word, viewer=OWNER).hits], before)
        self.assertEqual(self.index.conn.execute("SELECT count(*) FROM passages").fetchone()[0], 2)


class WithoutRmscene(unittest.TestCase):
    @unittest.skipIf(HAS_RMSCENE, "rmscene is installed")
    def test_the_built_in_reader_is_used(self):
        self.assertEqual(readers.chosen("auto").name, lines.NAME)
        with self.assertRaises(ValueError):
            readers.chosen("rmscene")

    def test_an_unknown_reader_is_refused(self):
        with self.assertRaises(ValueError):
            readers.chosen("other")


if __name__ == "__main__":
    unittest.main()
