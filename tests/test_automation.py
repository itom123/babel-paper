import unittest
from unittest.mock import patch

from automation import cases, public_tree, sync


class GuardTests(unittest.TestCase):
    def test_owner_only(self):
        item = dict(state='open', locked=False, user={'id': cases.OWNER_ID}, labels=[], author_association='OWNER', body='### Area\n\nReading\n\n### Expected result\n')
        self.assertTrue(cases.eligible(item))
        self.assertEqual(cases.route(item), 'reading')
        for delta in [{'user': {'id': 1}}, {'state': 'closed'}, {'locked': True}, {'pull_request': {}}, {'performed_via_github_app': {'id': 1}}, {'author_association': 'MEMBER'}, {'labels': [{'name': 'Hold'}]}]:
            self.assertFalse(cases.eligible(item | delta))

    def test_reject_incomplete_and_document_trees(self):
        tree = {'tree': [{'path': 'src/file.py'}], 'truncated': False}
        self.assertTrue(sync.allow_tree(tree))
        self.assertFalse(sync.allow_tree(tree | {'truncated': True}))
        self.assertFalse(sync.allow_tree(tree | {'tree': [{'path': 'Test.EPub'}]}))

    def test_registry(self):
        self.assertGreaterEqual(len(sync.sources()), 22)

    def test_fast_forward_only(self):
        dest = {'fork': True, 'parent': {'full_name': 'a/b'}, 'default_branch': 'main', 'full_name': 'itom123/bp-b'}
        before, after = '0' * 40, '1' * 40
        steps = [dest, {'enabled': False}, {'status': 'ahead', 'behind_by': 0},
                 {'truncated': False, 'tree': [{'path': 'ok.py'}]}, {'object': {'sha': after}}]
        with patch.object(sync, 'api', side_effect=steps) as api, patch.object(sync, 'head', side_effect=[before, after]):
            self.assertEqual(sync.sync_fork('a/b', 'main', 'bp-b', after, True), 'advanced')
            self.assertIn('force=false', api.call_args.args)
        for reason in [[dest, {'enabled': True}], [dest, {'enabled': False}, {'status': 'diverged'}], [dest | {'fork': False}]]:
            with patch.object(sync, 'api', side_effect=reason), patch.object(sync, 'head', return_value=before), self.assertRaises(ValueError):
                sync.sync_fork('a/b', 'main', 'bp-b', after, True)

    def test_public_boundary(self):
        self.assertTrue(public_tree.allowed('notes/local.py', '100644', b'print(1)'))
        for path, mode, content in [('a.rm', '100644', b''), ('a.py', '120000', b'/data'), ('a.py', '100644', b'ghp_' + b'X'*42), ('.env', '100644', b''), ('a.md', '100644', b'\x00')]:
            self.assertFalse(public_tree.allowed(path, mode, content))
