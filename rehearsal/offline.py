import argparse
from hashlib import sha512
import json
from pathlib import Path
import re
import subprocess
import tempfile

from notes.places import apart, private


VERSION = '3.30.0.121'
SELECT = 'AFFECT /qml/device/view/documentview/ItemSelection.qml'
TRIGGER = '    TRAVERSE Item#root > Component#selectionHandlerComponent > SceneSelectionHandler#selectionHandler'
WRITERS = {'duplicate-annotated-pages', 'create-document-from-pages'}


def transform(package, body):
    rows = body.splitlines()
    if package in WRITERS:
        if body.count('~&"7713361681381034&~') != 1 or '~&6503664356&~' not in body:
            raise ValueError('Review the changed writer')
        return body.replace('~&6503664356&~', 'bpSourceRoot').replace('~&"7713361681381034&~', '"notebook"')
    if package in ('disable-infinite-scroll', 'disable-selection-autoscroll'):
        positions = [i for i, line in enumerate(rows) if '1680526189435715738' in line]
        if len(positions) != 1:
            raise ValueError('Review the changed scroll trigger')
        if package == 'disable-infinite-scroll':
            if positions != [147] or '2632216410667939968' not in rows[126] or 'END TRAVERSE' not in rows[143]:
                raise ValueError('Review the moved selection component')
            rows[147] = '            running: root.notePage && Values.finiteCanvas ? false : ((root.selectionHandler?.dragging ?? false) || sceneViewGestures.cursorDragging)'
            moved = rows[127:144]
            del rows[126:145]
            rows.extend([SELECT, TRIGGER])
            for line in moved:
                line = line.replace('~&6504254477&~.~&7713361680718652&~', '(root.document && root.document.isNotepage(root.currentPage))')
                rows.append(line.replace('~&6504254477&~.~&495572996767745525&~?.~&14593461789319363686&~', '(!root.viewport || root.viewport.width <= root.viewport.height)'))
            rows.append('END AFFECT')
        else:
            rows[positions[0]] = '            running: sceneViewGestures.cursorDragging'
    elif package == 'toc-from-selection':
        if len(rows) != 152 or '18399528329672988301' not in rows[53]:
            raise ValueError('Review the changed contents action')
        rows[52:64] = [
            rows[52], 'TRAVERSE ?#itemSelection', 'LOCATE AFTER ALL', 'INSERT {',
            'onBpTocRequested: root.convertSelection(() => itemSelection.bpAddToToc())',
            '}', 'END TRAVERSE', 'END AFFECT', SELECT,
            'TRAVERSE Item#root', 'LOCATE AFTER ALL', 'INSERT {', 'signal bpTocRequested()',
            'function bpAddToToc() {',
            'hwcSelectionTool.addToTocFrom(root.controller.cloneSelectedItems(root.controller.currentLayer, root.defaultScale));',
            'root.endSelection();', '}', '}', 'END TRAVERSE', 'TRAVERSE ?#selectionHandler',
            'LOCATE AFTER ALL', 'INSERT { onAddToToc: root.bpTocRequested() }', 'END TRAVERSE'
        ]
    else:
        return body
    return '\n'.join(rows) + '\n'


def pinned(name, source, folder):
    data = (folder / name / source['name']).read_bytes()
    if sha512(data).hexdigest() != source['sha512']:
        raise ValueError('Wrong patch revision: ' + name)
    return data.decode('utf8')


def run(exe, root, table, output, patches):
    cmd = [exe, 'apply-diffs', '--version', VERSION, '--hashtab', table, root, output, *patches]
    result = subprocess.run(cmd, capture_output=True, timeout=90)
    return result.returncode == 0 and any(output.rglob('*.qml'))


def rehearse(exe, root, table, patches, scratch):
    root, table, patches, scratch = map(private, (root, table, patches, scratch))
    apart(root, scratch)
    if not root.is_dir() or not table.is_file() or not scratch.is_dir():
        raise ValueError('Private inputs are missing')
    catalog = json.loads((Path(__file__).resolve().parents[1] / 'device/catalog.json').read_text(encoding='utf8'))
    results = {}
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        stage = Path(folder)
        together = []
        for name, package in catalog['packages'].items():
            for source in package['sources']:
                if not source['name'].endswith('.qmd'):
                    continue
                text = pinned(name, source, patches)
                trial = transform(name, text)
                patch = stage / source['name']
                patch.write_text(trial, encoding='utf8', newline='\n')
                if not run(exe, root, table, stage / name, [patch]):
                    results[name] = 'blocked'
                    continue
                results[name] = 'port-applies' if trial != text else 'applies'
                if name not in WRITERS | {'disable-selection-autoscroll', 'toc-from-selection', 'bettertoc', 'filter-annotated-pages', 'createpages-paperpro'}:
                    together.append(patch)
        study = Path(__file__).resolve().parents[1] / 'reader' / 'study.qmd'
        results['study'] = run(exe, root, table, stage / 'study', [study])
        results['combined'] = run(exe, root, table, stage / 'group', [study, *together]) if together else False
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for key in ('exe', 'root', 'table', 'patches', 'scratch'):
        parser.add_argument('--' + key, type=Path, required=True)
    print(json.dumps(rehearse(**vars(parser.parse_args())), indent=2))
