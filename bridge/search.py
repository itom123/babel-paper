from pathlib import Path

from .books import book_link


def search_notes(handler, conn, index_path, query, *, open_index=None):
    user = handler.require_user(conn)
    if not user or user['status'] != 'active' or type(user['id']) is not int or user['id'] <= 0:
        raise PermissionError('An active Library member is required')
    if not isinstance(query, dict) or set(query) - {'q', 'offset', 'limit'}:
        raise ValueError('Invalid note search')
    text = query.get('q')
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 160 or len(text) > 200:
        raise ValueError('Invalid note search')
    offset = query.get('offset', 0)
    limit = query.get('limit', 20)
    if type(offset) is not int or not 0 <= offset <= 10000 or type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError('Invalid page')
    if open_index is None:
        from notes import NoteIndex
        open_index = NoteIndex
    with open_index(Path(index_path)) as index:
        result = index.search(text.strip(), viewer=str(user['id']), offset=offset, limit=limit)
        from ink.candidates import search
        candidates = search(index, str(user['id']), text, limit, offset)
        return {
            'possibleInk': candidates,
            'total': result.total,
            'hits': [
                {'id': h.note_id, 'revision': h.revision_id, 'kind': h.kind, 'snippet': h.snippet,
                 'marks': list(h.marks), 'owner': h.is_owner,
                 **({'book': book_link(conn, user['id'], h.document_id),
                     'title': h.title, 'page': h.number, 'document': h.document_id, 'pageId': h.page_id}
                    if h.is_owner else {})}
                for h in result.hits
            ]
        }


def send_notes(handler, conn, index_path, query):
    result = search_notes(handler, conn, index_path, query)
    handler.send_json(200, result, {'Cache-Control': 'private, no-store', 'Vary': 'Cookie'})
