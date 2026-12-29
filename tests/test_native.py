from pathlib import Path
import os
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ink.native import batch
from ink.recognise import packet


def sample():
    request = packet([[(10 + 1.8 * j, y - j / 10) for j in range(1, 56)] for y in (25, 75, 125)], 'ja')
    return {'languages': ['ja', 'ko', 'zh-Hans'], 'strokes': request['strokes']}


class LocalEngine(unittest.TestCase):
    def test_framing(self):
        text = '三'.encode('utf8')
        for content in [b'', struct.pack('<i', 999999999), struct.pack('<i', 3) + text, b'\xff'*12 + b'extra']:
            with patch('ink.native.subprocess.run', return_value=subprocess.CompletedProcess([], 0, content)), self.assertRaises(RuntimeError):
                batch([sample()])
        complete = struct.pack('<i', 3) + text + struct.pack('<ii', -1, 0)
        with patch('ink.native.subprocess.run', return_value=subprocess.CompletedProcess([], 0, complete)):
            self.assertEqual(batch([sample()]), [{'ja': '三', 'zh-Hans': ''}])

    def test_private_ink_stays_out_of_process_arguments(self):
        with patch('ink.native.subprocess.run', return_value=subprocess.CompletedProcess([], 2, b'')) as run:
            with self.assertRaises(RuntimeError):
                batch([sample()])
            self.assertEqual(len(run.call_args.args[0]), 1)
            self.assertTrue(run.call_args.kwargs['input'])

    @unittest.skipUnless(os.environ.get('PAPER_INK_TEST') == '1' and os.name == 'nt', 'Needs native Windows Ink')
    def test_real_compiler_and_three_local_packs(self):
        compiler = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        ink = Path(os.environ['CommonProgramFiles']) / 'Microsoft Shared/Ink/Microsoft.Ink.dll'
        source = Path(__file__).resolve().parents[1] / 'ink/LocalInk.cs'
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / 'LocalInk.exe'
            subprocess.run([str(compiler), '/nologo', '/optimize+', '/platform:x64', f'/reference:{ink}', f'/out:{binary}', str(source)], check=True)
            self.assertEqual(batch([sample(), sample()], binary), [{'ja': '三', 'ko': '三', 'zh-Hans': '三'}] * 2)
