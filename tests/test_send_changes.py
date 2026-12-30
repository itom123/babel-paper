import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from uuid import uuid4

READER = Path(__file__).resolve().parents[1] / 'reader'
MEBIBYTE = 1024 * 1024
WGET = '''#!/bin/bash
while [ $# -gt 0 ]; do case "$1" in --post-file) file=$2; shift 2;; --header) echo "$2" >> "$FAKE/headers"; case "$2" in X-Sum*) sum=${2#X-Sum: };; esac; shift 2;; -O|-T) shift 2;; -q) shift;; *) url=$1; shift;; esac; done
path=${url#https://library.example/api/v2/tablet/inbox/}
echo "$path" >> "$FAKE/asked"
[ "$(tr -d '\\0' < "$file" | wc -c)" = "$(wc -c < "$file")" ] || exit 1
openssl base64 -d -A -in "$file" -out "$FAKE/body"; file="$FAKE/body"
[ "$(sha256sum "$file" | cut -c1-64)" = "$sum" ] || exit 1
[ -x "$FAKE/meanwhile" ] && "$FAKE/meanwhile"
[ -f "$FAKE/fail" ] && grep -q "$(cat "$FAKE/fail")" <<< "$path" && exit 1
case "$path" in
  notes/*) mkdir -p "$FAKE/$(dirname "$path")"; cp "$file" "$FAKE/$path"; echo ok;;
  documents) cp "$file" "$FAKE/documents"; echo ok;;
  originals) cp "$file" "$FAKE/originals"; cat "$FAKE/wants" 2>/dev/null; exit 0;;
  books/*|renderings/*) IFS=/ read -r way name _ size at <<< "$path"; mkdir -p "$FAKE/$way"; book="$FAKE/$way/$name"; touch "$book"
    [ "$at" = ask ] || { [ "$(stat -c %s "$book")" = "$at" ] && cat "$file" >> "$book" || exit 1; }
    there=$(stat -c %s "$book"); [ "$there" = "$size" ] && echo have || echo "$there";;
esac
'''


