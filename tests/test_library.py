import base64
import contextlib
import getpass
import hashlib
import http.client
import io
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import quote, unquote, urljoin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from library import __main__ as command  # noqa: E402
from library import feeds, search, settings  # noqa: E402
from library.server import Gate, Off, Server  # noqa: E402
from library.vault import Refused, Vault  # noqa: E402

CHECKOUT = os.environ.get("BABEL_CHECKOUT")
EXCERPT = """
PRAGMA journal_mode = WAL;
CREATE TABLE users (
  id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE UNIQUE, email TEXT NOT NULL COLLATE NOCASE UNIQUE,
  display_name TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'member', status TEXT NOT NULL DEFAULT 'active',
  account_scope TEXT NOT NULL DEFAULT 'library' CHECK (account_scope IN ('library','shared'))
);
CREATE TABLE product_access (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, product TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('locked','pending','rejected','granted')), PRIMARY KEY(user_id, product)
);
CREATE TABLE items (
  id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT, kind TEXT NOT NULL,
  title TEXT, subtitle TEXT, authors TEXT NOT NULL DEFAULT '[]', language TEXT, year INTEGER, publisher TEXT, isbn TEXT,
  journal_name TEXT, abstract TEXT, keywords TEXT NOT NULL DEFAULT '[]', subjects TEXT NOT NULL DEFAULT '[]', description TEXT,
  extra TEXT NOT NULL DEFAULT '{}', visibility TEXT NOT NULL DEFAULT 'private' CHECK (visibility IN ('private', 'public')),
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT, moderation_note TEXT
);
CREATE TABLE item_files (
  id TEXT PRIMARY KEY, item_id TEXT NOT NULL UNIQUE REFERENCES items(id) ON DELETE CASCADE, storage_key TEXT NOT NULL UNIQUE,
  original_filename TEXT NOT NULL, extension TEXT NOT NULL, mime_type TEXT NOT NULL, size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
  sha256 TEXT NOT NULL CHECK (length(sha256) = 64)
);
CREATE TABLE kept_books (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  details TEXT NOT NULL DEFAULT '{}', kept_at TEXT NOT NULL, PRIMARY KEY (user_id, item_id)
) WITHOUT ROWID;
CREATE TABLE reading_names (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, sha256 TEXT NOT NULL, book_id TEXT NOT NULL, PRIMARY KEY (user_id, sha256)
);
CREATE TABLE reading_shelf (
  user_id INTEGER NOT NULL, sha256 TEXT NOT NULL, form TEXT NOT NULL DEFAULT 'book', book TEXT NOT NULL, marks BLOB,
  updated_at TEXT NOT NULL, PRIMARY KEY (user_id, sha256, form)
);
"""
SCHEMA = Path(CHECKOUT, "babel", "schema.sql").read_text(encoding="utf-8") if CHECKOUT else EXCERPT
ATOM, DC, OPENSEARCH = "{http://www.w3.org/2005/Atom}", "{http://purl.org/dc/terms/}", "{http://a9.com/-/spec/opensearch/1.1/}"
DAY = "2026-01-{:02d}T12:00:00.000Z"
PASSWORD = secrets.token_hex(12)
REAL_COST = dict(settings.COST)
OWNER = "reader_one"
SECRETS = ("NOTE-OF-A-READER", "PLACE-OF-A-READER", "NOTE-OF-A-LIBRARIAN", "HASH-OF-A-PASSWORD", "example.invalid", "DISPLAY-NAME", "PATH-ON-DISK")


def setUpModule():
    quick = patch.dict(settings.COST, n=2)
    quick.start()
    unittest.addModuleCleanup(quick.stop)


