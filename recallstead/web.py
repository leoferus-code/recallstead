"""The console: a small web server for one person on one computer.

Every request passes the same door, in this order: the Host header, the
cookie, and for everything under /api/ also the Origin, the type and the size.
A plain visit to an address (GET) only gives the page itself, never your data.
What the page can ask for is listed in ACTIONS; nothing else exists.
"""

import hashlib
import hmac
import json
import secrets
import sqlite3
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import web_backup, web_map, web_notes, web_parts, web_review  # noqa: F401  they fill ACTIONS
from .errors import Problem
from .web_core import ACTIONS, Args, Console, for_page  # noqa: F401  web.Console is used by web_cli

PORT = 8377
BODY_LIMIT = 12_000_000
SILENCE = 30   # seconds a browser may take to send its request
HERE = Path(__file__).parent / "web"
SCRIPT = "text/javascript; charset=utf-8"
FILES = {
    "/": ("page.html", "text/html; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8"), "/icon.svg": ("icon.svg", "image/svg+xml"),
    **{f"/{path.name}": (path.name, SCRIPT) for path in HERE.glob("*.js")},
}
OPEN_TO_ALL = ("/style.css", "/icon.svg")  # so that the "use the start link" page looks right
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; form-action 'none'; "
                               "base-uri 'none'; frame-ancestors 'none'; require-trusted-types-for 'script'; trusted-types 'none'",
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin",
}
PLAIN = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">{more}'
    '<title>Recallstead</title><link rel="stylesheet" href="/style.css"></head><body><main><h1>{title}</h1><p>{say}</p></main></body></html>'
)


class Refused(Exception):
    def __init__(self, status, say):
        super().__init__(say)
        self.status = status


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, console, port=PORT):
        self.console = console
        self._links, self._visitors, self._lock = set(), set(), threading.Lock()
        super().__init__(("127.0.0.1", port), Handler)
        self.port = self.server_address[1]
        self.hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        self.cookie = f"recallstead-{self.port}"  # cookies are shared between ports, so the name differs

    # ---- Who may come in -------------------------------------------------

    def new_link(self):
        """A start link. It works once."""
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._links.add(_hash(token))
        return f"http://127.0.0.1:{self.port}/start/{token}"

    def use_link(self, token):
        """Trade the token of a start link for a cookie, or None."""
        with self._lock:
            if _hash(token) not in self._links:
                return None
            self._links.discard(_hash(token))
            visitor = secrets.token_urlsafe(32)
            self._visitors.add(_hash(visitor))
            return visitor

    def waits(self, link):
        """Was this start link not used yet?"""
        with self._lock:
            return _hash(link.rpartition("/")[2]) in self._links

    def forget(self, link):
        with self._lock:
            self._links.discard(_hash(link.rpartition("/")[2]))

    def knows(self, visitor):
        with self._lock:
            return any(hmac.compare_digest(_hash(visitor), known) for known in self._visitors)

    def handle_error(self, request, client_address):
        """A browser that hangs up is not worth a page of text in the terminal."""
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


