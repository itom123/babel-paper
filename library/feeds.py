import math
import re
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from operator import itemgetter
from pathlib import PurePath
from typing import Iterable, NamedTuple, Sized
from urllib.parse import quote, urlencode

from library.search import fold, query, rank
from library.vault import EARLIEST, TYPES, Book

HOME = "/opds"
NAME = "Library of Babel"
NAVIGATION = "application/atom+xml;profile=opds-catalog;kind=navigation"
ACQUISITION = "application/atom+xml;profile=opds-catalog;kind=acquisition"
DESCRIPTION = "application/opensearchdescription+xml"
OPENSEARCH = "http://a9.com/-/spec/opensearch/1.1/"
NAMESPACES = {"xmlns": "http://www.w3.org/2005/Atom", "xmlns:dc": "http://purl.org/dc/terms/", "xmlns:opensearch": OPENSEARCH}
SECTION = "subsection"
NEWEST = "http://opds-spec.org/sort/new"
ACQUIRE = "http://opds-spec.org/acquisition"
PAGE = 50
ABOUT_LETTERS = 2000
NOT_IN_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
ISBN = re.compile(r"[\dXx-]{10,17}")


class Missing(Exception):
    pass


class Document(NamedTuple):
    kind: str
    body: bytes


class Page(NamedTuple):
    items: list
    number: int
    last: int
    total: int


class Author(NamedTuple):
    name: str
    books: list[Book]


def _add(parent: ET.Element, tag: str, text: str = "", **said: str) -> ET.Element:
    one = ET.SubElement(parent, tag, {name: NOT_IN_XML.sub("", value) for name, value in said.items()})
    one.text = NOT_IN_XML.sub("", text)
    return one


def _document(kind: str, root: ET.Element) -> Document:
    return Document(kind, ET.tostring(root, encoding="utf-8", xml_declaration=True))


def _address(path: str, **asked: str) -> str:
    return f"{HOME}{path}" + (f"?{urlencode(asked, quote_via=quote)}" if asked else "")


def _name(said: str) -> str:
    try:
        return uuid.UUID(said).urn
    except ValueError:
        return uuid.uuid5(uuid.NAMESPACE_URL, f"babel-paper:{said}").urn


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _changed(books: Iterable[Book]) -> datetime:
    return max((max(book.changed, book.added) for book in books), default=EARLIEST)


def _count(items: Sized, word: str) -> str:
    return f"{len(items)} {word}{'' if len(items) == 1 else 's'}"


def _page(items: list, asked: dict[str, str]) -> Page:
    said, last = asked.get("page", "1"), max(1, math.ceil(len(items) / PAGE))
    if not re.fullmatch(r"[1-9][0-9]{0,5}", said) or int(said) > last:
        raise Missing
    number = int(said)
    return Page(items[(number - 1) * PAGE:number * PAGE], number, last, len(items))


def _feed(kind: str, title: str, path: str, changed: datetime, page: Page | None = None, up: str = "", **asked: str) -> ET.Element:
    def at(number: int) -> str:
        return _address(path, **asked, **({"page": str(number)} if number > 1 else {}))

    number = page.number if page else 1
    links = [("self", at(number), kind), ("start", HOME, NAVIGATION), ("search", _address("/search.xml"), DESCRIPTION)]
    if path:
        links.append(("up", _address(up), NAVIGATION))
    if page and page.last > 1:
        steps = {"first": 1, "previous": number - 1, "next": number + 1, "last": page.last}
        links += [(rel, at(step), kind) for rel, step in steps.items() if 1 <= step <= page.last]
    feed = ET.Element("feed", NAMESPACES)
    _add(feed, "id", _name(at(1)))
    _add(feed, "title", title)
    _add(feed, "updated", _stamp(changed))
    _add(_add(feed, "author"), "name", NAME)
    for rel, href, type_ in links:
        _add(feed, "link", rel=rel, href=href, type=type_)
    if page:
        _add(feed, "opensearch:totalResults", str(page.total))
        _add(feed, "opensearch:itemsPerPage", str(PAGE))
        _add(feed, "opensearch:startIndex", str((number - 1) * PAGE + 1))
    return feed


def _section(feed: ET.Element, title: str, text: str, changed: datetime, href: str, kind: str, rel: str = SECTION) -> None:
    entry = _add(feed, "entry")
    _add(entry, "id", _name(f"entry {href}"))
    _add(entry, "title", title)
    _add(entry, "updated", _stamp(changed))
    _add(entry, "content", text, type="text")
    _add(entry, "link", rel=rel, href=href, type=kind)


