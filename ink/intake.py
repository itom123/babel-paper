import argparse
import json
import logging
import os
from pathlib import Path
import subprocess

from .recognise import invoke, recognise


def recognise_page(ink, language):
    from notes import Reading
    rows = ink.rows
    if sorted(id(s) for s in ink.strokes) != sorted(id(s) for line in rows for s in line):
        raise ValueError('Row segmentation changed the strokes')
    text = '\n'.join(recognise((s.points for s in line), language) for line in rows if line)
    if not text.strip():
        raise ValueError('No readable strokes')
    return Reading(text, 'windows-ink', '1', language)


def read_waiting(index, owner, language, limit):
    if language not in invoke({'list': True}):
        raise RuntimeError('Install the chosen language pack')
    read = 0
    held = 0
    for page in list(index.waiting_ink(owner=owner, document=None, limit=limit)):
        try:
            reading = recognise_page(page, language)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            index.ink_failed(owner, page.digest)
            held += 1
            continue
        index.add_reading(owner, page.digest, reading)
        read += 1
    return {'recognised': read, 'held': held}


def check_paths(snapshot, database):
    root = Path(__file__).resolve().parents[1]
    if not snapshot.is_absolute() or not database.is_absolute():
        raise ValueError('Use absolute paths')
    snapshot = snapshot.resolve(strict=True)
    database = database.resolve()
    if not snapshot.is_dir() or not database.parent.is_dir() or database.is_dir():
        raise ValueError('Select an existing private folder')
    if root in database.parents or snapshot in database.parents or database == snapshot:
        raise ValueError('Keep index and sources separate')
    if not any(snapshot.glob('*.metadata')) or not any(snapshot.glob('*.content')):
        raise ValueError('No usable snapshot')
    return snapshot, database


def main():
    from notes import NoteIndex, scan
    parser = argparse.ArgumentParser()
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--owner', type=int, required=True)
    parser.add_argument('--language')
    parser.add_argument('--limit', type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.limit <= 50 or args.owner < 1:
        parser.error('Invalid batch or principal')
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    folder, database = check_paths(args.snapshot, args.database)
    owner = str(args.owner)
    with NoteIndex(database, write=True) as index:
        report = scan(index, folder, owner, part=True)
        stats = {key: getattr(report, key) for key in ('documents', 'pages', 'read', 'unchanged', 'older')}
        stats['problems'] = len(report.problems)
        if args.language:
            stats.update(read_waiting(index, owner, args.language, args.limit))
    print(json.dumps(stats))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        raise SystemExit('Local intake stopped: ' + type(exc).__name__) from None
