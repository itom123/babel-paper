from pathlib import Path
import json
import os
import tempfile
import unittest
import zlib
from unittest import mock
from uuid import uuid4

from ink.batch import PROBE, EngineDown, process, read_lines
from notes import NoteIndex, scan
from notes.snapshot import Part
from notes.scene import Unreadable
from test_vectors import sample


class Line:
    points = ((10.0, 10.0), (90.0, 12.0))


class TwoLines:
    def __init__(self):
        self.strokes = (Line(), Line())
        self.rows = tuple((line,) for line in self.strokes)


class Batch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.index = NoteIndex(base / 'index', write=True)
        self.addCleanup(self.index.close)
        self.root = base / 'snapshot'
        self.root.mkdir()
        self.doc = str(uuid4())
        self.page = str(uuid4())
        folder = self.root / self.doc
        folder.mkdir()
        self.file = folder / (self.page + '.rm')
        self.file.write_bytes(sample())
        (self.root / (self.doc + '.metadata')).write_text(json.dumps({'type': 'DocumentType'}))
        (self.root / (self.doc + '.content')).write_text(json.dumps({'fileType': 'notebook', 'pages': [self.page]}))
        scan(self.index, self.root, '7')

    def test_file_changed(self):
        with self.assertRaises(Unreadable):
            Part(self.file, 1, 0).read()

    def test_never_repeat_confirmed_or_examined_inputs(self):
        def recognise(rows):
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['languages'], ['ja', 'ko'])
            return [{'ja': '三', 'ko': ''}]

        self.assertEqual(process(self.index, '8', languages=['ja'], recognise=self.fail), 0)
        self.assertEqual(process(self.index, '7', languages=['ja', 'ko'], recognise=recognise), 1)
        self.assertEqual(process(self.index, '7', languages=['ja', 'ko'], recognise=self.fail), 0)
        self.assertEqual(self.index.search('三', viewer='7').total, 0)
        ink = self.index.waiting_ink(owner='7')[0]
        self.index.correct_ink('7', ink.digest, '三')
        self.assertEqual(process(self.index, '7', languages=['en'], recognise=self.fail), 0)

    def test_retry_only_the_language_that_failed(self):
        process(self.index, '7', languages=['ko', 'ja'], recognise=lambda rows: [{'ko': '三', 'ja': None}])
        def retry(rows):
            self.assertEqual(rows[0]['languages'], ['ja'])
            return [{'ja': '三'}]
        self.assertEqual(process(self.index, '7', languages=['ko', 'ja'], recognise=retry), 1)
        self.assertEqual(process(self.index, '7', languages=['ko', 'ja'], recognise=self.fail), 0)

    def test_damaged_ink_is_held_and_does_not_stop_the_queue(self):
        with mock.patch('ink.batch.unpack', side_effect=zlib.error('damaged')):
            self.assertEqual(process(self.index, '7', languages=['ko'], recognise=self.fail), 1)
        self.assertEqual(self.index.conn.execute('SELECT status FROM ink_candidates').fetchone()[0], 'held')
        self.assertEqual(process(self.index, '7', languages=['ko'], recognise=self.fail), 0)

    def test_failures_are_bounded(self):
        def broken(rows):
            if rows[0]['strokes'] == PROBE:
                return [{'ko': '三'}]
            raise RuntimeError('this page')
        for expected in (1, 1, 1, 0):
            self.assertEqual(process(self.index, '7', languages=['ko'], recognise=broken), expected)
        self.assertEqual(self.index.conn.execute('SELECT status FROM ink_candidates').fetchone()[0], 'held')

    def test_an_engine_that_is_down_costs_no_page(self):
        def down(rows):
            raise RuntimeError('busy')
        for _ in range(4):
            with self.assertRaises(EngineDown):
                process(self.index, '7', languages=['ko'], recognise=down)
        self.assertEqual(self.index.conn.execute('SELECT count(*) FROM ink_candidates').fetchone()[0], 0)
        self.assertEqual(process(self.index, '7', languages=['ko'], recognise=lambda rows: [{'ko': '三'} for _ in rows]), 1)

    def test_lines_that_were_read_are_kept_after_the_last_try(self):
        with mock.patch('ink.batch.unpack', return_value=TwoLines()):
            for _ in range(3):
                process(self.index, '7', languages=['ko'], recognise=lambda rows: [{'ko': '첫 줄'}, {}])
        self.assertEqual(tuple(self.index.conn.execute('SELECT text, status FROM ink_candidates').fetchone()), ('첫 줄', 'candidate'))

    def test_a_page_that_moved_is_read_again_and_keeps_what_was_read_before(self):
        said = lambda: [tuple(row) for row in self.index.conn.execute('SELECT language, text, status FROM ink_candidates ORDER BY language')]
        process(self.index, '7', languages=['ko', 'en'], recognise=lambda rows: [{'ko': '하나', 'en': 'one'}])
        self.index.conn.execute('INSERT INTO ink_moved SELECT key FROM inks')
        self.assertEqual(said(), [('en', 'one', 'candidate'), ('ko', '하나', 'candidate')])
        self.assertEqual(process(self.index, '7', languages=['ko', 'en'], recognise=lambda rows: [{'ko': '하나', 'en': 'two'}]), 1)
        self.assertEqual(said(), [('en', 'two\none', 'candidate'), ('ko', '하나', 'candidate')])
        self.index.conn.execute('INSERT INTO ink_moved SELECT key FROM inks')
        self.assertEqual(process(self.index, '7', languages=['ko', 'en'], recognise=lambda rows: [{'ko': '둘'}]), 1)
        self.assertEqual(said(), [('en', 'two\none', 'candidate'), ('ko', '둘\n하나', 'candidate')])
        self.assertEqual(process(self.index, '7', languages=['ko', 'en'], recognise=self.fail), 0)

    @unittest.skipUnless(os.environ.get('PAPER_INK_TEST') == '1', 'Requires native recognition')
    def test_windows_batch(self):
        self.assertEqual(process(self.index, '7', languages=['zh-Hans', 'ko', 'ja'], recognise=read_lines), 1)
        answers = self.index.conn.execute('SELECT text FROM ink_candidates').fetchall()
        self.assertEqual([x[0] for x in answers], ['三'] * 3)
