"""Small provider-independent contracts. Model text is always untrusted."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Iterator, Protocol
import threading


class AnimationIntent(str, Enum):
    LOOK_AT_USER = "LOOK_AT_USER"
    TILT = "TILT"
    BOUNCE = "BOUNCE"
    WIGGLE = "WIGGLE"
    HAPPY_HOP = "HAPPY_HOP"
    CURIOUS_HOVER = "CURIOUS_HOVER"
    STARTLED_REACT = "STARTLED_REACT"
    THOUGHTFUL_IDLE = "THOUGHTFUL_IDLE"
    SLEEPY_DRIFT = "SLEEPY_DRIFT"
    RETURN_TO_IDLE = "RETURN_TO_IDLE"


MOODS = ("neutral", "curious", "happy", "playful", "mischievous", "sleepy",
         "confused", "thoughtful", "excited")


@dataclass(frozen=True)
class ChatRequest:
    model: str
    messages: list[dict[str, str]]
    options: dict = field(default_factory=dict)
    structured: bool = True
    keep_alive: str = "2m"


@dataclass(frozen=True)
class ChatResponseChunk:
    text: str = ""
    done: bool = False


@dataclass(frozen=True)
class ProviderStatus:
    connected: bool
    models: tuple[str, ...] = ()
    detail: str = ""


@dataclass(frozen=True)
class MemoryRecord:
    id: int
    category: str
    content: str
    source: str
    evidence: str
    created: str


@dataclass(frozen=True)
class PersonalityTrait:
    name: str
    baseline: float
    value: float


@dataclass(frozen=True)
class TraitChangeEvent:
    trait: str
    delta: float
    reason: str
    evidence: str
    created: str


class Cancelled(Exception):
    pass


class ProviderError(Exception):
    pass


class Cancellation:
    """Cancellation actively interrupts a socket, including a stalled read."""
    def __init__(self):
        self.event = threading.Event()
        self._lock = threading.Lock()
        self._closer = None

    def attach(self, closer):
        with self._lock:
            self._closer = closer
            if self.event.is_set():
                closer()

    def cancel(self):
        self.event.set()
        with self._lock:
            if self._closer:
                self._closer()

    def check(self):
        if self.event.is_set():
            raise Cancelled()


class LocalLLMProvider(Protocol):
    def discover(self, cancel: Cancellation) -> ProviderStatus: ...
    def stream(self, request: ChatRequest,
               cancel: Cancellation) -> Iterator[ChatResponseChunk]: ...


RESPONSE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["text", "mood", "action"],
    "properties": {
        "text": {"type": "string", "maxLength": 12000},
        "mood": {"type": "string", "enum": list(MOODS)},
        "action": {"type": "string", "enum": [a.value for a in AnimationIntent]},
    },
}