def _hash(text):
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "Recallstead", ""
    timeout = SILENCE

    def log_message(self, *_):
        """No log: addresses and searches are private."""

    # ---- Answers ---------------------------------------------------------

    def _send(self, status, body, kind="text/html; charset=utf-8", cookie=None):
        self.send_response(status)
        for name, value in {**HEADERS, "Content-Type": kind, "Content-Length": str(len(body))}.items():
            self.send_header(name, value)
        if cookie:
            self.send_header("Set-Cookie", f"{self.server.cookie}={cookie}; Path=/; HttpOnly; SameSite=Strict")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _page(self, status, title, say, more="", cookie=None):
        self._send(status, PLAIN.format(title=title, say=say, more=more).encode(), cookie=cookie)

    def _json(self, status, value):
        self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8", "replace"), "application/json; charset=utf-8")

    def send_error(self, code, message=None, explain=None):
        """Python's own refusals, such as an address that is too long."""
        self.close_connection = True
        self._page(code, "This did not work", "The console cannot answer this request.")

    # ---- The door --------------------------------------------------------

    def _check_host(self):
        # Another site can point its own name at this computer. Then the Host gives it away.
        if self.headers.get_all("Host", []) not in [[host] for host in self.server.hosts]:
            raise Refused(403, "This address is not the console. Use the link from the terminal.")

    def _known(self):
        for part in "; ".join(self.headers.get_all("Cookie", [])).split(";"):
            name, _, value = part.strip().partition("=")
            if name == self.server.cookie and self.server.knows(value):
                return True
        return False

    def _check_api(self):
        if not self._known():
            raise Refused(401, "Open the console with the link from the terminal.")
        if self.headers.get_all("Origin", []) != [f"http://{self.headers['Host']}"] or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            raise Refused(403, "This request did not come from the console page.")
        if self.headers.get_content_type() != "application/json":
            raise Refused(415, "The console only takes JSON.")
        length = self.headers.get_all("Content-Length", [])
        if self.headers.get("Transfer-Encoding") or len(length) != 1 or not (length[0].isascii() and length[0].isdigit()):
            raise Refused(411, "The size of the request is missing.")
        if len(length[0]) > 12 or int(length[0]) > BODY_LIMIT:
            raise Refused(413, f"This is too big. The limit is {BODY_LIMIT // 1_000_000} MB.")
        return int(length[0])

    def do_GET(self):
        try:
            self._check_host()
            if self.path.startswith("/start/"):
                return self._start(self.path.removeprefix("/start/"))
            if self.path not in OPEN_TO_ALL and not self._known():
                raise Refused(401, "Open the console with the link from the terminal. If that link was used already, press Enter there to get a new one.")
            if self.path not in FILES:
                raise Refused(404, "There is no such page. Go back to the console.")
            name, kind = FILES[self.path]
            self._send(200, (HERE / name).read_bytes(), kind)
        except Refused as error:
            self.close_connection = True
            self._page(error.status, "Not here", str(error))

    def _start(self, token):
        visitor = self.server.use_link(token)
        if not visitor and not self._known():
            raise Refused(403, "This link was used already, or it is from another day. Press Enter in the terminal to get a new one.")
        # A page that moves on by itself, not a redirect: a browser would hold back
        # the new cookie if the link was clicked on some other site.
        self._page(200, "One moment", '<a href="/">Open the console</a>', '<meta http-equiv="refresh" content="0;url=/">', visitor)

    def do_POST(self):
        try:
            self._check_host()
            length = self._check_api()
            run = ACTIONS.get(self.path.removeprefix("/api/")) if self.path.startswith("/api/") else None
            if not run:
                raise Refused(404, "The console does not know this request. Reload the page.")
            body = self.rfile.read(length)
            try:
                data = json.loads(body)
                json.dumps(data, ensure_ascii=False).encode()  # half a character cannot be saved
            except (ValueError, RecursionError):
                raise Refused(400, "The request cannot be read. Reload the page.")
            if len(body) != length or not isinstance(data, dict):
                raise Refused(400, "The request cannot be read. Reload the page.")
        except Refused as error:
            self.close_connection = True  # what was sent is not read
            return self._json(error.status, {"ok": False, "say": str(error)})
        self._json(*self._run(run, data))

    def _run(self, run, data):
        console = self.server.console
        try:
            reply = {"ok": True, "data": run(console, Args(data))}
            status = 200
        except Problem as error:
            status, reply = 409, {"ok": False, "say": for_page(error)}
        except sqlite3.Error as error:
            status, reply = 500, {"ok": False, "say": f"A database file could not be used: {error}. Check that the disk is not full or read-only, then try again."}
        except OSError as error:
            status, reply = 500, {"ok": False, "say": f"A file could not be used: {error.strerror or error}. Check that the disk is connected and not full."}
        except Exception:
            traceback.print_exc()
            status, reply = 500, {"ok": False, "say": "Something went wrong inside the console. Your notes are safe. The terminal shows the details."}
        return status, {**reply, **console.news()}