class MadeUpLibrary:
    def __init__(self, case: unittest.TestCase):
        self.folder = Path(tempfile.mkdtemp(prefix="babel-paper-library-"))
        case.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.database, self.vault, self.room = self.folder / "user library.sqlite3", self.folder / "vault", self.folder / "room"
        self.vault.mkdir()
        self.room.mkdir()
        self.writer = sqlite3.connect(self.database)
        case.addCleanup(self.writer.close)
        self.writer.executescript(SCHEMA)
        self.owner = self.member(OWNER)

    def change(self, sql: str, *values) -> int:
        with self.writer:
            return self.writer.execute(sql, values).lastrowid

    def put(self, table: str, **values) -> int:
        return self.change(f"INSERT INTO {table}({','.join(values)}) VALUES({','.join('?' * len(values))})", *values.values())

    def member(self, name: str, **said) -> int:
        return self.put("users", username=name, email=f"{name}@example.invalid", display_name=f"DISPLAY-NAME {name}", password_hash="HASH-OF-A-PASSWORD", **said)

    def book(self, title="A Made-up Book", owner=None, data=None, extension="epub", day=1, name=None, room=False, key=None, **said) -> str:
        item, stamp = str(uuid.uuid4()), DAY.format(day)
        data = data or f"made-up bytes of {item}".encode()
        if not key:
            key = f"reading-room/PATH-ON-DISK/{item}.{extension}" if room else f"uploads/{item}/original.{extension}"
            path = self.room / key.removeprefix("reading-room/") if room else self.vault / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        lists = {column: json.dumps(said.pop(column), ensure_ascii=False) for column in ("authors", "keywords", "subjects") if column in said}
        self.put("items", id=item, owner_id=owner or self.owner, kind="book", title=title, created_at=stamp, updated_at=stamp, **lists, **said)
        self.put(
            "item_files", id=str(uuid.uuid4()), item_id=item, storage_key=key, original_filename=name or f"made-up-{item}.{extension}", extension=extension,
            mime_type="application/octet-stream", size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
        )
        return item

    def keep(self, item: str, user=None, day=2, **details) -> None:
        self.put("kept_books", user_id=user or self.owner, item_id=item, details=json.dumps(details, ensure_ascii=False), kept_at=DAY.format(day))

    def settings(self, **changes) -> settings.Settings:
        return settings.Settings(True, OWNER, settings.new_verifier(PASSWORD), self.database, self.vault, self.room, 0)._replace(**changes)

    def shown(self, **changes) -> list[str]:
        return [book.title for book in Vault(self.settings(**changes)).books()]


class Client:
    def __init__(self, case: unittest.TestCase, made_up: MadeUpLibrary, **changes):
        self.settings = made_up.settings(**changes)
        self.server = Server(self.settings)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        case.addCleanup(self.server.server_close)
        case.addCleanup(self.server.shutdown)

    def ask(self, path: str, method="GET", name=OWNER, password=PASSWORD, body=None, **headers):
        if password is not None:
            headers["Authorization"] = "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, path, body, {key.replace("_", "-"): value for key, value in headers.items()})
            answer = connection.getresponse()
            return answer.status, answer.headers, answer.read()
        finally:
            connection.close()

    def feed(self, path: str) -> ET.Element:
        status, _, body = self.ask(path)
        assert status == 200, (path, status, body)
        return ET.fromstring(body)

    def pages(self, path: str) -> list[ET.Element]:
        found = []
        while path:
            found.append(self.feed(path))
            path = links(found[-1]).get("next")
        return found


def links(element: ET.Element) -> dict[str, str]:
    return {link.get("rel"): link.get("href") for link in element.findall(f"{ATOM}link")}


def titles(*pages: ET.Element) -> list[str]:
    return [entry.findtext(f"{ATOM}title") for page in pages for entry in page.findall(f"{ATOM}entry")]


class Search(unittest.TestCase):
    def find(self, text, title="", names=(), others=()):
        return search.rank(search.query(text), title, names, others)

    def test_a_short_chinese_word_is_found_in_the_middle_of_a_title(self):
        for text in ("花园", "园", "虚构", "构的花"):
            self.assertIsNotNone(self.find(text, "论虚构的花园"), text)
        self.assertIsNone(self.find("城市", "论虚构的花园"))

    def test_japanese_and_korean_keep_their_own_letters(self):
        self.assertIsNotNone(self.find("ｶﾞﾗｽ", "ガラスの図書館"))
        self.assertIsNotNone(self.find("ガラス", "ｶﾞﾗｽの図書館"))
        self.assertIsNone(self.find("カラス", "ガラスの図書館"))
        self.assertIsNotNone(self.find("도서", "가상의 도서관"))
        self.assertIsNone(self.find("가사", "가상의 도서관"))

    def test_width_accents_marks_and_punctuation_make_no_difference(self):
        self.assertIsNotNone(self.find("ＡＴＬＡＳ", "An Imagined Atlas"))
        self.assertIsNotNone(self.find("muller", others=["Müller"]))
        self.assertIsNotNone(self.find("一百座城", "一百座·城"))
        self.assertIsNotNone(self.find("《一百座城》", "一百座城"))
        self.assertIsNotNone(self.find("葛城", "葛\U000e0100城の地図"))
        self.assertIsNotNone(self.find("虚构花园", "虚构\u200b花园"))

    def test_each_word_must_be_found_but_not_across_two_details(self):
        self.assertIsNotNone(self.find("林试 花园", "虚构的花园", ["林试"]))
        self.assertIsNone(self.find("林试 城市", "虚构的花园", ["林试"]))
        self.assertIsNone(self.find("园林", "虚构的花园", ["林试"]))

    def test_a_short_latin_word_is_the_start_of_a_word(self):
        self.assertIsNotNone(self.find("art", "Art of Maps"))
        self.assertIsNone(self.find("art", "Heart of Maps"))
        self.assertIsNotNone(self.find("tography", "Cartography"))

    def test_a_number_is_found_with_and_without_hyphens(self):
        for text in ("9780000000019", "978-0-00-000001-9", "978-0000000019"):
            self.assertIsNotNone(self.find(text, "Maps", others=["978-0-00-000001-9"]), text)

    def test_the_best_match_comes_first(self):
        ranks = [
            self.find("花园", "花园"), self.find("花园", "花园之夜"), self.find("花园", "虚构的花园"),
            self.find("花园", "夜", ["花园主人"]), self.find("花园", "夜", others=["花园出版社"]),
        ]
        self.assertEqual(ranks, [0, 1, 2, 3, 4])

    def test_nothing_asked_finds_nothing(self):
        for text in ("", "  ", "·《》"):
            self.assertIsNone(self.find(text, "虚构的花园"), text)


