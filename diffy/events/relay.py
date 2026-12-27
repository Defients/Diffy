"""Local chat-tool adapter. Never read config or forward chat."""
from __future__ import annotations

import http.client
import json
from pathlib import Path
import re
import sys

from .schema import STAGE_EFFECTS
from .server import BIND_HOST

SESSION = "stage-session.json"
COMMANDS = {"!" + event: event for event in STAGE_EFFECTS}


def session_path(folder=None) -> Path:
    if folder is None:
        from ..difference.migrate import data_root
        folder = data_root()
    return Path(folder) / SESSION


def send(command: str, *, folder=None) -> int:
    """Forward one fixed command. Return only HTTP status, or 0 when offline."""
    if not isinstance(command, str) or not command.isascii() or command.lower() not in COMMANDS:
        return 400
    command = command.lower()
    try:
        link = json.loads(session_path(folder).read_text(encoding="utf-8"))
        port, token = link["port"], link["token"]
        if (type(port) is not int or not 1024 <= port <= 65535 or
                not isinstance(token, str) or not re.fullmatch("[0-9a-f]{32}", token)):
            return 0
        client = http.client.HTTPConnection(BIND_HOST, port, timeout=1.5)
        try:
            client.request("POST", "/event", json.dumps({"event": COMMANDS[command]}),
                           {"X-Diffy-Token": token, "Content-Type": "application/json"})
            return client.getresponse().status
        finally:
            client.close()
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        return 0


def main(args):
    if args == ["--help"]:
        print("Use one fixed command or pipe one command per line.")
        print(" ".join(COMMANDS))
        return 0
    if args:
        code = send(args[0]) if len(args) == 1 else 400
        print({0: "offline", 202: "accepted", 429: "paced"}.get(code, "rejected"))
        return int(code != 202)
    # A persistent local bot can pipe one complete command at a time.
    # Never echo a rejected line, including command arguments or chat.
    for line in sys.stdin:
        command = line.rstrip("\r\n")
        send(command)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
