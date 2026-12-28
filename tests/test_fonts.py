import io
import tempfile
from hashlib import sha256
from pathlib import Path
import unittest
from unittest.mock import patch

from reader.fonts import fetch, sources


class FontSources(unittest.TestCase):
    def test_known_families(self):
        spec = sources()
        self.assertEqual(len(set(row['sha256'] for row in spec['files'].values())), 3)

    @patch('reader.fonts.urlopen')
    def test_reject_changed_contents_and_existing_targets(self, request):
        entry = {'path': 'Serif/LICENSE', 'sha256': sha256(b'proof').hexdigest()}
        request.side_effect = [io.BytesIO(x) for x in [b'wrong', b'proof', b'proof']]
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'result'
            with self.assertRaises(ValueError):
                fetch(entry, target, '0' * 40)
            self.assertFalse(target.exists())
            fetch(entry, target, '0' * 40)
            self.assertEqual(target.read_bytes(), b'proof')
            with self.assertRaises(FileExistsError):
                fetch(entry, target, '0' * 40)
