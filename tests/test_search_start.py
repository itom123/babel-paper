import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

READER = Path(__file__).resolve().parents[1] / 'reader'


@unittest.skipUnless(os.name == 'posix' and shutil.which('bash'), 'Needs the tools of the tablet')
class Started(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.said = self.home / 'said'
        shutil.copy(READER / 'search-start.sh', self.home / 'search-start.sh')
        self.tool('start', 'systemctl daemon-reload\nsystemctl restart xochitl.service')
        self.tool('real', f'echo "$*" >> "{self.said}"\n[ ! -f "{self.home}/is-down" ]')
        self.tool('later', f'echo later "$*" >> "{self.said}"')

    def tool(self, name, text):
        path = self.home / name
        path.write_text(f'#!/bin/bash\n{text}\n')
        path.chmod(0o755)

    def begin(self, how='boot'):
        self.said.unlink(missing_ok=True)
        subprocess.run(['bash', str(self.home / 'search-start.sh'), how], check=False, timeout=20, capture_output=True, env={
            **os.environ, 'BABEL_PLACE': str(self.home), 'BABEL_START': str(self.home / 'start'), 'BABEL_RUN': str(self.home / 'run'),
            'BABEL_SYSTEMCTL': str(self.home / 'real'), 'BABEL_LATER': str(self.home / 'later')})
        return self.said.read_text().splitlines() if self.said.exists() else []

    def tries(self):
        path = self.home / 'search.tries'
        return path.read_text().strip() if path.exists() else None

    def test_the_interface_starts_anew_without_closing(self):
        said = self.begin()
        self.assertEqual(said[:2], ['daemon-reload', 'kill --kill-whom=main --signal=KILL xochitl.service'])
        self.assertEqual((len(said), self.tries()), (3, '1'))

    def test_three_bad_starts_leave_the_tablet_plain_one_time(self):
        for count in ('1', '2', '3'):
            self.assertTrue(self.begin())
            self.assertEqual(self.tries(), count)
        self.assertEqual((self.begin(), self.tries()), ([], None))
        self.assertTrue(self.begin())

    def test_a_good_start_counts_from_the_beginning(self):
        self.begin()
        (self.home / 'is-down').touch()
        self.begin('well')
        self.assertEqual(self.tries(), '1')
        (self.home / 'is-down').unlink()
        self.begin('well')
        self.assertIsNone(self.tries())

    def test_another_firmware_stays_as_it_is(self):
        self.tool('start', 'exit 1')
        self.assertEqual((self.begin(), self.tries()), ([], None))


if __name__ == '__main__':
    unittest.main()
