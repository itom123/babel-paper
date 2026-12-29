import json
import os
from pathlib import Path
import subprocess
import sys
import time
import zlib

from .candidates import LANGUAGES, normal
from .recognise import invoke, packet
from notes.strokes import unpack


QUEUE = '''SELECT i.key, i.digest, i.strokes, min(d.kind='epub') AS layout
    FROM inks i JOIN revisions r ON r.ink=i.key JOIN pages g ON g.revision=r.key
    JOIN documents d ON d.key=g.document
    WHERE i.owner=?1 AND d.owner=?1 AND d.state='present' AND g.number IS NOT NULL
    AND g.newest=r.key AND r.state='read'
    AND NOT EXISTS(SELECT 1 FROM transcripts t WHERE t.ink=i.key)
    AND (SELECT count(*) FROM ink_candidates c WHERE c.ink=i.key AND c.language IN
    (SELECT value FROM json_each(?2)) AND c.status IN ('candidate','checked-empty','held')) < ?3
    GROUP BY i.key ORDER BY i.failures, layout, min(d.kind!='notebook'), i.key LIMIT ?4'''


def read_lines(rows):
    if sys.platform != 'win32':
        raise RuntimeError('Requires Windows Ink')
    shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    inputs = b''.join((json.dumps(r, separators=(',', ':')) + '\n').encode('ascii') for r in rows)
    if len(inputs) > 16000000:
        raise ValueError('Too many coordinates')
    result = subprocess.run([str(shell), '-NoProfile', '-NonInteractive', '-File', str(Path(__file__).with_suffix('.ps1'))],
                            input=inputs, capture_output=True, timeout=150, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError('Windows Ink batch failed')
    replies = [json.loads(line) for line in result.stdout.decode('utf-8-sig').split('\n') if line.strip()]
    if len(rows) != len(replies) or not all(isinstance(reply, dict) for reply in replies):
        raise RuntimeError('Incomplete recognition batch')
    return replies


def process(index, owner, limit=10, languages=None, recognise=read_lines):
    if not index.can_write or not 1 <= limit <= 25:
        raise ValueError('Select a bounded writable batch')
    packs = invoke({'list': True}) if languages is None else languages
    langs = [lang for lang in LANGUAGES if lang in packs]
    if not langs:
        raise RuntimeError('No recognisers')
    db = index.conn
    db.execute('''CREATE TABLE IF NOT EXISTS ink_candidates(
        ink INTEGER NOT NULL REFERENCES inks(key), language TEXT NOT NULL, text TEXT NOT NULL,
        folded TEXT NOT NULL, status TEXT NOT NULL, PRIMARY KEY (ink, language))''')
    group = db.execute(QUEUE, (owner, json.dumps(langs), len(langs), limit)).fetchall()
    requests = []
    pages = []
    cost = 0
    for key, digest, packed, _ in group:
        done = {r[0] for r in db.execute("SELECT language FROM ink_candidates WHERE ink=? AND status IN ('candidate','checked-empty','held')", (key,))}
        wanted = [lang for lang in langs if lang not in done]
        offset = len(requests)
        try:
            ink = unpack(digest, packed)
            size = sum(len(line.points) for line in ink.strokes)
            if cost and cost + size > 70000:
                break
            if size <= 150000:
                rows = ink.rows
                if sorted(id(s) for s in ink.strokes) != sorted(id(s) for line in rows for s in line):
                    raise ValueError('Non-conserving segmentation')
                for line in rows:
                    request = packet((s.points for s in line), wanted[0])
                    requests.append({'languages': wanted, 'strokes': request['strokes']})
                cost += size
        except (ValueError, ArithmeticError, TypeError, IndexError, RecursionError, zlib.error):
            del requests[offset:]
        pages.append((key, wanted, offset, len(requests)))
    apply_batch(index, pages, requests, recognise)
    return len(pages)


PROBE = [[(200, 400), (900, 400)], [(300, 800), (800, 800)], [(100, 1300), (1000, 1300)]]


class EngineDown(RuntimeError):
    pass


def check_engine(recognise, languages):
    try:
        replies = recognise([{'languages': languages, 'strokes': PROBE}])
        is_working = len(replies) == 1 and isinstance(replies[0], dict)
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        is_working = False
    if not is_working:
        raise EngineDown('The engine does not answer')


def apply_batch(index, pages, requests, recognise):
    if not pages:
        return
    first, last = pages[0][2], pages[-1][3]
    try:
        replies = recognise(requests[first:last]) if last > first else []
        if len(replies) != last - first or not all(isinstance(item, dict) for item in replies):
            raise RuntimeError('Unexpected reply count')
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        if len(pages) > 1:
            mid = len(pages) // 2
            apply_batch(index, pages[:mid], requests, recognise)
            apply_batch(index, pages[mid:], requests, recognise)
            return
        check_engine(recognise, pages[0][1])
        replies = [{} for _ in range(last - first)]
    with index.writing() as conn:
        for key, wanted, start, stop in pages:
            failed = False
            for lang in wanted:
                texts = [reply.get(lang) for reply in replies[start - first:stop - first]]
                if not all(isinstance(text, str) for text in texts):
                    failed = True
                    previous = conn.execute('SELECT status FROM ink_candidates WHERE ink=? AND language=?', (key, lang)).fetchone()
                    state = {'retry-1': 'retry-2', 'retry-2': 'held'}.get(previous[0] if previous else '', 'retry-1')
                    said = [text.strip() for text in texts if isinstance(text, str) and text.strip()] if state == 'held' else []
                    text = '\n'.join(said)
                    state = 'candidate' if said else state
                else:
                    text = '\n'.join(row.strip() for row in texts if row.strip())
                    state = 'candidate' if text else 'checked-empty' if texts else 'held'
                conn.execute("""INSERT INTO ink_candidates VALUES(?,?,?,?,?) ON CONFLICT(ink,language)
                    DO UPDATE SET text=excluded.text,folded=excluded.folded,status=excluded.status
                    WHERE ink_candidates.status NOT IN ('candidate','checked-empty','held')""",
                    (key, lang, text, normal(text), state))
            if failed:
                conn.execute('UPDATE inks SET failures=failures+1 WHERE key=?', (key,))


def work(index, owner, seconds=300):
    end = time.monotonic() + seconds
    languages = invoke({'list': True})
    count = 0
    while time.monotonic() < end:
        pages = process(index, owner, languages=languages)
        if not pages:
            break
        count += pages
    return count
