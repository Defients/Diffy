"""The local event interface — loopback-only, token-authorized, finite.

An opt-in HTTP endpoint so streaming tools (a chat bot, an OBS script,
a stream-deck plugin) can ask the creature to react to audience
moments. The shape mirrors the games feeds inverted: instead of
polling loopback outward, we listen loopback inward — same daemon
thread, same bounded queue out, same drain-on-main-loop discipline.
The frame thread never blocks on sockets; the socket thread never
touches the sim.

Hard rules, structural not conventional:

  * BIND_HOST is a module constant — 127.0.0.1, never configurable.
    There is no code path that binds anything else.
  * every request is authorized before it is read
  * every body is size-capped before it is parsed
  * every parsed object is validated against the finite schema
  * every validated event is rate-limited
  * any failure at any layer is a closed rejection — 4xx, no detail
    beyond a status word, never an exception into the app
  * each accepted packet contains a finite gesture only. The public
    stage interprets it without contacting the private companion.

What this interface never does: serve state, accept text, write
memory, touch config, name the user, or answer anything but a status
code. There is exactly one route.
"""

from __future__ import annotations

import hmac
import json
import logging
import queue
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .schema import MAX_BODY_BYTES, VOTES, RateLimiter, validate_event

log = logging.getLogger("diffy.events")

BIND_HOST = "127.0.0.1"   # structural: never configurable, never remote
MAX_QUEUE = 64


def generate_token() -> str:
    """Fresh bearer credential for one period of viewer access."""
    import secrets
    return secrets.token_hex(16)


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field")
    return result


class _Handler(BaseHTTPRequestHandler):
    # quiet — access logging is noise for a local endpoint
    def log_message(self, fmt, *args):
        pass

    def setup(self):
        # a client that stalls mid-request must never hold the feed:
        # five seconds to say everything it has to say
        super().setup()
        try:
            self.connection.settimeout(5.0)
        except Exception:
            pass

    server_version = "DiffyEvents/1"
    protocol_version = "HTTP/1.1"

    # -- the one route ------------------------------------------------
    def do_POST(self):
        iface = self.server.event_interface  # type: ignore[attr-defined]
        if self.path != "/event":
            self._reject_post(404, "no-route")
            return
        # authorization first — before the body is even read
        token = self.headers.get("X-Diffy-Token", "")
        if (len(self.headers.get_all("X-Diffy-Token", [])) != 1 or not iface.token or
                not hmac.compare_digest(token.encode("utf-8", "replace"), iface.token.encode("utf-8"))):
            self._reject_post(401, "unauthorized")
            return
        if "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1:
            self._reject_post(400, "bad-length")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._reject_post(400, "bad-length")
            return
        if length <= 0 or length > MAX_BODY_BYTES:
            self._reject_post(413, "too-big")
            return
        try:
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError("Incomplete body")
            obj = json.loads(body.decode("utf-8", "strict"), object_pairs_hook=_unique_fields)
        except Exception:
            self._answer(400, "bad-json")
            return
        validated = validate_event(obj, stage=iface._stage)
        if validated is None:
            self._answer(400, "bad-event")
            return
        self._answer(*iface._enqueue(validated))

    def _reject_post(self, code, word):
        # Closing with a packet still in flight can reset the connection on
        # Windows before the sender sees the rejection. Finish the response
        # first, then discard at most one socket buffer without parsing it.
        self._answer(code, word)
        try:
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(0.1)
            self.connection.recv(8192)
        except OSError:
            pass

    def send_error(self, code, message=None, explain=None):
        # Never echo a method or malformed request line.
        self._answer(code, "rejected")

    def do_GET(self):
        self._answer(404, "no-route")

    def do_PUT(self):
        self._answer(404, "no-route")

    def do_DELETE(self):
        self._answer(404, "no-route")

    def _answer(self, code: int, word: str):
        try:
            self.close_connection = True
            payload = json.dumps({"status": word}).encode("ascii")
            self.send_response(code)
            self.send_header("Connection", "close")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except Exception:
            pass


class _QuietServer(ThreadingHTTPServer):
    """Clients connect and drop as a matter of course — a bot restarting,
    a script ending. On Windows that surfaces as a noisy aborted-
    connection traceback that means nothing. Real faults still log."""
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, *args):
        self.slots = threading.BoundedSemaphore(8)
        super().__init__(*args)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        import sys
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError,
                            BrokenPipeError, TimeoutError, OSError)):
            return
        log.warning("event interface handler error: %s", exc)


class EventInterface:
    """Lifecycle owner: socket thread in, bounded queue out, drain on
    the main loop. Constructed only when the gate opens; close() leaves
    nothing behind."""

    def __init__(self, token: str, port: int, clock=None, *, stage=False):
        self.token = token or ""
        self.port = int(port)
        self.outbox = queue.Queue(maxsize=MAX_QUEUE)
        self._stage = stage
        self._lock = threading.Lock()
        self._accepting = False
        self._clock = clock or time.perf_counter
        self.limiter = RateLimiter(clock=self._clock)
        self._ballots = RateLimiter(rate=4, burst=8, clock=self._clock)
        self._httpd = None
        self._thread = None
        self.reachable = None   # tri-state like the game feeds

    def start(self) -> bool:
        if self._httpd is not None:
            return True
        if not self.token:
            log.warning("event interface refused: no token")
            self.reachable = False
            return False
        try:
            self._httpd = _QuietServer((BIND_HOST, self.port), _Handler)
            self._httpd.daemon_threads = True
        except OSError as e:
            log.warning("event interface bind failed (%s) — interface off",
                        e)
            self._httpd = None
            self.reachable = False
            return False
        # the handler reaches the interface through the server object —
        # the standard library's intended extension point
        self._httpd.event_interface = self  # type: ignore[attr-defined]
        self._httpd.timeout = 0.5
        self._accepting = True
        self._thread = threading.Thread(
            target=self._serve, args=(self._httpd,), daemon=True, name="DiffyEventFeed")
        self.reachable = True
        try:
            self._thread.start()
        except RuntimeError:
            self.reachable = self._accepting = False
            self._httpd.server_close()
            self._httpd = self._thread = None
            return False
        log.info("event interface listening on %s:%d", BIND_HOST, self.port)
        return True

    def _enqueue(self, validated):
        name, gesture, priority, cooldown, _ = validated
        # The budget and queue must change together across handler threads.
        with self._lock:
            if not self._accepting:
                return 403, "closed"
            now = self._clock()
            budget = self._ballots if name in VOTES else self.limiter
            if not budget.allow(name, cooldown, now):
                return 429, "paced"
            try:
                self.outbox.put_nowait((name, gesture, priority, now))
            except queue.Full:
                return 429, "busy"
            return 202, "accepted"

    def _serve(self, httpd):
        try:
            httpd.serve_forever(poll_interval=0.05)
        except Exception:
            log.exception("event interface server died")
            self.reachable = False

    def drain(self):
        """Main-loop seam: everything accepted since last tick, oldest
        first. Bounded by the queue; empty most ticks."""
        items = []
        while True:
            try:
                items.append(self.outbox.get_nowait())
            except queue.Empty:
                break
        return items

    def close(self):
        with self._lock:
            self._accepting = False
            self.token = ""
            self.drain()
        httpd, self._httpd = self._httpd, None
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        self.reachable = None
