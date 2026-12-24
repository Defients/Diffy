"""Numbers: OCR token parsing and per-slot anomaly tracking.

Privacy contract: OCR words arrive as (text, rect); only bare numeric
tokens and a fixed unit allowlist are kept — every other word is dropped
immediately. Anything that leaves the tracker (events, journal,
inspector) carries ratios and kinds only, never the raw value. Sensitive
context (passwords, cards, tokens) voids the whole observation.
"""

from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass
import math
import re

from ..platform_win.screen_context import sensitive_text
from .model import clamp01

_NUM_RE = re.compile(
    r"^([+\-−]?\d{1,3}(?:[,\u202f ]\d{3})+(?:\.\d+)?"
    r"|[+\-−]?\d+(?:\.\d+)?)([%kKmMx×]?)$")
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")
_RATIO_RE = re.compile(r"^(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)$")
UNIT_WORDS = frozenset(
    {"dmg", "hp", "xp", "pts", "pts.", "score", "gold", "kills", "%"})

MAX_SLOTS = 96
HISTORY = 8
NOISY_RATE_S = 60.0


@dataclass(frozen=True)
class Token:
    value: float
    kind: str                  # "count"|"percent"|"ratio"|"time"|"multiplier"
    rect: tuple                # (x, y, w, h) desktop px
    height_px: float
    unit: str = ""


@dataclass(frozen=True)
class NumberEvent:
    slot: str
    rect: tuple                # (l, t, r, b) desktop px
    kind: str                  # "jump"|"record"|"progress"|"complete"|"countdown"|"noisy"|"new"
    magnitude: float
    confidence: float
    emotion: str
    ratio: float = 0.0         # rounded relative change (never the value)
    prominence: float = 0.0    # glyph-height prominence, feeds `context`


def _parse_token(text: str) -> tuple[float, str] | None:
    text = text.strip()
    m = _TIME_RE.match(text)
    if m:
        h, mnt, s = int(m.group(1)), int(m.group(2)), m.group(3)
        return (h * 3600 + mnt * 60 + (int(s) if s else 0)
                if s else h * 60 + mnt, "time")
    m = _RATIO_RE.match(text)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        if b <= 0:
            return None
        return (a / b, "ratio")
    m = _NUM_RE.match(text)
    if not m:
        return None
    body, suffix = m.group(1).replace("−", "-"), m.group(2)
    try:
        value = float(body.replace(",", "").replace("\u202f", "")
                        .replace(" ", ""))
    except ValueError:
        return None
    if suffix in ("k", "K"):
        return value * 1e3, "count"
    if suffix in ("m", "M"):
        return value * 1e6, "count"
    if suffix == "%":
        return value, "percent"
    if suffix in ("x", "×"):
        return value, "multiplier"
    return value, "count"


def parse_numeric_tokens(words) -> tuple[list, bool]:
    """words: [(text, (x, y, w, h)), ...] in desktop coords.

    Returns (tokens, sensitive). Non-numeric words are dropped unless
    they sit next to a number and are in the unit allowlist.
    """
    words = [(str(t), tuple(r)) for t, r in (words or ())
             if isinstance(t, str) and isinstance(r, (list, tuple))
             and len(r) == 4]
    if not words:
        return [], False
    if sensitive_text(" ".join(t for t, _ in words)):
        return [], True
    texts = [t for t, _ in words]
    out = []
    for i, (text, rect) in enumerate(words):
        parsed = _parse_token(text)
        if parsed is None:
            continue
        value, kind = parsed
        unit = ""
        for j in (i - 1, i + 1):
            if 0 <= j < len(words) and texts[j].lower() in UNIT_WORDS:
                unit = texts[j]
                break
        if kind == "percent":
            unit = unit or "%"
        try:
            x, y, w, h = (float(v) for v in rect)
        except (TypeError, ValueError):
            continue
        out.append(Token(value=value, kind=kind, rect=(x, y, w, h),
                         height_px=max(1.0, h), unit=unit))
    return out, False


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))


def _prominence(height_px: float) -> float:
    return clamp01((height_px - 12.0) / 36.0)


