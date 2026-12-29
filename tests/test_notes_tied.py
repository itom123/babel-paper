from __future__ import annotations

import json
import sqlite3
import sys
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notes_made_up import OWNER, MadePage, NotesCase  # noqa: E402

from notes import layers, readers, tied  # noqa: E402
from notes.index import NoteIndex  # noqa: E402

ROWS = ("the harbour was quiet when", "the lamps were lit and nobody", "in the long room looked up", "until the last page was turned")
LEFT, STEP, TOP, PITCH, HIGH = -300.0, 20.0, 200.0, 70.0, 50.0


def sheet(rows=ROWS) -> tied.Sheet:
    signs = [(sign, LEFT + STEP * k, TOP + PITCH * n, LEFT + STEP * (k + 1), TOP + PITCH * n + HIGH) for n, row in enumerate(rows) for k, sign in enumerate(row) if sign != " "]
    return tied.Sheet(tied.lines_of(signs), 1000.0, 1400.0)


def notes(page: MadePage, before="", after="", rows=ROWS) -> list[dict]:
    return tied.shape(readers.read_page(readers.chosen("builtin"), {"ink": page.data()}), tied.Page(sheet(rows), before, after))["notes"]


def straight(x0, y0, x1, y1, count=9):
    return [(x0 + (x1 - x0) * k / (count - 1), y0 + (y1 - y0) * k / (count - 1)) for k in range(count)]


class Tied(unittest.TestCase):
    def test_the_lines_and_words_of_a_page_are_read(self):
        self.assertEqual([line.text for line in sheet().lines], list(ROWS))

    def test_a_line_under_words_is_tied_to_their_letters(self):
        [note] = notes(MadePage().stroke(straight(LEFT + 4 * STEP, TOP + 47, LEFT + 11 * STEP, TOP + 47)), before="Before it.")
        self.assertEqual((note["k"], note["t"], note["b"], note["a"][:9]), ("on", "harbour", "Before it. the ", " was quie"))
        moves = note["s"][0][2]
        self.assertEqual((moves[0], sum(moves[::3])), (0, 700))

    def test_a_ring_around_a_word_is_tied_to_it(self):
        import math
        ring = [(LEFT + 7.5 * STEP + 85 * math.cos(a / 8), TOP + PITCH + 25 + 32 * math.sin(a / 8)) for a in range(51)]
        [note] = notes(MadePage().stroke(ring))
        self.assertEqual((note["k"], note["t"]), ("on", "lamps were"))

    def test_a_line_beside_a_paragraph_has_its_words(self):
        [note] = notes(MadePage().stroke(straight(LEFT - 40, TOP + 75, LEFT - 38, TOP + 185)))
        self.assertEqual((note["k"], note["e"], note["t"]), ("by", 0, " ".join(ROWS[1:3])))

    def test_writing_beside_a_line_is_one_note_with_the_words_of_the_line(self):
        page = MadePage()
        for k in range(4):
            page = page.stroke([(330 + 25 * k, TOP + 140), (340 + 25 * k, TOP + 175), (345 + 25 * k, TOP + 150)])
        [note] = notes(page)
        self.assertEqual((note["k"], note["t"], len(note["s"]), note["w"], note["h"]), ("note", ROWS[2], 4, 90, 35))
        self.assertEqual(note["s"][0][2][:2], [0, 0])

    def test_a_highlight_has_the_words_around_it(self):
        [note] = notes(MadePage().highlight("the lamps", top=TOP + PITCH))
        self.assertEqual((note["k"], note["t"], note["b"][-11:], note["a"][:11]), ("lit", "the lamps", "quiet when ", " were lit a"))

    def test_an_added_page_stands_after_the_words_before_it(self):
        made = tied.Page(tied.NOTHING, "the end of the page before", "the page after")
        scene = readers.read_page(readers.chosen("builtin"), {"ink": MadePage().stroke(straight(0, 100, 200, 300)).data()})
        [note] = tied.shape(scene, made)["notes"]
        self.assertEqual((note["k"], note["t"], note["b"], note["a"]), ("note", "", "the end of the page before", "the page after"))


class Pages:
    def __init__(self, path):
        if not path.is_file():
            raise FileNotFoundError(path)
        self.count = int(path.read_text())

    def __len__(self):
        return self.count

    def sheet(self, number):
        return sheet()

    def close(self):
        pass


class Kept(NotesCase):
    def renew(self):
        with NoteIndex(self.path) as index, patch.object(tied, "Rendering", Pages):
            return layers.renew(index, self.tablet.root, OWNER, [self.tablet.root.parent / "none", self.tablet.root])

    def held(self):
        conn = sqlite3.connect(self.path.with_name(layers.NAME))
        try:
            return [(form, json.loads(zlib.decompress(data))["notes"]) for form, data in conn.execute("SELECT format, data FROM layers")]
        finally:
            conn.close()

    def test_an_epub_waits_for_the_pages_of_the_tablet_and_is_then_tied(self):
        name, _ = self.tablet.document("Novel", MadePage().highlight("the lamps", top=TOP + PITCH), kind="epub")
        about = self.tablet.root / f"{name}.content"
        about.write_text(json.dumps({**json.loads(about.read_text()), "originalPageCount": 1}))
        self.scan()
        self.assertEqual(self.renew(), {"kept": 0, "made": 1, "waiting": 0, "removed": 0})
        [(form, [note])] = self.held()
        self.assertEqual((form, note["t"], note["b"]), (layers.LOOSE, "the lamps", ""))
        self.assertEqual(self.renew()["kept"], 1)
        made = self.tablet.root / f"{name}.pdf"
        made.write_text("7")
        self.assertEqual(self.renew(), {"kept": 1, "made": 0, "waiting": 0, "removed": 0})
        made.write_text("1")
        self.assertEqual(self.renew(), {"kept": 0, "made": 1, "waiting": 0, "removed": 0})
        [(form, [note])] = self.held()
        self.assertEqual((form, note["b"][-5:]), (layers.TIED, "when "))
        self.assertEqual(self.renew()["kept"], 1)


if __name__ == "__main__":
    unittest.main()
