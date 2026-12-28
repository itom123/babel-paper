import os
import struct
import unittest
from unittest.mock import patch

from ink.pages import HEADER, transcribe


def sample(tool=15):
    data = HEADER + b'5' + b' ' * 10 + struct.pack('<II', 1, 3)
    for y in [25, 75, 125]:
        data += struct.pack('<IIIfII', tool, 0, 0, 1, 0, 55)
        data += b''.join(struct.pack('<ff16x', 10 + 1.8 * j, y - j / 10) for j in range(1, 56))
    return data


class PageTest(unittest.TestCase):
    @patch('ink.recognise.invoke')
    def test_three_strokes(self, invoke):
        invoke.return_value = {'text': '三', 'language': 'ja'}
        self.assertEqual(transcribe(sample(), 'ja'), '三')
        self.assertEqual([len(line) for line in invoke.call_args.args[0]['strokes']], [55] * 3)

    @patch('ink.recognise.invoke')
    def test_incomplete_erased_and_nonwriting_ink_are_not_transcribed(self, invoke):
        for raw in [b'', sample()[:-1], sample(6), sample(8), sample(18), sample(999), sample() + b'x']:
            with self.assertRaises(ValueError):
                transcribe(raw, 'ja')
        invoke.assert_not_called()

    @unittest.skipUnless(os.getenv('PAPER_INK_TEST') == '1', 'Requires installed Windows Ink packs')
    def test_native(self):
        for language in ['zh-Hans', 'ja', 'ko']:
            self.assertEqual(transcribe(sample(), language), '三')
