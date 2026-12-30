import argparse
from collections import Counter
from contextlib import closing
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from notes.places import apart, local, private


DOCUMENT = r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}'
ALLOWED = re.compile(DOCUMENT + r'(?:\.(?:metadata|content|pagedata|template|epub|pdf|epubindex)|(?:\.highlights)?/(?:' + DOCUMENT + r'|\d{1,5})(?:-metadata\.json|\.json|\.rm))')
PICTURE = re.compile(DOCUMENT + '/(?:' + DOCUMENT + r'|\d{1,5})/' + DOCUMENT + r'\.(?:png|jpe?g)')
SCHEMA = '''
CREATE TABLE IF NOT EXISTS verified(path TEXT PRIMARY KEY, stamp TEXT NOT NULL, digest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS objects(digest TEXT PRIMARY KEY, source TEXT NOT NULL, stamp TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS history(name TEXT NOT NULL, digest TEXT NOT NULL REFERENCES objects(digest), PRIMARY KEY(name,digest));
CREATE TABLE IF NOT EXISTS latest(name TEXT PRIMARY KEY, digest TEXT NOT NULL REFERENCES objects(digest));
'''


def stamp(path):
    info = path.stat()
    return f'{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}'


def digest(path, signature):
    with path.open('rb') as stream:
        value = file_digest(stream, 'sha256').hexdigest()
    if signature != stamp(path):
        raise ValueError('Source changed during verification')
    return value


def plain(path):
    return not path.is_symlink() and not getattr(path, 'is_junction', lambda: False)()


def inventory(root):
    for child in root.iterdir():
        if not plain(child):
            raise ValueError('Linked input')
        if child.is_file() and ALLOWED.fullmatch(child.name):
            yield child.name, child
        elif child.is_dir() and re.fullmatch(DOCUMENT + r'(?:\.highlights)?', child.name):
            for page in child.iterdir():
                name = page.relative_to(root).as_posix()
                if not plain(page):
                    raise ValueError('Linked input')
                if page.is_file() and ALLOWED.fullmatch(name):
                    yield name, page
                elif page.is_dir() and re.fullmatch(DOCUMENT + r'|\d{1,5}', page.name):
                    for picture in page.iterdir():
                        if not plain(picture):
                            raise ValueError('Linked input')
                        if picture.is_file() and PICTURE.fullmatch(name := picture.relative_to(root).as_posix()):
                            yield name, picture


def saved(conn, path, counts, full=False):
    sig = stamp(path)
    row = conn.execute('SELECT digest FROM verified WHERE path=? AND stamp=?', (str(path), sig)).fetchone()
    if row and not full:
        counts['reused'] += 1
        return row[0], sig
    value = digest(path, sig)
    counts['hashed'] += 1
    conn.execute('INSERT OR REPLACE INTO verified VALUES(?,?,?)', (str(path), sig, value))
    return value, sig


def archive(conn, storage, source, value, sig, counts):
    row = conn.execute('SELECT source,stamp FROM objects WHERE digest=?', (value,)).fetchone()
    if row:
        found = Path(row[0])
        if plain(found) and found.is_file() and stamp(found) == row[1] and found.stat().st_nlink == 1 and not found.samefile(source):
            counts['already_safe'] += 1
            return
    target = storage / value
    if not plain(target):
        raise ValueError('Linked output')
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=storage) as stage:
            tmp = Path(stage) / 'part'
            with tmp.open('xb') as out, source.open('rb') as src:
                while chunk := src.read(1024 * 1024):
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            if stamp(source) != sig or digest(tmp, stamp(tmp)) != value:
                raise ValueError('Unstable source or incomplete copy')
            os.link(tmp, target)
        counts['new_objects'] += 1
        counts['new_bytes'] += target.stat().st_size
    else:
        if digest(target, stamp(target)) != value:
            raise ValueError('Recovery object differs')
    conn.execute('INSERT OR REPLACE INTO objects VALUES(?,?,?)', (value, str(target), stamp(target)))