def _about(book: Book) -> str:
    source = ", ".join(filter(None, (book.journal or book.publisher, book.year)))
    text = "\n".join(filter(None, (book.subtitle, source, book.about))) or book.extension.upper()
    return text if len(text) <= ABOUT_LETTERS else f"{text[:ABOUT_LETTERS].rstrip()}…"


def _book(feed: ET.Element, book: Book) -> None:
    entry = _add(feed, "entry")
    _add(entry, "id", _name(book.id))
    _add(entry, "title", book.title)
    _add(entry, "updated", _stamp(max(book.changed, book.added)))
    for name in book.authors:
        _add(_add(entry, "author"), "name", name)
    isbn = f"urn:isbn:{book.isbn}" if ISBN.fullmatch(book.isbn) else ""
    for tag, text in (("dc:language", book.language), ("dc:publisher", book.publisher), ("dc:issued", book.year), ("dc:identifier", isbn)):
        if text:
            _add(entry, tag, text)
    _add(entry, "content", _about(book), type="text")
    _add(entry, "link", rel=ACQUIRE, href=_address(f"/books/{book.id}.{book.extension}"), type=TYPES[book.extension], length=str(book.size))


def _books(title: str, path: str, books: list[Book], asked: dict[str, str], up: str = "", **kept: str) -> Document:
    page = _page(books, asked)
    feed = _feed(ACQUISITION, title, path, _changed(books), page, up, **kept)
    for book in page.items:
        _book(feed, book)
    return _document(ACQUISITION, feed)


def _by_title(books: Iterable[Book]) -> list[Book]:
    return sorted(books, key=lambda book: (fold(book.title), book.id))


def _by_author(books: list[Book]) -> dict[str, Author]:
    authors: dict[str, Author] = {}
    for book in books:
        for key, name in {fold(name): name for name in book.authors}.items():
            authors.setdefault(key, Author(name, [])).books.append(book)
    return authors


def root(books: list[Book], asked: dict[str, str]) -> Document:
    changed = _changed(books)
    feed = _feed(NAVIGATION, NAME, "", changed)
    _section(feed, "Recently added", _count(books, "book"), changed, _address("/recent"), ACQUISITION, NEWEST)
    _section(feed, "Titles", _count(books, "book"), changed, _address("/titles"), ACQUISITION)
    _section(feed, "Authors", _count(_by_author(books), "author"), changed, _address("/authors"), NAVIGATION)
    return _document(NAVIGATION, feed)


def recent(books: list[Book], asked: dict[str, str]) -> Document:
    newest = sorted(books, key=lambda book: (book.added, book.id), reverse=True)
    return _books("Recently added", "/recent", newest, asked)


def titles(books: list[Book], asked: dict[str, str]) -> Document:
    return _books("Titles", "/titles", _by_title(books), asked)


def authors(books: list[Book], asked: dict[str, str]) -> Document:
    page = _page([author for _, author in sorted(_by_author(books).items())], asked)
    feed = _feed(NAVIGATION, "Authors", "/authors", _changed(books), page)
    for name, written in page.items:
        _section(feed, name, _count(written, "book"), _changed(written), _address("/author", name=name), ACQUISITION)
    return _document(NAVIGATION, feed)


def author(books: list[Book], asked: dict[str, str]) -> Document:
    found = _by_author(books).get(fold(asked.get("name", "")))
    if not found:
        raise Missing
    return _books(found.name, "/author", _by_title(found.books), asked, "/authors", name=found.name)


def search(books: list[Book], asked: dict[str, str]) -> Document:
    text = asked.get("q", "").strip()
    wanted, found = query(text), []
    for book in _by_title(books):
        others = (book.publisher, book.journal, book.isbn, book.year, *book.topics, PurePath(book.file_name).stem)
        place = rank(wanted, book.title, (book.subtitle, *book.authors), others)
        if place is not None:
            found.append((place, book))
    found.sort(key=itemgetter(0))
    return _books(text or "Search", "/search", [book for _, book in found], asked, q=text)


def description() -> Document:
    root = ET.Element("OpenSearchDescription", {"xmlns": OPENSEARCH})
    _add(root, "ShortName", NAME)
    _add(root, "Description", NAME)
    _add(root, "InputEncoding", "UTF-8")
    _add(root, "OutputEncoding", "UTF-8")
    _add(root, "Url", type=ACQUISITION, template=f"{_address('/search')}?q={{searchTerms}}")
    return _document(DESCRIPTION, root)