class TheVault(unittest.TestCase):
    def setUp(self):
        self.library = MadeUpLibrary(self)

    def test_it_has_the_own_books_and_the_kept_public_books(self):
        other = self.library.member("reader_two")
        self.library.book("own private")
        self.library.book("own public", visibility="public")
        self.library.book("other private", other)
        self.library.book("other public", other, visibility="public")
        self.library.keep(self.library.book("other kept", other, visibility="public"))
        self.library.keep(self.library.book("other kept, private again", other))
        self.library.keep(self.library.book("kept by the other", self.library.member("reader_three"), visibility="public"), user=other)
        self.library.book("own trash", deleted_at=DAY.format(3))
        self.library.keep(self.library.book("other trash", other, visibility="public", deleted_at=DAY.format(3)))
        self.assertCountEqual(self.library.shown(), ["own private", "own public", "other kept"])

    def test_an_administrator_does_not_see_more(self):
        self.library.change("UPDATE users SET role='admin'")
        hidden = self.library.book("other private", self.library.member("reader_two"))
        self.assertEqual(self.library.shown(), [])
        self.assertIsNone(Vault(self.library.settings()).file(hidden))

    def test_only_a_member_with_access_has_a_catalogue(self):
        self.library.book("own")
        changes = ("status='suspended'", "status='active', account_scope='shared'")
        for change in changes:
            self.library.change(f"UPDATE users SET {change}")
            with self.assertRaises(Refused):
                self.library.shown()
        for status in ("locked", "pending", "rejected"):
            self.library.change("INSERT OR REPLACE INTO product_access(user_id, product, status) VALUES(?, 'library', ?)", self.library.owner, status)
            with self.assertRaises(Refused):
                self.library.shown()
        self.library.change("UPDATE product_access SET status='granted', product='another'")
        with self.assertRaises(Refused):
            self.library.shown()
        self.library.change("UPDATE product_access SET product='library'")
        self.assertEqual(self.library.shown(), ["own"])
        with self.assertRaises(Refused):
            self.library.shown(owner="nobody")

    def test_the_own_words_for_a_kept_book_show_and_those_of_others_do_not(self):
        other = self.library.member("reader_two")
        item = self.library.book("Its Title", other, visibility="public", authors=["Its Author"], publisher="Its Press")
        self.library.keep(item, title="我的书名", authors=["林试"])
        self.library.keep(item, user=other, title="A Title of the Other")
        book, = Vault(self.library.settings()).books()
        self.assertEqual((book.title, book.authors, book.publisher), ("我的书名", ("林试",), "Its Press"))

    def test_one_file_is_one_book(self):
        other, data = self.library.member("reader_two"), b"the same made-up bytes"
        self.library.keep(self.library.book("kept", other, data, visibility="public"))
        self.library.book("own", data=data, day=5)
        self.assertEqual(self.library.shown(), ["own"])

    def test_only_books_that_can_be_opened_are_shown(self):
        for extension in ("docx", "png", "epub"):
            self.library.book(extension, extension=extension)
        self.library.book("in the room", room=True)
        self.assertCountEqual(self.library.shown(), ["epub", "in the room"])
        self.assertEqual(self.library.shown(reading_room=None), ["epub"])

    def test_a_book_without_a_title_has_the_name_of_its_file(self):
        self.library.book(None, name="虚构的花园.epub")
        self.assertEqual(self.library.shown(), ["虚构的花园"])

    def test_the_connection_reads_nothing_else_and_changes_nothing(self):
        self.library.book("own")
        before = "\n".join(self.library.writer.iterdump())
        with Vault(self.library.settings())._open() as (connection, _):
            for sql in (
                "SELECT book, marks FROM reading_shelf", "SELECT COUNT(*) FROM reading_shelf", "SELECT 1 FROM reading_names", "SELECT password_hash FROM users",
                "SELECT email FROM users", "SELECT extra FROM items", "SELECT moderation_note FROM items", "SELECT sql FROM sqlite_master",
                "UPDATE items SET title='x'", "DELETE FROM items", "CREATE TABLE x(y)", "PRAGMA query_only=OFF", "ATTACH ':memory:' AS x",
            ):
                with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                    connection.execute(sql).fetchall()
        self.assertEqual("\n".join(self.library.writer.iterdump()), before)

    def test_it_sees_each_change_while_the_library_is_in_use(self):
        item = self.library.book("before")
        self.assertEqual(self.library.shown(), ["before"])
        self.library.writer.execute("UPDATE items SET title='after' WHERE id=?", (item,))
        self.assertEqual(self.library.shown(), ["before"])
        self.library.writer.commit()
        self.assertEqual(self.library.shown(), ["after"])

    def test_no_file_outside_the_two_folders_is_given(self):
        outside = self.library.folder / "outside.epub"
        outside.write_bytes(b"not for readers")
        keys = ["../outside.epub", "uploads/../../outside.epub", "reading-room/../outside.epub", str(outside), "reading-room/" + str(outside), "uploads", "uploads/missing.epub"]
        vault = Vault(self.library.settings())
        for key in keys:
            self.assertIsNone(vault.file(self.library.book(key=key)), key)
        link = self.library.vault / "uploads" / "link.epub"
        with contextlib.suppress(OSError):
            link.symlink_to(outside)
            self.assertIsNone(vault._path("uploads/link.epub"))

    def test_a_file_with_a_long_path_is_found(self):
        key = "reading-room/" + "/".join("虚构的很长的名字" * 5 for _ in range(6)) + "/book.epub"
        long_path = "\\\\?\\" + str(self.library.room) if os.name == "nt" else str(self.library.room)
        path = os.path.join(long_path, *key.removeprefix("reading-room/").split("/"))
        os.makedirs(os.path.dirname(path))
        Path(path).write_bytes(b"made-up")
        self.addCleanup(shutil.rmtree, long_path, ignore_errors=True)
        self.assertGreater(len(path), 260)
        self.assertEqual(Path(Vault(self.library.settings()).file(self.library.book(key=key)).path).read_bytes(), b"made-up")


