import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from bridge.search import search_notes
from ink.intake import read_waiting
from notes import NoteIndex, scan
from test_vectors import sample


class Pipeline(unittest.TestCase):
    @unittest.skipUnless(os.getenv('PAPER_INK_TEST') == '1', 'Windows Ink and rmscene')
    def test_scene_recognition(self):
        from rmscene.scene_stream import simple_text_document, write_blocks, SceneLineItemBlock, CrdtId, CrdtSequenceItem
        from rmscene.scene_items import Line, Point, Pen, PenColor
        from ink.pages import transcribe
        blocks = list(simple_text_document('例'))
        previous = CrdtId(0, 0)
        for i, y in enumerate([25, 75, 125]):
            key = CrdtId(1, 100 + i)
            points = [Point(10 + 1.8 * j, y - j / 10, 1, 1, 1, 100) for j in range(1, 56)]
            line = Line(PenColor.BLACK, Pen.BALLPOINT_2, points, 1.0, 0.0)
            blocks.append(SceneLineItemBlock(CrdtId(0, 11), CrdtSequenceItem(key, previous, CrdtId(0, 0), 0, line)))
            previous = key
        buf = io.BytesIO()
        write_blocks(buf, blocks)
        self.assertEqual(transcribe(buf.getvalue(), 'ja'), '三')
        from notes.readers import chosen, read_page
        from notes.strokes import pack, unpack
        from ink.intake import recognise_page
        scene = read_page(chosen('auto'), {'ink': sample()})
        ink = unpack(*pack(scene.drawn))
        self.assertEqual(recognise_page(ink, 'zh-Hans').text, '三')

    def test_handwriting_to_private_search(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.closing(sqlite3.connect(':memory:')) as library:
            home = Path(temp)
            src = home / 'tablet'
            document, page = str(uuid4()), str(uuid4())
            (src / document).mkdir(parents=True)
            (src / (document + '.metadata')).write_text(json.dumps({'visibleName': 'Proof', 'type': 'DocumentType', 'parent': '', 'lastModified': '10'}), encoding='utf8')
            (src / (document + '.content')).write_text(json.dumps({'fileType': 'notebook', 'pages': [page]}), encoding='utf8')
            (src / document / (page + '.rm')).write_bytes(sample())
            path = home / 'private.sqlite'
            with NoteIndex(path, write=True) as index:
                first = scan(index, src, '7', part=True)
                self.assertEqual(first.read, 1)
                from ink.candidates import build, search
                with patch('ink.candidates.invoke', return_value=['ja', 'zh-Hans']), patch('ink.intake.recognise', return_value='三'):
                    self.assertEqual(build(index, '7')['candidates'], 2)
                    self.assertEqual(build(index, '7')['processed'], 0)
                self.assertEqual(len(search(index, '7', '三')), 1)
                self.assertEqual(search(index, '8', '三'), [])
                self.assertEqual(index.search('三', viewer='7').total, 0)
                with patch('ink.intake.invoke', return_value=['ja']), patch('ink.intake.recognise', return_value='三'):
                    counts = read_waiting(index, '7', 'ja', 5)
                self.assertEqual(counts['recognised'], 1)
                self.assertEqual(scan(index, src, '7', part=True).read, 0)
            library.executescript('''
                CREATE TABLE users(id INTEGER, status TEXT, account_scope TEXT);
                CREATE TABLE product_access(user_id INTEGER, product TEXT, status TEXT);
                CREATE TABLE items(id TEXT, owner_id INTEGER, deleted_at TEXT, extra TEXT);
                CREATE TABLE remarkable_documents(id TEXT, item_id TEXT, status TEXT);
            ''')
            handler = Mock()
            handler.require_user.return_value = {'id': 7, 'status': 'active'}
            owner = search_notes(handler, library, path, {'q': '三'})
            self.assertEqual(owner['total'], 1)
            self.assertEqual(owner['hits'][0]['document'], document)
            self.assertIsNone(owner['hits'][0]['book'])
            handler.require_user.return_value = {'id': 8, 'status': 'active', 'role': 'admin'}
            self.assertEqual(owner['possibleInk'], [])
            self.assertEqual(search_notes(handler, library, path, {'q': '三'}), {'total': 0, 'hits': [], 'possibleInk': []})
