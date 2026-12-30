from __future__ import annotations

import hashlib
import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notes_made_up import LAYER, OWNER, READER, MadePage, NotesCase, old_page, writing  # noqa: E402

from notes import NotFound, Reading, Stroke, WrongPlace, offline  # noqa: E402
from notes.strokes import rows_of  # noqa: E402


def flat(y: float, left: float = 0, height: float = 5) -> Stroke:
    return Stroke(17, 4.0, tuple((left + at * 10.0, y + at % 2 * height) for at in range(8)))


def drawn(text: str, **more) -> list[Stroke]:
    return [Stroke(17, 4.0, tuple(points)) for points in writing(text, **more)]


class Rows(unittest.TestCase):
    def same(self, strokes: list[Stroke]) -> None:
        self.assertEqual(sorted(one for row in rows_of(strokes) for one in row), sorted(strokes))

    def test_three_flat_strokes_are_one_row_and_none_is_lost(self):
        strokes = [flat(25), flat(75), flat(125)]
        self.assertEqual(rows_of(strokes), (tuple(strokes),))

    def test_flat_strokes_join_the_next_row_without_moving_others(self):
        strokes = [*drawn("中", top=0), flat(110), *drawn("大", top=150), flat(260), flat(290), *drawn("木", top=500)]
        self.same(strokes)
        self.assertEqual([len(row) for row in rows_of(strokes)], [5, 5, 4])

    def test_no_stroke_is_ever_lost_or_doubled(self):
        chance = random.Random(3)
        for _ in range(400):
            strokes = [
                flat(chance.uniform(0, 900), chance.uniform(0, 500), chance.choice((0, 2, 5, 13, 30, 60, 90, 400))) for _ in range(chance.randrange(1, 30))]
            self.same(strokes)
        self.assertEqual(rows_of([]), ())

    def test_rows_of_writing_are_found(self):
        for size in (0.5, 1.0, 2.0):
            with self.subTest(size):
                self.assertEqual([len(row) for row in rows_of(drawn("中大\n木中\n十", size=size))], [7, 8, 2])

    def test_rows_that_touch_are_parted(self):
        for pitch, long in ((80, 85), (70, 90), (90, 120)):
            rows = [[*(flat(row * pitch, at * 90, 40) for at in range(8)), *(flat(row * pitch, 800 + at * 90, long) for at in range(2))] for row in range(4)]
            with self.subTest(pitch):
                self.assertEqual([sorted(row) for row in rows_of([one for row in rows for one in row])], [sorted(row) for row in rows])

    def test_one_uneven_row_stays_whole(self):
        slanted = [Stroke(17, 4.0, tuple((x + at * 120, y + at * 12) for x, y in points)) for at, letter in enumerate("中大木中大木中大") for points in writing(letter, top=0)]
        self.assertEqual(len(rows_of(slanted)), 1)


