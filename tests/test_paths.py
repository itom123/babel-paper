from pathlib import Path
import shutil
import tempfile
import unittest
from notes.snapshot import Snapshot


class SnapshotLocations(unittest.TestCase):
    def test_desktop_folder_is_a_valid_tablet_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'remarkable' / 'desktop'
            source.mkdir(parents=True)
            document = '01234567-89ab-cdef-0123-456789abcdef'
            (source / f'{document}.metadata').write_text('{"type":"DocumentType","visibleName":"Made-up","parent":""}')
            (source / f'{document}.content').write_text('{"fileType":"notebook","pages":[]}')
            snapshot = Snapshot(source)
            self.assertEqual(snapshot.names(), [document])
