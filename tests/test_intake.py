import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from ink.intake import check_paths, read_waiting


class Intake(unittest.TestCase):
    def test_separate_database_and_non_empty_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            src = root / 'input'
            src.mkdir()
            with self.assertRaises(ValueError):
                check_paths(src, root / 'index')
            (src / 'x.metadata').touch()
            (src / 'x.content').touch()
            with self.assertRaises(ValueError):
                check_paths(src, src / 'index')
            self.assertEqual(check_paths(src, root / 'index'), (src, root / 'index'))

    @patch('ink.intake.invoke', return_value=['ja'])
    @patch('ink.intake.recognise_page')
    def test_hold_failed_rows(self, recognise_page, invoke):
        index = MagicMock()
        index.waiting_ink.return_value = [SimpleNamespace(digest='a'), SimpleNamespace(digest='b')]
        recognise_page.side_effect = [RuntimeError('unknown'), 'words']
        self.assertEqual(read_waiting(index, '9', 'ja', 2), {'recognised': 1, 'held': 1})
        index.add_reading.assert_called_once_with('9', 'b', 'words')
        with self.assertRaises(RuntimeError):
            read_waiting(index, '9', 'zh-Hant', 1)