class _Slot:
    __slots__ = ("last_value", "baseline", "mad", "history",
                 "last_reacted", "last_change_t", "stable_count",
                 "done", "noisy", "last_noisy_t", "mono", "rect", "kind",
                 "height_px", "unit", "window")

    def __init__(self, token: Token, rect, window, now: float):
        self.last_value = token.value
        self.baseline = abs(token.value)
        self.mad = 0.0
        self.history = deque([token.value], maxlen=HISTORY)
        self.last_reacted = token.value
        self.last_change_t = now
        self.stable_count = 0
        self.done = False
        self.noisy = False
        self.last_noisy_t = -NOISY_RATE_S
        self.mono = 0
        self.rect = rect
        self.kind = token.kind
        self.height_px = token.height_px
        self.unit = token.unit
        self.window = window


class NumberTracker:
    """Per-slot anomaly detection. Slot key = (position quantized to
    32 px, kind); positions are window-relative when a window rect is
    given, else absolute."""

    def __init__(self):
        self.slots: OrderedDict[str, _Slot] = OrderedDict()

    def _key(self, token: Token, window) -> str:
        x, y, w, h = token.rect
        ox, oy = (window[0], window[1]) if window else (0.0, 0.0)
        qx = int((x - ox) // 32)
        qy = int((y - oy) // 32)
        return f"{qx},{qy}:{token.kind}"

    @staticmethod
    def _token_rect(token: Token) -> tuple:
        x, y, w, h = token.rect
        return (x, y, x + w, y + h)

    def observe(self, tokens, now: float, window=None,
                sens: float = 1.0) -> list:
        sens = clamp01(sens)
        gain = 0.3 + 0.7 * sens
        events = []
        for token in tokens or ():
            if token.kind == "ratio" and token.value > 1.0:
                continue
            rect = self._token_rect(token)
            key = self._key(token, window)
            slot = self.slots.get(key)
            if slot is None:
                slot = _Slot(token, rect, tuple(window) if window else None,
                             now)
                self.slots[key] = slot
                self.slots.move_to_end(key)
                if len(self.slots) > MAX_SLOTS:
                    self.slots.popitem(last=False)
                mag = (0.5 * _prominence(token.height_px)
                       + (0.15 if len(str(int(abs(token.value)))) >= 4
                          else 0.0)) * gain
                events.append(NumberEvent(
                    slot=key, rect=rect, kind="new",
                    magnitude=clamp01(mag), confidence=0.4, emotion="",
                    ratio=0.0, prominence=_prominence(token.height_px)))
                continue
            self.slots.move_to_end(key)
            slot.rect, slot.height_px, slot.unit = (
                rect, token.height_px, token.unit)
            v, prev = token.value, slot.last_value
            if v == prev:
                slot.stable_count += 1
                continue
            slot.stable_count = 0
            slot.history.append(v)
            slot.last_change_t = now
            flips = self._flips(slot)
            if v == slot.last_reacted:
                # oscillation back onto a reacted value: OCR noise, not a jump
                slot.last_value = v
                if flips >= 3:
                    ev = self._noisy(slot, key, now)
                    if ev:
                        events.append(ev)
                continue
            slot.last_value = v
            if flips >= 3:
                ev = self._noisy(slot, key, now)
                if ev:
                    events.append(ev)
                continue
            events.extend(self._react(slot, key, token, v, prev, now, gain))
        return events

    @staticmethod
    def _flips(slot: _Slot) -> int:
        hist = list(slot.history)
        return sum(1 for i in range(2, len(hist))
                   if hist[i] == hist[i - 2] and hist[i] != hist[i - 1])

    def _noisy(self, slot: _Slot, key: str, now: float):
        slot.noisy = True
        if now - slot.last_noisy_t < NOISY_RATE_S:
            return None
        slot.last_noisy_t = now
        return NumberEvent(slot=key, rect=slot.rect, kind="noisy",
                           magnitude=0.2, confidence=0.4 * 0.4,
                           emotion="confusion", ratio=0.0)

    def _progress_events(self, slot: _Slot, key: str, v: float,
                         prev: float, prom: float, ratio: float,
                         gain: float, countdown: bool) -> list:
        moved = (v < prev) if countdown else (v > prev)
        if not moved:
            slot.mono = 0
            if not countdown and v < (100.0 if slot.kind == "percent"
                                      else 1.0) * 0.9:
                slot.done = False
            return []
        slot.mono += 1
        out = []
        if slot.mono >= 2:
            out.append(NumberEvent(
                slot=key, rect=slot.rect,
                kind="countdown" if countdown else "progress",
                magnitude=clamp01((0.3 + 0.25 * prom) * gain),
                confidence=min(0.9, 0.35 + 0.15 * slot.mono),
                emotion="anticipation", ratio=ratio, prominence=prom))
        return out

    def _react(self, slot: _Slot, key: str, token: Token, v: float,
               prev: float, now: float, gain: float) -> list:
        prom = _prominence(token.height_px)
        ratio = round(v / prev, 1) if prev else 0.0
        if token.kind in ("percent", "ratio"):
            target = 100.0 if token.kind == "percent" else 1.0
            if v >= target * 0.995 and v > prev:
                slot.mono += 1
                out = []
                if slot.mono >= 2:
                    out.append(NumberEvent(
                        slot=key, rect=slot.rect, kind="progress",
                        magnitude=clamp01((0.3 + 0.25 * prom) * gain),
                        confidence=min(0.9, 0.35 + 0.15 * slot.mono),
                        emotion="anticipation", ratio=ratio, prominence=prom))
                if not slot.done:
                    slot.done = True
                    slot.last_reacted = v
                    out.append(NumberEvent(
                        slot=key, rect=slot.rect, kind="complete",
                        magnitude=clamp01((0.55 + 0.3 * prom) * gain),
                        confidence=0.75, emotion="satisfaction",
                        ratio=ratio, prominence=prom))
                return out
            return self._progress_events(slot, key, v, prev, prom,
                                         ratio, gain, countdown=False)
        if token.kind == "time":
            if v <= 0 and v < prev:
                if not slot.done:
                    slot.done = True
                    slot.last_reacted = v
                    return [NumberEvent(
                        slot=key, rect=slot.rect, kind="complete",
                        magnitude=clamp01((0.55 + 0.3 * prom) * gain),
                        confidence=0.75, emotion="satisfaction",
                        ratio=0.0, prominence=prom)]
                return []
            if v > prev * 1.5:
                slot.done = False
            return self._progress_events(slot, key, v, prev, prom,
                                         0.0, gain, countdown=True)
        # count / multiplier: jump detection
        r = abs(v - prev) / max(1.0, abs(slot.baseline))
        z = abs(v - prev) / (slot.mad + 1.0)
        mag = clamp01(0.45 * _sigmoid(math.log2(1.0 + r))
                      + 0.35 * clamp01(z / 6.0) + 0.20 * prom)
        hist = list(slot.history)[:-1]
        kind, emotion = "jump", ""
        if len(hist) >= 4 and v > max(hist) * 1.15:
            mag = clamp01(mag + 0.2)
            kind, emotion = "record", "wonder"
        slot.baseline = 0.7 * slot.baseline + 0.3 * abs(v)
        slot.mad = 0.7 * slot.mad + 0.3 * abs(v - slot.baseline)
        if mag * gain < 0.12:
            return []
        slot.last_reacted = v
        conf = clamp01(0.45 + 0.3 * clamp01(z / 6.0) + 0.1)
        if slot.noisy:
            conf *= 0.4
        return [NumberEvent(slot=key, rect=slot.rect, kind=kind,
                            magnitude=clamp01(mag * gain),
                            confidence=conf, emotion=emotion, ratio=ratio,
                            prominence=prom)]

    def progress_slots(self, now: float, within: float = 8.0) -> list:
        """(rect, confidence) for slots mid-progress/countdown."""
        out = []
        for key, slot in self.slots.items():
            if slot.mono >= 1 and not slot.done \
                    and now - slot.last_change_t <= within:
                out.append((slot.rect,
                            min(0.9, 0.35 + 0.15 * slot.mono)))
        return out

    def __len__(self):
        return len(self.slots)
