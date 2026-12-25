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
  * the effect of an accepted event is one gesture request on the
    behavior bridge at priority 1 — the same gate a model's reply
    uses. The creature can always lose to itself.

What this interface never does: serve state, accept text, write
memory, touch config, name the user, or answer anything but a status
code. There is exactly one route.
"""

from __future__ import annotations

import hmac
import json
import logging
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .schema import MAX_BODY_BYTES, RateLimiter, validate_event

log = logging.getLogger("diffy.events")

BIND_HOST = "127.0.0.1"   # structural: never configurable, never remote
MAX_QUEUE = 64


def generate_token() -> str:
    """Per-install bearer token — the streamer copies it into their
    bot. Lives in config beside everything else the install owns."""
    import secrets
    return secrets.token_hex(16)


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
            self._answer(404, "no-route")
            return
        # authorization first — before the body is even read
        token = self.headers.get("X-Diffy-Token", "")
        if not iface.token or not hmac.compare_digest(
                token.encode("utf-8", "replace")[:256],
                iface.token.encode("utf-8")):
            self._answer(401, "unauthorized")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._answer(400, "bad-length")
            return
        if length <= 0 or length > MAX_BODY_BYTES:
            self._answer(413, "too-big")
            return
        try:
            body = self.rfile.read(length)
            obj = json.loads(body.decode("utf-8", "strict"))
        except Exception:
            self._answer(400, "bad-json")
            return
        validated = validate_event(obj)
        if validated is None:
            self._answer(400, "bad-event")
            return
        name, gesture, priority, cooldown, tag = validated
        now = time.perf_counter()
        if not iface.limiter.allow(name, cooldown, now):
            self._answer(429, "paced")
            return
        try:
            iface.outbox.put_nowait((name, gesture, priority, now))
        except queue.Full:
            self._answer(429, "busy")
            return
        self._answer(202, "accepted")

    def do_GET(self):
        self._answer(404, "no-route")

    def do_PUT(self):
        self._answer(404, "no-route")

    def do_DELETE(self):
        self._answer(404, "no-route")

    def _answer(self, code: int, word: str):
        try:
            payload = json.dumps({"status": word}).encode("ascii")
            self.send_response(code)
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

    def __init__(self, token: str, port: int, clock=None):
        self.token = token or ""
        self.port = int(port)
        self.outbox = queue.Queue(maxsize=MAX_QUEUE)
        self.limiter = RateLimiter(clock=clock or time.perf_counter)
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
        self._thread = threading.Thread(
            target=self._serve, daemon=True, name="DiffyEventFeed")
        self._thread.start()
        self.reachable = True
        log.info("event interface listening on %s:%d", BIND_HOST, self.port)
        return True

    def _serve(self):
        try:
            self._httpd.serve_forever(poll_interval=0.25)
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
