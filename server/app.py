"""HTTP layer: serve the static page and a small JSON API using only the standard library.

Routes
  GET  /             -> web/index.html
  GET  /app.js       -> web/app.js
  GET  /styles.css   -> web/styles.css
  GET  /api/catalog  -> users, price lists, policy values (no costs)
  POST /api/replay   -> {"viewer": "<user id>", "steps": [...]} replayed on a fresh desk;
                        422 + "clarify" when a step needs the person to answer a question
"""

import json
import os
import socket
from contextlib import suppress
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Timer
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit

from quote_sim.access import PermissionDenied
from quote_sim.demo_data import load_fake_data

from server.scenario import ClarificationNeeded, StepFormatError, replay
from server.serialize import catalog_json, replay_json

WEB_DIRECTORY = Path(__file__).resolve().parents[1] / "web"
MAX_REQUEST_BYTES = 64 * 1024
# How much of an oversized body we read and throw away before answering. Reading it avoids a
# connection reset (see _read_json_body); the cap stops a client from making us read forever.
MAX_DISCARD_BYTES = 2 * MAX_REQUEST_BYTES
# Far more digits than any real length; Python refuses to convert numbers with over 4300 digits.
MAX_LENGTH_DIGITS = 20
REQUEST_TIMEOUT_SECONDS = 10
# After answering, how long to wait for the rest of a request that was not read.
LEFTOVER_TIMEOUT_SECONDS = 1
# The longest one connection may last in total. The largest request is 64 KiB, so this only cuts
# clients slower than about 2 KB per second.
CONNECTION_DEADLINE_SECONDS = 30
DEFAULT_PORT = 8000

