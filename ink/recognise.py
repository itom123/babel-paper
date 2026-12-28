import json
import math
import os
from pathlib import Path
import subprocess
import sys


def packet(strokes, language, scale=10):
    if not isinstance(language, str) or not 0 < scale <= 100:
        raise ValueError('Invalid ink parameters')
    result = []
    remaining = 150000
    for line in strokes:
        points = []
        for x, y in line:
            if remaining <= 0 or not all(math.isfinite(v) and abs(v) < 100000 for v in (x, y)):
                raise ValueError('Invalid ink extent')
            remaining -= 1
            points.append([round(x * scale), round(y * scale)])
        if points:
            result.append(points)
    if not 0 < len(result) <= 5000:
        raise ValueError('Invalid ink stroke count')
    return {'strokes': result, 'language': language}


def invoke(body):
    if sys.platform != 'win32':
        raise RuntimeError('Windows Ink is not available')
    shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    proc = subprocess.run([str(shell), '-NoProfile', '-NonInteractive', '-File', str(Path(__file__).with_suffix('.ps1'))],
                          input=(json.dumps(body) + '\n').encode('ascii'), capture_output=True, timeout=90,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    if proc.returncode == 3:
        raise RuntimeError('Language pack unavailable')
    if proc.returncode:
        raise RuntimeError('Windows Ink did not return a result')
    return json.loads(proc.stdout.decode('utf-8-sig'))


def recognise(strokes, language, scale=10):
    value = invoke(packet(strokes, language, scale))
    if value['language'] != language or not isinstance(value['text'], str) or not value['text'].strip():
        raise RuntimeError('No transcription')
    return value['text']


if __name__ == '__main__':
    print(json.dumps(invoke({'list': True})))
