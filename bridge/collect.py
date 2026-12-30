import io
import json
import os
import re
import tarfile
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable, Collection, Iterable, Iterator

UUID = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
PAGE = rf'(?:{UUID}|\d{{1,5}})'
NAME = re.compile(rf'({UUID})(?:\.(?:metadata|content|pagedata)|/{PAGE}(?:\.rm|-metadata\.json)|\.highlights/{PAGE}\.json)')
PICTURE = re.compile(rf'({UUID})/{PAGE}/{UUID}\.(?:png|jpe?g)')
FOLDER = '/home/root/.local/share/remarkable/xochitl'
LIST = f"cd {FOLDER} && find . -type f ! -name '*.pdf' ! -name '*.epub'"
SEND = f'cd {FOLDER} && tar -cf - -T -'
MOST_BYTES = 64 * 1024 * 1024
AT_ONCE = 2000
DOCUMENTS_AT_ONCE = 50
PICTURES_AT_ONCE = 20
FEW = 3
SURE_SECONDS = 12 * 3600
DAY_MS = 24 * 3600 * 1000


def is_wanted(name: str) -> bool:
    return bool(NAME.fullmatch(name) or PICTURE.fullmatch(name))


class Local:
    def __init__(self, root: Path):
        self.root = root

    def listing(self) -> set[str]:
        return {
            name for path in self.root.rglob('*')
            if is_wanted(name := path.relative_to(self.root).as_posix()) and path.is_file() and not path.is_symlink()}

    def read(self, names: Iterable[str]) -> Iterator[tuple[str, bytes, int]]:
        for name in names:
            path = self.root / name
            yield name, path.read_bytes(), path.stat().st_mtime_ns


class Tablet:
    def __init__(self, run: Callable[[str, bytes], bytes]):
        self.run = run

    def listing(self) -> set[str]:
        said = self.run(LIST, b'').decode('utf-8', 'replace').splitlines()
        return {name for line in said if is_wanted(name := line.strip().removeprefix('./'))}

    def read(self, names: Iterable[str]) -> Iterator[tuple[str, bytes, int]]:
        names = list(names)
        for start in range(0, len(names), AT_ONCE):
            asked = set(names[start:start + AT_ONCE])
            data = self.run(SEND, ''.join(f'{name}\n' for name in sorted(asked)).encode())
            with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as packed:
                for member in packed:
                    if member.isfile() and member.name in asked and member.size <= MOST_BYTES:
                        yield member.name, packed.extractfile(member).read(), int(member.mtime) * 10**9


def modified(data: bytes) -> int | None:
    try:
        said = json.loads(data)
        when = int(said.get('lastModified') or 0) if said['type'] == 'CollectionType' else int(said['lastModified']) if said['type'] == 'DocumentType' else 0
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        return None
    return when if 0 <= when <= time.time() * 1000 + DAY_MS else None


def known(path: Path) -> int | None:
    try:
        return modified(path.read_bytes())
    except FileNotFoundError:
        return None


def put(path: Path, data: bytes, changed: int) -> bool:
    if path.is_file() and path.stat().st_size == len(data) and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix='.arriving-')
    try:
        with os.fdopen(handle, 'wb') as out:
            out.write(data)
        os.utime(name, ns=(changed, changed))
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return True


def is_notebook(path: Path) -> bool:
    try:
        said = json.loads(path.with_suffix('.content').read_bytes())
        return isinstance(said, dict) and said.get('fileType') in ('notebook', '', None)
    except (OSError, ValueError, RecursionError):
        return False


