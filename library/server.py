import base64
import contextlib
import hashlib
import hmac
import io
import logging
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import BinaryIO, NamedTuple
from urllib.parse import parse_qsl, quote, urlsplit

from library import feeds
from library.settings import Settings, is_password
from library.vault import TYPES, Refused, Vault

LOG = logging.getLogger("library")
HOST = "127.0.0.1"
IDLE_SECONDS = 30
BLOCK_BYTES = 64 * 1024
PLAIN = "text/plain; charset=utf-8"
CHALLENGE = {"WWW-Authenticate": f'Basic realm="{feeds.NAME}", charset="UTF-8"'}
FEEDS = {
    feeds.HOME: feeds.root,
    f"{feeds.HOME}/recent": feeds.recent,
    f"{feeds.HOME}/titles": feeds.titles,
    f"{feeds.HOME}/authors": feeds.authors,
    f"{feeds.HOME}/author": feeds.author,
    f"{feeds.HOME}/search": feeds.search,
}
SEARCH_XML = f"{feeds.HOME}/search.xml"
FILE = re.compile(rf"{feeds.HOME}/books/([0-9a-fA-F-]{{8,64}})\.([a-z0-9]{{2,5}})")
METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
LEFT = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError)


class Off(Exception):
    pass


class Answer(NamedTuple):
    status: int
    kind: str = PLAIN
    body: bytes = b""
    headers: dict[str, str] = {}
    stream: BinaryIO | None = None


class Gate:
    def __init__(self, settings: Settings):
        self._settings = settings
        self._key = secrets.token_bytes(32)
        self._known = b""
        self._one_at_a_time = threading.Lock()

    def opens(self, name: str, password: str) -> bool:
        mark = hmac.digest(self._key, password.encode("utf-8"), "sha256")
        if not hmac.compare_digest(mark, self._known):
            with self._one_at_a_time:
                if not is_password(password, self._settings.verifier):
                    return False
            self._known = mark
        return hmac.compare_digest(name.casefold().encode("utf-8"), self._settings.owner.encode("utf-8"))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "BabelPaper"
    sys_version = ""
    timeout = IDLE_SECONDS

    def do_GET(self) -> None:
        self._respond(self._answer)

    do_HEAD = do_GET

    def _refuse(self) -> None:
        self.close_connection = True
        with contextlib.suppress(ValueError, *LEFT):
            self.rfile.read(max(0, min(int(self.headers.get("Content-Length", 0)), BLOCK_BYTES)))
        self._respond(lambda: ("-", Answer(405, body=b"This catalogue is read-only.", headers={"Allow": "GET, HEAD"})))

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _refuse

    def _respond(self, find) -> None:
        began = time.monotonic()
        try:
            route, answer = find()
        except Exception as error:
            route, answer = "-", self._problem(error)
        try:
            self._send(answer)
        except LEFT:
            self.close_connection = True
            route = f"{route} (left early)"
        method = self.command if self.command in METHODS else "-"
        LOG.info("%s %s %d %d ms", method, route, answer.status, (time.monotonic() - began) * 1000)

    def _problem(self, error: Exception) -> Answer:
        if isinstance(error, feeds.Missing):
            return Answer(404, body=b"Nothing here.")
        if isinstance(error, Refused):
            return Answer(403, body=b"This account has no access to the library.")
        place = traceback.extract_tb(error.__traceback__)[-1]
        LOG.warning("%s in %s, line %s", type(error).__name__, os.path.basename(place.filename), place.lineno)
        if isinstance(error, (sqlite3.Error, OSError)):
            return Answer(503, body=b"The library cannot be read at the moment.")
        return Answer(500, body=b"Something went wrong.")

    def _answer(self) -> tuple[str, Answer]:
        if not self._is_owner():
            return "-", Answer(401, body=b"Sign in to use this catalogue.", headers=CHALLENGE)
        address = urlsplit(self.path)
        path, vault = address.path.rstrip("/"), self.server.vault
        if path in FEEDS:
            document = FEEDS[path](vault.books(), dict(parse_qsl(address.query)))
        elif path == SEARCH_XML:
            vault.check()
            document = feeds.description()
        elif found := FILE.fullmatch(path):
            return "file", self._file(*found.groups())
        else:
            raise feeds.Missing
        tag = f'"{hashlib.sha256(document.body).hexdigest()[:32]}"'
        headers = {"ETag": tag, "Cache-Control": "private, no-cache"}
        is_known = tag in self.headers.get("If-None-Match", "")
        return path.rpartition("/")[2], Answer(304 if is_known else 200, document.kind, document.body, headers)

    def _file(self, item_id: str, extension: str) -> Answer:
        stored = self.server.vault.file(item_id)
        if not stored or stored.extension != extension:
            raise feeds.Missing
        name = quote(stored.name, safe="")
        disposition = f"attachment; filename=\"{name}\"; filename*=UTF-8''{name}"
        return Answer(200, TYPES[extension], headers={"Content-Disposition": disposition, "Cache-Control": "private, no-store"}, stream=open(stored.path, "rb"))

    def _is_owner(self) -> bool:
        scheme, _, sent = self.headers.get("Authorization", "").partition(" ")
        try:
            name, _, password = base64.b64decode(sent.strip(), validate=True).decode("utf-8").partition(":")
        except ValueError:
            return False
        return scheme.lower() == "basic" and self.server.gate.opens(name, password)

    def _send(self, answer: Answer) -> None:
        with answer.stream or io.BytesIO(answer.body) as stream:
            self._start(answer, os.fstat(stream.fileno()).st_size if answer.stream else len(answer.body))
            if self.command != "HEAD" and answer.status != 304:
                shutil.copyfileobj(stream, self.wfile, BLOCK_BYTES)

    def _start(self, answer: Answer, size: int) -> None:
        self.send_response(answer.status)
        if answer.status != 304:
            self.send_header("Content-Type", answer.kind)
            self.send_header("Content-Length", str(size))
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in answer.headers.items():
            self.send_header(name, value)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()

    def send_error(self, code, message=None, explain=None) -> None:
        self.close_connection = True
        self._respond(lambda: ("-", Answer(int(code), body=b"This request is not correct.")))

    def log_message(self, *_) -> None:
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, settings: Settings):
        if settings.enabled is not True:
            raise Off
        self.gate, self.vault = Gate(settings), Vault(settings)
        super().__init__((HOST, settings.port), Handler)

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address) -> None:
        LOG.warning("%s in a connection", type(sys.exception()).__name__)
