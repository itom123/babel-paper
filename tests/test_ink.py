import unittest
from unittest.mock import patch

from ink.recognise import packet, recognise


class InkTest(unittest.TestCase):
    def test_scale_preserves_pen_lifts_and_signed_coordinates(self):
        value = packet([[(-2.6, 7)], [], [(5, 15), (3, 8)]], 'ko')
        self.assertEqual(value['strokes'], [[[-26, 70]], [[50, 150], [30, 80]]])

    def test_bounds(self):
        for invalid in [[], [[]], [[(0, float('nan'))]], [[(0, 999999)]], [[(0, 0)]] * 5001]:
            with self.assertRaises(ValueError):
                packet(invalid, 'ja')

    @patch('ink.recognise.invoke')
    def test_no_language_substitution_or_blank_result(self, invoke):
        for reply in [{'text': ' ', 'language': 'ja'}, {'text': '三', 'language': 'zh-Hans'}]:
            invoke.return_value = reply
            with self.assertRaises(RuntimeError):
                recognise([[(1, 2)]], 'ja')
        invoke.return_value = {'text': '三', 'language': 'ja'}
        self.assertEqual(recognise([[(1, 2)]], 'ja'), '三')
