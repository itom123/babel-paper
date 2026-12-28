import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]


def sources():
    spec = json.loads((ROOT / 'font-sources.json').read_text(encoding='utf8'))
    if not re.fullmatch('[a-f0-9]{40}', spec['commit']) or set(spec['files']) != {'license', 'sc', 'tc', 'hk', 'jp', 'kr'}:
        raise ValueError('Invalid font inventory')
    for key, entry in spec['files'].items():
        path = entry['path']
        if key == 'license':
            if path != 'Serif/LICENSE':
                raise ValueError('Missing licence')
        elif not re.fullmatch(r'Serif/OTF/[A-Za-z]+/NotoSerifCJK' + key + r'-Regular\.otf', path):
            raise ValueError('Unexpected font path')
        if not re.fullmatch('[a-f0-9]{64}', entry['sha256']):
            raise ValueError('No digest')
    return spec


def fetch(entry, target, revision):
    address = f"https://raw.githubusercontent.com/notofonts/noto-cjk/{revision}/{entry['path']}"
    with urlopen(address, timeout=90) as response:
        data = response.read(32000001)
    if len(data) > 32000000 or sha256(data).hexdigest() != entry['sha256']:
        raise ValueError('Font or licence digest mismatch')
    with target.open('xb') as stream:
        stream.write(data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('region', nargs='+', choices=['sc', 'tc', 'hk', 'jp', 'kr'])
    args = parser.parse_args()
    folder = args.output.resolve()
    if folder == ROOT or ROOT in folder.parents:
        parser.error('Use a new external folder')
    spec = sources()
    folder.mkdir()
    for key in ['license', *dict.fromkeys(args.region)]:
        entry = spec['files'][key]
        dest = folder / key
        dest.mkdir()
        fetch(entry, dest / Path(entry['path']).name, spec['commit'])
        print(key, 'verified')


if __name__ == '__main__':
    main()
