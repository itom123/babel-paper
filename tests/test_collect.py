import io
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from bridge import collect as made
from bridge.collect import LIST, SEND, Local, Tablet, collect


class Collected(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.device, self.mirror = self.home / 'device', self.home / 'mirror'
        self.device.mkdir()
        self.asked, self.stop = [], None

    def document(self, name=None, modified=1000, pages=None, root=None, kind='DocumentType', **more):
        name, root = name or str(uuid4()), root or self.device
        (root / name).mkdir(parents=True, exist_ok=True)
        for page, data in (pages or {'1': b'ink'}).items():
            (root / name / f'{page}.rm').write_bytes(data)
        (root / f'{name}.content').write_text(json.dumps({'fileType': 'notebook', 'pages': list(pages or {'1': 0})}))
        (root / f'{name}.metadata').write_text(json.dumps({'type': kind, 'lastModified': str(modified), 'visibleName': 'Made up', **more}))
        return name

    def run_there(self, command, given):
        self.asked.append(command)
        if command == LIST:
            lines = []
            for path in self.device.rglob('*'):
                if path.is_file() and path.suffix not in ('.pdf', '.epub'):
                    lines.append(f'./{path.relative_to(self.device).as_posix()}')
            return '\n'.join(lines).encode()
        self.assertEqual(command, SEND)
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode='w') as packed:
            for name in given.decode().splitlines():
                if name != self.stop:
                    packed.add(self.device / name, name)
        return out.getvalue()

    def collect(self):
        return collect(Tablet(self.run_there), self.mirror, is_first_voice=True)

    def held(self):
        return {path.relative_to(self.mirror).as_posix(): path.read_bytes() for path in self.mirror.rglob('*') if path.is_file()}

    def test_the_tablet_gets_only_two_reading_commands(self):
        self.document()
        self.collect()
        self.assertEqual(set(self.asked), {LIST, SEND})
        for word in ('rm ', 'mv ', '>', 'touch', 'cp '):
            self.assertNotIn(word, LIST + SEND)

    def test_a_second_time_writes_nothing(self):
        self.document()
        self.assertEqual(self.collect(), {'documents': 1, 'files': 3})
        before = {path: path.stat().st_mtime_ns for path in self.mirror.rglob('*')}
        self.assertEqual(self.collect(), {'documents': 0, 'files': 0})
        self.assertEqual({path: path.stat().st_mtime_ns for path in self.mirror.rglob('*')}, before)

    def test_only_a_newer_document_replaces_the_copy(self):
        name = self.document(modified=2000, pages={'1': b'new'})
        self.collect()
        self.document(name, modified=1000, pages={'1': b'older and longer'})
        self.collect()
        self.assertEqual(self.held()[f'{name}/1.rm'], b'new')
        self.document(name, modified=3000, pages={'1': b'newest', '2': b'second'})
        self.assertEqual(self.collect()['documents'], 1)
        self.assertEqual((self.held()[f'{name}/1.rm'], self.held()[f'{name}/2.rm']), (b'newest', b'second'))

    def hang(self, name, root=None, data=b'picture'):
        path = (root or self.device) / name / '1' / f'{uuid4()}.png'
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        return path.relative_to(root or self.device).as_posix()

    def test_a_picture_on_a_page_comes_too_also_when_the_page_is_known(self):
        name = self.document()
        first = self.hang(name)
        self.assertEqual(self.collect(), {'documents': 1, 'files': 3, 'pictures': 1})
        second = self.hang(name)
        self.assertEqual(self.collect(), {'documents': 0, 'files': 0, 'pictures': 1})
        self.assertEqual(self.collect(), {'documents': 0, 'files': 0})
        self.assertLessEqual({first, second}, self.held().keys())
        (self.device / first).unlink()
        self.collect()
        self.assertIn(first, self.held())

    def test_the_cable_puts_a_forged_picture_right(self):
        name = self.document()
        there = self.hang(name)
        self.collect()
        (self.mirror / there).write_bytes(b'forged')
        self.collect()
        self.assertEqual(self.held()[there], b'forged')
        collect(Tablet(self.run_there), self.mirror, is_first_voice=True, unsure={name})
        self.assertEqual(self.held()[there], b'picture')

    def test_a_picture_of_an_unknown_document_and_other_files_beside_it_stay_away(self):
        stranger = str(uuid4())
        (self.device / stranger).mkdir()
        self.hang(stranger)
        name = self.document()
        folder = self.device / name / '1'
        folder.mkdir()
        (folder / 'notes.png').write_bytes(b'x')
        (folder / f'{uuid4()}.svg').write_bytes(b'x')
        self.assertEqual(self.collect(), {'documents': 1, 'files': 3})

    def test_an_empty_or_reset_tablet_removes_nothing(self):
        self.document()
        self.collect()
        before = self.held()
        for path in sorted(self.device.rglob('*'), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
        self.assertEqual(self.collect(), {'documents': 0, 'files': 0})
        self.assertEqual(self.held(), before)

    def test_a_copy_that_was_cut_short_is_tried_again(self):
        name = self.document(pages={'1': b'one', '2': b'two'})
        self.stop = f'{name}/2.rm'
        self.assertEqual(self.collect()['incomplete'], 1)
        self.assertEqual(self.held(), {})
        self.stop = None
        self.assertEqual(self.collect()['documents'], 1)
        self.assertEqual(len(self.held()), 4)

    def test_a_page_that_arrives_later_is_added(self):
        name = self.document(pages={'1': b'one'})
        self.collect()
        (self.device / name / '2.rm').write_bytes(b'two')
        self.assertEqual(self.collect()['documents'], 1)
        self.assertEqual(self.held()[f'{name}/2.rm'], b'two')

    def test_the_same_bytes_keep_their_time(self):
        name = self.document()
        self.collect()
        page = self.mirror / name / '1.rm'
        before = page.stat().st_mtime_ns
        self.document(name, modified=5000)
        os.utime(self.device / name / '1.rm', (1_900_000_000, 1_900_000_000))
        self.collect()
        self.assertEqual(page.stat().st_mtime_ns, before)

    def test_a_move_to_the_bin_arrives(self):
        name = self.document()
        self.collect()
        self.document(name, parent='trash')
        self.collect()
        self.assertEqual(json.loads(self.held()[f'{name}.metadata'])['parent'], 'trash')

    def test_books_and_strange_names_are_never_asked_for(self):
        name = self.document()
        for other in (f'{name}.pdf', f'{name}.epub', f'{name}.local', 'notes.txt', f'{name}/../evil.rm'):
            (self.device / other).write_bytes(b'x')
        self.collect()
        self.assertEqual(sorted(self.held()), sorted([f'{name}.metadata', f'{name}.content', f'{name}/1.rm']))

    def test_a_strange_answer_writes_nothing_outside(self):
        name = self.document()

        def lies(command, given):
            if command == LIST:
                return self.run_there(command, given) + b'\n./../outside.rm\n./' + name.encode() + b'/../../outside.rm'
            out = io.BytesIO()
            with tarfile.open(fileobj=out, mode='w') as packed:
                for member in ('../outside.rm', f'{name}.metadata'):
                    info = tarfile.TarInfo(member)
                    info.size = 5
                    packed.addfile(info, io.BytesIO(b'wrong'))
            return out.getvalue()

        self.assertEqual(collect(Tablet(lies), self.mirror)['unreadable'], 1)
        self.assertEqual((self.held(), list(self.home.glob('outside*'))), ({}, []))

    def test_a_folder_on_this_computer_fills_the_copy_first(self):
        folder = self.home / 'windows'
        name = self.document(root=folder, modified=1000)
        self.assertEqual(collect(Local(folder), self.mirror)['documents'], 1)
        self.assertEqual((self.mirror / name / '1.rm').stat().st_mtime_ns, (folder / name / '1.rm').stat().st_mtime_ns)
        self.document(name, modified=2000, pages={'1': b'later on the tablet'})
        self.collect()
        self.assertEqual(collect(Local(folder), self.mirror)['documents'], 0)
        self.assertEqual(self.held()[f'{name}/1.rm'], b'later on the tablet')

    def test_names(self):
        for name in ('a.metadata', f'{uuid4()}.pdf', f'{uuid4()}/x/1.rm', f'{uuid4()}.metadata\n'):
            self.assertIsNone(made.NAME.fullmatch(name))
