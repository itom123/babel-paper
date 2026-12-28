import json
import subprocess
import unicodedata

from .intake import recognise_page
from .recognise import invoke


LANGUAGES = ('zh-Hans', 'zh-Hant', 'ja', 'ko', 'en', 'de')


def normal(text):
    return unicodedata.normalize('NFKC', text).casefold()


def build(index, owner, limit=5, max_rows=12):
    from notes.strokes import unpack
    if not index.can_write or not 0 < limit <= 50:
        raise ValueError('Select a bounded writable batch')
    packs = invoke({'list': True})
    languages = [lang for lang in LANGUAGES if lang in packs]
    if not languages:
        raise RuntimeError('No suitable recognisers')
    db = index.conn
    db.execute('''CREATE TABLE IF NOT EXISTS ink_candidates(
        ink INTEGER NOT NULL REFERENCES inks(key), language TEXT NOT NULL, text TEXT NOT NULL,
        folded TEXT NOT NULL, status TEXT NOT NULL, PRIMARY KEY (ink, language))''')
    queue = db.execute('''SELECT DISTINCT i.key, i.digest, i.strokes FROM inks i
        JOIN revisions r ON r.ink=i.key JOIN pages g ON g.revision=r.key
        JOIN documents d ON d.key=g.document
        WHERE i.owner=?1 AND d.owner=?1 AND d.state='present' AND g.number IS NOT NULL
        AND g.newest=r.key AND r.state='read'
        AND NOT EXISTS(SELECT 1 FROM transcripts t WHERE t.ink=i.key)
        AND (SELECT count(*) FROM ink_candidates c WHERE c.ink=i.key AND c.language IN
        (SELECT value FROM json_each(?2))) < ?3 ORDER BY i.key LIMIT ?4''',
        (owner, json.dumps(languages), len(languages), limit)).fetchall()
    totals = {'processed': 0, 'candidates': 0, 'held': 0}
    for key, digest, packed in queue:
        ink = unpack(digest, packed)
        limited = len(ink.rows) > max_rows
        for lang in languages:
            if db.execute('SELECT 1 FROM ink_candidates WHERE ink=? AND language=?', (key, lang)).fetchone():
                continue
            text = ''
            status = 'long-page' if limited else 'failed'
            if not limited:
                try:
                    text = recognise_page(ink, lang).text.strip()
                    status = 'candidate'
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                    pass
            totals['candidates' if text else 'held'] += 1
            db.execute('INSERT OR IGNORE INTO ink_candidates VALUES(?,?,?,?,?)', (key, lang, text, normal(text), status))
        totals['processed'] += 1
    return totals


def search(index, viewer, text, limit=20, offset=0):
    if not viewer or not isinstance(viewer, str) or not text.strip() or not 1 <= limit <= 50 or offset < 0:
        raise ValueError('Invalid candidate lookup')
    db = index.conn
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ink_candidates'").fetchone():
        return []
    rows = db.execute('''SELECT d.id,g.id,g.number,group_concat(c.language),r.id FROM ink_candidates c
        JOIN inks i ON i.key=c.ink JOIN revisions r ON r.ink=i.key JOIN pages g ON g.revision=r.key
        JOIN documents d ON d.key=g.document
        WHERE i.owner=?1 AND d.owner=?1 AND d.state='present' AND g.number IS NOT NULL
        AND g.newest=r.key AND r.state='read' AND c.status='candidate' AND instr(c.folded,?2)>0
        AND NOT EXISTS(SELECT 1 FROM transcripts t WHERE t.ink=i.key)
        GROUP BY g.key ORDER BY d.modified_ms DESC,g.key LIMIT ?3 OFFSET ?4''',
        (viewer, normal(text.strip()), limit, offset))
    return [dict(document=doc, pageId=page_id, page=page, languages=langs.split(','), revision=rev, verified=False)
            for doc, page_id, page, langs, rev in rows]