class InkReading(NotesCase):
    def setUp(self) -> None:
        super().setUp()
        self.name, self.pages = self.tablet.document("Ink", MadePage().text("typed").write("中大\n木中"), old_page(writing("大木")))
        self.scan()

    def texts_of_ink(self, query: str) -> list[tuple[str, str]]:
        return [(hit.text, hit.origin) for hit in self.index.search(query, viewer=OWNER, kinds=("ink",)).hits]

    def test_old_and_new_pages_give_the_same_kind_of_ink(self):
        new, old = self.index.waiting_ink(owner=OWNER)
        self.assertEqual(([len(row) for row in new.rows], [len(row) for row in old.rows]), ([7, 8], [7]))
        self.assertEqual(new.strokes[0].points[0], (-580.0, 230.0))
        self.assertEqual(old.strokes[0].points[0], (-585.0, 235.0))
        self.assertEqual(self.index.ink(old.digest, owner=OWNER), old)

    def test_a_reading_makes_ink_searchable_and_keeps_its_source(self):
        ink = self.index.waiting_ink(owner=OWNER)[0]
        self.assertTrue(self.index.add_reading(OWNER, ink.digest, Reading("中大\n木中", "made-up", "1.2", "zh-Hans", 0.8)))
        self.assertFalse(self.index.add_reading(OWNER, ink.digest, Reading("中大\n木中", "made-up", "1.2", "zh-Hans", 0.8)))
        self.assertEqual((self.texts_of_ink("木中"), len(self.index.waiting_ink(owner=OWNER))), ([("中大\n木中", "machine")], 1))
        held = self.index.readings(ink.digest, owner=OWNER)
        self.assertEqual([(one["method"], one["engine"], one["engine_version"], one["language"], one["confidence"]) for one in held], [("program", "made-up", "1.2", "zh-Hans", 0.8)])

    def test_an_empty_reading_is_an_answer(self):
        for ink in self.index.waiting_ink(owner=OWNER):
            self.index.add_reading(OWNER, ink.digest, Reading("", "made-up", "1"))
        self.assertEqual((self.index.waiting_ink(owner=OWNER), self.index.summary(owner=OWNER)["ink"]), ([], {"pages": 2, "read": 2}))

    def test_the_text_of_a_person_wins_and_nothing_is_lost(self):
        digest = self.index.waiting_ink(owner=OWNER)[0].digest
        self.index.add_reading(OWNER, digest, Reading("中太", "made-up", "1"))
        self.index.correct_ink(OWNER, digest, "中大 by hand")
        self.index.add_reading(OWNER, digest, Reading("中犬", "made-up", "2"))
        self.assertEqual((self.texts_of_ink("中大"), self.texts_of_ink("中犬"), self.texts_of_ink("中太")), ([("中大 by hand", "person")], [], []))
        self.assertEqual([one["text"] for one in self.index.readings(digest, owner=OWNER)], ["中太", "中大 by hand", "中犬"])
        self.scan(full=True)
        self.assertEqual(self.texts_of_ink("中大"), [("中大 by hand", "person")])

    def test_a_reading_stays_while_the_ink_is_the_same(self):
        digest = self.index.waiting_ink(owner=OWNER)[0].digest
        self.index.add_reading(OWNER, digest, Reading("中大", "made-up", "1"))
        self.tablet.page(self.name, self.pages[0], MadePage().text("typed\nand more").write("中大\n木中"))
        self.tablet.describe(self.name, "Ink")
        self.scan()
        self.assertEqual((self.texts("more"), self.texts_of_ink("中大")), (["and more"], [("中大", "machine")]))
        self.tablet.page(self.name, self.pages[0], MadePage().write("中"))
        self.tablet.describe(self.name, "Ink")
        self.scan()
        self.assertEqual((self.texts_of_ink("中大"), len(self.index.waiting_ink(owner=OWNER))), ([], 2))

    def test_ink_that_moved_is_kept_at_its_new_place_and_read_again(self):
        def page(first: str) -> MadePage:
            return MadePage().text(first, "below").layer((1, 7), parent=LAYER, anchor=(0, 0xFFFFFFFFFFFF)).stroke([(0, 0), (9, 9)], layer=(1, 7))
        name, pages = self.tablet.document("Notebook", page("short"))
        self.scan()
        self.index.conn.execute("CREATE TABLE ink_candidates(ink INTEGER, language TEXT, text TEXT, folded TEXT, status TEXT, PRIMARY KEY(ink, language))")
        key, digest = self.index.conn.execute("SELECT key, digest FROM inks ORDER BY key DESC").fetchone()
        self.index.conn.execute("INSERT INTO ink_candidates VALUES(?,'en','guess','guess','candidate')", (key,))
        before = self.index.ink(digest, owner=OWNER).strokes[0].points[0][1]
        self.scan(full=True)
        self.assertEqual(self.index.conn.execute("SELECT status FROM ink_candidates").fetchone()[0], "candidate")
        self.tablet.page(name, pages[0], page("long " * 40))
        self.scan()
        self.assertGreater(self.index.ink(digest, owner=OWNER).strokes[0].points[0][1], before + 40)
        self.assertEqual(self.index.conn.execute("SELECT status FROM ink_candidates").fetchall()[0][0], "moved")

    def test_a_reading_without_a_source_is_refused(self):
        digest = self.index.waiting_ink(owner=OWNER)[0].digest
        for reading in (
            Reading("a", "", "1"), Reading("a", "b", ""), Reading("a", "b\nc", "1"), Reading("a", "b", "1", "zh Hans"), Reading("a", "b", "1", "", 2), Reading("a", "b", "1", "", "0.5"),
            Reading("a" * 100_001, "b", "1"),
        ):
            with self.subTest(reading[1:]), self.assertRaises(ValueError):
                self.index.add_reading(OWNER, digest, reading)
        with self.assertRaises(ValueError):
            self.index.add_reading(OWNER, digest, Reading("a", "b", "1"), method="other")
        with self.assertRaises(NotFound):
            self.index.add_reading(OWNER, "0" * 64, Reading("a", "b", "1"))

    def test_ink_that_fails_goes_to_the_end_of_the_line(self):
        first, second = (ink.digest for ink in self.index.waiting_ink(owner=OWNER))
        self.index.ink_failed(OWNER, first)
        self.assertEqual([ink.digest for ink in self.index.waiting_ink(owner=OWNER)], [second, first])
        self.assertEqual(len(self.index.waiting_ink(owner=OWNER, limit=1)), 1)
        self.assertEqual(self.index.waiting_ink(owner=OWNER, document="other"), [])


