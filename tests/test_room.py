import json
import os
import unittest

from test_identity_made_up import digest, pdf
from test_routes import LATER, AllRoutes

from bridge import originals
from bridge.identity import audit
from bridge.room import NEW, REASONS, fill


class Kept(AllRoutes):
    def setUp(self):
        super().setUp()
        self.ledger, self.room, self.seen = self.home / 'private' / 'identity.sqlite3', self.home / 'room', self.home / 'private' / 'room.json'

    def left(self, words, title, reason='it can be a private paper', root=None):
        name = self.document_in(root or self.windows, 'pdf', pdf(words), title=title)
        os.utime((root or self.windows) / f'{name}.pdf', (LATER, LATER))
        self.library.intake(name, 'left_out')
        self.library.change('UPDATE remarkable_documents SET reason=? WHERE id=?', reason, name)
        return name

    def go(self):
        self.routes.notes(self.run_there)
        rows = self.routes.list_originals(self.run_there)
        audit(self.windows, self.library.database, self.ledger, also=originals.as_found(rows), is_kept=True)
        return fill(self.room, self.seen, self.ledger, self.library.database, [self.windows, self.books], self.mirror)

    def inside(self):
        return sorted(path.name for path in (self.room / NEW).iterdir()) if (self.room / NEW).is_dir() else []

    def test_a_file_that_the_library_left_out_goes_to_the_room_one_time(self):
        self.left('a letter', 'A "letter": 1/2.pdf')
        self.left('a letter', 'A "letter": 1/2')
        self.assertEqual((self.go(), self.inside()), (1, sorted(['A letter 1 2.pdf', REASONS])))
        self.assertIn('it can be a private paper', (self.room / NEW / REASONS).read_text(encoding='utf-8'))
        self.assertEqual(digest((self.room / NEW / 'A letter 1 2.pdf').read_bytes()), digest(pdf('a letter')))
        (self.room / NEW / 'A letter 1 2.pdf').unlink()
        self.assertEqual((self.go(), self.inside()), (0, [REASONS]))

    def test_two_files_with_one_name_both_stay(self):
        self.left('one', 'Note')
        self.left('two', 'Note')
        self.assertEqual((self.go(), self.inside()), (2, ['Note (2).pdf', 'Note.pdf', REASONS]))

    def test_books_of_the_library_and_files_that_still_wait_stay_outside(self):
        self.library.book(pdf('in the library'))
        self.left('in the library', 'Known')
        waiting = self.document_in(self.windows, 'pdf', pdf('waits'), title='Waits')
        self.library.intake(waiting, 'waiting')
        self.assertEqual((self.go(), self.inside()), (0, []))

    def test_what_was_judged_before_does_not_come_again(self):
        self.left('judged', 'Judged')
        self.seen.write_text(json.dumps([digest(pdf('judged'))]))
        self.assertEqual((self.go(), self.inside()), (0, []))


for name in [name for name in dir(AllRoutes) if name.startswith('test_')]:
    setattr(Kept, name, None)
del AllRoutes

if __name__ == '__main__':
    unittest.main()