class Feeds(unittest.TestCase):
    def setUp(self):
        self.library = MadeUpLibrary(self)

    def check(self, feed: ET.Element) -> None:
        ids = [one.findtext(f"{ATOM}id") for one in (feed, *feed.findall(f"{ATOM}entry"))]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(feed.find(f"{ATOM}author/{ATOM}name").text)
        self.assertLessEqual({"self", "start", "search"}, links(feed).keys())
        for one in (feed, *feed.findall(f"{ATOM}entry")):
            uuid.UUID(one.findtext(f"{ATOM}id"))
            self.assertTrue(one.findtext(f"{ATOM}title"))
            self.assertRegex(one.findtext(f"{ATOM}updated"), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        for entry in feed.findall(f"{ATOM}entry"):
            self.assertTrue(entry.findtext(f"{ATOM}content"))
            self.assertEqual(len(links(entry)), 1)

    def test_each_way_from_the_start_leads_to_all_books(self):
        for number in range(1, 8):
            self.library.book(f"虚构之书 {number}", authors=["林试"], day=number)
        client = Client(self, self.library)
        start = client.feed("/opds")
        self.check(start)
        self.assertEqual(titles(start), ["Recently added", "Titles", "Authors"])
        recent, by_title, authors = (links(entry).popitem()[1] for entry in start.findall(f"{ATOM}entry"))
        self.assertEqual(titles(*client.pages(recent)), [f"虚构之书 {number}" for number in range(7, 0, -1)])
        self.assertEqual(titles(*client.pages(by_title)), [f"虚构之书 {number}" for number in range(1, 8)])
        self.assertEqual(titles(client.feed(authors)), ["林试"])
        for path in (recent, by_title, authors, links(client.feed(authors).find(f"{ATOM}entry"))["subsection"]):
            self.check(client.feed(path))
        self.assertEqual(len(titles(client.feed(links(client.feed(authors).find(f"{ATOM}entry"))["subsection"]))), 7)

    def test_pages_have_each_book_one_time(self):
        for number in range(feeds.PAGE * 2 + 1):
            self.library.book(f"书 {number:03d}", authors=[f"Author {number:03d}"])
        client = Client(self, self.library)
        for path in ("/opds/titles", "/opds/recent", "/opds/authors", f"/opds/search?q={quote('书')}"):
            pages = client.pages(path)
            self.assertEqual([len(titles(page)) for page in pages], [feeds.PAGE, feeds.PAGE, 1], path)
            self.assertEqual(len(set(titles(*pages))), feeds.PAGE * 2 + 1, path)
            self.assertEqual([page.findtext(f"{OPENSEARCH}startIndex") for page in pages], ["1", "51", "101"])
            self.assertEqual({page.findtext(f"{OPENSEARCH}totalResults") for page in pages}, {"101"})
            self.assertEqual(len({page.findtext(f"{ATOM}id") for page in pages}), 1)
            first, middle, last = map(links, pages)
            self.assertNotIn("previous", first)
            self.assertNotIn("next", last)
            self.assertEqual((middle["previous"], middle["first"]), (first["self"], first["self"]))
            self.assertEqual(first["last"], last["self"])
        for page in ("0", "4", "-1", "x", "٣", "1e1"):
            self.assertEqual(client.ask(f"/opds/titles?page={quote(page)}")[0], 404, page)

    def test_an_author_is_one_author_in_each_spelling(self):
        self.library.book("一", authors=["Testa Müller", "林试"])
        self.library.book("二", authors=["testa  muller", "Testa Müller"])
        client = Client(self, self.library)
        authors = client.feed("/opds/authors")
        self.assertEqual([entry.findtext(f"{ATOM}content") for entry in authors.findall(f"{ATOM}entry")], ["2 books", "1 book"])
        self.assertEqual(titles(client.feed("/opds/author?name=" + quote("TESTA MÜLLER"))), ["一", "二"])
        self.assertEqual(client.ask("/opds/author?name=nobody")[0], 404)
        self.assertEqual(client.ask("/opds/author")[0], 404)

    def test_the_search_follows_its_description(self):
        self.library.book("虚构的花园", authors=["林试"], isbn="978-0-00-000001-9")
        self.library.book("花园", authors=["見本太郎"])
        self.library.book("An Atlas & <Maps>", authors=["Testa Müller"], publisher="花园出版社")
        client = Client(self, self.library)
        status, headers, body = client.ask(links(client.feed("/opds"))["search"])
        self.assertEqual((status, headers["Content-Type"]), (200, "application/opensearchdescription+xml"))
        described = ET.fromstring(body)
        self.assertLessEqual(len(described.findtext(f"{OPENSEARCH}ShortName")), 16)
        template = described.find(f"{OPENSEARCH}Url").get("template")
        found = client.feed(template.replace("{searchTerms}", quote("花园")))
        self.check(found)
        self.assertEqual(titles(found), ["花园", "虚构的花园", "An Atlas & <Maps>"])
        self.assertEqual(titles(client.feed(template.replace("{searchTerms}", quote("虚构 林试")))), ["虚构的花园"])
        self.assertEqual(titles(client.feed(template.replace("{searchTerms}", "9780000000019"))), ["虚构的花园"])
        nothing = client.feed(template.replace("{searchTerms}", quote("没有")))
        self.assertEqual((titles(nothing), nothing.findtext(f"{OPENSEARCH}totalResults")), ([], "0"))
        self.assertIn("search", links(nothing))
        self.assertEqual(titles(client.feed("/opds/search")), [])

    def test_a_book_has_its_details_and_one_file(self):
        item = self.library.book(
            "虚构的花园", authors=["林试", "見本太郎"], subtitle="一个例子", language="zh", year=2024, publisher="样本出版社", isbn="978-0-00-000001-9",
            description="Made up\x0b for a <test> & nothing else", extension="pdf", data=b"%PDF made-up",
        )
        entry = Client(self, self.library).feed("/opds/titles").find(f"{ATOM}entry")
        self.assertEqual(entry.findtext(f"{ATOM}id"), f"urn:uuid:{item}")
        self.assertEqual([author.text for author in entry.findall(f"{ATOM}author/{ATOM}name")], ["林试", "見本太郎"])
        self.assertEqual([entry.findtext(DC + name) for name in ("language", "publisher", "issued", "identifier")], ["zh", "样本出版社", "2024", "urn:isbn:978-0-00-000001-9"])
        self.assertEqual(entry.findtext(f"{ATOM}content"), "一个例子\n样本出版社, 2024\nMade up for a <test> & nothing else")
        self.assertEqual(entry.find(f"{ATOM}link").attrib, {"rel": "http://opds-spec.org/acquisition", "href": f"/opds/books/{item}.pdf", "type": "application/pdf", "length": "12"})

    def test_koreader_can_tell_the_type_of_each_file(self):
        known = {
            "epub": "application/epub+zip", "pdf": "application/pdf", "mobi": "application/x-mobipocket-ebook", "azw3": "application/vnd.amazon.mobi8-ebook",
            "fb2": "application/x-fictionbook+xml", "djvu": "image/vnd.djvu", "txt": "text/plain",
        }
        for extension in known:
            self.library.book(extension, extension=extension.upper() if extension == "pdf" else extension)
        client = Client(self, self.library)
        for entry in client.feed("/opds/titles").findall(f"{ATOM}entry"):
            link, extension = entry.find(f"{ATOM}link"), entry.findtext(f"{ATOM}title")
            self.assertEqual((link.get("type"), link.get("href").rpartition(".")[2]), (known[extension], extension))
            self.assertEqual(client.ask(link.get("href"))[1]["Content-Type"], known[extension])

    def test_a_feed_that_did_not_change_is_not_sent_again(self):
        item = self.library.book("before")
        client = Client(self, self.library)
        _, headers, _ = client.ask("/opds/titles")
        status, again, body = client.ask("/opds/titles", If_None_Match=headers["ETag"])
        self.assertEqual((status, again["ETag"], body), (304, headers["ETag"], b""))
        self.library.change("UPDATE items SET title='after' WHERE id=?", item)
        self.assertEqual(client.ask("/opds/titles", If_None_Match=headers["ETag"])[0], 200)


class TheServer(unittest.TestCase):
    def setUp(self):
        self.library = MadeUpLibrary(self)
        self.data = "虚构的内容".encode() * 50_000
        self.item = self.library.book("虚构的花园", authors=["林试"], data=self.data, name="虚构 的花园 100%.epub")
        self.file = f"/opds/books/{self.item}.epub"
        self.routes = ("/opds", "/opds/recent", "/opds/titles", "/opds/authors", f"/opds/author?name={quote('林试')}", f"/opds/search?q={quote('花园')}", "/opds/search.xml", self.file)

    def test_it_does_not_start_unless_it_is_switched_on(self):
        for enabled in (False, None, 1, "true"):
            with self.assertRaises(Off):
                Server(self.library.settings(enabled=enabled))

    def test_it_listens_on_this_computer_only(self):
        client = Client(self, self.library)
        self.assertEqual(client.server.socket.getsockname()[0], "127.0.0.1")
        with self.assertRaises(OSError):
            Server(self.library.settings(port=client.port))

    def test_each_address_asks_for_the_name_and_the_password(self):
        client = Client(self, self.library)
        for path in (*self.routes, "/", "/opds/nothing"):
            status, headers, body = client.ask(path, password=None)
            self.assertEqual((status, headers["WWW-Authenticate"].split()[0]), (401, "Basic"), path)
            self.assertNotIn("花园", body.decode())
            for name, password in ((OWNER, "wrong"), ("reader_two", PASSWORD), (OWNER, ""), ("", ""), (OWNER, client.settings.verifier)):
                self.assertEqual(client.ask(path, name=name, password=password)[0], 401, (path, name))
        for sent in ("", "Basic", "Basic ???", "Basic " + base64.b64encode(b"\xff\xfe:\xff").decode(), "Bearer " + base64.b64encode(f"{OWNER}:{PASSWORD}".encode()).decode(), "Basic " + base64.b64encode(OWNER.encode()).decode()):
            self.assertEqual(client.ask("/opds", password=None, Authorization=sent)[0], 401, sent)
        for path in self.routes:
            self.assertEqual(client.ask(path)[0], 200, path)
        self.assertEqual(client.ask("/opds/", name=OWNER.upper())[0], 200)

    def test_access_that_ends_ends_at_once(self):
        client = Client(self, self.library)
        self.library.change("UPDATE users SET status='suspended'")
        for path in self.routes:
            self.assertEqual(client.ask(path)[0], 403, path)
        self.library.change("UPDATE users SET status='active'")
        self.library.change("UPDATE items SET deleted_at=?", DAY.format(9))
        self.assertEqual(client.ask(self.file)[0], 404)

    def test_the_file_arrives_whole_and_with_its_name(self):
        client = Client(self, self.library)
        status, headers, body = client.ask(self.file)
        self.assertEqual((status, body == self.data, headers["Content-Length"]), (200, True, str(len(self.data))))
        plain, extended = re.fullmatch(r"attachment; filename=\"([^\"]+)\"; filename\*=UTF-8''(\S+)", headers["Content-Disposition"]).groups()
        self.assertEqual((unquote(plain), unquote(extended)), ("虚构 的花园 100%.epub",) * 2)
        for path in (f"/opds/books/{self.item}.pdf", f"/opds/books/{uuid.uuid4()}.epub", f"/opds/books/{self.item}", "/opds/books/..%2F..%2Fx.epub"):
            self.assertEqual(client.ask(path)[0], 404, path)

    def test_a_question_for_the_head_has_no_body(self):
        client = Client(self, self.library)
        for path in self.routes:
            _, full, _ = client.ask(path)
            status, headers, body = client.ask(path, "HEAD")
            self.assertEqual((status, headers["Content-Length"], headers["Content-Type"], body), (200, full["Content-Length"], full["Content-Type"], b""), path)

    def test_it_takes_nothing(self):
        client = Client(self, self.library)
        before = "\n".join(self.library.writer.iterdump())
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            status, headers, _ = client.ask("/opds/titles", method, body=b"a note")
            self.assertEqual((status, headers["Allow"]), (405, "GET, HEAD"), method)
        self.assertEqual("\n".join(self.library.writer.iterdump()), before)

    def test_one_connection_serves_many_questions(self):
        client = Client(self, self.library)
        connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=10)
        self.addCleanup(connection.close)
        sent = {"Authorization": "Basic " + base64.b64encode(f"{OWNER}:{PASSWORD}".encode()).decode()}
        tag = client.ask("/opds")[1]["ETag"]
        for method, path, more, status in (("GET", "/opds", {}, 200), ("HEAD", self.file, {}, 200), ("GET", "/opds", {"If-None-Match": tag}, 304), ("GET", "/x", {}, 404), ("GET", self.file, {}, 200)):
            connection.request(method, path, headers=sent | more)
            answer = connection.getresponse()
            answer.read()
            self.assertEqual(answer.status, status)

    def test_a_library_that_cannot_be_read_is_an_error_without_details(self):
        client = Client(self, self.library, database=self.library.folder / "missing.sqlite3")
        with self.assertLogs("library", "WARNING") as log:
            status, _, body = client.ask("/opds")
        self.assertEqual((status, body), (503, b"The library cannot be read at the moment."))
        self.assertNotIn("missing", "".join(log.output))

    def test_no_answer_has_a_note_or_anything_private(self):
        other = self.library.member("reader_two")
        self.library.book("in the room", room=True, extra='{"x": "PATH-ON-DISK"}', moderation_note="NOTE-OF-A-LIBRARIAN")
        kept = self.library.book("kept", other, visibility="public")
        self.library.keep(kept)
        self.library.keep(kept, user=other, title="NOTE-OF-A-READER", description="NOTE-OF-A-READER")
        for user in (self.library.owner, other):
            sha256 = hashlib.sha256(self.data).hexdigest()
            self.library.put("reading_names", user_id=user, sha256=sha256, book_id=self.item)
            self.library.put("reading_shelf", user_id=user, sha256=sha256, book='{"flagNames": {"1": "PLACE-OF-A-READER"}}', marks=b"NOTE-OF-A-READER", updated_at=DAY.format(1))
        client = Client(self, self.library)
        said = b"".join(client.ask(path)[2] + str(client.ask(path)[1]).encode() for path in self.routes if path != self.file).decode()
        self.assertIn("kept", said)
        for secret in (*SECRETS, hashlib.sha256(self.data).hexdigest(), str(self.library.folder), "reader_two", OWNER):
            self.assertNotIn(secret, said, secret)

    def test_the_log_has_no_password_no_name_and_no_book(self):
        client = Client(self, self.library)
        errors = io.StringIO()
        with self.assertLogs("library", "DEBUG") as log, contextlib.redirect_stderr(errors), contextlib.redirect_stdout(errors):
            for path in (*self.routes, f"/opds/titles?token={PASSWORD}", f"/{PASSWORD}"):
                client.ask(path)
                client.ask(path, password="a-wrong-password")
            for line in (f"GET http://{OWNER}:{PASSWORD}@127.0.0.1/opds HTTP/1.1", f"{PASSWORD} /opds HTTP/1.1", f"GET /{PASSWORD}", f"GET /{PASSWORD} {PASSWORD} HTTP/1.1", f"GET / HTTP/{PASSWORD}"):
                connection = http.client.HTTPConnection("127.0.0.1", client.port, timeout=10)
                connection.connect()
                connection.sock.sendall(f"{line}\r\n\r\n".encode())
                connection.sock.recv(4096)
                connection.close()
        written = "\n".join(record.getMessage() for record in log.records) + errors.getvalue()
        self.assertIn("GET search 200", written)
        sent = base64.b64encode(f"{OWNER}:{PASSWORD}".encode()).decode()
        for secret in (PASSWORD, sent, "a-wrong-password", OWNER, self.item, "花园", quote("花园"), "Traceback"):
            self.assertNotIn(secret, written, secret)


