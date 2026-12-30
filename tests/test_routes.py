import json
import os
import shutil
import sqlite3
import time
import unittest
import uuid

from test_identity_made_up import IdentityCase, digest, epub, pdf

from bridge import originals
from bridge.collect import LIST
from bridge.identity import audit
from bridge.routes import ORIGINALS, Routes

LATER = 1_700_000_000


class AllRoutes(IdentityCase):
    def setUp(self):
        super().setUp()
        self.windows, self.device = self.tablet.root, self.home / 'device'
        self.device.mkdir()
        self.always = always = self.document_in(self.windows, 'pdf', pdf('always there'))
        os.utime(self.windows / f'{always}.pdf', (LATER, LATER))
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

    def test_a_fetched_book_that_moves_gets_a_new_name_or_a_second_copy_stays_one_book(self):
        shelf, desk = self.folder_in(self.device, 'Library of Babel'), self.folder_in(self.device, 'Desk')
        book = self.library.book(pdf('fetched'))
        name = self.document_in(self.device, 'pdf', pdf('fetched'), parent=shelf, modified=1000)
        before = self.library_files()
        moves = ({'parent': desk, 'modified': 2000}, {'parent': '', 'modified': 3000, 'title': 'My own name'}, {'parent': shelf, 'modified': 4000})
        for step, more in enumerate(({'parent': shelf, 'modified': 1000}, *moves)):
            self.document_in(self.device, 'pdf', None, name=name, **more)
            for way in (self.over_wifi, self.over_usb):
                _, said = way()
                self.assertEqual((said.get('brought', 0), self.poured, self.names()), (0, [], []), step)
            held = json.loads((self.mirror / f'{name}.metadata').read_text())
            self.assertEqual((held['parent'], held['lastModified']), (more['parent'], str(more['modified'])))
        self.document_in(self.device, 'pdf', pdf('fetched'), parent=desk, title='A second copy')
        for way in (self.over_wifi, self.over_usb):
            self.assertEqual(way()[1].get('brought', 0), 0)
        self.assertEqual((self.library_files(), self.poured), (before, []))
        self.assertTrue(book)

    def library_files(self):
        with sqlite3.connect(self.library.database) as conn:
            return conn.execute('SELECT sha256, count(*) FROM item_files GROUP BY sha256 ORDER BY sha256').fetchall()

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
        os.utime(self.inbox / "originals.txt", (time.time() + 60, time.time() + 60))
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

    def test_a_forged_document_from_wifi_is_put_right_by_the_cable(self):
        name = self.document_in(self.device, 'pdf', pdf('real'), modified=1000)
        (self.device / name).mkdir()
        (self.device / name / '1.rm').write_bytes(b'real ink')
        self.over_usb()
        notes = self.inbox / 'notes'
        (notes / name).mkdir(parents=True)
        self.document_in(notes, 'pdf', name=name, modified=int(time.time() * 1000), title='Forged')
        (notes / name / '1.rm').write_bytes(b'forged ink')
        self.routes.notes(None)
        self.assertEqual((self.mirror / name / '1.rm').read_bytes(), b'forged ink')
        self.over_usb()
        self.assertEqual(self.names(notes), [name])
        self.routes.notes(None)
        self.assertEqual(((self.mirror / name / '1.rm').read_bytes(), json.loads((self.mirror / f'{name}.metadata').read_text())['visibleName']), (b'real ink', 'Made up'))
        self.assertEqual(self.routes.read_unsure(), (set(), {name}))

    def is_deleted(self, name):
        return bool(json.loads((self.mirror / f'{name}.metadata').read_text(encoding='utf-8')).get('deleted'))

    def remove(self, name):
        for path in self.device.glob(f'{name}.*'):
            path.unlink()

    def test_a_notebook_that_is_gone_from_the_tablet_goes_and_a_book_stays(self):
        book, first, second = self.document_in(self.device, 'pdf', pdf('a book')), *(self.document_in(self.device, 'notebook') for _ in range(2))
        self.library.intake(book, 'known')
        self.over_usb()
        for name in (book, first):
            self.remove(name)
        self.assertEqual(self.routes.notes(self.run_there)['usb']['gone'], 1)
        self.assertEqual([self.is_deleted(name) for name in (book, first, second)], [False, True, False])
        self.assertNotIn('gone', self.routes.notes(self.run_there)['usb'])
        self.document_in(self.device, 'notebook', name=first)
        self.over_usb()
        self.assertFalse(self.is_deleted(first))

    def test_an_empty_or_new_tablet_and_a_great_loss_take_no_notebook_away(self):
        names = [self.document_in(self.device, 'notebook') for _ in range(9)]
        self.over_usb()
        for name in names:
            self.remove(name)
        self.over_usb()
        self.document_in(self.device, 'notebook')
        self.over_usb()
        self.document_in(self.device, 'notebook', name=names[0])
        self.over_usb()
        self.assertEqual([name for name in names if self.is_deleted(name)], [])

    def test_only_a_book_that_the_library_has_outlives_the_tablet(self):
        known, deleted, guide, refused = (self.document_in(self.device, 'pdf', pdf(name)) for name in ('known', 'deleted', 'guide', 'refused'))
        item = self.library.book(pdf('deleted'))
        self.library.intake(known, 'known')
        self.library.intake(deleted, 'taken', item)
        self.library.intake(refused, 'left_out')
        self.assertEqual(self.routes.in_library(), {known, deleted})
        self.library.trash(item)
        self.over_usb()
        for name in (known, deleted, guide, refused):
            self.remove(name)
        self.document_in(self.device, 'pdf', pdf('stays'), name=known)
        self.over_usb()
        self.assertEqual([self.is_deleted(name) for name in (known, deleted, guide, refused)], [False, True, True, True])

    def test_a_great_loss_counts_when_it_is_still_so_half_a_day_later(self):
        names = [self.document_in(self.device, 'notebook') for _ in range(9)]
        self.over_usb()
        for name in names[1:]:
            self.remove(name)
        self.over_usb()
        self.assertEqual([self.is_deleted(name) for name in names], [False] * 9)
        waiting = self.routes.read_waiting()
        self.assertEqual(set(waiting), set(names[1:]))
        self.document_in(self.device, 'notebook', name=names[1])
        self.routes.absent.write_text(json.dumps({name: when - 13 * 3600 for name, when in waiting.items()}))
        self.over_usb()
        self.assertEqual([self.is_deleted(name) for name in names], [False, False] + [True] * 7)
        self.over_usb()
        self.assertEqual(self.routes.read_waiting(), {})

    def test_the_list_that_came_over_wifi_takes_a_notebook_away_and_an_old_list_does_not(self):
        self.library.intake(self.always, 'known')
        first, second = (self.document_in(self.device, 'notebook') for _ in range(2))
        self.over_wifi()
        listing = self.inbox / 'documents.txt'
        listing.write_text(f'{second}\n../x\n')
        os.utime(listing, (1, 1))
        self.assertNotIn('gone', self.routes.notes(None)['wifi'])
        os.utime(listing, (time.time() + 9, time.time() + 9))
        self.assertEqual(self.routes.notes(None)['wifi']['gone'], 1)
        self.assertEqual([self.is_deleted(name) for name in (first, second)], [True, False])
        self.routes.notes(None)
        self.assertTrue(self.is_deleted(first))

    def test_descriptions_that_cannot_be_true_stop_nothing(self):
        good = self.document_in(self.device, 'pdf', pdf('good'))
        notes = self.inbox / 'notes'
        notes.mkdir(parents=True)
        for at, when in enumerate(('1e999', '99999999999999999999', '99999999999999', '-5', '"x"', '[' * 100_000, '{}')):
            (notes / f'0000000{at}-0000-0000-0000-000000000000.metadata').write_text(f'{{"type":"DocumentType","visibleName":"x","lastModified":{when}}}')
        self.assertEqual(self.routes.notes(self.run_there)['wifi']['unreadable'], 7)
        self.assertIn(f'{good}.metadata', self.names(self.mirror))
        self.assertEqual([name for name in self.names(self.mirror) if name.startswith('0000000')], [])

    def test_a_list_with_times_from_the_future_is_not_used(self):
        self.inbox.mkdir()
        (self.inbox / 'originals.txt').write_text(f'{uuid.uuid4()} pdf 5 999999999999 {"0" * 64}\n')
        self.assertEqual((self.routes.list_originals(None), self.routes.listing.exists()), ([], False))

    def test_a_folder_that_is_renamed_or_moved_arrives_over_each_way(self):
        for way in (self.over_wifi, self.over_usb):
            folder = self.folder_in(self.device, 'Before')
            way()
            (self.device / f'{folder}.metadata').write_text(json.dumps({'type': 'CollectionType', 'visibleName': 'After', 'parent': 'trash'}))
            way()
            self.assertEqual(json.loads((self.mirror / f'{folder}.metadata').read_text())['visibleName'], 'After')

    def test_a_book_that_was_left_out_follows_its_document_into_the_folder_of_the_owner(self):
        name = self.document_in(self.device, 'pdf', pdf('unclear'))
        self.over_usb()
        self.library.intake(name, 'left_out')
        chosen = self.folder_in(self.device, '收录')
        self.document_in(self.device, 'pdf', name=name, parent=chosen)
        self.over_usb()
        self.assertEqual((json.loads((self.books / f'{name}.metadata').read_text())['parent'], (self.books / f'{chosen}.metadata').is_file(), self.poured), (chosen, True, [f'{name}.pdf']))

    def test_only_a_book_that_came_over_wifi_alone_has_the_mark(self):
        first = self.document_in(self.device, 'pdf', pdf('first'))
        self.over_wifi()
        second = self.document_in(self.device, 'pdf', pdf('second'))
        self.over_usb()
        self.assertEqual([path.name for path in self.books.glob('*.over-wifi')], [f'{first}.over-wifi'])
        self.assertTrue((self.books / f'{second}.pdf').is_file())

    def test_the_waiting_place_is_emptied_only_when_the_copy_is_as_new(self):
        done, open_ = self.document_in(self.device, 'pdf', pdf('done')), self.document_in(self.device, 'pdf', pdf('open'))
        self.over_wifi()
        parts = self.inbox / 'parts'
        parts.mkdir()
        (parts / 'x').write_bytes(b'part')
        self.document_in(self.inbox / 'notes', 'pdf', name=open_, modified=9000)
        for path in self.inbox.rglob('*'):
            os.utime(path, (1_600_000_000, 1_600_000_000))
        self.routes.clean()
        self.assertEqual((self.names(self.inbox / 'notes'), self.names(parts)), (sorted([f'{open_}.content', f'{open_}.metadata']), []))
        self.assertTrue((self.mirror / f'{done}.metadata').is_file())

    def test_our_folders_must_be_apart_from_the_windows_folder(self):
        for inside in ('mirror', 'books', 'inbox'):
            with self.assertRaises(ValueError):
                Routes(**{**dict(windows=self.windows, mirror=self.mirror, books=self.books, inbox=self.inbox, listing=self.routes.listing, database=self.library.database), inside: self.windows / 'x'})

    def test_the_library_remembers_the_file_of_a_book_that_left_the_tablet(self):
        ledger = self.home / 'private' / 'identity.sqlite3'
        both = self.document_in(self.windows, 'pdf', pdf('in the app'))
        novel = self.document_in(self.windows, 'epub', epub('a novel'))
        for name in (both, novel):
            for path in self.windows.glob(f'{name}.*'):
                os.utime(path, (LATER, LATER))
        only = self.document_in(self.device, 'pdf', pdf('only on the tablet'))

        def look():
            audit(self.windows, self.library.database, ledger, also=originals.as_found(self.routes.list_originals(self.run_there)), is_kept=True)
            with sqlite3.connect(ledger) as conn:
                return dict(conn.execute('SELECT document, sha256 FROM pdfs')), dict(conn.execute("SELECT document, sha256 FROM listed WHERE kind='epub'"))

        wanted = {both: digest(pdf('in the app')), only: digest(pdf('only on the tablet'))}
        before, _ = look()
        self.assertEqual({name: before[name] for name in wanted}, wanted)
        for path in (*self.device.glob(f'{only}.*'), *self.windows.glob(f'{both}.*'), *self.windows.glob(f'{novel}.*')):
            path.unlink()
        for _ in range(3):
            pdfs, epubs = look()
            self.assertEqual({name: pdfs.get(name) for name in wanted}, wanted)
            self.assertEqual(epubs, {novel: digest(epub('a novel'))})
        self.document_in(self.windows, 'pdf', pdf('in the app'), name=both)
        os.utime(self.windows / f'{both}.pdf', (LATER, LATER))
        self.assertEqual(look()[0][both], wanted[both])

    def test_a_listed_sum_is_only_true_as_long_as_it_is_listed(self):
        forged, ledger = str(uuid.uuid4()), self.home / 'private' / 'identity.sqlite3'
        self.library.book(pdf('a book'))
        row = originals.Original(forged, 'pdf', 5, LATER, digest(pdf('a book')))
        audit(self.windows, self.library.database, ledger, also=originals.as_found([row]))
        conn = sqlite3.connect(ledger)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute('SELECT count(*) FROM pdfs WHERE document=?', (forged,)).fetchone()[0], 1)
        audit(self.windows, self.library.database, ledger)
        self.assertEqual(conn.execute('SELECT count(*) FROM pdfs WHERE document=?', (forged,)).fetchone()[0], 0)
        self.assertEqual(conn.execute('SELECT count(*) FROM originals WHERE document=?', (forged,)).fetchone()[0], 0)

    def test_a_false_sum_does_not_touch_a_file_that_the_computer_read(self):
        name = self.document_in(self.windows, 'pdf', pdf('read here'))
        os.utime(self.windows / f'{name}.pdf', (LATER, LATER))
        ledger = self.home / 'private' / 'identity.sqlite3'
        for also in ([], [originals.Original(name, 'pdf', 5, LATER, '0' * 64)], []):
            audit(self.windows, self.library.database, ledger, also=originals.as_found(also))
        (self.windows / f'{name}.pdf').unlink()
        audit(self.windows, self.library.database, ledger, also=originals.as_found([originals.Original(name, 'pdf', 5, LATER, '0' * 64)]))
        conn = sqlite3.connect(ledger)
        self.addCleanup(conn.close)
        self.assertNotIn(('0' * 64,), conn.execute('SELECT sha256 FROM pdfs WHERE document=?', (name,)).fetchall())

    def test_a_ledger_from_before_gets_the_list(self):
        ledger = self.home / 'private' / 'identity.sqlite3'
        audit(self.windows, self.library.database, ledger)
        conn = sqlite3.connect(ledger)
        self.addCleanup(conn.close)
        before = conn.execute('SELECT document, sha256 FROM pdfs').fetchall()
        conn.executescript('DROP VIEW pdfs; DROP TABLE listed; CREATE VIEW pdfs AS SELECT 1 AS document;')
        audit(self.windows, self.library.database, ledger)
        self.assertEqual((conn.execute('SELECT document, sha256 FROM pdfs').fetchall(), len(before)), (before, 1))

    def test_a_forged_page_leaves_the_index_when_the_cable_is_in(self):
        from test_notes_made_up import MadePage

        from notes import NoteIndex, scan
        name = self.document_in(self.device, 'pdf', pdf('real'), modified=1000)
        (self.device / f'{name}.content').write_text(json.dumps({'fileType': 'pdf', 'pages': ['1']}))
        (self.device / name).mkdir()
        (self.device / name / '1.rm').write_bytes(MadePage().text('real words').data())

        def search(run):
            self.routes.notes(run)
            with NoteIndex(self.home / 'private' / 'notes.sqlite3', write=True) as index:
                scan(index, self.mirror, '1', part=True, reader='builtin', sure=self.routes.settled())
                self.routes.is_scanned()
                return [len(index.search(words, viewer='1').hits) for words in ('real', 'forged')]
        self.assertEqual(search(self.run_there), [1, 0])
        notes = self.inbox / 'notes'
        shutil.copytree(self.device / name, notes / name)
        shutil.copyfile(self.device / f'{name}.content', notes / f'{name}.content')
        (notes / name / '1.rm').write_bytes(MadePage().text('forged words').data())
        self.document_in(notes, 'pdf', name=name, modified=int(time.time() * 1000))
        (notes / f'{name}.content').write_text(json.dumps({'fileType': 'pdf', 'pages': ['1']}))
        self.assertEqual(search(None), [0, 1])
        self.assertEqual([search(self.run_there), search(None), self.routes.settled()], [[1, 0], [1, 0], set()])

    def test_an_old_description_with_the_same_time_is_put_right_too(self):
        name = self.document_in(self.device, 'pdf', pdf('real'), parent='trash')
        self.over_usb()
        notes = self.inbox / 'notes'
        notes.mkdir(parents=True)
        self.document_in(notes, 'pdf', name=name)
        self.routes.notes(None)
        self.over_usb()
        self.routes.notes(None)
        self.assertEqual(json.loads((self.mirror / f'{name}.metadata').read_text())['parent'], 'trash')

    def test_a_page_that_just_arrived_is_not_cleaned(self):
        name = self.document_in(self.device, 'pdf', pdf('new'))
        self.over_wifi()
        for path in self.inbox.rglob('*'):
            os.utime(path, (1_600_000_000, 1_600_000_000))
        (self.inbox / 'notes' / name).mkdir()
        (self.inbox / 'notes' / name / '1.rm').write_bytes(b'just now')
        self.routes.clean()
        self.assertEqual(len(self.routes.sent_of(name)), 3)

    def test_a_document_keeps_its_link_when_it_leaves_the_windows_folder(self):
        name, ledger = self.document_in(self.windows, 'pdf', pdf('a book')), self.home / 'private' / 'identity.sqlite3'
        os.utime(self.windows / f'{name}.pdf', (LATER, LATER))
        audit(self.windows, self.library.database, ledger)
        for path in self.windows.glob(f'{name}.*'):
            path.unlink()
        row = originals.Original(name, 'pdf', len(pdf('a book')), LATER, digest(pdf('a book')))
        audit(self.windows, self.library.database, ledger, also=originals.as_found([row]))
        conn = sqlite3.connect(ledger)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute('SELECT sha256 FROM pdfs WHERE document=?', (name,)).fetchall(), [(row.sha256,)])


if __name__ == '__main__':
    unittest.main()
