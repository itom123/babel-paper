import argparse
import json
import re
import subprocess


REPO = 'itom123/babel-paper'
OWNER_ID = 13485518
HOLD = {'hold', 'human', 'upstream', 'in progress', 'needs review', 'blocked'}


def api(path, *args):
    return subprocess.check_output(['gh', 'api', 'repos/' + REPO + path, *args], encoding='utf8')


def eligible(issue):
    return (issue.get('state') == 'open' and not issue.get('locked', True)
            and 'pull_request' not in issue and issue.get('user', {}).get('id') == OWNER_ID
            and issue.get('author_association') == 'OWNER' and not issue.get('performed_via_github_app')
            and not any(label['name'].casefold() in HOLD for label in issue['labels']))


def route(issue):
    match = re.search(r'^### Area\s+(Device|Reading|Library|Notes|Automation)\s*$', issue.get('body') or '', re.M)
    return match.group(1).lower() if match else 'general'


def pending():
    pages = json.loads(api('/issues?state=open&per_page=100&sort=created&direction=asc', '--paginate', '--slurp'))
    return [{'number': i['number'], 'lane': route(i)} for page in pages for i in page if eligible(i)]


def claim(number):
    path = f'/issues/{number}'
    item = json.loads(api(path))
    if not eligible(item):
        raise ValueError('not an eligible case')
    branch = f'case/{number}'
    base = json.loads(api('/git/ref/heads/main'))['object']['sha']
    api('/git/refs', '-X', 'POST', '-f', 'ref=refs/heads/' + branch, '-f', 'sha=' + base)
    api(path + '/labels', '-X', 'POST', '-f', 'labels[]=in progress')
    return {'number': number, 'lane': route(item), 'branch': branch, 'updated': item['updated_at']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--claim', type=int)
    args = parser.parse_args()
    print(json.dumps(claim(args.claim) if args.claim is not None else pending()))