class Offline(NotesCase):
    def setUp(self) -> None:
        super().setUp()
        self.tablet.document("Secret title", MadePage().write("中"), old_page(writing("大木")))
        self.scan()
        self.folder = self.home / "ink"
        self.assertEqual(offline.hand_out(self.index, OWNER, self.folder), 2)
        self.files = sorted(self.folder.iterdir())

    def answer(self, *readings: object, **more) -> offline.Taken:
        path = self.home / "readings.json"
        path.write_text(json.dumps({"format": offline.FORMAT, "engine": "made-up", "engine_version": "3", "readings": list(readings), **more}), encoding="utf-8")
        return offline.take_in(self.index, OWNER, path)

    def one(self, at: int = 0, **more) -> dict:
        data = self.files[at].read_bytes()
        return {"ink": json.loads(data)["ink"], "input_sha256": hashlib.sha256(data).hexdigest(), "text": "手写", **more}

    def test_the_files_hold_strokes_and_no_titles(self):
        for path in self.files:
            said = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((said["format"], said["units_per_inch"], path.stem), ("babel-paper-ink/1", 226, said["ink"]))
            self.assertEqual(sorted(said["rows"][0][0]), ["points", "tool", "width"])
            self.assertNotIn("Secret", path.read_text(encoding="utf-8"))

    def test_readings_come_in_with_their_source(self):
        first = self.one(made_at="2026-12-28T21:00:00+01:00", confidence=0.5)
        self.assertEqual(self.answer(first, self.one(1, text=""), language="zh"), (2, 0, ()))
        self.assertEqual(self.answer(first, language="zh"), (0, 1, ()))
        held = self.index.readings(first["ink"], owner=OWNER)[0]
        self.assertEqual((held["method"], held["engine"], held["engine_version"], held["language"], held["confidence"], held["input_sha256"], held["made_at"]),
                         ("offline", "made-up", "3", "zh", 0.5, first["input_sha256"], "2026-12-28T20:00:00+00:00"))
        self.assertEqual(self.texts("手写"), ["手写"])

    def test_wrong_readings_are_reported_and_the_others_are_kept(self):
        wrong = [self.one(input_sha256="0" * 64), self.one(ink="0" * 64), self.one(text=None), "text", self.one(made_at="2026-12-28T21:00:00"), self.one(made_at="soon"), self.one(confidence=7)]
        done = self.answer(*wrong, self.one(1))
        self.assertEqual((done.added, [at for at, _ in done.problems]), (1, list(range(len(wrong)))))

    def test_a_file_without_a_source_is_refused(self):
        for more in ({"format": "other"}, {"engine": None}, {"engine_version": 3}, {"readings": {}}):
            with self.subTest(more), self.assertRaises(ValueError):
                self.answer(self.one(), **more)
        self.assertEqual(len(self.index.waiting_ink(owner=OWNER)), 2)

    def test_the_readings_of_another_account_are_refused(self):
        path = self.home / "readings.json"
        path.write_text(json.dumps({"format": offline.FORMAT, "engine": "a", "engine_version": "1", "readings": [self.one()]}), encoding="utf-8")
        self.assertEqual(offline.take_in(self.index, READER, path).added, 0)

    def test_ink_is_not_written_into_a_git_checkout(self):
        (self.home / "code" / ".git").mkdir(parents=True)
        with self.assertRaises(WrongPlace):
            offline.hand_out(self.index, OWNER, self.home / "code" / "ink")
        self.assertFalse((self.home / "code" / "ink").exists())


if __name__ == "__main__":
    unittest.main()
