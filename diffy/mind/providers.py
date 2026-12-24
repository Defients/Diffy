"""Ollama HTTP API. Standard library only, loopback only, no ambient proxy."""
from __future__ import annotations

import http.client
import io
import ipaddress
import json
import shutil
import socket
import threading
import time
from urllib.parse import urlsplit

from .contracts import (Cancellation, Cancelled, ChatRequest, ChatResponseChunk,
                        ProviderError, ProviderStatus, RESPONSE_SCHEMA)


class _CancellableReader(io.RawIOBase):
    """Polling at the raw socket layer avoids BufferedReader's timeout poison.

    On Windows shutdown() does not reliably wake a timed recv's select(). A
    short recv timeout plus cancellation checks provides a bounded stop delay.
    """
    def __init__(self, sock, cancel, deadline):
        self.sock = sock.dup()
        self.sock.settimeout(0.15)
        self.cancel, self.deadline = cancel, deadline

    def readable(self):
        return True

    def readinto(self, buffer):
        while True:
            self.cancel.check()
            if time.monotonic() >= self.deadline:
                raise TimeoutError("Ollama request deadline")
            try:
                return self.sock.recv_into(buffer)
            except socket.timeout:
                continue

    def close(self):
        self.sock.close()
        super().close()


class _SocketView:
    def __init__(self, sock, cancel, deadline):
        self.sock, self.cancel, self.deadline = sock, cancel, deadline

    def makefile(self, mode):
        return io.BufferedReader(_CancellableReader(self.sock, self.cancel, self.deadline))


def local_endpoint(value: str) -> tuple[str, int]:
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        # Explicit IP literals avoid DNS rebinding. localhost resolves to a literal.
        literal = "127.0.0.1" if host == "localhost" else host
        if (url.scheme != "http" or not ipaddress.ip_address(literal).is_loopback
                or url.username or url.password or url.path not in ("", "/")
                or url.query or url.fragment):
            raise ValueError()
        return literal, url.port or 11434
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Use an HTTP loopback address, e.g. http://127.0.0.1:11434") from None


def model_name(value: str) -> str:
    import re
    if not isinstance(value, str) or not re.fullmatch(r"[\w][\w./:@-]{0,150}", value, re.ASCII):
        raise ValueError("Enter a valid Ollama model name.")
    return value


def local_model_name(value):
    name = model_name(value)
    import re
    if re.search(r"(?:^|[:/\-])cloud(?:$|[:/\-])", name, re.I):
        raise ProviderError("Cloud-backed models are disabled. Choose installed local weights.")
    return name