class ThePassword(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(settings.COST, REAL_COST))

    def test_only_a_salted_and_slow_sum_is_kept(self):
        first, second = (settings.new_verifier(PASSWORD) for _ in range(2))
        self.assertNotEqual(first, second)
        self.assertGreaterEqual(settings.COST["n"] * settings.COST["r"] * settings.COST["p"], 2**19)
        for kept in (first, second):
            self.assertNotIn(PASSWORD, kept)
            self.assertNotIn(hashlib.sha256(PASSWORD.encode()).hexdigest(), kept)
            self.assertTrue(settings.is_password(PASSWORD, kept))
            self.assertFalse(settings.is_password(PASSWORD + "x", kept))

    def test_a_password_that_is_weak_or_changes_on_the_way_is_refused(self):
        for password in ("", "elevensigns", "x" * 129, "has a space inside", "percent%41percent", "十二个字的密码也不能在这里用"):
            with self.assertRaises(settings.Wrong, msg=password):
                settings.new_verifier(password)

    def test_a_correct_password_is_calculated_one_time_and_a_wrong_one_each_time(self):
        gate = Gate(MadeUpLibrary(self).settings())
        with patch("library.server.is_password", wraps=settings.is_password) as calculated:
            for password, is_open, times in ((PASSWORD, True, 1), (PASSWORD, True, 1), ("wrong", False, 2), ("wrong", False, 3), (PASSWORD, True, 3)):
                self.assertEqual((gate.opens(OWNER, password), calculated.call_count), (is_open, times))
            self.assertFalse(gate.opens("reader_two", PASSWORD))
        self.assertNotIn(PASSWORD, repr(vars(gate)))