@unittest.skipUnless(os.name == 'posix' and all(shutil.which(tool) for tool in ('bash', 'flock', 'awk', 'openssl')), 'Needs the tools of the tablet')
class Sent(unittest.TestCase):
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
        for name in ('originals.sh', 'send-changes.sh', 'send-when-still.sh'):
            shutil.copy(READER / name, self.place / name)
        self.reading, self.key = 'bt_' + 'r' * 43, 'bt_' + 's' * 43
        self.connect(send=self.key)
        (self.place / 'sent').write_text('')

    def connect(self, **more):
        (self.place / 'connection.json').write_text(json.dumps({'address': 'https://library.example', 'key': self.reading, **more}))

    def document(self, kind='pdf', data=None, name=None, pages=('1',), ink=b'ink', age=600, parent=''):
        name = name or str(uuid4())
        (self.documents / name).mkdir(exist_ok=True)
        files = [self.documents / name / f'{page}.rm' for page in pages]
        for path in files:
            path.write_bytes(ink)
        files += [self.documents / f'{name}.content', self.documents / f'{name}.metadata']
        files[-2].write_text(json.dumps({'fileType': kind}))
        files[-1].write_text(json.dumps({'type': 'DocumentType', 'deleted': False, 'parent': parent}))
        if data is not None:
            files.append(self.documents / f'{name}.{kind}')
            files[-1].write_bytes(data)
        self.stamp(files, age)
        return name

    def stamp(self, files, age):
        now = int(subprocess.run(['date', '+%s'], capture_output=True, text=True, check=True).stdout)
        for path in files:
            os.utime(path, (now - age, now - age))

    def run_script(self, name='send-changes.sh', **more):
        for path in ('asked', 'headers'):
            (self.fake / path).unlink(missing_ok=True)
        done = subprocess.run(['bash', str(self.place / name)], capture_output=True, text=True, timeout=60, env={
            **os.environ, 'PATH': f"{self.home / 'bin'}:{os.environ['PATH']}", 'FAKE': str(self.fake), 'BABEL_PLACE': str(self.place), 'BABEL_DOCUMENTS': str(self.documents), 'BABEL_PARTS': '1', **more})
        every = (self.fake / 'asked').read_text().splitlines() if (self.fake / 'asked').exists() else []
        self.asked, self.lists = [one for one in every if one != 'documents'], every.count('documents')
        return done

    def test_only_changes_are_sent_and_the_description_comes_last(self):
        name = self.document(pages=('1', '2'), ink=b'ink\0with\0zeros')
        self.run_script()
        self.assertEqual((self.fake / 'notes' / name / '1.rm').read_bytes(), b'ink\0with\0zeros')
        self.assertEqual(sorted(self.asked), sorted(f'notes/{name}{end}' for end in ('.content', '.metadata', '/1.rm', '/2.rm')))
        self.assertEqual(self.asked[-1], f'notes/{name}.metadata')
        self.run_script()
        self.assertEqual(self.asked, [])
        (self.documents / name / '2.rm').write_bytes(b'more ink')
        self.stamp([self.documents / name / '2.rm'], 300)
        self.run_script()
        self.assertEqual(self.asked, [f'notes/{name}/2.rm', f'notes/{name}.metadata'])
        self.assertEqual((self.fake / 'notes' / name / '2.rm').read_bytes(), b'more ink')

    def test_the_list_of_documents_is_sent_when_one_comes_or_goes(self):
        first, second = sorted((self.document(), self.document()))
        self.run_script()
        self.assertEqual((self.lists, (self.fake / 'documents').read_text()), (1, f'{first}\n{second}\n'))
        self.run_script()
        self.assertEqual(self.lists, 0)
        for path in (self.documents / f'{second}.metadata', self.documents / f'{second}.content'):
            path.unlink()
        shutil.rmtree(self.documents / second)
        (self.fake / 'fail').write_text('documents')
        self.run_script()
        self.assertEqual((self.fake / 'documents').read_text(), f'{first}\n{second}\n')
        (self.fake / 'fail').unlink()
        self.run_script()
        self.assertEqual((self.lists, (self.fake / 'documents').read_text()), (1, f'{first}\n'))

    def test_a_picture_on_a_page_is_sent_with_it(self):
        name, picture = self.document(), f'{uuid4()}.png'
        folder = self.documents / name / '1'
        folder.mkdir()
        for file in (picture, 'other.png'):
            (folder / file).write_bytes(b'picture')
        self.stamp([folder / picture, folder / 'other.png'], 600)
        self.run_script()
        self.assertEqual(sorted(self.asked), sorted(f'notes/{name}{end}' for end in ('.content', '.metadata', '/1.rm', f'/1/{picture}')))

    def test_a_page_in_use_waits(self):
        self.document(age=5)
        self.assertEqual((self.run_script().returncode, self.asked), (75, []))

    def when_still(self, **more):
        return self.run_script('send-when-still.sh', **{'BABEL_STILL': '3', 'BABEL_ONLINE': 'true', **more})

    def test_it_waits_until_nobody_writes_and_then_sends_one_time(self):
        name = self.document(age=0)
        began = time.monotonic()
        self.assertEqual(self.when_still().returncode, 0)
        self.assertGreaterEqual(time.monotonic() - began, 1.5)
        self.assertEqual(self.asked.count(f'notes/{name}.metadata'), 1)
        self.stamp([self.documents], 600)
        self.when_still()
        self.assertEqual(self.asked, [])

    def test_a_page_that_is_newer_than_its_folder_is_sent_too(self):
        name = self.document()
        page = self.documents / name / '1.rm'
        self.when_still()
        page.write_bytes(b'more ink')
        self.stamp([page], 0)
        self.stamp([self.documents], 600)
        self.assertEqual(self.when_still().returncode, 0)
        self.assertEqual((self.fake / 'notes' / name / '1.rm').read_bytes(), b'more ink')

    def test_without_a_network_it_sends_nothing_and_ends(self):
        self.document()
        self.stamp([self.documents], 600)
        self.assertEqual((self.when_still(BABEL_ONLINE='false').returncode, self.asked), (0, []))

    def test_without_the_library_it_ends_and_tries_again_later(self):
        name = self.document()
        self.stamp([self.documents], 600)
        (self.fake / 'fail').write_text('notes')
        self.assertEqual(self.when_still().returncode, 1)
        (self.fake / 'fail').unlink()
        self.when_still()
        self.assertEqual(self.asked[-1], f'notes/{name}.metadata')

    def test_a_clock_that_was_set_back_does_not_stop_it(self):
        name = self.document()
        self.stamp([self.documents], -5000)
        self.assertEqual(self.when_still().returncode, 0)
        self.assertEqual(self.asked[-1], f'notes/{name}.metadata')

    def test_a_page_that_is_written_during_a_send_is_not_lost(self):
        name = self.document(pages=('1', '2', '3'))
        page, about = self.documents / name / '3.rm', self.documents / f'{name}.metadata'
        (self.fake / 'meanwhile').write_text(f'#!/bin/bash\n[ -f "$FAKE/done" ] && exit\ntouch "$FAKE/done"\necho new ink > "{page}"\necho \'{{"type":"DocumentType","lastModified":"5"}}\' > "{about}"\n')
        (self.fake / 'meanwhile').chmod(0o755)
        self.run_script()
        sent = (self.place / 'sent').read_text()
        if f'{name}.metadata' in sent:
            self.assertEqual((self.fake / 'notes' / name / '3.rm').read_text(), 'new ink\n')
        (self.fake / 'meanwhile').unlink()
        self.stamp([page, about], 300)
        self.run_script()
        self.assertEqual(((self.fake / 'notes' / name / '3.rm').read_text(), self.asked[-1]), ('new ink\n', f'notes/{name}.metadata'))

    def test_a_document_that_did_not_arrive_is_sent_again(self):
        name = self.document(pages=('1', '2'))
        (self.fake / 'fail').write_text('metadata')
        self.assertNotEqual(self.run_script().returncode, 0)
        (self.fake / 'fail').unlink()
        self.run_script()
        self.assertEqual((len(self.asked), self.asked[-1]), (4, f'notes/{name}.metadata'))

    def test_without_a_key_or_a_start_nothing_is_sent(self):
        self.document()
        for send in ('', self.reading[:-1], 'bt_x"; reboot; "'):
            self.connect(send=send)
            self.assertEqual((self.run_script().returncode, self.asked), (0, []))
        self.connect(send=self.key)
        (self.place / 'sent').unlink()
        self.assertEqual((self.run_script().returncode, self.asked), (0, []))

    def test_the_reading_key_is_not_used_and_no_key_is_shown(self):
        self.document()
        done = self.run_script()
        headers = (self.fake / 'headers').read_text()
        self.assertIn(self.key, headers)
        self.assertNotIn(self.reading, headers)
        self.assertNotIn(self.key, done.stdout + done.stderr)

    def test_the_originals_are_listed_one_time_and_the_wanted_book_comes_in_parts(self):
        book = b'%PDF' + bytes(range(256)) * 9000 + b'%%EOF'
        name = self.document(data=book)
        novel = self.document('epub', b'PK\x03\x04 words PK\x05\x06' + b'\0' * 18)
        made = self.documents / f'{novel}.pdf'
        made.write_bytes(b'%PDF made by the tablet %%EOF')
        self.stamp([made], 600)
        self.document(data=b'%PDF in the bin %%EOF', parent='trash')
        self.document(data=b'%PDF not whole')
        (self.fake / 'wants').write_text(f'{name}.pdf\n../../etc/passwd\n')
        self.run_script()
        rows = {line.split()[0]: line.split() for line in (self.fake / 'originals').read_text().splitlines()}
        self.assertEqual({one: (row[1], int(row[2]), row[4]) for one, row in rows.items()}, {
            name: ('pdf', len(book), hashlib.sha256(book).hexdigest()),
            novel: ('epub', (self.documents / f'{novel}.epub').stat().st_size, hashlib.sha256((self.documents / f'{novel}.epub').read_bytes()).hexdigest())})
        self.assertEqual((self.fake / 'books' / f'{name}.pdf').read_bytes(), book)
        self.assertEqual([line.rsplit('/', 1)[1] for line in self.asked if line.startswith('books/')], ['ask', '0', str(MEBIBYTE), str(2 * MEBIBYTE)])
        self.run_script()
        self.assertEqual(self.asked, [])

    def test_a_book_goes_on_after_a_lost_connection(self):
        book = b'%PDF' + b'x' * (2 * MEBIBYTE) + b'%%EOF'
        name = self.document(data=book)
        (self.fake / 'wants').write_text(f'{name}.pdf\n')
        (self.fake / 'fail').write_text(f'/{MEBIBYTE}$')
        self.assertNotEqual(self.run_script().returncode, 0)
        (self.fake / 'fail').unlink()
        self.run_script()
        self.assertEqual([line.rsplit('/', 1)[1] for line in self.asked], ['ask', str(MEBIBYTE), str(2 * MEBIBYTE)])
        self.assertEqual((self.fake / 'books' / f'{name}.pdf').read_bytes(), book)

    def test_the_pages_of_an_epub_with_new_ink_go_apart_from_the_books(self):
        novel = self.document('epub', b'PK\x03\x04 words PK\x05\x06' + b'\0' * 18)
        quiet = self.document('epub', b'PK\x03\x04 other PK\x05\x06' + b'\0' * 18, pages=())
        pages = {name: self.documents / f'{name}.pdf' for name in (novel, quiet)}
        for path in pages.values():
            path.write_bytes(b'%PDF' + b'\0y' * MEBIBYTE + b'%%EOF')
        self.stamp(pages.values(), 600)
        (self.fake / 'fail').write_text('renderings.*/ask')
        self.assertEqual(self.run_script().returncode, 1)
        (self.fake / 'fail').unlink()
        self.run_script()
        self.assertEqual((self.fake / 'renderings' / f'{novel}.pdf').read_bytes(), pages[novel].read_bytes())
        self.assertEqual([path.name for path in (self.fake / 'renderings').iterdir()], [f'{novel}.pdf'])
        self.assertFalse((self.fake / 'books').exists())
        self.assertNotIn('.pdf', ''.join(line for line in (self.fake / 'originals').read_text().splitlines()))
        page = self.documents / novel / '1.rm'
        page.write_bytes(b'more ink')
        self.stamp([page], 300)
        self.run_script()
        self.assertEqual([line for line in self.asked if line.startswith('renderings')], [])
        self.stamp([page, pages[novel]], 200)
        self.run_script()
        self.assertEqual(sum(line.startswith('renderings') for line in self.asked) > 0, True)

    def test_a_known_sum_is_not_made_again(self):
        self.document(data=b'%PDF one %%EOF')
        first = self.run_script('originals.sh').stdout
        tool = self.home / 'bin' / 'sha256sum'
        tool.write_text('#!/bin/bash\nexit 1\n')
        tool.chmod(0o755)
        self.assertEqual((self.run_script('originals.sh').stdout, len(first.split())), (first, 5))

    def test_only_originals_are_listed(self):
        book, novel = self.document(data=b'%PDF one %%EOF'), self.document(kind='epub', data=b'made up PK\x05\x06 end')
        rendering, lost = self.documents / f'{novel}.pdf', self.document(kind='epub')
        for path in (rendering, self.documents / f'{lost}.pdf'):
            path.write_bytes(b'%PDF made by the tablet %%EOF')
            self.stamp([path], 600)
        self.document(data=b'%PDF in the bin %%EOF', parent='trash')
        said = [line.split()[:2] for line in self.run_script('originals.sh').stdout.splitlines()]
        self.assertEqual(sorted(said), sorted([[book, 'pdf'], [novel, 'epub']]))

    def test_the_tablet_only_reads_its_documents(self):
        self.document(data=b'%PDF one %%EOF')
        before = {path: path.stat().st_mtime_ns for path in self.documents.rglob('*')}
        self.run_script()
        self.assertEqual({path: path.stat().st_mtime_ns for path in self.documents.rglob('*')}, before)


if __name__ == '__main__':
    unittest.main()