class OllamaProvider:
    def __init__(self, endpoint="http://127.0.0.1:11434", timeout=120):
        self.host, self.port = local_endpoint(endpoint)
        self.timeout = max(2.0, min(600.0, float(timeout)))
        self._capabilities = {}

    def _lines(self, path, payload, cancel, timeout=None):
        cancel.check()
        conn = http.client.HTTPConnection(self.host, self.port, timeout=3)
        deadline = time.monotonic() + (timeout or self.timeout)
        conn.response_class = lambda sock, **kw: http.client.HTTPResponse(
            _SocketView(sock, cancel, deadline), **kw)
        transport = [None]
        def interrupt():
            # HTTPConnection drops conn.sock for Connection: close responses,
            # while HTTPResponse still owns a buffered read on that socket.
            sock = transport[0] or conn.sock
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            conn.close()
        cancel.attach(interrupt)
        timed_out = threading.Event()
        def expire():
            timed_out.set()
            interrupt()
        timer = threading.Timer(timeout or self.timeout, expire)
        timer.daemon = True
        timer.start()
        try:
            conn.connect()
            # Keep a duplicate descriptor alive when HTTPResponse takes ownership
            # and closes the connection's original socket wrapper.
            transport[0] = conn.sock.dup()
            cancel.check()
            conn.sock.settimeout(timeout or self.timeout)
            conn.request("GET" if payload is None else "POST", path,
                         body=None if payload is None else json.dumps(payload).encode("utf-8"),
                         headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                detail = response.read(4096).decode("utf-8", "replace")
                if response.status == 404:
                    raise ProviderError("Selected model is missing. Refresh models or install it explicitly.")
                if "memory" in detail.lower() or "alloc" in detail.lower():
                    raise ProviderError("Model could not fit in memory. Choose a smaller model or Eco mode.")
                raise ProviderError(f"Ollama rejected the request ({response.status}). "
                                    "Check the model and structured-output setting.")
            total = 0
            while True:
                cancel.check()
                line = response.readline(262145)
                if len(line) > 262144:
                    raise ProviderError("Ollama returned an oversized record.")
                if not line:
                    break
                total += len(line)
                if total > 4_000_000:
                    raise ProviderError("Ollama response exceeded the safety limit.")
                if line.strip():
                    try:
                        obj = json.loads(line)
                        if not isinstance(obj, dict):
                            raise ValueError()
                    except (ValueError, UnicodeError):
                        raise ProviderError("Ollama returned malformed JSON. Retry or choose another model.") from None
                    if obj.get("error"):
                        error = str(obj["error"]).lower()
                        if "memory" in error or "alloc" in error:
                            raise ProviderError("Model ran out of memory. Choose a smaller model or Eco mode.")
                        raise ProviderError("Ollama could not complete the request. Check its server log and retry.")
                    yield obj
            if timed_out.is_set():
                raise ProviderError("Model timed out. Try a smaller model or increase the timeout.")
        except (OSError, http.client.HTTPException) as exc:
            cancel.check()
            if timed_out.is_set() or isinstance(exc, TimeoutError):
                raise ProviderError("Model timed out. Try a smaller model or increase the timeout.") from None
            raise ProviderError("Cannot reach local Ollama. Start Ollama and refresh the connection.") from None
        finally:
            timer.cancel()
            conn.close()
            if transport[0] is not None:
                transport[0].close()

    def discover(self, cancel):
        try:
            objects = list(self._lines("/api/tags", None, cancel, timeout=5))
            models = objects[0].get("models") if len(objects) == 1 else None
            if not isinstance(models, list):
                raise ProviderError("Ollama returned an invalid model list.")
            names = set()
            for model in models:
                if not isinstance(model, dict) or model.get("remote_host") or model.get("remote_model"):
                    continue
                try:
                    names.add(local_model_name(model.get("name")))
                except (ValueError, ProviderError):
                    continue
            names = tuple(sorted(names))
            return ProviderStatus(True, names, "Connected" if names else "Connected; no local models installed.")
        except ProviderError as exc:
            installed = bool(shutil.which("ollama"))
            detail = str(exc) if installed else "Ollama was not found on PATH. Install it, then start Ollama."
            return ProviderStatus(False, (), detail)

    def stream(self, request, cancel):
        local_model_name(request.model)
        if request.model not in self._capabilities:
            info = list(self._lines("/api/show", {"model": model_name(request.model)}, cancel, timeout=5))
            if len(info) != 1:
                raise ProviderError("Ollama returned invalid model metadata.")
            if info[0].get("remote_host") or info[0].get("remote_model"):
                raise ProviderError("This model forwards to a remote server. Select installed local weights; no conversation was sent.")
            capabilities = info[0].get("capabilities", [])
            if not isinstance(capabilities, list):
                raise ProviderError("Ollama returned invalid model capabilities.")
            if capabilities and "completion" not in capabilities:
                raise ProviderError("This model does not support chat completion. Choose a local chat model.")
            self._capabilities[request.model] = capabilities
        payload = {"model": model_name(request.model), "messages": request.messages,
                   "stream": True, "options": request.options, "keep_alive": request.keep_alive}
        if "thinking" in self._capabilities[request.model]:
            payload["think"] = False
        if request.structured:
            payload["format"] = RESPONSE_SCHEMA
        for obj in self._lines("/api/chat", payload, cancel):
            msg = obj.get("message", {})
            if not isinstance(msg, dict) or not isinstance(msg.get("content", ""), str):
                raise ProviderError("Ollama returned an invalid chat chunk.")
            done = obj.get("done", False)
            if not isinstance(done, bool):
                raise ProviderError("Ollama returned an invalid completion marker.")
            yield ChatResponseChunk(msg.get("content", ""), done)
            if done:
                return
        cancel.check()
        raise ProviderError("Ollama disconnected before completing the response. Retry when ready.")

    def pull(self, name, cancel):
        """Only called from an explicit Download button. No startup downloads."""
        complete = False
        for obj in self._lines("/api/pull", {"model": local_model_name(name), "stream": True}, cancel, timeout=600):
            status = str(obj.get("status", "Downloading"))[:180]
            total, done = obj.get("total", 0), obj.get("completed", 0)
            if isinstance(total, int) and isinstance(done, int) and total > 0:
                status += f" · {min(100, max(0, done * 100 // total))}%"
            yield status
            complete = status == "success"
        if not complete:
            raise ProviderError("Model download was interrupted. Click Download again to resume.")
