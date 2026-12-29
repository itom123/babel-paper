import hashlib
from pathlib import Path
import tempfile
import unittest

from rehearsal.offline import pinned, transform


class Rehearsal(unittest.TestCase):
    def test_pinned_only(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            path = base / 'tool' / 'input.qmd'
            path.parent.mkdir()
            path.write_bytes(b'test')
            source = {'name': path.name, 'sha512': hashlib.sha512(b'test').hexdigest()}
            self.assertEqual(pinned('tool', source, base), 'test')
            path.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                pinned('tool', source, base)

    def test_ports_reject_unknown_structure(self):
        for name in ('duplicate-annotated-pages', 'disable-infinite-scroll', 'disable-selection-autoscroll', 'toc-from-selection'):
            with self.assertRaises(ValueError):
                transform(name, 'unexpected')
        self.assertEqual(transform('ghostbuster', 'unchanged'), 'unchanged')

    def test_study_has_no_persistent_layout_or_network(self):
        text = (Path(__file__).resolve().parents[1] / 'reader/study.qmd').read_text(encoding='utf8')
        self.assertIn('root.document.pageForId(entry.id)', text)
        self.assertIn('entry.book !== activeBook', text)
        self.assertIn('onActiveBookChanged:', text)
        self.assertIn('sceneView.toolPicked', text)
        for action in ('XMLHttpRequest', 'Settings.', 'setSource(', 'writeFile', 'execute(', 'saveDocument', 'Qt.openUrlExternally'):
            self.assertNotIn(action, text)