def drop_gone(mirror: Path, there: Collection[str], listed_ns: float = float('inf'), books: Collection[str] | None = None, waiting: dict[str, float] | None = None) -> set[str]:
    live, known_there = {}, False
    for path in mirror.glob('*.metadata'):
        try:
            said = json.loads(path.read_bytes())
            changed = path.stat().st_mtime_ns
        except (OSError, ValueError, RecursionError):
            continue
        if not isinstance(said, dict) or said.get('type') != 'DocumentType':
            continue
        known_there |= path.stem in there
        if not said.get('deleted') and said.get('parent') != 'trash' and (is_notebook(path) or books is not None and path.stem not in books):
            live[path] = said, changed
    gone = {path: held for path, held in live.items() if path.stem not in there and held[1] < listed_ns}
    waiting = {} if waiting is None else waiting
    if not known_there:
        return set()
    if len(gone) > max(FEW, len(live) // 2):
        now, absent = time.time(), {path.stem for path in gone}
        for name in waiting.keys() - absent:
            del waiting[name]
        for name in absent:
            waiting.setdefault(name, now)
        gone = {path: held for path, held in gone.items() if now - waiting[path.stem] > SURE_SECONDS}
    else:
        waiting.clear()
    for path, (said, changed) in gone.items():
        put(path, json.dumps({**said, 'deleted': True}, ensure_ascii=False).encode(), changed)
    return {path.stem for path in gone}


def last(name: str) -> int:
    return 2 if name.endswith('.metadata') else 1 if name.endswith('.content') else 0


def collect(source, mirror: Path, is_first_voice: bool = False, is_tablet: bool = False, unsure: set[str] | None = None, settled: set[str] | None = None, gone: set[str] | None = None, books: Collection[str] | None = None, waiting: dict[str, float] | None = None) -> dict[str, int]:
    is_tablet, unsure, settled = is_tablet or is_first_voice, set() if unsure is None else unsure, set() if settled is None else settled
    mirror.mkdir(parents=True, exist_ok=True, mode=0o700)
    doubted = set(unsure) if is_first_voice else set()
    counts, parts, about, pictures = Counter(documents=0, files=0), defaultdict(set), {}, []
    for name in source.listing():
        if found := NAME.fullmatch(name):
            parts[found[1]].add(name)
        else:
            pictures.append(name)
    for name, data, changed in source.read(sorted(f'{one}.metadata' for one in parts if f'{one}.metadata' in parts[one])):
        document = name.removesuffix('.metadata')
        now, before = modified(data), known(mirror / name)
        if now is None:
            counts['unreadable'] += 1
        elif before is None or now > before or is_first_voice and document in unsure or is_tablet and now == before and any(not (mirror / one).is_file() for one in parts[document]):
            about[name] = data, changed
        elif is_tablet and now == before:
            is_new = put(mirror / name, data, changed)
            counts['files'] += is_new
            if is_new and not is_first_voice:
                unsure.add(document)
    names = sorted(about)
    for start in range(0, len(names), DOCUMENTS_AT_ONCE):
        chosen, arrived = names[start:start + DOCUMENTS_AT_ONCE], defaultdict(dict)
        for name, data, changed in source.read(sorted(one for name in chosen for one in parts[name.removesuffix('.metadata')] if one != name)):
            arrived[NAME.fullmatch(name)[1]][name] = data, changed
        for name in chosen:
            document = name.removesuffix('.metadata')
            if parts[document] - arrived[document].keys() != {name}:
                counts['incomplete'] += 1
                continue
            for one, (data, changed) in sorted({**arrived[document], name: about[name]}.items(), key=lambda pair: (last(pair[0]), pair[0])):
                counts['files'] += put(mirror / one, data, changed)
            counts['documents'] += 1
            if is_tablet and not is_first_voice:
                unsure.add(document)
            elif document in unsure:
                unsure.discard(document)
                if is_first_voice:
                    settled.add(document)
    missing = sorted(
        name for name in pictures
        if (mirror / f'{(document := PICTURE.fullmatch(name)[1])}.metadata').is_file() and (document in doubted or not (mirror / name).is_file()))
    for start in range(0, len(missing), PICTURES_AT_ONCE):
        for name, data, changed in source.read(missing[start:start + PICTURES_AT_ONCE]):
            counts['pictures'] += put(mirror / name, data, changed)
    if is_first_voice and (dropped := drop_gone(mirror, parts.keys(), books=books, waiting=waiting)):
        counts['gone'] = len(dropped)
        if gone is not None:
            gone |= dropped
    return dict(counts)
