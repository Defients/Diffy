"""One invitation, one connection, one temporary Den visit.

Only the owner interface supplies a public form and a small move enum.
No config, stores, desktop observers, audience server or render objects
are available to the socket worker. Under invitation-specific TLS 1.3,
forms and turns use single bytes. A mutually enabled v2 visit adds one
fixed-size recognition exchange after approval, before any turns.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import queue
import secrets
import socket
import ssl
import threading
import time
from typing import NamedTuple

# Wire order is stable. A membership bit adds a single public Zi to the cast.
FORMS = ("que", "piv", "glim", "que.edge", "piv.lumen", "glim.crown")
MOVES = ("wave", "star", "hop", "loop", "bow")
PRIVATE = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
LOCAL = "127.0.0.1"
IDENTITY = "diffy-den-v1"
REMEMBER = "den2-"
CONTACTS = 12
OPT_IN = 128
INVITE_SECONDS = 120
VISIT_SECONDS = 30 * 60
TIMEOUT = 3.
INTERVAL = .1
TURN = 4.6


class Player(NamedTuple):
    form: str
    zi: bool = False

    def code(self):
        return FORMS.index(self.form) + 1 + len(FORMS) * int(self.zi)

    @staticmethod
    def read(code):
        if not 1 <= code <= 2 * len(FORMS):
            raise ValueError("Unknown form")
        return Player(FORMS[(code-1) % len(FORMS)], code > len(FORMS))


class Cue(NamedTuple):
    side: int
    move: str


def address(value):
    ip = ipaddress.IPv4Address(value)
    if str(ip) != LOCAL and not any(ip in net for net in PRIVATE):
        raise ValueError("Choose this computer or a private IPv4 address")
    return str(ip)


def interfaces():
    """Only called when an owner asks to select a private network."""
    found = set()
    try:
        for row in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM):
            try:
                found.add(address(row[4][0]))
            except ValueError:
                pass
    except OSError:
        pass
    return sorted(found - {LOCAL})


def _encode(ip, port, key, *, remember=False):
    payload = ipaddress.IPv4Address(address(ip)).packed + port.to_bytes(2) + key
    if remember:
        payload = b"\x02" + payload
    return (REMEMBER if remember else "den1-") + base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def parse_invite(code):
    if not isinstance(code, str):
        raise ValueError("Invalid invitation")
    if code.startswith(REMEMBER) and len(code) == 57:
        raw = base64.b64decode(code[5:], altchars=b"-_", validate=True)
        if raw[:1] != b"\x02":
            raise ValueError("Invalid invitation")
        raw = raw[1:]
    elif code.startswith("den1-") and len(code) == 56:
        raw = base64.b64decode(code[5:] + "=", altchars=b"-_", validate=True)
    else:
        raise ValueError("Invalid invitation")
    ip, port, key = address(raw[:4]), int.from_bytes(raw[4:6]), raw[6:]
    if len(key) != 32 or port < 1024 or _encode(ip, port, key, remember=code.startswith(REMEMBER)) != code:
        raise ValueError("Invalid invitation")
    return ip, port, key


def _context(server, key, remember=False):
    protocol = "diffy-den-v2" if remember else IDENTITY
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    if server:
        ctx.num_tickets = 0
        ctx.set_psk_server_callback(lambda identity: key if identity == protocol else b"")
    else:
        # An empty trust store, CERT_REQUIRED and no certificate fallback.
        # Only a peer with the invitation's PSK can finish this handshake.
        ctx.check_hostname = False
        ctx.set_psk_client_callback(lambda hint: (protocol, key))
    return ctx


def _receive(sock):
    value = sock.recv(1)
    if not value:
        raise ConnectionError("Visit ended")
    return value[0]


def _read_exact(peer, size):
    data = bytearray()
    while len(data) < size:
        chunk = peer.recv(size - len(data))
        if not chunk:
            raise ConnectionError("Visit ended")
        data.extend(chunk)
    return bytes(data)


def _recognize(peer, hosting: bool, contacts: tuple[bytes, ...]) -> bytes:
    """Match a random pair key without a global ID or a reusable wire tag.

    Both contribute fresh randomness inside this approved TLS connection.
    Pad and shuffle every set, including the first meeting. Neither side
    learns the other's book size, slot order, past moves or other friends.
    A match only selects a local record. It never authorizes admission.
    """
    local = secrets.token_bytes(32)
    peer.sendall(local)
    other = _read_exact(peer, 32)
    nonce = local + other if hosting else other + local
    keys = list(contacts)
    keys.extend(secrets.token_bytes(32) for _ in range(CONTACTS - len(keys)))
    secrets.SystemRandom().shuffle(keys)

    def tag(key, side):
        return hmac.digest(key, b"Diffy/playdate/v2/" + side + nonce, "sha256")

    if hosting:
        peer.sendall(b"".join(tag(key, b"host") for key in keys))
        answer = _read_exact(peer, 32)
        matches = [k for k in keys if hmac.compare_digest(tag(k, b"guest"), answer)]
        match = matches[0] if matches else None
        peer.sendall(bytes([int(match is not None)]))
    else:
        data = _read_exact(peer, 32 * CONTACTS)
        tags = [data[i:i+32] for i in range(0, len(data), 32)]
        match = None
        for key in keys:
            proof = tag(key, b"host")
            if sum(hmac.compare_digest(proof, candidate) for candidate in tags):
                match = key
        peer.sendall(tag(match, b"guest") if match else secrets.token_bytes(32))
        if _receive(peer) != int(match is not None):
            raise ValueError("Inconsistent recognition")
    # Independent of both invitation and account. Only retained locally
    # after the dots have actually finished a turn.
    return match or hashlib.sha256(b"Diffy/new pair/v2/" + nonce).digest()


class Link:
    """One bounded worker, round trips paced by the host, no socket work in Tk."""

    def __init__(self, player, hosting, contacts=None):
        if contacts is not None:
            contacts = tuple(contacts)
            if len(contacts) > CONTACTS or any(type(k) is not bytes or len(k) != 32 for k in contacts):
                raise ValueError("Invalid contacts")
        self._contacts = contacts
        self._v2 = contacts is not None
        self.friend = None
        self.player = player
        self.hosting = hosting
        self.state = "opening" if hosting else "connecting"
        self.code = ""
        self.cast = None
        self.expires = time.monotonic() + INVITE_SECONDS
        self._accepted = threading.Event()
        self._stop = threading.Event()
        self._wish = queue.Queue(maxsize=1)
        self._queued = threading.Event()
        self._cues = queue.Queue(maxsize=2)
        self._socket = None
        self._thread = None

    @classmethod
    def host(cls, player, ip, *, contacts=None):
        link = cls(player, True, contacts)
        return link._start(address(ip), 0, secrets.token_bytes(32))

    @classmethod
    def join(cls, player, code, *, contacts=None):
        args = parse_invite(code)
        link = cls(player, False, contacts if code.startswith(REMEMBER) else None)
        link._v2 = code.startswith(REMEMBER)
        return link._start(*args)

    def _start(self, ip, port, key):
        self._thread = threading.Thread(target=self._run, args=(ip, port, key),
                                        name="DiffyPlaydate", daemon=True)
        self._thread.start()
        return self

    def approve(self):
        if self.state != "knock" or self._stop.is_set():
            return False
        self._accepted.set()
        return True

    def suggest(self, move):
        if (self.state != "playing" or self._stop.is_set() or self._queued.is_set()
                or move not in MOVES):
            return False
        try:
            self._queued.set()
            self._wish.put_nowait(MOVES.index(move)+1)
            return True
        except queue.Full:
            return False

    def poll(self):
        if self.state == "playing" and not self._stop.is_set():
            try:
                return self._cues.get_nowait()
            except queue.Empty:
                pass
        return None

    def _take(self):
        try:
            return self._wish.get_nowait()
        except queue.Empty:
            return 0

    def _publish(self, code):
        if not 1 <= code <= 2 * len(MOVES):
            raise ValueError("Invalid move")
        i, j = divmod(code-1, len(MOVES))
        self._cues.put_nowait(Cue(i, MOVES[j]))

    def _wrap(self, ctx, raw):
        raw.settimeout(TIMEOUT)
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        peer = ctx.wrap_socket(raw, server_side=self.hosting, do_handshake_on_connect=False)
        self._socket = peer
        try:
            if self._stop.is_set():
                raise ConnectionError()
            peer.do_handshake()
            return peer
        except Exception:
            peer.close()
            raise

    def _listen(self, ctx, ip, key):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            self._socket = listener
            listener.bind((ip, 0))
            listener.listen(1)
            listener.settimeout(.2)
            self.code = _encode(ip, listener.getsockname()[1], key, remember=self._v2)
            self.state = "inviting"
            while not self._stop.is_set() and time.monotonic() < self.expires:
                try:
                    raw, remote = listener.accept()
                except TimeoutError:
                    continue
                with raw:
                    try:
                        address(remote[0])
                        peer = self._wrap(ctx, raw)
                    except (ValueError, OSError):
                        self._socket = listener
                        self._stop.wait(.12)
                        continue
                    self.code = ""
                    return peer
        raise TimeoutError()

    def _pair(self, peer):
        # The requester must wait for a separate owner approval. Before
        # that decision both peers exchange only a fixed zero heartbeat.
        self.state = "knock" if self.hosting else "waiting"
        while not self._stop.is_set() and time.monotonic() < self.expires:
            if self.hosting:
                accepted = self._accepted.is_set()
                peer.sendall(bytes([self.player.code() if accepted else 0]))
                value = _receive(peer)
                if accepted:
                    consent = self._v2 and bool(value & OPT_IN)
                    guest = Player.read(value ^ OPT_IN if consent else value)
                    if consent:
                        self.friend = _recognize(peer, True, self._contacts)
                    return self.player, guest
                if value:
                    raise ValueError("Early disclosure")
            else:
                value = _receive(peer)
                if value:
                    host = Player.read(value)
                    consent = self._v2 and self._contacts is not None
                    peer.sendall(bytes([self.player.code() | (OPT_IN if consent else 0)]))
                    if consent:
                        self.friend = _recognize(peer, False, self._contacts)
                    return host, self.player
                peer.sendall(b"\0")
            self._stop.wait(INTERVAL)
        raise TimeoutError()

    def _play(self, peer):
        self.expires = time.monotonic() + VISIT_SECONDS
        self.state = "playing"
        ready = 0.
        turn = 0
        remote = 0
        sent = 0
        while not self._stop.is_set() and time.monotonic() < self.expires:
            now = time.monotonic()
            if self.hosting:
                code = 0
                if now >= ready:
                    # Alternate first choice when both owners tap during a beat.
                    if remote and (turn % 2 or self._wish.empty()):
                        code, remote = len(MOVES) + remote, 0
                    else:
                        code = self._take()
                        if code:
                            self._queued.clear()
                    if not code:
                        code = (turn % 2)*len(MOVES) + (turn % len(MOVES)) + 1
                    turn += 1
                    ready = now + TURN
                peer.sendall(bytes([code]))
                wish = _receive(peer)
                if wish > len(MOVES):
                    raise ValueError("Invalid request")
                remote = remote or wish
            else:
                code = _receive(peer)
                if code:
                    if now < ready:
                        raise ValueError("Too frequent")
                    ready = now + TURN/2
                # A tap in this round trip can only be answered on the
                # next one. An automatic cue must not release its slot.
                if sent and code == len(MOVES) + sent:
                    self._queued.clear()
                    sent = 0
                wish = self._take()
                sent = sent or wish
                peer.sendall(bytes([wish]))
            if code:
                self._publish(code)
            self._stop.wait(INTERVAL)

    def _run(self, ip, port, key):
        outcome = "ended"
        try:
            ctx = _context(self.hosting, key, self._v2)
            if self._stop.is_set():
                return
            if self.hosting:
                peer = self._listen(ctx, ip, key)
            else:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw:
                    self._socket = raw
                    raw.settimeout(TIMEOUT)
                    raw.connect((ip, port))
                    peer = self._wrap(ctx, raw)
            with peer:
                self.cast = self._pair(peer)
                self._contacts = None
                self._play(peer)
        except (OSError, ValueError, queue.Full, NotImplementedError, AttributeError):
            if self.state in ("connecting", "opening"):
                outcome = "unavailable"
            elif self.state in ("knock", "waiting"):
                outcome = "declined"
            else:
                outcome = "disconnected"
        finally:
            self.code = ""
            self._socket = None
            self._contacts = self.friend = None
            self.cast = None
            self.state = "expired" if time.monotonic() >= self.expires else outcome
            self._stop.set()

    def close(self):
        self._stop.set()
        self.code = ""
        sock = self._socket
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=.3)
        self.code = ""
        self.cast = None
        self._contacts = self.friend = None
        self.state = "ended"
