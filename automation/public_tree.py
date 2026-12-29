import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {'.md', '.py', '.yml', '.yaml', '.toml', '.json', '.css', '.html', '.lua', '.qmd', '.ps1', '.sh', '.txt', '.service', '.timer', '.path'}
SECRET = re.compile(rb'(?i)-----BEGIN (?:OPENSSH |RSA |EC )?PRIVATE KEY|github_pat_[A-Za-z0-9_]{25,}|gh[oprstu]_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9_-]{26,}|\bbt_[A-Za-z0-9_-]{43}|[A-Z]:[\\/](?:Users|Documents[ ])')


def allowed(name, mode, content):
    path = Path(name)
    if mode not in ('100644', '100755') or len(content) > 512000 or b'\0' in content or SECRET.search(content):
        return False
    if name in ('.gitignore', '.gitattributes', 'device/.gitignore', 'ink/LocalInk.cs'):
        return True
    return path.suffix.lower() in ALLOWED and not any(x.startswith('.') and x != '.github' for x in path.parts)


def check():
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT)

    for entry in git('ls-files', '--stage', '-z').split(b'\0'):
        if entry:
            header, name = entry.decode('utf8').split('\t', 1)
            mode, blob, stage = header.split()
            data = git('cat-file', 'blob', blob)
            if stage != '0' or not allowed(name, mode, data):
                raise SystemExit('The index contains an unapproved file or credential pattern')
            data.decode('utf8')


if __name__ == '__main__':
    check()
