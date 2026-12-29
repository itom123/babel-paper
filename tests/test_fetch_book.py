import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from uuid import uuid4

SCRIPT = Path(__file__).resolve().parents[1] / 'reader' / 'fetch-book.sh'
WGET = '''#!/bin/bash
out=-
for a in "$@"; do printf '%s\\n' "$a" >> "$FAKE/asked"; done
while [ $# -gt 0 ]; do case "$1" in -O) out=$2; shift 2;; --header|-T) shift 2;; -q) shift;; *) url=$1; shift;; esac; done
case "$url" in
  */sum) [ -f "$FAKE/sum" ] && cat "$FAKE/sum" || exit 1;;
  */file) [ -f "$FAKE/file" ] && cat "$FAKE/file" > "$out" || exit 1;;
esac
'''


@unittest.skipUnless(hasattr(os, 'mkfifo') and shutil.which('bash') and shutil.which('timeout'), 'Needs named pipes')
class Fetched(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.place, self.documents, self.fake = (self.home / name for name in ('place', 'documents', 'fake'))
        for folder in (self.place, self.documents, self.fake, self.home / 'bin'):
            folder.mkdir()
        tool = self.home / 'bin' / 'wget'
        tool.write_text(WGET)
        tool.chmod(0o755)
        self.key, self.item, self.data = 'bt_' + 'k' * 43, str(uuid4()), b'%PDF made up\n%%EOF'
        (self.place / 'connection.json').write_text(json.dumps({'address': 'https://library.example', 'key': self.key}))
        self.serve(self.data)
        self.broker = self.home / 'broker'
        os.mkfifo(self.broker)
        os.mkfifo(f'{self.broker}-out')
        self.imported, self.folder, self.answer = [], str(uuid4()), None

    def serve(self, data, kind='pdf', sum_=None):
        (self.fake / 'file').write_bytes(data)
        (self.fake / 'sum').write_text(f'{sum_ or hashlib.sha256(data).hexdigest()} {kind}\n')

    def tablet(self, times):
        for _ in range(times):
            said = self.broker.read_text().strip()
            if said.startswith('>eensureFolder:'):
                answer = self.folder
            else:
                path, parent = said.removeprefix('>eimportDocument:').rsplit(',', 1)
                answer = self.answer or str(uuid4())
                self.imported.append((Path(path).name, parent, answer))
                if not self.answer:
                    shutil.copy(path, self.documents / f'{answer}{Path(path).suffix}')
                    (self.documents / f'{answer}.metadata').write_text('{"type": "DocumentType", "parent": ""}')
            Path(f'{self.broker}-out').write_text(answer)

    def want(self, title='The Orchard', item=None, asks=2):
        (self.place / 'wanted').write_text(f'{item or self.item}\n{title}\n')
        helper = threading.Thread(target=self.tablet, args=(asks,), daemon=True)
        helper.start()
        subprocess.run(['bash', str(SCRIPT)], check=True, timeout=30, env={
            **os.environ, 'PATH': f"{self.home / 'bin'}:{os.environ['PATH']}", 'FAKE': str(self.fake),
            'BABEL_PLACE': str(self.place), 'BABEL_DOCUMENTS': str(self.documents), 'BABEL_BROKER': str(self.broker)})
        helper.join(5)
        self.assertFalse((self.place / 'wanted').exists() or (self.place / 'arriving').exists())
        return (self.place / 'status').read_text().split()

    def test_a_book_arrives_in_the_folder_of_the_library(self):
        said = self.want()
        self.assertEqual(self.imported, [('The Orchard.pdf', self.folder, said[2])])
        self.assertEqual((said[:2], (self.documents / f'{said[2]}.pdf').read_bytes()), (['done', self.item], self.data))

    def test_the_same_book_is_not_imported_twice(self):
        first = self.want()
        self.assertEqual(self.want(asks=0), first)
        (self.place / 'links').unlink()
        self.assertEqual(self.want(asks=0), first)
        self.assertEqual(self.want(item=str(uuid4()), asks=0)[2], first[2])
        self.assertEqual(len(self.imported), 1)

    def test_a_book_that_the_owner_moved_or_renamed_opens_where_it_is_now(self):
        first = self.want()
        about = self.documents / f'{first[2]}.metadata'
        for said in ({'parent': str(uuid4())}, {'parent': '', 'visibleName': 'My own name'}):
            about.write_text(json.dumps({'type': 'DocumentType', **said}))
            self.assertEqual(self.want(asks=0), first)
            (self.place / 'links').unlink()
            self.assertEqual(self.want(asks=0), first)
        self.assertEqual(len(self.imported), 1)

    def test_a_book_in_the_bin_comes_again(self):
        first = self.want()
        (self.documents / f'{first[2]}.metadata').write_text('{"type": "DocumentType", "parent": "trash"}')
        self.assertNotEqual(self.want()[2], first[2])

    def test_a_damaged_or_missing_answer_imports_nothing(self):
        self.serve(self.data, sum_='0' * 64)
        self.assertEqual(self.want(asks=0), ['failed', self.item, 'damaged'])
        for name in ('file', 'sum'):
            self.serve(self.data)
            (self.fake / name).unlink()
            self.assertEqual(self.want(asks=0), ['failed', self.item, 'connection'])
        self.serve(self.data, kind='exe')
        self.assertEqual(self.want(asks=0), ['failed', self.item, 'connection'])
        self.assertEqual((self.imported, list(self.documents.iterdir())), ([], []))

    def test_an_error_of_the_tablet_is_told(self):
        self.answer = 'ERROR: no space'
        self.assertEqual(self.want(), ['failed', self.item, 'tablet'])
        self.assertFalse((self.place / 'links').exists())

    def test_a_title_cannot_leave_the_folder_or_run_a_command(self):
        for title, name in (('../../etc/x, second', 'etc x, second.pdf'), ('$(touch bad) `id`; "q"', '$(touch bad) `id`; "q".pdf'), ('', 'Untitled.pdf'), ('果' * 90, '果' * 60 + '.pdf')):
            with self.subTest(title):
                item = str(uuid4())
                self.serve(self.data + item.encode())
                self.want(title, item)
                self.assertEqual(self.imported[-1][0].replace(' ', ''), name.replace(' ', '').lstrip('.'))

    def test_only_a_real_id_and_an_encrypted_address_are_used(self):
        for item in ('x', '../../secret', f'{self.item}?a=1'):
            (self.place / 'status').write_text('before')
            self.assertEqual(self.want(item=item, asks=0), ['before'])
        (self.place / 'connection.json').write_text(json.dumps({'address': 'http://library.example', 'key': self.key}))
        self.assertEqual(self.want(asks=0), ['failed', self.item, 'account'])
        self.assertFalse((self.fake / 'asked').exists())


if __name__ == '__main__':
    unittest.main()
