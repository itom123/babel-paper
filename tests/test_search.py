import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from bridge.search import search_notes


class SearchBoundary(unittest.TestCase):
    def setUp(self):
        self.handler = MagicMock()
        self.conn = object()
        self.open = MagicMock()
        self.search = self.open.return_value.__enter__.return_value.search
        self.handler.require_user.return_value = {'status': 'active', 'id': 7, 'role': 'admin'}

    def request(self, **query):
        return search_notes(self.handler, self.conn, 'test-index', query, open_index=self.open)

    def test_member_only_before_opening_index(self):
        for user in (None, {'status': 'disabled', 'id': 7}, {'status': 'active', 'id': True}):
            self.handler.require_user.return_value = user
            with self.assertRaises(PermissionError):
                self.request(q='字')
        self.open.assert_not_called()

    def test_unapproved_identity(self):
        self.handler.require_user.side_effect = PermissionError
        with self.assertRaises(PermissionError):
            self.request(q='字')
        self.open.assert_not_called()

    def test_no_override_or_unbounded_search(self):
        for q in ({'viewer': '8'}, {'owner': 7}, {'limit': True}, {'limit': 500}, {'q': ' '}, {'offset': -1}):
            with self.assertRaises(ValueError):
                self.request(**({'q': '字'} | q))
        self.open.assert_not_called()

    def test_admin_does_not_gain_source_context(self):
        hit = SimpleNamespace(note_id='n', revision_id='r', kind='ink', is_owner=False, snippet='字', marks=[(0, 1)], title='SECRET', text='SECRET', document_id='SECRET', page_id='SECRET')
        self.search.return_value = SimpleNamespace(total=1, hits=[hit])
        result = self.request(q='字')
        self.handler.require_user.assert_called_once_with(self.conn)
        self.search.assert_called_once_with('字', viewer='7', offset=0, limit=20)
        self.assertNotIn('SECRET', str(result))
        self.assertEqual(result['total'], 1)
