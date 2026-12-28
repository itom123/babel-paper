import http.client
import importlib.util
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from library import settings  # noqa: E402
from library.vault import Refused, Vault  # noqa: E402

CHECKOUT = os.environ.get("BABEL_CHECKOUT")
CLOSED_PORT = "http://127.0.0.1:9"


@unittest.skipUnless(CHECKOUT, "BABEL_CHECKOUT does not name a checkout of the Library of Babel")
class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp(prefix="babel-paper-contract-"))
        cls.addClassCleanup(shutil.rmtree, cls.folder, ignore_errors=True)
        cls.data, cls.room = cls.folder / "babel" / "data", cls.folder / "room"
        cls.room.mkdir()
        cls.enterClassContext(patch.object(sys, "dont_write_bytecode", True))
        cls.enterClassContext(patch.object(sys, "path", [*sys.path]))
        cls.enterClassContext(patch.dict(os.environ, {
            "SWARMHOLLER_DATA_ROOT": str(cls.folder), "BABEL_DATA_DIR": str(cls.data), "BABEL_READING_ROOM_ROOT": str(cls.room), "BABEL_LEGACY_ORIGIN": CLOSED_PORT,
        }))
        spec = importlib.util.spec_from_file_location("babel_server_contract", Path(CHECKOUT, "babel", "server.py"))
        cls.babel = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.babel)
        cls.babel.init_db()
        assert cls.babel.DB_PATH.is_relative_to(cls.folder.resolve()) and cls.babel.HOME.is_relative_to(cls.folder.resolve())
        cls.babel.live_usage_snapshot = lambda max_age=0: {"usage": {}, "default": 0}
        cls.writer = sqlite3.connect(cls.babel.DB_PATH, timeout=10)
        cls.addClassCleanup(cls.writer.close)
        cls.server = cls.babel.LibraryServer(("127.0.0.1", 0), cls.babel.Handler)
        threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        cls.addClassCleanup(lambda: cls.babel.library_feed().close())
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        self.tokens = {}
        for name, role in (("reader_one", "admin"), ("reader_two", "member")):
            user = self.change("INSERT INTO users(username,email,display_name,password_hash,role) VALUES(?,?,?,'x',?)", name, f"{name}@example.invalid", name, role)
            self.tokens[name] = self.babel.make_session(self.writer, user)
            self.writer.commit()

    def tearDown(self):
        for table in ("items", "sessions", "product_access", "audit_log", "users"):
            self.change(f"DELETE FROM {table}")

    def change(self, sql, *values):
        with self.writer:
            return self.writer.execute(sql, values).lastrowid

    def ask(self, method, path, body=None, name="reader_one"):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        cookie = f"{self.babel.SESSION_COOKIE}={self.tokens[name]}; {self.babel.CSRF_COOKIE}=made-up"
        data = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
        try:
            connection.request(method, f"/api/v2{path}", data, {"Cookie": cookie, "X-CSRF-Token": "made-up", "X-Library-Account": str(self.account(name))})
            answer = connection.getresponse()
            return answer.status, answer.read()
        finally:
            connection.close()

    def done(self, *asked, **said):
        status, body = self.ask(*asked, **said)
        self.assertLess(status, 300, (asked[:2], status, body[:300]))
        return json.loads(body)

    def account(self, name):
        return self.writer.execute("SELECT id FROM users WHERE username=?", (name,)).fetchone()[0]

    def upload(self, title, name="reader_one", visibility="private", data=None):
        asked = urlencode({"kind": "book", "filename": f"{title}.txt", "title": title, "visibility": visibility})
        return self.done("POST", f"/items/upload?{asked}", data or f"made-up text of {title}".encode(), name=name)["item"]["id"]

    def vault(self, name="reader_one"):
        return Vault(settings.Settings(True, name, "", self.babel.DB_PATH, self.babel.VAULT, self.room, settings.PORT))

    def in_babel(self, name="reader_one"):
        state, me = self.done("GET", "/client-state", name=name)["state"], self.account(name)
        return {
            item["id"]: (item["meta"]["title"], tuple(item["meta"]["authors"]), item["file"]["ext"], item["file"]["size"]) for item in state["items"]
            if item["deletedAt"] is None and "shownAs" not in item and (item["ownerId"] == me or "keptAt" in item)
        }

    def in_koreader(self, name="reader_one"):
        return {book.id: (book.title, book.authors, book.extension, book.size) for book in self.vault(name).books()}

    def assert_the_same(self, *titles):
        for name in self.tokens:
            self.assertEqual(self.in_koreader(name), self.in_babel(name), name)
        self.assertCountEqual([title for title, *_ in self.in_koreader().values()], titles)

    def test_the_catalogue_has_the_vault_that_babel_shows(self):
        own = self.upload("自己的书")
        self.upload("公开的书", visibility="public")
        self.upload("别人的书", "reader_two")
        shared = self.upload("共享的书", "reader_two", "public")
        self.assert_the_same("自己的书", "公开的书")
        self.done("POST", f"/items/{shared}/keep", {})
        self.assert_the_same("自己的书", "公开的书", "共享的书")
        self.done("PATCH", f"/items/{shared}/keep", {"title": "我的书名", "authors": ["林试"]})
        self.assert_the_same("自己的书", "公开的书", "我的书名")
        self.done("PATCH", f"/items/{shared}", {"visibility": "private"}, name="reader_two")
        self.assert_the_same("自己的书", "公开的书", "我的书名")
        self.assertNotIn(shared, self.in_koreader())
        self.done("DELETE", f"/items/{own}")
        self.assert_the_same("公开的书", "我的书名")
        self.done("POST", f"/items/{own}/restore", {})
        self.assert_the_same("自己的书", "公开的书", "我的书名")

    def test_each_file_has_the_same_bytes(self):
        self.upload("自己的书")
        self.done("POST", f"/items/{self.upload('共享的书', 'reader_two', 'public')}/keep", {})
        for item in self.in_koreader():
            self.assertEqual(Path(self.vault().file(item).path).read_bytes(), self.ask("GET", f"/items/{item}/download")[1])
        hidden = self.upload("别人的书", "reader_two")
        self.assertEqual((self.vault().file(hidden), self.ask("GET", f"/items/{hidden}/download")[0]), (None, 200))

    def test_babel_keeps_notes_where_the_catalogue_cannot_read(self):
        own = self.upload("自己的书")
        self.done("PUT", f"/reading/{own}", {"base": 0, "book": {"flagNames": {"1": "NOTE-OF-A-READER"}}, "marks": {"tag": "x", "data": "Tk9URQ=="}})
        self.assertIn("NOTE-OF-A-READER", self.writer.execute("SELECT book FROM reading_shelf").fetchone()[0])
        self.assertNotIn("NOTE-OF-A-READER", repr(self.vault().books()))
        with self.vault()._open() as (connection, _), self.assertRaises(sqlite3.DatabaseError):
            connection.execute("SELECT book FROM reading_shelf")

    def test_access_begins_and_ends_together(self):
        self.upload("自己的书")

        def both():
            try:
                self.vault().check()
                is_open = True
            except Refused:
                is_open = False
            self.assertEqual(self.ask("GET", "/me")[0], 200 if is_open else 401)
            return is_open

        self.assertTrue(both())
        self.change("UPDATE users SET account_scope='shared'")
        self.assertFalse(both())
        for status in ("pending", "granted", "locked"):
            self.change("INSERT OR REPLACE INTO product_access(user_id,product,status) VALUES(?,'library',?)", self.account("reader_one"), status)
            self.assertEqual(both(), status == "granted")
        self.change("UPDATE users SET account_scope='library', status='suspended'")
        self.assertFalse(both())


if __name__ == "__main__":
    unittest.main()
