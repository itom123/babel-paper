import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from bridge.recovery import reconcile, restore


class Recover(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.folder = self.base / 'current'
        self.backup = self.base / 'old'
        self.target = self.base / 'safe'
        self.manifest = self.base / 'earlier.json'
        self.name = str(uuid4()) + '.content'
        for folder in self.folder, self.backup:
            folder.mkdir()
            (folder / self.name).write_bytes(b'v1')
        self.manifest.write_text(json.dumps({'sha256': {'old/' + self.name: hashlib.sha256(b'v1').hexdigest()}}))

    def scan(self):
        return reconcile(self.folder, self.backup, self.manifest, self.target)

    def test_no_second_copy_even_with_different_names(self):
        self.assertNotIn('new_objects', self.scan())
        (self.folder / self.name).write_bytes(b'v2')
        (self.folder / (str(uuid4()) + '.content')).write_bytes(b'v2')
        self.assertEqual(self.scan()['new_objects'], 1)
        self.assertNotIn('hashed', self.scan())
        dest = self.base / 'read'
        restore(self.target, self.name, dest)
        self.assertEqual(dest.read_bytes(), b'v2')
        with self.assertRaises(ValueError):
            restore(self.target, self.name, dest)
        with self.assertRaises(ValueError):
            restore(self.target, '../bad', dest)

    def test_prior_copy_must_match_its_manifest(self):
        (self.backup / self.name).write_bytes(b'wrong')
        counts = self.scan()
        self.assertEqual(counts['mismatch'], 1)
        self.assertEqual(counts['new_objects'], 1)
        (self.folder / self.name).unlink()
        self.scan()
        restore(self.target, self.name, self.base / 'read')
        self.assertEqual((self.base / 'read').read_bytes(), b'v1')

    def test_previous_revision_survives_change(self):
        (self.folder / self.name).write_bytes(b'v2')
        self.scan()
        target = self.base / 'historic'
        restore(self.target, self.name, target, hashlib.sha256(b'v1').hexdigest())
        self.assertEqual(target.read_bytes(), b'v1')

    def test_shared_hardlink_needs_an_independent_object(self):
        path = self.backup / self.name
        path.unlink()
        path.hardlink_to(self.folder / self.name)
        counts = self.scan()
        self.assertEqual(counts['linked_backup'], 1)
        self.assertEqual(counts['new_objects'], 1)
        path.write_bytes(b'v2')
        restore(self.target, self.name, self.base / 'saved')
        self.assertEqual((self.base / 'saved').read_bytes(), b'v1')

    def test_full_verification_does_not_reuse_cached_digest(self):
        self.scan()
        stats = reconcile(self.folder, self.backup, self.manifest, self.target, full=True)
        self.assertEqual(stats['hashed'], 2)
        self.assertNotIn('reused', stats)

    def test_a_picture_on_a_page_is_saved_and_comes_back(self):
        document, page = str(uuid4()), str(uuid4())
        folder = self.folder / document / page
        folder.mkdir(parents=True)
        name = f'{document}/{page}/{uuid4()}.jpg'
        (self.folder / name).write_bytes(b'picture')
        (folder / 'other.jpg').write_bytes(b'not needed')
        self.assertEqual(self.scan()['checked'], 2)
        (self.folder / name).unlink()
        self.assertEqual(self.scan()['checked'], 1)
        restore(self.target, name, self.base / 'back')
        self.assertEqual((self.base / 'back').read_bytes(), b'picture')

    def test_ignore_unrelated_files_and_do_not_store_books_by_default(self):
        for ext in ('.local', '.pdf', '.epub', '.db', '.png'):
            (self.folder / (str(uuid4()) + ext)).write_bytes(b'not needed')
        self.assertEqual(self.scan()['checked'], 1)
        with self.assertRaises(ValueError):
            reconcile(self.folder, self.backup, self.manifest, self.folder / 'bad')