class TheCommands(unittest.TestCase):
    def setUp(self):
        self.library = MadeUpLibrary(self)
        self.library.book("虚构的花园")
        self.config = self.library.folder / "settings" / "library.json"

    def run_command(self, *words, typed=lambda prompt: PASSWORD, is_terminal=True):
        said, code = io.StringIO(), 0
        with (
            patch.object(sys, "argv", ["library", *words, "--config", str(self.config)]), patch.object(sys, "stdin", Mock(isatty=lambda: is_terminal)),
            patch("getpass.getpass", typed), contextlib.redirect_stdout(said), contextlib.redirect_stderr(said),
        ):
            try:
                command.main()
            except SystemExit as stop:
                print(stop.code)
                code = 1
        self.assertNotIn(PASSWORD, said.getvalue())
        return code, said.getvalue()

    def asked(self, *more, owner=OWNER):
        return ("setup", "--owner", owner, "--database", str(self.library.database), "--reading-room", str(self.library.room), *more)

    def test_setup_leaves_the_catalogue_off_and_the_password_nowhere(self):
        code, said = self.run_command(*self.asked())
        self.assertEqual(code, 0, said)
        self.assertIn(": 1\n", said)
        self.assertEqual([path.name for path in self.config.parent.iterdir()], ["library.json"])
        kept = self.config.read_text(encoding="utf-8")
        for secret in (PASSWORD, hashlib.sha256(PASSWORD.encode()).hexdigest()):
            self.assertNotIn(secret, kept)
        made = settings.read(self.config)
        self.assertEqual((made.enabled, made.vault, settings.is_password(PASSWORD, made.verifier)), (False, self.library.vault, True))
        self.assertEqual(self.run_command("serve")[0], 1)
        with self.assertRaises(Off):
            Server(made)

    def test_setup_again_changes_the_password(self):
        other = secrets.token_hex(12)
        self.run_command(*self.asked())
        self.assertEqual(self.run_command(*self.asked("--enable"), typed=lambda prompt: other)[0], 0)
        client = Client(self, self.library, **{**settings.read(self.config)._asdict(), "port": 0})
        self.assertEqual(client.ask("/opds", password=other)[0], 200)
        self.assertEqual(client.ask("/opds")[0], 401)

    def test_a_password_that_is_not_typed_well_or_could_be_seen_changes_nothing(self):
        def echoing(prompt):
            warnings.warn("Password input may be echoed.", getpass.GetPassWarning)
            return PASSWORD

        def stopping(prompt):
            raise KeyboardInterrupt

        twice = iter((PASSWORD, PASSWORD + "x"))
        for typed in (lambda prompt: next(twice), lambda prompt: "short", echoing, stopping):
            self.assertEqual(self.run_command(*self.asked(), typed=typed)[0], 1)
        never = Mock()
        self.assertEqual(self.run_command(*self.asked(), typed=never, is_terminal=False)[0], 1)
        never.assert_not_called()
        done = subprocess.run(
            [sys.executable, "-m", "library", *self.asked(), "--config", str(self.config)], input=f"{PASSWORD}\n" * 2, cwd=ROOT, capture_output=True,
            text=True, encoding="utf-8", timeout=30, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"},
        )
        self.assertEqual(done.returncode, 1)
        self.assertNotIn(PASSWORD, done.stdout + done.stderr)
        self.assertFalse(self.config.parent.exists())

    def test_setup_needs_a_member_and_the_real_folders(self):
        for asked in (self.asked(owner="nobody"), self.asked(owner="Not A Name"), self.asked("--vault", str(self.library.folder / "missing")), self.asked("--port", "80")):
            self.assertEqual(self.run_command(*asked)[0], 1)
        self.assertFalse(self.config.exists())

    def test_settings_that_are_not_known_are_refused(self):
        self.run_command(*self.asked("--enable"))
        said = json.loads(self.config.read_text(encoding="utf-8"))
        settings.checked(said)
        wrong = [{"host": "0.0.0.0"}, {"enabled": "true"}, {"port": 80}, {"port": True}, {"verifier": PASSWORD}, {"password": PASSWORD}, {"owner": None}, {"database": "library.sqlite3"}]
        for change in wrong:
            with self.assertRaises(settings.Wrong, msg=change.keys()) as refused:
                settings.checked({**said, **change})
            self.assertNotIn(PASSWORD, str(refused.exception))
        for name in said:
            with self.assertRaises(settings.Wrong, msg=name):
                settings.checked({key: value for key, value in said.items() if key != name})


if __name__ == "__main__":
    logging.disable(logging.NOTSET)
    unittest.main()
