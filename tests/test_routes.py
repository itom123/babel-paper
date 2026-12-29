import json
import os
import shutil
import sqlite3
import unittest
import uuid

from test_identity_made_up import IdentityCase, digest, epub, pdf

from bridge import originals
from bridge.collect import LIST
from bridge.identity import audit
from bridge.routes import ORIGINALS, Routes

LATER = 1_800_000_000


class AllRoutes(IdentityCase):
    def setUp(self):
        super().setUp()
        self.windows, self.device = self.tablet.root, self.home / 'device'
        self.device.mkdir()
        self.document_in(self.windows, 'pdf', pdf('always there'))
        self.mirror, self.books, self.inbox = (self.home / name for name in ('mirror', 'books', 'inbox'))
        self.routes = Routes(self.windows, self.mirror, self.books, self.inbox, self.home / 'private' / 'originals.txt', self.library.database)
        (self.home / 'private').mkdir(exist_ok=True)
        self.poured = []

    def document_in(self, root, kind, data=None, name=None, parent='', modified=1000, title='Made up', **more):
        name = name or str(uuid.uuid4())
        if data is not None:
            (root / f'{name}.{kind}').write_bytes(data)
        (root / f'{name}.content').write_text(json.dumps({'fileType': kind, 'pages': []}))
        (root / f'{name}.metadata').write_text(json.dumps({'type': 'DocumentType', 'lastModified': str(modified), 'visibleName': title, 'parent': parent, **more}))
        return name

    def folder_in(self, root, title, parent=''):
        name = str(uuid.uuid4())
        (root / f'{name}.metadata').write_text(json.dumps({'type': 'CollectionType', 'visibleName': title, 'parent': parent}))
        return name

    def rows(self, root):
        said = []
        for path in sorted(root.iterdir()):
            content = root / f'{path.stem}.content'
            if path.suffix in ('.pdf', '.epub') and json.loads(content.read_text())['fileType'] == path.suffix[1:]:
                said.append(f'{path.stem} {path.suffix[1:]} {path.stat().st_size} {LATER} {digest(path.read_bytes())}\n')
        return ''.join(said)

    def run_there(self, command, given):
        if command == ORIGINALS:
            return self.rows(self.device).encode()
        if command == LIST:
            return '\n'.join(f'./{path.relative_to(self.device).as_posix()}' for path in self.device.rglob('*') if path.is_file() and path.suffix not in ('.pdf', '.epub')).encode()
        import io
        import tarfile
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode='w') as packed:
            for name in given.decode().splitlines():
                packed.add(self.device / name, name)
        return out.getvalue()

    def pour(self, name, place):
        self.poured.append(name)
        shutil.copyfile(self.device / name, place)

    def over_usb(self):
        self.routes.notes(self.run_there)
        rows = self.routes.list_originals(self.run_there)
        return rows, self.routes.bring(rows, self.pour)

    def over_wifi(self):
        for path in self.device.rglob('*'):
            if path.is_file():
                place = self.inbox / ('books' if path.suffix in ('.pdf', '.epub') else 'notes') / path.relative_to(self.device)
                place.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, place)
        (self.inbox / 'originals.txt').write_text(self.rows(self.device))
        self.routes.notes(None)
        rows = self.routes.list_originals(None)
        return rows, self.routes.bring(rows, None)

    def names(self, root=None):
        root = root or self.books
        return sorted(path.name for path in root.iterdir()) if root.is_dir() else []

    def test_only_books_that_neither_windows_nor_the_library_has_are_brought(self):
        self.library.book(pdf('in the library'))
        cut = pdf('two pages on one')
        self.library.book(pdf('single pages'))
        self.library.cut(cut, pdf('single pages'))
        removed = self.library.book(pdf('removed by the owner'))
        self.library.trash(removed)
        both = self.document_in(self.windows, 'pdf', pdf('in both'))
        self.document_in(self.device, 'pdf', pdf('in both'), both)
        for words in ('in the library', 'two pages on one', 'removed by the owner'):
            self.document_in(self.device, 'pdf', cut if words.startswith('two') else pdf(words))
        self.document_in(self.device, 'pdf', pdf('in the bin'), parent='trash')
        converted = self.document_in(self.device, 'epub', epub('a new novel'))
        (self.device / f'{converted}.pdf').write_bytes(pdf('made by the tablet'))
        new = self.document_in(self.device, 'pdf', pdf('new'))
        self.document_in(self.device, 'pdf', pdf('new'))
        _, said = self.over_usb()
        self.assertEqual((said['brought'], len(self.poured)), (2, 2))
        self.assertIn(f'{converted}.epub', self.poured)
        self.assertNotIn(f'{converted}.pdf', self.names())
        self.assertEqual(sum(name.endswith('.pdf') for name in self.names()), 1)
        self.assertTrue(new)

    def test_the_windows_folder_is_never_written(self):
        before = self.held(self.windows)
        self.document_in(self.device, 'pdf', pdf('new'))
        self.over_usb()
        self.over_wifi()
        self.assertEqual(self.held(self.windows), before)

    def held(self, root):
        return {path.relative_to(root).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns) for path in root.rglob('*') if path.is_file()}

    def test_all_three_routes_with_the_same_book_bring_it_one_time(self):
        name = self.document_in(self.device, 'pdf', pdf('new'))
        self.over_usb()
        first = self.held(self.books)
        _, again = self.over_wifi()
        self.assertEqual((self.held(self.books), again['brought'], again['there'], len(self.poured)), (first, 0, 1, 1))
        self.library.intake(name, 'taken', self.library.book(pdf('new')))
        for path in self.device.glob(f'{name}.*'):
            shutil.copyfile(path, self.windows / path.name)
        rows, last = self.over_usb()
        self.assertEqual((rows, last['finished'], last['clean'], self.names(), self.names(self.inbox / 'books')), ([], 1, 1, [], []))

    def test_a_book_that_is_taken_is_not_brought_again(self):
        name = self.document_in(self.device, 'pdf', pdf('new'))
        for status in ('taken', 'double', 'left_out', 'known', 'added'):
            self.library.change('DELETE FROM remarkable_documents')
            self.library.intake(name, status)
            self.over_usb()
            self.assertEqual(self.poured, [], status)

    def test_the_folder_of_the_owner_comes_with_the_book(self):
        chosen = self.folder_in(self.device, '收录')
        inner = self.folder_in(self.device, 'Deeper', chosen)
        name = self.document_in(self.device, 'pdf', pdf('new'), parent=inner)
        self.over_usb()
        self.assertEqual(self.names(), sorted([f'{chosen}.metadata', f'{inner}.metadata', f'{name}.content', f'{name}.metadata', f'{name}.pdf']))

    def test_a_file_that_changes_on_the_way_is_not_kept(self):
        self.document_in(self.device, 'pdf', pdf('new'))
        self.pour = lambda name, place: place.write_bytes(pdf('another'))
        self.assertEqual((self.over_usb()[1]['waiting'], self.names()), (1, []))

    def test_the_list_stays_when_the_tablet_is_away_and_the_later_list_counts(self):
        first = self.document_in(self.device, 'pdf', pdf('first'))
        rows, _ = self.over_usb()
        self.assertEqual([row.document for row in self.routes.list_originals(None)], [first])
        second = self.document_in(self.device, 'pdf', pdf('second'))
        self.inbox.mkdir(exist_ok=True)
        (self.inbox / 'originals.txt').write_text(self.rows(self.device))
        os.utime(self.inbox / 'originals.txt', (LATER, LATER))
        self.assertEqual({row.document for row in self.routes.list_originals(None)}, {first, second})
        (self.inbox / 'originals.txt').write_text('nothing that can be read')
        self.assertEqual(len(self.routes.list_originals(None)), 2)

    def test_a_book_from_the_library_is_linked_also_without_windows(self):
        item = self.library.book(pdf('sent by the library'))
        name = self.document_in(self.device, 'pdf', pdf('sent by the library'))
        rows, _ = self.over_usb()
        ledger = self.home / 'private' / 'identity.sqlite3'
        for _ in range(2):
            found = audit(self.windows, self.library.database, ledger, also=originals.as_found(rows))
            self.assertEqual([(one.verdict, one.item_ids) for one in found.identities if one.document_id == name], [('identical', (item,))])
        conn = sqlite3.connect(ledger)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute('SELECT sha256 FROM pdfs WHERE document=?', (name,)).fetchone()[0], digest(pdf('sent by the library')))
        for path in self.device.glob(f'{name}.*'):
            shutil.copyfile(path, self.windows / path.name)
            os.utime(self.windows / path.name, (1_700_000_000, 1_700_000_000))
        audit(self.windows, self.library.database, ledger, also=originals.as_found(self.routes.list_originals(self.run_there)))
        self.assertEqual(conn.execute('SELECT count(*) FROM pdfs WHERE document=?', (name,)).fetchone()[0], 1)

    def test_a_newer_page_wins_on_each_route(self):
        name = self.document_in(self.device, 'pdf', pdf('new'), modified=1000)
        (self.device / name).mkdir()
        (self.device / name / '1.rm').write_bytes(b'first')
        self.over_usb()
        (self.device / name / '1.rm').write_bytes(b'second')
        self.document_in(self.device, 'pdf', name=name, modified=2000)
        self.over_wifi()
        self.assertEqual((self.mirror / name / '1.rm').read_bytes(), b'second')
        self.document_in(self.windows, 'pdf', name=name, modified=1500)
        (self.windows / name).mkdir()
        (self.windows / name / '1.rm').write_bytes(b'older')
        self.routes.notes(None)
        self.assertEqual((self.mirror / name / '1.rm').read_bytes(), b'second')


if __name__ == '__main__':
    unittest.main()