# A fixed whitelist instead of mapping URL paths onto the disk, so "/../secret" cannot escape.
STATIC_FILES = MappingProxyType(
    {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/app.js": ("app.js", "text/javascript; charset=utf-8"),
        "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    }
)
CONTENT_SECURITY_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
# Tells browsers to use HTTPS for this site for a year, even if someone types or links "http://".
# Browsers ignore it on plain-HTTP responses, so local use on http://localhost is unaffected.
STRICT_TRANSPORT_SECURITY = "max-age=31536000"


class BadRequest(ValueError):
    """The request itself is malformed; answered with HTTP 400 and a short reason."""


class QuoteSimHandler(BaseHTTPRequestHandler):
    """Every request is independent: nothing is stored between requests."""

    server_version = "quote-sim"
    # The standard library applies this to the socket as soon as a connection opens, so it limits
    # reading the headers as well as the body. It restarts whenever data arrives, so it only stops
    # silent clients; connection_deadline stops clients that keep sending one byte at a time.
    timeout = REQUEST_TIMEOUT_SECONDS
    connection_deadline = CONNECTION_DEADLINE_SECONDS

    def setup(self) -> None:
        super().setup()
        self._deadline_timer = Timer(self.connection_deadline, self._cut_connection)
        self._deadline_timer.daemon = True  # A waiting timer must not delay stopping the server.
        self._deadline_timer.start()

    def handle(self) -> None:
        # A client that disappears, or is cut at the deadline, is normal and not worth a traceback.
        with suppress(ConnectionError):
            super().handle()

    def finish(self) -> None:
        self._discard_leftovers()
        # Without this, every finished request would leave a thread waiting for the deadline.
        self._deadline_timer.cancel()
        super().finish()

    def _cut_connection(self) -> None:
        # Shutting the socket down wakes the thread blocked on reading it, so that thread can end.
        with suppress(OSError):  # The client may have disconnected at the same moment.
            self.connection.shutdown(socket.SHUT_RDWR)

    def _discard_leftovers(self) -> None:
        """Closing while the client is still sending can destroy the answer on its way there.
        So say "nothing more from us" first, then read what is left; most clients just close."""
        with suppress(OSError):  # Also covers a timeout: the client had its chance.
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(LEFTOVER_TIMEOUT_SECONDS)
            discarded = 0
            while discarded < MAX_DISCARD_BYTES and (data := self.connection.recv(MAX_REQUEST_BYTES)):
                discarded += len(data)

    def do_HEAD(self) -> None:
        self.do_GET()  # The same headers; _send leaves the body out.

    def do_GET(self) -> None:
        path = self._requested_path()
        if path is None:
            self._send_json(400, {"error": "the address cannot be read"})
        elif path in STATIC_FILES:
            file_name, content_type = STATIC_FILES[path]
            self._send(200, (WEB_DIRECTORY / file_name).read_bytes(), content_type)
        elif path == "/api/catalog":
            self._send_json(200, catalog_json(load_fake_data()))
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        path = self._requested_path()
        if path is None:
            self._send_json(400, {"error": "the address cannot be read"})
            return
        if path != "/api/replay":
            self._send_json(404, {"error": "not found"})
            return
        try:
            body = self._read_json_body()
            if not isinstance(body, dict):
                raise BadRequest("request body must be a JSON object")
            data = load_fake_data()
            viewer_id = body.get("viewer")
            if not isinstance(viewer_id, str):
                raise BadRequest("viewer must be a user id")
            try:
                viewer = data.users.get(viewer_id)
            except PermissionDenied as error:
                raise BadRequest(str(error)) from error
            result = replay(body.get("steps"), data)
            payload = replay_json(result, viewer)
        except (BadRequest, StepFormatError) as error:
            self._send_json(400, {"error": str(error)})
            return
        except ClarificationNeeded as question:
            # 422: the request was well-formed, but a person must answer before it can run.
            self._send_json(
                422,
                {
                    "error": str(question),
                    "clarify": {"step": question.step_index, "options": question.options()},
                },
            )
            return
        except TimeoutError:
            self._send_json(408, {"error": "request timed out"})
            return
        self._send_json(200, payload)

    def log_message(self, format: str, *args: Any) -> None:
        # Keep test output quiet; a deployment platform still sees the process's stderr on errors.
        if os.environ.get("QUOTE_SIM_ACCESS_LOG") == "1":
            super().log_message(format, *args)

    def _requested_path(self) -> str | None:
        """None means the address is malformed, such as "http://["."""
        try:
            return urlsplit(self.path).path
        except ValueError:
            return None

    def _read_json_body(self) -> object:
        # The body is read BEFORE the other checks. If we answer 400 and close the connection
        # while the client's body is still unread, Windows sends a reset (RST) and the client
        # may get a connection error instead of our answer.
        length_text = self.headers.get("Content-Length", "")
        if not length_text.isascii() or not length_text.isdecimal():
            raise BadRequest("Content-Length is required")
        if len(length_text) > MAX_LENGTH_DIGITS:
            raise BadRequest("request is too large")
        length = int(length_text)
        if length > MAX_REQUEST_BYTES:
            self.rfile.read(min(length, MAX_DISCARD_BYTES))
            raise BadRequest("request is too large")
        raw = self.rfile.read(length)
        content_type = self.headers.get("Content-Type", "").split(";", maxsplit=1)[0]
        if content_type.strip().lower() != "application/json":
            raise BadRequest("Content-Type must be application/json")
        try:
            # parse_float=Decimal means no binary float is ever created from request data.
            body = json.loads(
                raw.decode("utf-8"),
                parse_float=Decimal,
                parse_constant=_reject_constant,
            )
            # JSON can spell half an emoji ("\ud83d"), which cannot be written as UTF-8. Answers
            # repeat parts of the request, so refuse it here instead of failing while answering.
            json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
            return body
        # RecursionError: a small body such as 20,000 nested "[" exhausts the parser's stack.
        # ArithmeticError: Decimal cannot hold a number such as 1e99999999999999999999.
        # Without catching them the thread dies and the client gets no answer at all.
        except (
            UnicodeError,
            json.JSONDecodeError,
            ValueError,
            RecursionError,
            ArithmeticError,
        ) as error:
            raise BadRequest("request body is not valid JSON") from error

    def _send_json(self, status: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        self.send_header("Strict-Transport-Security", STRICT_TRANSPORT_SECURITY)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


def _reject_constant(name: str) -> object:
    raise ValueError(f"{name} is not allowed")


def listen_address() -> tuple[str, int]:
    """A hosting platform sets PORT and connects from outside. Without PORT the server runs on
    someone's own computer, so other devices on the same network cannot open it."""
    port_text = os.environ.get("PORT")
    if port_text is None:
        return "127.0.0.1", DEFAULT_PORT
    try:
        port = int(port_text)
    except ValueError as error:
        raise SystemExit("PORT must be a valid TCP port number") from error
    if not 1 <= port <= 65535:
        raise SystemExit("PORT must be between 1 and 65535")
    return "0.0.0.0", port


def main() -> None:
    host, port = listen_address()
    server = ThreadingHTTPServer((host, port), QuoteSimHandler)
    print(f"quote-sim listening on http://localhost:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping quote-sim.")
    finally:
        server.server_close()
