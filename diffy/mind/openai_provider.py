"""OpenAI-compatible local endpoint. Loopback unless the user explicitly allows remote."""
from __future__ import annotations

import json
import os

from .contracts import ChatResponseChunk, ProviderError, ProviderStatus
from .providers import OllamaProvider


def resolve_openai_endpoint(value: str, allow_remote: bool = False):
    import ipaddress
    from urllib.parse import urlsplit
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        literal = "127.0.0.1" if host == "localhost" else host
        try:
            loopback = ipaddress.ip_address(literal).is_loopback
        except ValueError:
            loopback = False
        if url.scheme not in ("http", "https") or url.username or url.password or url.query or url.fragment:
            raise ValueError()
        if not loopback and not allow_remote:
            raise ValueError("remote")
        if not loopback and url.scheme != "https":
            raise ValueError("https")
        port = url.port or (443 if url.scheme == "https" else 80)
        return literal if loopback else host, port, url.scheme, loopback
    except ValueError as exc:
        if str(exc) == "remote":
            raise ValueError("Remote endpoints stay off until you explicitly allow them. The default is this computer only.") from None
        if str(exc) == "https":
            raise ValueError("A remote endpoint has to use HTTPS.") from None
        raise ValueError("Use a local address such as http://127.0.0.1:11434, or explicitly allow a remote HTTPS endpoint.") from None


def endpoint_is_loopback(value: str) -> bool:
    try:
        _host, _port, _scheme, loopback = resolve_openai_endpoint(value, allow_remote=True)
        return loopback
    except ValueError:
        return False


def parse_openai_line(line: str) -> ChatResponseChunk | None:
    text = line.strip()
    if not text:
        return None
    if text.startswith("data:"):
        text = text[5:].strip()
    if text == "[DONE]":
        return ChatResponseChunk("", True)
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProviderError("The local endpoint returned malformed JSON.") from exc
    if not isinstance(obj, dict):
        raise ProviderError("The local endpoint returned an unexpected payload.")
    if obj.get("error"):
        raise ProviderError("The local endpoint rejected the request.")
    choices = obj.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ChatResponseChunk("", False)
    choice = choices[0]
    delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
    message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    content = delta.get("content", message.get("content", ""))
    if not isinstance(content, str):
        raise ProviderError("The local endpoint returned a non-text reply.")
    done = bool(choice.get("finish_reason"))
    return ChatResponseChunk(content, done)


class OpenAICompatibleProvider(OllamaProvider):
    """Chat-completions client. No tools, no downloads, no ambient proxy."""

    def __init__(self, endpoint="http://127.0.0.1:11434", timeout=120, allow_remote=False):
        self.host, self.port, self.scheme, self.loopback = resolve_openai_endpoint(endpoint, allow_remote)
        self.timeout = max(2.0, min(600.0, float(timeout)))
        self._capabilities = {}
        self.allow_remote = bool(allow_remote) and not self.loopback

    def _request(self, method, path, payload, cancel, timeout=None):
        import http.client
        cancel.check()
        connection_cls = http.client.HTTPSConnection if self.scheme == "https" else http.client.HTTPConnection
        conn = connection_cls(self.host, self.port, timeout=3)
        headers = {"Content-Type": "application/json"}
        token = os.environ.get("DIFFY_LLM_API_KEY", "")
        if token:
            headers["Authorization"] = "Bearer " + token
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            raw = response.read(1_000_000)
            if response.status != 200:
                raise ProviderError(f"The local endpoint returned HTTP {response.status}.")
            return raw
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError("Cannot reach the configured local endpoint.") from exc
        finally:
            conn.close()

    def discover(self, cancel):
        try:
            raw = self._request("GET", "/v1/models", None, cancel, timeout=5)
            obj = json.loads(raw.decode("utf-8"))
            rows = obj.get("data") if isinstance(obj, dict) else None
            if not isinstance(rows, list):
                raise ProviderError("The endpoint returned an invalid model list.")
            names = []
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("id"), str):
                    names.append(row["id"][:150])
            names = tuple(sorted(set(names)))
            detail = "Connected" if names else "Connected; no models reported."
            if self.allow_remote:
                detail += " Remote endpoint: conversation text can leave this computer."
            return ProviderStatus(True, names, detail)
        except ProviderError as exc:
            return ProviderStatus(False, (), str(exc))

    def stream(self, request, cancel):
        if request.structured:
            # The creature still validates the envelope. Ask for JSON without tools.
            prompt = list(request.messages)
        else:
            prompt = list(request.messages)
        payload = {
            "model": request.model,
            "messages": prompt,
            "stream": True,
            "temperature": request.options.get("temperature", 0.7),
            "max_tokens": request.options.get("num_predict", 320),
        }
        import http.client
        cancel.check()
        connection_cls = http.client.HTTPSConnection if self.scheme == "https" else http.client.HTTPConnection
        conn = connection_cls(self.host, self.port, timeout=3)
        headers = {"Content-Type": "application/json"}
        token = os.environ.get("DIFFY_LLM_API_KEY", "")
        if token:
            headers["Authorization"] = "Bearer " + token
        deadline_text = ""
        try:
            conn.request("POST", "/v1/chat/completions", body=json.dumps(payload).encode("utf-8"), headers=headers)
            response = conn.getresponse()
            if response.status != 200:
                response.read(4096)
                raise ProviderError(f"The local endpoint returned HTTP {response.status}.")
            while True:
                cancel.check()
                line = response.readline(262145)
                if not line:
                    break
                if len(line) > 262144:
                    raise ProviderError("The endpoint returned an oversized record.")
                parsed = parse_openai_line(line.decode("utf-8", "replace"))
                if parsed is None:
                    continue
                deadline_text += parsed.text
                if len(deadline_text) > 24000:
                    raise ProviderError("The reply exceeded the response limit.")
                yield parsed
                if parsed.done:
                    return
        except ProviderError:
            raise
        except Exception as exc:
            cancel.check()
            raise ProviderError("The local endpoint closed the reply early.") from exc
        finally:
            conn.close()
        cancel.check()
        raise ProviderError("The endpoint disconnected before completing the response.")

    def pull(self, name, cancel):
        raise ProviderError("This endpoint does not install models from here. Install one in that server, then refresh.")
        yield ""
