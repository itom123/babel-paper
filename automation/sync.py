import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
from pathlib import Path


OWNER = 'itom123'
ROOT = Path(__file__).resolve().parents[1]
BLOCKED = {'.epub', '.pdf', '.rmdoc', '.rm', '.djvu', '.cbz', '.cbr', '.mobi', '.azw3', '.fb2', '.chm', '.docx'}


def check_id(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{40}', value):
        raise ValueError('invalid revision')
    return value


def sources():
    rows = json.loads((ROOT / 'sources.json').read_text(encoding='utf8'))
    names = set()
    for row in rows:
        source, branch, fork = row['source'], row['branch'], row['fork']
        if not re.fullmatch(r'[\w-]+/[\w.-]+', source, re.ASCII) or branch not in ('master', 'main'):
            raise ValueError('invalid source')
        if fork is not None and not re.fullmatch(r'bp-[a-z0-9-]+', fork):
            raise ValueError('invalid mirror')
        for key in (source.casefold(), fork or 'local-' + source.casefold()):
            if key in names:
                raise ValueError('duplicate source or mirror')
            names.add(key)
        check_id(row['observed'])
    return rows


def run(*args):
    return subprocess.run(args, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=180, encoding='utf8',
                          env={**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GH_PROMPT_DISABLED': '1'}).stdout.strip()


def api(path, *args):
    return json.loads(run('gh', 'api', 'repos/' + path, *args))


def head(repo, branch):
    return check_id(api(f'{repo}/git/ref/heads/{branch}')['object']['sha'])


def allow_tree(tree):
    return bool(tree.get('tree')) and not tree['truncated'] and not any(
        Path(item['path']).suffix.lower() in BLOCKED for item in tree['tree'])


def sync_fork(source, branch, name, remote, apply):
    dest = f'{OWNER}/{name}'
    info = api(dest)
    if (not info['fork'] or info['parent']['full_name'].lower() != source.lower()
            or info['default_branch'] != branch or info['full_name'].lower() != dest.lower()):
        raise ValueError('unexpected fork relationship')
    if api(dest + '/actions/permissions')['enabled']:
        raise ValueError('disable fork Actions before tracking')
    old = head(dest, branch)
    if remote == old:
        return 'current'
    diff = api(f'{source}/compare/{old}...{remote}')
    if diff['status'] != 'ahead' or diff['behind_by'] != 0:
        raise ValueError('fork divergence')
    if not allow_tree(api(f'{source}/git/trees/{remote}?recursive=1')):
        raise ValueError('review upstream tree')
    if not apply:
        return 'fast-forward available'
    result = api(f'{dest}/git/refs/heads/{branch}', '-X', 'PATCH', '-f', f'sha={remote}', '-F', 'force=false')
    if result['object']['sha'] != remote or head(dest, branch) != remote:
        raise ValueError('postcondition failed')
    return 'advanced'


def sync_local(root, source, branch, remote, apply):
    path = root / source.replace('/', '--')
    if not path.is_dir():
        if not apply:
            return 'local mirror pending'
        path.mkdir(parents=True)
        run('git', 'init', '--bare', '-b', branch, str(path))
    git = ('git', '-C', str(path))
    if path.is_symlink() or run(*git, 'rev-parse', '--is-bare-repository') != 'true':
        raise ValueError('not a bare mirror')
    ref = 'refs/heads/' + branch
    old = run(*git, 'for-each-ref', '--format=%(objectname)', ref)
    if old == remote:
        return 'local current'
    if not apply:
        return 'local update available'
    run(*git, 'fetch', '--no-tags', '--no-recurse-submodules', f'https://github.com/{source}.git', remote)
    if old:
        run(*git, 'merge-base', '--is-ancestor', check_id(old), remote)
    run(*git, 'update-ref', ref, remote, old or '0' * 40)
    if run(*git, 'rev-parse', ref) != remote:
        raise ValueError('local postcondition failed')
    return 'local advanced'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--only')
    parser.add_argument('--state', type=Path, required=True)
    args = parser.parse_args()
    state = args.state.resolve()
    if state == ROOT or ROOT in state.parents:
        parser.error('use a dedicated external private state directory')
    rows = [r for r in sources() if not args.only or r['source'] == args.only]
    if not rows:
        parser.error('unknown source')
    state.mkdir(parents=True, exist_ok=True)

    def worker(row):
        src, branch = row['source'], row['branch']
        result = {'source': src, 'ok': False}
        try:
            current = head(src, branch)
            result.update(head=current, changed=current != row['observed'])
            if row['fork']:
                result['status'] = sync_fork(src, branch, row['fork'], current, args.apply)
            else:
                result['status'] = sync_local(state / 'bare', src, branch, current, args.apply)
            result['ok'] = True
        except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
            result['status'] = str(exc) if type(exc) is ValueError else type(exc).__name__
        print(src, result['status'], flush=True)
        if args.apply:
            name = src.replace('/', '--')
            tmp = state / f'{name}.{os.getpid()}.tmp'
            tmp.write_text(json.dumps(result) + '\n', encoding='utf8')
            tmp.replace(state / f'{name}.json')
        return result['ok']

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        return 0 if all(list(pool.map(worker, rows))) else 1


if __name__ == '__main__':
    sys.exit(main())