def reconcile(snapshot, backup, manifest, destination, include_books=False, ledger=None, full=False):
    root, old, dest = local(snapshot), local(backup), private(destination)
    apart(root, old)
    apart(root, dest)
    apart(old, dest)
    if not root.is_dir() or not old.is_dir():
        raise ValueError('Missing input')
    previous = json.loads(local(manifest).read_text(encoding='utf-8-sig'))['sha256']
    storage = dest / 'objects'
    database = dest / 'recovery.sqlite3'
    if not plain(storage) or not plain(database):
        raise ValueError('Linked output')
    storage.mkdir(parents=True, exist_ok=True, mode=0o700)
    counts = Counter()
    with closing(sqlite3.connect(database)) as conn:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.executescript(SCHEMA)
        mapped = {}
        expected_files = set()
        for key in previous:
            parts = key.replace(chr(92), '/').split('/', 1)
            if len(parts) == 2 and parts[0] == old.name and ALLOWED.fullmatch(parts[1]):
                if include_books or not parts[1].endswith(('.pdf', '.epub')):
                    expected_files.add(parts[1])
        for position, (name, path) in enumerate(inventory(old), 1):
            if path.suffix in ('.pdf', '.epub') and not include_books:
                continue
            expected_files.discard(name)
            key = str(Path(old.name) / name)
            expected = previous.get(key) or previous.get(key.replace('\\', '/')) or previous.get(key.replace('/', '\\'))
            if not expected:
                counts['not_in_previous_manifest'] += 1
                continue
            value, sig = saved(conn, path, counts, full)
            if value != expected:
                counts['mismatch'] += 1
                continue
            if path.stat().st_nlink > 1:
                counts['linked_backup'] += 1
                continue
            row = conn.execute('SELECT source,stamp FROM objects WHERE digest=?', (value,)).fetchone()
            if not row or not plain(Path(row[0])) or not Path(row[0]).is_file() or stamp(Path(row[0])) != row[1] or full:
                conn.execute('INSERT OR REPLACE INTO objects VALUES(?,?,?)', (value, str(path), sig))
            conn.execute('INSERT OR IGNORE INTO history VALUES(?,?)', (name, value))
            if position % 500 == 0:
                conn.commit()
        if expected_files:
            counts['missing_backup'] = len(expected_files)
        for name, path in inventory(root):
            if path.suffix in ('.pdf', '.epub') and not include_books:
                continue
            sig = stamp(path)
            value = ledger.known(path) if ledger and not full and path.suffix in ('.pdf', '.epub') else None
            if value is None:
                value, sig = saved(conn, path, counts, full)
            elif not re.fullmatch('[a-f0-9]{64}', value):
                raise ValueError('Invalid original digest')
            else:
                counts['from_ledger'] += 1
            archive(conn, storage, path, value, sig, counts)
            if stamp(path) != sig:
                raise ValueError('Source changed')
            conn.execute('INSERT OR IGNORE INTO history VALUES(?,?)', (name, value))
            mapped[name] = value
            counts['checked'] += 1
            if counts['checked'] % 500 == 0:
                conn.commit()
        conn.executemany('INSERT INTO latest VALUES(?,?) ON CONFLICT(name) DO UPDATE SET digest=excluded.digest WHERE digest<>excluded.digest', mapped.items())
        if conn.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('Recovery index invalid')
        conn.commit()
    return dict(counts)


def restore(source, name, output, revision=None):
    if not (ALLOWED.fullmatch(name) or PICTURE.fullmatch(name)):
        raise ValueError('Not a native file')
    dest = private(output)
    with closing(sqlite3.connect((private(source) / 'recovery.sqlite3').as_uri() + '?mode=ro', uri=True)) as conn:
        if revision is None:
            row = conn.execute('SELECT source,digest FROM latest JOIN objects USING(digest) WHERE name=?', (name,)).fetchone()
        else:
            row = conn.execute('SELECT source,digest FROM history JOIN objects USING(digest) WHERE name=? AND digest=?', (name, revision)).fetchone()
    if not row:
        raise ValueError('No saved file')
    path, value = Path(row[0]), row[1]
    if not plain(path) or not plain(Path(output)) or dest.exists():
        raise ValueError('Restore requires a new file')
    with tempfile.TemporaryDirectory(dir=dest.parent) as stage:
        tmp = Path(stage) / 'copy'
        with path.open('rb') as src, tmp.open('xb') as out:
            while chunk := src.read(1024 * 1024):
                out.write(chunk)
        if digest(tmp, stamp(tmp)) != value:
            raise ValueError('Recovery object changed')
        os.link(tmp, dest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for key in ('snapshot', 'backup', 'manifest', 'destination'):
        parser.add_argument('--' + key, required=True, type=Path)
    parser.add_argument('--full', action='store_true')
    parser.add_argument('--include-books', action='store_true')
    result = reconcile(**vars(parser.parse_args()))
    print(json.dumps(result))
    raise SystemExit(int(bool(result.get('mismatch') or result.get('missing_backup') or not result.get('checked'))))
