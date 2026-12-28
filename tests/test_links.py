import sqlite3
import unittest

from bridge.books import book_link


class BookLinks(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript('''
            CREATE TABLE users(id INTEGER PRIMARY KEY, status TEXT, account_scope TEXT);
            CREATE TABLE product_access(user_id INTEGER, product TEXT, status TEXT);
            CREATE TABLE items(id TEXT, owner_id INTEGER, deleted_at TEXT);
            CREATE TABLE remarkable_documents(id TEXT, item_id TEXT, status TEXT);
            INSERT INTO users VALUES(7, 'active', 'shared'),(9, 'active', 'library');
            INSERT INTO items VALUES('item',7,NULL),('second',9,NULL);
            INSERT INTO remarkable_documents VALUES('a','item','double'),('b','second','taken');
            ALTER TABLE items ADD COLUMN extra TEXT;
        ''')

    def test_no_title_guess_or_ambiguous_legacy_links(self):
        self.db.execute("INSERT INTO remarkable_documents VALUES('old',NULL,'known')")
        self.db.execute("UPDATE items SET extra='broken'")
        self.assertIsNone(book_link(self.db, 9, 'old'))
        meta = '{"source":"remarkable","remarkable_id":"old"}'
        self.db.execute('UPDATE items SET extra=?', (meta,))
        self.assertEqual(book_link(self.db, 9, 'old'), {'itemId': 'second', 'match': 'legacy'})
        self.db.execute("INSERT INTO items VALUES('third',9,NULL,?)", (meta,))
        self.assertIsNone(book_link(self.db, 9, 'old'))

    def test_grant_is_checked_on_each_read(self):
        self.assertIsNone(book_link(self.db, 7, 'a'))
        self.db.execute("INSERT INTO product_access VALUES(7,'library','granted')")
        self.assertEqual(book_link(self.db, 7, 'a'), {'itemId': 'item', 'match': 'equivalent'})
        self.db.execute("UPDATE product_access SET status='revoked'")
        self.assertIsNone(book_link(self.db, 7, 'a'))

    def test_no_cross_owner_unsettled_or_removed_book_links(self):
        self.assertEqual(book_link(self.db, 9, 'b')['match'], 'intake')
        self.assertIsNone(book_link(self.db, 9, 'a'))
        self.db.execute("UPDATE remarkable_documents SET status='waiting'")
        self.assertIsNone(book_link(self.db, 9, 'b'))
        self.db.execute("UPDATE remarkable_documents SET status='taken'")
        self.db.execute("UPDATE items SET deleted_at='removed'")
        self.assertIsNone(book_link(self.db, 9, 'b'))
