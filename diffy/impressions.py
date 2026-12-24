"""The glass — where Dïffy presses what it noticed.

Rest marks are the creature's own weight: a place it settled, session
only, never a cursor log. Difference marks are pressed only when the
difference pipeline has already decided the moment was worth keeping
(express, journal, remark, offer). Ignore and record leave no mark.

Nothing here is written to disk. A mark may remember the pipeline's
fact for the session; the Nest names the kind of mark, and the journal
keeps the sentence. The model is not given this book.

Marks are drawn as light on the trail surface while trails are on, and
around the body when they are not. The body also wears a stain of the
latest difference, so a noticing is visible after the creature has
walked away from the place.

Each mark lands where the noticing happened — a difference about the
app in front presses at that window's edge, a quiet moment beside the
hand — and each kind carries its own sigil: a small deterministic
glyph of light on a soft underglow. A press lands with a ripple, then
settles quiet: the glass reads as a field of faint runes that wake
when the hand comes near, never a crowd of blobs.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from .sim.duet import Phrase


KEEP_ACTIONS = ("express", "journal", "remark", "offer")
MAX_MARKS = 12
MERGE_RADIUS = 150.0
RECALL_NEAR = 64.0
RECALL_FAR = 820.0
SHOW_RANGE = 720.0
ATTEND_RANGE = 210.0      # hand distance at which a mark wakes fully
RIPPLE_T = 1.7            # s — the landing wavefront's run
RIPPLE_MAX = 320.0        # px — how far a press's ripple may travel

# form, rgb, rgb2, radius, life, strength, label
_KIND = {
    "learning_discovery": ("sprout", (0.55, 0.65, 1.0), (0.35, 0.8, 0.9), 34.0, 4.0, 0.36,
                           "a developing theory"),
    "learning_confirmed": ("seal", (0.60, 0.9, 0.85), (0.65, 0.7, 1.0), 42.0, 4.0, 0.38,
                           "a confirmed lesson"),
    "learning_correction": ("mend", (0.65, 0.62, 0.9), (0.4, 0.7, 0.9), 40.0, 4.0, 0.30,
                            "a reconsidered idea"),
    "learning_dream": ("constellation", (0.68, 0.55, 0.95), (0.55, 0.75, 1.0), 38.0, 65.0, 0.30,
                       "an imagined constellation"),
    "rest": ("rings", (0.55, 0.64, 0.98), (0.55, 0.64, 0.98), 76.0, 48.0, 0.34,
             "where it settled"),
    "long_dwell": ("sundial", (0.98, 0.62, 0.26), (0.98, 0.78, 0.40), 98.0, 170.0, 0.72,
                   "a long stay"),
    "rapid_switching": ("bolt", (0.62, 0.36, 1.00), (0.30, 0.88, 1.00), 56.0, 110.0, 0.78,
                        "fast switching"),
    "alternation": ("swap", (0.98, 0.42, 0.72), (0.42, 0.74, 1.00), 64.0, 130.0, 0.74,
                    "back and forth"),
    "return_visit": ("return", (1.00, 0.82, 0.42), (1.00, 0.90, 0.62), 104.0, 190.0, 0.80,
                     "something returned"),
    "familiar_absent": ("ghost", (0.48, 0.58, 0.90), (0.48, 0.58, 0.90), 96.0, 150.0, 0.55,
                        "a familiar absence"),
    "idle_after_burst": ("drip", (0.42, 0.72, 0.88), (0.42, 0.72, 0.88), 112.0, 100.0, 0.48,
                         "still after the rush"),
    "extended_idle": ("moon", (0.32, 0.46, 0.74), (0.32, 0.46, 0.74), 124.0, 140.0, 0.46,
                      "a long quiet"),
    "trace": ("trace", (0.64, 0.60, 1.00), (0.42, 0.86, 1.00), 60.0, 17.0, 0.40,
              "a line it flew"),
}
_FALLBACK = ("press", (0.72, 0.55, 0.98), (0.72, 0.55, 0.98), 84.0, 120.0, 0.6,
             "a difference")

# Kinds whose sigils keep two small motes circling — the restless ones.
_MOTES = frozenset({"bolt", "swap", "sprout"})
# Geometry presses own their anchor (the contour IS the mark); every
# other form is a sigil that may slot for space around it.
_GEOMETRY = frozenset({"trace", "constellation"})
# pulse rate, spin rate — per form, in snapshot()
_RATES = {
    "sprout": (1.5, 1.1), "seal": (1.0, 0.0), "mend": (0.9, 0.10),
    "constellation": (0.85, 0.0), "rings": (0.7, 0.0),
    "sundial": (1.1, 0.08), "bolt": (2.2, 1.45), "swap": (1.4, 0.9),
    "return": (1.15, 0.20), "ghost": (0.8, 0.04), "drip": (0.6, 0.0),
    "moon": (0.55, 0.0), "trace": (0.9, 0.0), "press": (1.25, 0.0),
    # legacy form names — callers that hand-assemble blooms still work
    "spark": (2.5, 1.45), "sink": (0.55, 0.0), "ring": (1.15, 0.22),
    "hollow": (0.9, 0.0), "pool": (1.25, 0.0),
}

# Difference kinds that read as "the window in front did something" —
# their marks press at that window's edge when it is known.
SITE_WINDOW_KINDS = frozenset({
    "long_dwell", "rapid_switching", "alternation",
    "return_visit", "familiar_absent"})
# Difference kinds about the hand going quiet — they press where the
# hand was, not on the creature.
SITE_HAND_KINDS = frozenset({"idle_after_burst", "extended_idle"})


def _spec(kind: str):
    return _KIND.get(kind, _FALLBACK)


def _sig_seed(signature) -> int:
    """A small deterministic integer from a signature — the same
    noticing keeps the same mark's face."""
    seed = 0
    for ch in str(signature):
        seed = (seed * 131 + ord(ch)) & 0xFFFFFFFF
    return seed


def focused_edge(rect, ref, offset: float = 30.0):
    """The point just outside a window rect's border nearest `ref`.

    A mark pressed here sits on the border of the thing that was
    noticed — outside the content, unmistakably of it."""
    if rect is None or ref is None:
        return None
    try:
        l, t, r, b = (float(rect.left), float(rect.top),
                      float(rect.right), float(rect.bottom))
    except (AttributeError, TypeError, ValueError):
        return None
    if r - l < 60.0 or b - t < 40.0:
        return None
    rx, ry = float(ref[0]), float(ref[1])
    cx = min(max(rx, l), r)
    cy = min(max(ry, t), b)
    cands = ((l - offset, cy), (r + offset, cy),
             (cx, t - offset), (cx, b + offset))
    return min(cands, key=lambda p: (p[0] - rx) ** 2 + (p[1] - ry) ** 2)


def difference_site(kind, *, cursor=None, focused=None, body=None):
    """Where a kept difference presses.

    Window-family kinds press at the focused window's nearest edge —
    the mark sits beside the app that earned it. Quiet-family kinds
    press beside the hand's resting place. Everything else presses at
    the creature, the noticer itself. Falls back gracefully when a
    better site is unknown."""
    cur = _finite_point(cursor)
    ref = cur or _finite_point(body)
    if kind in SITE_WINDOW_KINDS:
        edge = focused_edge(focused, ref)
        if edge is not None:
            return edge
        if cur is not None:
            return cur
    elif kind in SITE_HAND_KINDS and cur is not None:
        return cur
    return _finite_point(body) or cur


def _clean_fact(text) -> str:
    if not isinstance(text, str):
        return ""
    kept = []
    for ch in text:
        kept.append(ch if ch.isprintable() and ch not in "\r\n\t" else " ")
    return " ".join("".join(kept).split())[:180]


def _memory_text(item) -> str:
    """A mark's words: its handle plus the fact it carries."""
    label = str(item.label or "an impression")
    fact = _clean_fact(item.fact)
    if fact and fact.lower() != label.lower():
        return f"{label} — {fact}"
    return label


def _hint_line(verb, item) -> str:
    text = f"{verb} · {item.label}"
    fact = _clean_fact(item.fact)
    if fact and fact.lower() != str(item.label).lower():
        text += " — " + fact
    return text[:140]


def _finite_point(pos):
    if pos is None:
        return None
    try:
        x = float(pos[0])
        y = float(pos[1])
    except (TypeError, ValueError, IndexError):
        return None
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    return x, y


@dataclass
class Impression:
    id: int
    kind: str
    x: float
    y: float
    born: float
    life: float
    strength: float
    signature: str
    fact: str
    form: str
    rgb: tuple
    rgb2: tuple
    radius: float
    label: str
    points: object = None           # trace/constellation: offsets from (x, y)
    tube: object = None             # trace/constellation: precomputed patch
    phrase: Phrase | None = None    # bounded, read-only session contour

    def age(self, now: float) -> float:
        return float(now) - self.born

    def presence(self, now: float) -> float:
        age = self.age(now)
        if age < 0.0 or age >= self.life or self.life <= 0.0:
            return 0.0
        fade_in = 0.42 + 0.58 * min(1.0, age / 0.8)
        tail = max(5.0, self.life * 0.30)
        fade_out = min(1.0, (self.life - age) / tail)
        return self.strength * fade_in * fade_out

    def alive(self, now: float) -> bool:
        age = self.age(now)
        return 0.0 <= age < self.life


class Glass:
    """Session book of impressions. One creature, one glass."""

    def __init__(self, enabled: bool = True):
        self.enabled = bool(enabled)
        self.visual = 1.0
        self.items: list[Impression] = []
        self.now = 0.0
        self._next_id = 1
        self._rest_open = True
        self._shared_id = None
        self._shared_born = -1.0
        self._shared_until = -1.0
        self._pointed_id = None
        self._spoken_id = None
        self._spoken_text = ""
        self._spoken_until = -1.0
        self._attention = None   # the hand's point — marks near it wake
        self.bounds = None       # duck-typed .contains(x, y, margin)

    def clear(self) -> None:
        self.items.clear()
        self._rest_open = True
        self._shared_id = None
        self._shared_until = -1.0
        self._pointed_id = None
        self._spoken_id = None
        self._spoken_text = ""
        self._spoken_until = -1.0
        self._attention = None

    def set_attention(self, pos) -> None:
        """Where the hand is, or None. The glass is quiet at rest and
        wakes near attention — the noticing notices being noticed."""
        self._attention = _finite_point(pos)

    def point(self, mark_id) -> None:
        """The creature is showing this mark to the hand — the bloom
        beckons, and the mark stays circle-able from a step farther
        than an unmarked impression."""
        self._pointed_id = mark_id

    def gesture_targets(self, pos):
        """Only live, visible, nearby marks can be addressed by the hand."""
        point = _finite_point(pos)
        if not self.enabled or self.visual <= 0.02 or point is None:
            return []
        return [(item.id, item.x, item.y) for item in self.items
                if item.presence(self.now) > 0.12 and
                math.hypot(item.x - point[0], item.y - point[1]) <=
                (760.0 if item.id == self._pointed_id else SHOW_RANGE)]

    def rekindle(self, mark_id, t) -> bool:
        """Briefly relight an existing mark without renewing its life or fact."""
        if not self.enabled or self.visual <= 0.02:
            return False
        now = max(self.now, float(t))
        item = next((item for item in self.items if item.id == mark_id
                     and item.presence(now) > 0.12), None)
        if item is None:
            return False
        self.now = now
        self._shared_id = item.id
        self._shared_born = now
        self._shared_until = now + 3.2
        self.note_spoken(item.id, now)
        return True

    def note_spoken(self, mark_id, now=None, *, label="", fact="",
                    duration=60.0) -> None:
        """Record the mark a call just spoke for.

        The shared bloom's window is seconds, but a question about what
        was remembered may come much later — the last spoken mark's
        words stay explainable long after the glow settles."""
        now = self.now if now is None else float(now)
        item = next((it for it in self.items if it.id == mark_id), None)
        if item is not None:
            text = _memory_text(item)
        else:
            fact = _clean_fact(fact)
            label = _clean_fact(label)
            if fact and label and fact.lower() != label.lower():
                text = f"{label} — {fact}"
            else:
                text = fact or label
        if not text:
            return
        self._spoken_id = mark_id
        self._spoken_text = text[:240]
        self._spoken_until = now + max(1.0, float(duration))

    def explain_memory(self) -> str:
        """The mark most worth answering for — being shared or shown,
        else the one most recently spoken of. Empty when none."""
        if not self.enabled:
            return ""
        item = self._shared_impression()
        if item is None:
            item = next((it for it in self.items
                         if it.id == self._pointed_id
                         and it.presence(self.now) > 0.12), None)
        if item is not None:
            return _memory_text(item)
        if self._spoken_text and self.now < self._spoken_until:
            return self._spoken_text
        return ""

    def _shared_impression(self):
        if not self.enabled or self.visual <= 0.02 or self.now >= self._shared_until:
            return None
        return next((item for item in self.items if item.id == self._shared_id
                     and item.alive(self.now)), None)

    def shared_target(self):
        item = self._shared_impression()
        return None if item is None else np.array([item.x, item.y], dtype=float)

    def shared_impression(self) -> Impression | None:
        """The live rekindled mark, including its session-only contour."""
        return self._shared_impression()

    def observe(self, *, t: float, dt: float, state: str, pos, rest_age: float,
                perched: bool) -> None:
        """Advance the clock and maybe press a rest mark.

        `t` is the simulation clock. A rest mark is one per resting
        episode, after the body has actually settled.
        """
        self.now = float(t)
        self.items = [item for item in self.items if item.alive(self.now)]
        if state != "REST":
            self._rest_open = True
            return
        if not self.enabled:
            return
        point = _finite_point(pos)
        if point is None:
            return
        settled = float(rest_age) >= 2.4 or (bool(perched) and float(rest_age) >= 1.1)
        if not settled or not self._rest_open:
            return
        self._rest_open = False
        spec = _spec("rest")
        self._place("rest", point, self.now, strength=spec[5], life=spec[4],
                    signature="rest", fact="")

    def press_difference(self, *, category, action, score, fact, signature, pos, t) -> bool:
        """Press a mark for a decision the pipeline already kept.

        Returns False when the action was only recorded or ignored, the
        glass is off, or the position is unusable.
        """
        if not self.enabled:
            return False
        if action not in KEEP_ACTIONS:
            return False
        point = _finite_point(pos)
        if point is None:
            return False
        kind = category if isinstance(category, str) and category else "difference"
        if kind not in _KIND:
            kind = "difference"
        spec = _spec(kind)
        try:
            scored = float(score)
        except (TypeError, ValueError):
            scored = 0.55
        if not math.isfinite(scored):
            scored = 0.55
        scored = max(0.0, min(1.0, scored))
        strength = min(1.0, spec[5] * (0.72 + 0.40 * scored))
        life = spec[4] * (0.75 + 0.35 * scored)
        sig = signature if isinstance(signature, str) and signature else kind
        self.now = max(self.now, float(t))
        self._place(kind, point, float(t), strength=strength, life=life,
                    signature=sig[:80], fact=_clean_fact(fact))
        return True

    def press_trace(self, points, t, *, warm=False, label=None,
                    phrase: Phrase | None = None) -> bool:
        """The ghost — press the contour of a line about to be flown.

        A traded line stays faintly legible while the creature still
        flies it: the hand can see the very contour it is asked to
        answer, and even circle back to rekindle it. `warm` marks a
        motif return — the remembered line wears a warmer light.
        `label` names the pressing for the Nest; the fact stays plain.
        A valid `phrase` is copied into bounded, read-only session memory.
        Missing or invalid phrase metadata leaves a purely visual mark.
        """
        if not self.enabled:
            return False
        pts = np.asarray(points, dtype=float)
        if (pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 4
                or not np.isfinite(pts).all()):
            return False
        ax, ay = float(pts[:, 0].mean()), float(pts[:, 1].mean())
        rel = pts - np.array([ax, ay])
        reach = float(np.linalg.norm(rel, axis=1).max())
        if reach < 40.0 or reach > 900.0:
            return False
        self.now = max(self.now, float(t))
        spec = _spec("trace")
        tint = ((0.98, 0.72, 0.42), (1.00, 0.88, 0.60)) if warm else None
        fact = "the line that came back" if warm else "a line it flew"
        self._place("trace", (ax, ay), float(t), strength=spec[5],
                    life=(21.0 if warm else spec[4]), signature="trace",
                    fact=fact, label=fact if label is None else label,
                    points=rel, radius=reach + 46.0, tint=tint,
                    phrase=_remember_phrase(phrase))
        return True

    def press_constellation(self, pos, t, *, fact="",
                            signature="learning_dream", nodes=None) -> bool:
        """Press an imagined constellation — a learning dream made visible.

        The star layout is derived deterministically from the signature
        when `nodes` is not given, so the same dream returns the same
        small sky and no rng is consumed. Session-only, like every mark.
        """
        if not self.enabled:
            return False
        point = _finite_point(pos)
        if point is None:
            return False
        if nodes is None:
            seed = 0
            for ch in str(signature):
                seed = (seed * 131 + ord(ch)) & 0xFFFFFFFF
            count = 3 + seed % 3                 # 3–5 stars
            s = seed or 1
            ang = (seed % 360) * math.pi / 180.0
            nodes = []
            for _i in range(count):
                s = (s * 1103515245 + 12345) & 0x7FFFFFFF
                reach = 22.0 + (s % 100) / 100.0 * 26.0
                s = (s * 1103515245 + 12345) & 0x7FFFFFFF
                turn = ((s % 1000) / 1000.0 - 0.5) * 2.2
                ang += (2.0 * math.pi / count) + turn
                nodes.append((math.cos(ang) * reach, math.sin(ang) * reach))
        pts = np.asarray(nodes, dtype=float)
        if (pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 3
                or not np.isfinite(pts).all()):
            return False
        self.now = max(self.now, float(t))
        spec = _spec("learning_dream")
        reach = float(np.linalg.norm(pts, axis=1).max())
        self._place("learning_dream", point, float(t), strength=spec[5],
                    life=spec[4], signature=str(signature)[:80],
                    fact=_clean_fact(fact), points=pts,
                    radius=max(48.0, reach + 30.0))
        return True

    def recall_target(self, pos):
        """A difference mark worth looking back at, or None.

        Rest marks are the haunt map's job. Standing on a mark is not
        a look — the light is already in it. Far marks wait.
        """
        shared = self.shared_target()
        if shared is not None:
            return shared
        point = _finite_point(pos)
        if point is None:
            return None
        px, py = point
        best = None
        best_p = 0.12
        for item in self.items:
            if item.kind == "rest":
                continue
            presence = item.presence(self.now)
            if presence <= best_p:
                continue
            dist = math.hypot(item.x - px, item.y - py)
            if dist < RECALL_NEAR or dist > RECALL_FAR:
                continue
            best = item
            best_p = presence
        if best is None:
            return None
        return np.array([best.x, best.y], dtype=np.float64)

    def hint(self) -> str:
        """Short Nest header phrase. Empty when only rest marks remain."""
        shared = self._shared_impression()
        if shared is not None:
            return _hint_line("Remembering", shared)
        pointed = next((item for item in self.items
                        if item.id == self._pointed_id), None)
        if pointed is not None and pointed.presence(self.now) > 0.12:
            return _hint_line("Showing", pointed)
        latest = self._latest_difference()
        if latest is None:
            return ""
        return "Impression · " + latest.label

    def line(self) -> str:
        n = len(self.items)
        if n == 0:
            return "The glass is clear." if self.enabled else "Impressions are off."
        latest = max(self.items, key=lambda item: item.born)
        noun = "impression" if n == 1 else "impressions"
        text = f"{n} {noun} on the glass. The latest is {latest.label}."
        if not self.enabled:
            text = "Impressions are off. " + text
        return text[:280]

    def snapshot(self) -> dict:
        visual = float(np.clip(self.visual, 0.0, 1.0))
        shared = self._shared_impression()
        shared_gain = 0.0 if shared is None else math.sin(
            math.pi * max(0.0, min(1.0, (self.now - self._shared_born) / 3.2)))
        att = self._attention
        blooms = []
        stain = np.zeros(3, dtype=np.float64)
        stain_w = 0.0
        diff_w = 0.0
        for item in self.items:
            presence = item.presence(self.now)
            if presence <= 0.0:
                continue
            age = item.age(self.now)
            rate, spin_rate = _RATES.get(item.form, (1.25, 0.0))
            pulse = 0.88 + 0.12 * math.sin(age * rate + item.id * 0.7)
            alpha = presence * visual * pulse
            is_shared = shared is item
            if is_shared:
                alpha = min(0.95, alpha + 0.40 * shared_gain * visual)
            elif item.id == self._pointed_id:
                # the creature is showing this one — a beckoning shimmer
                alpha = min(0.92, alpha + 0.22 * visual *
                            (0.5 + 0.5 * math.sin(self.now * 4.5)))
            if alpha > 0.02 and visual > 0.02:
                # the hand's nearness wakes a mark — quiet field until
                # noticed, never noise
                hot = 0.0
                if att is not None:
                    h = 1.0 - math.hypot(item.x - att[0],
                                         item.y - att[1]) / ATTEND_RANGE
                    if h > 0.0:
                        hot = h * h * (3.0 - 2.0 * h)
                bloom = {
                    "x": item.x,
                    "y": item.y,
                    "rgb": item.rgb,
                    "rgb2": item.rgb2,
                    "form": item.form,
                    "kind": item.kind,
                    "radius": item.radius,
                    "alpha": alpha,
                    "age": age,
                    "hot": hot,
                    "tw": age * 2.2 + item.id * 1.7,
                    "spin": age * spin_rate + item.id,
                }
                if item.id == self._pointed_id:
                    bloom["pointed"] = True
                if is_shared:
                    bloom["shared"] = True
                if item.tube is not None:
                    bloom["tube"] = item.tube
                if item.form in _GEOMETRY and \
                        item.points is not None:
                    bloom["points"] = item.points + np.array(
                        [item.x, item.y])
                blooms.append(bloom)
            if item.kind == "rest":
                if diff_w <= 0.0:
                    stain += np.array(item.rgb) * presence
                    stain_w += presence * 0.22
            else:
                stain += np.array(item.rgb) * presence
                stain_w += presence
                diff_w += presence
        weight = 0.0
        color = (0.0, 0.0, 0.0)
        if stain_w > 1e-4:
            color = tuple(float(c) for c in (stain / stain_w))
            cap = 0.40 if diff_w > 0.0 else 0.10
            weight = min(cap, (0.55 if diff_w > 0.0 else 0.28) * stain_w) * visual
        if shared is not None:
            color = shared.rgb
            weight = max(weight, (0.16 + 0.26 * shared_gain) * visual)
        return {
            "stain": color,
            "weight": float(weight),
            "blooms": blooms,
            "count": len(self.items),
        }

    def _latest_difference(self):
        found = [item for item in self.items
                 if item.kind != "rest" and item.presence(self.now) > 0.08]
        if not found:
            return None
        return max(found, key=lambda item: item.born)

    def _slot(self, x, y, radius):
        """A clear place near the anchor for a new mark.

        Golden-angle walk out from the press point: a mark never
        stacks on a live one, lands under the hand, or drifts past the
        region's edge. Deterministic — the same scene answers the same
        way."""
        spacing = max(96.0, radius * 1.15)
        att = self._attention
        bounds = self.bounds
        live = [(it.x, it.y) for it in self.items
                if it.presence(self.now) > 0.03]

        def clear(px, py):
            if att is not None and \
                    (px - att[0]) ** 2 + (py - att[1]) ** 2 < 76.0 * 76.0:
                return False
            if bounds is not None:
                try:
                    if not bounds.contains(px, py, radius * 0.55):
                        return False
                except Exception:
                    pass
            for ix, iy in live:
                if (ix - px) ** 2 + (iy - py) ** 2 \
                        < (spacing * 0.82) ** 2:
                    return False
            return True

        if clear(x, y):
            return x, y
        for k in range(1, 28):
            ang = k * 2.399963229728653      # golden angle
            rad = spacing * 0.62 * math.sqrt(k)
            px = x + rad * math.cos(ang)
            py = y + rad * math.sin(ang)
            if clear(px, py):
                return px, py
        return x, y

    def _place(self, kind, point, t, *, strength, life, signature, fact,
               points=None, radius=None, tint=None, label=None,
               phrase: Phrase | None = None) -> None:
        x, y = point
        spec = _spec(kind)
        for item in self.items:
            if item.signature != signature:
                continue
            if math.hypot(item.x - x, item.y - y) > MERGE_RADIUS:
                continue
            item.x = item.x * 0.65 + x * 0.35
            item.y = item.y * 0.65 + y * 0.35
            item.born = t
            item.life = life
            item.strength = min(1.0, max(item.strength, strength))
            if fact:
                item.fact = fact
            if points is not None:
                # A trace owns its anchor: merging re-centers it on the
                # new line rather than sliding between the two.
                item.x, item.y = x, y
                item.points = np.asarray(points, dtype=float)
                item.phrase = phrase  # replacement geometry replaces its song too
                if radius is not None:
                    item.radius = float(radius)
                item.tube = _render_patch(item.form, item.points,
                                          item.radius)
            if tint is not None:
                item.rgb, item.rgb2 = tuple(tint[0]), tuple(tint[1])
            if label is not None:
                item.label = label
            return
        while len(self.items) >= MAX_MARKS:
            victim = min(self.items, key=lambda item: item.presence(self.now))
            self.items.remove(victim)
        form, rgb, rgb2, spec_radius, _life, _strength, spec_label = spec
        if tint is not None:
            rgb, rgb2 = tint
        eff_radius = float(radius if radius is not None else spec_radius)
        if points is None:
            # a sigil finds clear glass near its anchor — the field
            # reads as scattered runes, never a stacked smudge
            x, y = self._slot(x, y, eff_radius)
        item = Impression(
            id=self._next_id, kind=kind, x=x, y=y, born=t, life=float(life),
            strength=float(strength), signature=signature, fact=fact,
            form=form, rgb=tuple(rgb), rgb2=tuple(rgb2),
            radius=eff_radius,
            label=label if label is not None else spec_label,
            points=(None if points is None
                    else np.asarray(points, dtype=float)),
            phrase=phrase,
        )
        if item.points is not None:
            item.tube = _render_patch(item.form, item.points, item.radius)
        else:
            item.tube = _render_glyph(item.form, _sig_seed(item.signature),
                                      item.radius)
        self.items.append(item)
        self._next_id += 1


def _remember_phrase(phrase):
    """Retain only the fixed-size contour form used by the duet reader."""
    from .sim.duet import Phrase

    if not isinstance(phrase, Phrase):
        return None
    try:
        points = np.asarray(phrase.points)
        if points.shape != (49, 2):
            return None
        points = np.array(points, dtype=float, copy=True)
        seconds = float(phrase.seconds)
    except (TypeError, ValueError, OverflowError):
        return None
    if not np.isfinite(points).all():
        return None
    if not math.isfinite(seconds) or not 0.65 <= seconds <= 3.5:
        return None
    points.setflags(write=False)
    return Phrase(points, seconds)


def expand_bounds(bbox, center, blooms, max_w: int, max_h: int, quantize: int = 16):
    """Union a trail box with nearby blooms, anchored on the creature.

    Blooms farther than SHOW_RANGE stay in the book and off this surface.
    No nearby bloom leaves `bbox` untouched, including None.
    """
    point = _finite_point(center)
    if point is None:
        return bbox
    cx, cy = point
    near = []
    reach = []
    for bloom in blooms or []:
        bp = _finite_point((bloom.get("x"), bloom.get("y")))
        if bp is None:
            continue
        if math.hypot(bp[0] - cx, bp[1] - cy) <= SHOW_RANGE:
            near.append(bp)
            # A drawn form reaches past its anchor: a trace's tube
            # extends to its contour, a sigil to its halo and ripple.
            r = float(bloom.get("radius") or 0.0)
            reach.append(min(940.0, r) + 96.0 if r > 96.0 else 116.0)
    if not near:
        return bbox
    xs = [cx] + [p[0] for p in near]
    ys = [cy] + [p[1] for p in near]
    pads = [108.0] + reach
    if bbox is not None:
        x0, y0, w, h = bbox
        xs.extend((x0, x0 + w))
        ys.extend((y0, y0 + h))
        pads.extend((108.0, 108.0))
    q = max(4, int(quantize))
    x_min = min(x - p for x, p in zip(xs, pads))
    x_max = max(x + p for x, p in zip(xs, pads))
    y_min = min(y - p for y, p in zip(ys, pads))
    y_max = max(y + p for y, p in zip(ys, pads))
    qx0 = int(math.floor(x_min / q) * q)
    qy0 = int(math.floor(y_min / q) * q)
    qx1 = int(math.ceil(x_max / q) * q)
    qy1 = int(math.ceil(y_max / q) * q)
    w = max(q * 4, qx1 - qx0)
    h = max(q * 4, qy1 - qy0)
    max_w = int(max_w)
    max_h = int(max_h)
    if w > max_w:
        qx0 = int(math.floor((cx - max_w * 0.5) / q) * q)
        w = max_w
    if h > max_h:
        qy0 = int(math.floor((cy - max_h * 0.5) / q) * q)
        h = max_h
    return (qx0, qy0, int(w), int(h))


def _disc(xs, ys, x, y, sigma):
    dx = xs - x
    dy = ys - y
    sig2 = max(sigma * sigma, 1.0)
    return np.exp(-(dx * dx + dy * dy) / (2.0 * sig2))


def _render_tube(points, radius):
    """Precompute a trace's luminance patch, centered on its anchor.

    The pressed contour is static, so its field is rendered once — a
    uniform-arc string of soft splats along the line plus a faint pool
    at the heart — and each frame's composite gathers from the patch
    instead of re-splatting sixty gaussians.
    """
    pts = np.asarray(points, dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 2:
        return None
    seg = np.hypot(np.diff(pts[:, 0]), np.diff(pts[:, 1]))
    total = float(seg.sum())
    if not np.isfinite(total) or total < 1.0:
        return None
    n = int(np.clip(total / 11.0, 12, 56))
    acc = np.concatenate(([0.0], np.cumsum(seg)))
    d = np.linspace(0.0, total, n)
    idx = np.clip(np.searchsorted(acc, d) - 1, 0, len(seg) - 1)
    u = (d - acc[idx]) / np.maximum(seg[idx], 1e-6)
    sx = pts[idx, 0] + (pts[idx + 1, 0] - pts[idx, 0]) * u
    sy = pts[idx, 1] + (pts[idx + 1, 1] - pts[idx, 1]) * u
    side = int(math.ceil(radius)) * 2 + 18
    half = side / 2.0
    gy, gx = np.mgrid[0:side, 0:side].astype(np.float32)
    gx -= half - 0.5
    gy -= half - 0.5
    F = np.zeros((side, side), dtype=np.float32)
    sig = max(6.5, float(radius) * 0.045)
    s2 = 2.0 * sig * sig
    for px, py in zip(sx, sy):
        F += np.exp(-((gx - px) ** 2 + (gy - py) ** 2) / s2)
    core = max(radius * 0.34, 10.0)
    F += 0.30 * np.exp(-(gx * gx + gy * gy) / (2.0 * core * core))
    peak = float(F.max())
    if peak > 1e-6:
        F /= peak
    return F


def _render_constellation(points, radius):
    """Precompute a constellation's luminance patch, centered on anchor.

    Three to five star knots joined by thin filaments — an imagined
    asterism pressed once and then gathered like a trace's tube, so a
    dream twinkles on the glass without per-frame splatting.
    """
    pts = np.asarray(points, dtype=float)
    if (pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 3
            or not np.isfinite(pts).all()):
        return None
    side = int(math.ceil(radius)) * 2 + 18
    half = side / 2.0
    gy, gx = np.mgrid[0:side, 0:side].astype(np.float32)
    gx -= half - 0.5
    gy -= half - 0.5
    F = np.zeros((side, side), dtype=np.float32)
    # filaments: soft splats along the segments joining the stars
    f2 = 2.0 * 2.1 * 2.1
    for i in range(len(pts) - 1):
        ax, ay = float(pts[i, 0]), float(pts[i, 1])
        bx, by = float(pts[i + 1, 0]), float(pts[i + 1, 1])
        n = max(2, int(math.hypot(bx - ax, by - ay) / 7.0))
        for u in np.linspace(0.0, 1.0, n):
            px, py = ax + (bx - ax) * u, ay + (by - ay) * u
            F += 0.42 * np.exp(-((gx - px) ** 2 + (gy - py) ** 2) / f2)
    # star cores: bright knots with a soft halo; earlier stars brighter
    for i, (px, py) in enumerate(pts):
        w = 1.0 - 0.12 * i
        F += w * np.exp(-((gx - px) ** 2 + (gy - py) ** 2)
                        / (2.0 * 3.4 * 3.4))
        F += 0.22 * w * np.exp(-((gx - px) ** 2 + (gy - py) ** 2)
                               / (2.0 * 9.5 * 9.5))
    # a faint pool at the heart so the asterism sits on the glass
    core = max(float(radius) * 0.30, 9.0)
    F += 0.20 * np.exp(-(gx * gx + gy * gy) / (2.0 * core * core))
    peak = float(F.max())
    if peak > 1e-6:
        F /= peak
    return F


def _render_patch(form, points, radius):
    """The static luminance patch for a pressed geometry, built once."""
    if form == "constellation":
        return _render_constellation(points, radius)
    return _render_tube(points, radius)


# ---------------------------------------------------------------------------
# Sigils — deterministic SDF glyphs, one face per kind
# ---------------------------------------------------------------------------
def _sd_seg(px, py, ax, ay, bx, by):
    vx, vy = bx - ax, by - ay
    l2 = vx * vx + vy * vy
    if l2 < 1e-9:
        return np.hypot(px - ax, py - ay)
    u = np.clip(((px - ax) * vx + (py - ay) * vy) / l2, 0.0, 1.0)
    return np.hypot(px - (ax + vx * u), py - (ay + vy * u))


def _sd_path(px, py, pts, closed=False):
    d = None
    pairs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    if closed:
        pairs.append((pts[-1], pts[0]))
    for (ax, ay), (bx, by) in pairs:
        dd = _sd_seg(px, py, ax, ay, bx, by)
        d = dd if d is None else np.minimum(d, dd)
    return d


def _sd_ring(px, py, cx, cy, r):
    return np.abs(np.hypot(px - cx, py - cy) - r)


def _sd_arc(px, py, cx, cy, r, a0, a1):
    """Distance to a circle arc swept CCW from a0 to a1 (radians)."""
    span = (a1 - a0) % (2.0 * np.pi)
    if span <= 1e-6:
        span = 2.0 * np.pi
    off = (np.arctan2(py - cy, px - cx) - a0) % (2.0 * np.pi)
    d_ring = _sd_ring(px, py, cx, cy, r)
    e0 = np.hypot(px - (cx + r * np.cos(a0)), py - (cy + r * np.sin(a0)))
    e1 = np.hypot(px - (cx + r * np.cos(a1)), py - (cy + r * np.sin(a1)))
    return np.where(off <= span, d_ring, np.minimum(e0, e1))


def _line(F, d, gain=1.0, core=1.45, halo=5.8):
    """A stroke of light: crisp core with a short halo already in it."""
    F += gain * (np.exp(-(d * d) / (2.0 * core * core))
                 + 0.34 * np.exp(-(d * d) / (2.0 * halo * halo)))


def _dot(F, px, py, cx, cy, r, gain=1.0):
    F += gain * np.exp(-((px - cx) ** 2 + (py - cy) ** 2)
                       / (2.0 * r * r))


def _arrow(F, px, py, tip, dir_angle, size):
    """Two barbs meeting at `tip`, pointing along `dir_angle`."""
    bx = tip[0] - math.cos(dir_angle) * size
    by = tip[1] - math.sin(dir_angle) * size
    nx, ny = -math.sin(dir_angle), math.cos(dir_angle)
    for s in (-1.0, 1.0):
        _line(F, _sd_seg(px, py,
                         bx + nx * size * 0.55 * s,
                         by + ny * size * 0.55 * s,
                         tip[0], tip[1]), gain=0.95)


def _render_glyph(form, seed, radius):
    """The static luminance patch for a sigil, built once at press.

    Each kind presses its own small glyph of light — a sundial for a
    long stay, a bolt for fast switching, a crescent for a long quiet.
    The face is deterministic from the mark's signature, so the same
    noticing keeps the same tilt; orientation lives in the seed, never
    in a random draw.
    """
    g = max(12.0, float(radius) * 0.62)         # glyph extent
    side = int(math.ceil(float(radius) * 2.0)) + 16
    half = side / 2.0
    gy, gx = np.mgrid[0:side, 0:side].astype(np.float32)
    px = gx - (half - 0.5)
    py = gy - (half - 0.5)
    F = np.zeros((side, side), dtype=np.float32)
    # deterministic tilt from the signature, in the form's comfort arc
    tilt_span = {"sprout": 0.5, "seal": 0.2, "mend": math.pi,
                 "bolt": 0.6, "swap": 0.35, "return": 0.7,
                 "drip": 0.4, "moon": 0.9, "press": 0.9}.get(form, 0.0)
    rot = (((seed >> 8) % 1000) / 1000.0 - 0.5) * 2.0 * tilt_span
    ca, sa = math.cos(rot), math.sin(rot)
    rx = px * ca - py * sa
    ry = px * sa + py * ca

    if form == "sprout":
        _line(F, _sd_seg(rx, ry, 0.0, g * 0.55, 0.0, -g * 0.28))
        _line(F, _sd_seg(rx, ry, 0.0, -g * 0.02, g * 0.42, -g * 0.46))
        _line(F, _sd_seg(rx, ry, 0.0, -g * 0.02, -g * 0.42, -g * 0.46))
        _dot(F, rx, ry, 0.0, -g * 0.62, g * 0.10)
    elif form == "seal":
        _line(F, _sd_ring(rx, ry, 0.0, 0.0, g * 0.62))
        _line(F, _sd_path(rx, ry, [(-g * 0.30, g * 0.03),
                                   (-g * 0.06, g * 0.27),
                                   (g * 0.34, -g * 0.23)]))
    elif form == "mend":
        _line(F, _sd_arc(rx, ry, 0.0, 0.0, g * 0.62,
                         0.42, 2.0 * math.pi - 0.42))
        _dot(F, rx, ry, g * 0.62, 0.0, g * 0.10)
    elif form == "rings":
        for rr in (0.26, 0.50, 0.74):
            _line(F, _sd_ring(px, py, 0.0, 0.0, g * rr),
                  gain=(1.0 if rr == 0.74 else 0.7))
        _dot(F, px, py, 0.0, 0.0, g * 0.07)
    elif form == "sundial":
        _dot(F, px, py, 0.0, 0.0, g * 0.15)
        _line(F, _sd_ring(px, py, 0.0, 0.0, g * 0.46))
        ticks = 7 + seed % 3
        phase = (seed % 360) * math.pi / 180.0
        for k in range(ticks):
            a = phase + k * 2.0 * math.pi / ticks
            cx, sx = math.cos(a), math.sin(a)
            _line(F, _sd_seg(px, py, cx * g * 0.64, sx * g * 0.64,
                             cx * g * 0.80, sx * g * 0.80), gain=0.9)
    elif form == "bolt":
        m = -1.0 if (seed & 1) else 1.0
        _line(F, _sd_path(rx, ry, [(-0.10 * g * m, -0.72 * g),
                                   (0.22 * g * m, -0.10 * g),
                                   (-0.14 * g * m, 0.02 * g),
                                   (0.12 * g * m, 0.72 * g)]))
    elif form == "swap":
        _line(F, _sd_arc(rx, ry, 0.0, 0.0, g * 0.60,
                         math.pi * 0.16, math.pi * 0.84))
        _line(F, _sd_arc(rx, ry, 0.0, 0.0, g * 0.60,
                         math.pi * 1.16, math.pi * 1.84))
        a1 = math.pi * 0.84
        tip = (g * 0.60 * math.cos(a1), g * 0.60 * math.sin(a1))
        _arrow(F, rx, ry, tip, a1 + math.pi * 0.5, g * 0.16)
        a0 = math.pi * 1.16
        tip = (g * 0.60 * math.cos(a0), g * 0.60 * math.sin(a0))
        _arrow(F, rx, ry, tip, a0 - math.pi * 0.5, g * 0.16)
    elif form == "return":
        a0, a1 = math.pi * 0.55, math.pi * 1.95
        _line(F, _sd_arc(rx, ry, 0.0, 0.0, g * 0.60, a0, a1))
        tip = (g * 0.60 * math.cos(a0), g * 0.60 * math.sin(a0))
        _arrow(F, rx, ry, tip, a0 + math.pi * 0.5, g * 0.17)
    elif form == "ghost":
        phase = (seed % 6) * math.pi / 9.0
        for k in range(6):
            a0 = phase + k * math.pi / 3.0 + 0.24
            a1 = phase + (k + 1) * math.pi / 3.0 - 0.24
            _line(F, _sd_arc(rx, ry, 0.0, 0.0, g * 0.60, a0, a1),
                  gain=0.9)
        _line(F, _sd_ring(rx, ry, 0.0, 0.0, g * 0.10), gain=0.6)
    elif form == "drip":
        _dot(F, rx, ry, 0.0, -g * 0.52, g * 0.10)
        _line(F, _sd_arc(rx, ry, 0.0, -g * 0.52, g * 0.30,
                         math.pi * 0.14, math.pi * 0.86), gain=0.9)
        _line(F, _sd_arc(rx, ry, 0.0, -g * 0.52, g * 0.56,
                         math.pi * 0.14, math.pi * 0.86), gain=0.7)
    elif form == "moon":
        _line(F, _sd_arc(rx, ry, 0.0, 0.0, g * 0.60,
                         math.pi / 3.0, math.pi * 5.0 / 3.0))
        _line(F, _sd_arc(rx, ry, g * 0.30, 0.0, g * 0.52,
                         math.pi / 2.0, math.pi * 3.0 / 2.0), gain=0.85)
    else:  # "press" and any unknown — a small named nothing
        _line(F, _sd_path(rx, ry, [(0.0, -g * 0.55), (g * 0.55, 0.0),
                                   (0.0, g * 0.55), (-g * 0.55, 0.0)],
                          closed=True))
        _dot(F, rx, ry, 0.0, 0.0, g * 0.08)
        _line(F, _sd_ring(rx, ry, 0.0, 0.0, g * 0.82), gain=0.45)

    peak = float(F.max())
    if peak > 1e-6:
        F /= peak
    return F


def _gather(tube, xs, ys, x, y):
    """Bilinear-free gather of a mark's static patch in window space."""
    if not isinstance(tube, np.ndarray) or tube.ndim != 2:
        return None
    half = tube.shape[1] / 2.0
    ci = np.clip(np.rint(xs[0] - x + half - 0.5).astype(int),
                 0, tube.shape[1] - 1)
    ri = np.clip(np.rint(ys[:, 0] - y + half - 0.5).astype(int),
                 0, tube.shape[0] - 1)
    return tube[ri[:, None], ci[None, :]]


def _ripple_layer(bloom, xs, ys, x, y, radius):
    """The landing wavefront — every press arrives as a ripple first."""
    age = float(bloom.get("age") or 99.0)
    if age >= RIPPLE_T:
        return None
    run = min(radius * 1.9, RIPPLE_MAX)
    rr = min(radius * 0.30 + age * 90.0, run)
    width = 4.0 + 5.5 * (age / RIPPLE_T)
    dx = xs - x
    dy = ys - y
    band = np.exp(-((np.sqrt(dx * dx + dy * dy) - rr) ** 2)
                  / (2.0 * width * width))
    return (band, (1.0 - age / RIPPLE_T) * 0.62)


def _fields(bloom, xs, ys):
    """(mask, rgb, mul) layers for one bloom in window pixel space."""
    x = float(bloom["x"])
    y = float(bloom["y"])
    radius = max(8.0, float(bloom["radius"]))
    form = bloom.get("form") or "pool"
    rgb = bloom.get("rgb") or (1.0, 1.0, 1.0)
    rgb2 = bloom.get("rgb2") or rgb
    # a mark wakes as the hand nears; shown and shared marks sing
    attn = max(float(bloom.get("hot") or 0.0),
               0.85 if bloom.get("pointed") else 0.0,
               0.9 if bloom.get("shared") else 0.0)
    tw = 0.88 + 0.12 * math.sin(float(bloom.get("tw") or 0.0))

    if form in _GEOMETRY:
        gather = _gather(bloom.get("tube"), xs, ys, x, y)
        if gather is None:
            return ()
        layers = [(gather, rgb, 1.0)]
        rip = _ripple_layer(bloom, xs, ys, x, y, radius)
        if rip is not None:
            layers.append((rip[0], rgb2, rip[1]))
        return tuple(layers)

    if form == "spark":      # legacy hand-assembled blooms
        ang = float(bloom.get("spin") or 0.0)
        ox = math.cos(ang) * radius * 0.42
        oy = math.sin(ang) * radius * 0.42
        sig = radius * 0.30
        return (
            (_disc(xs, ys, x + ox, y + oy, sig), rgb, 1.0),
            (_disc(xs, ys, x - ox, y - oy, sig), rgb2, 1.0),
        )
    if form in ("ring", "hollow"):
        dx = xs - x
        dy = ys - y
        r = np.sqrt(dx * dx + dy * dy)
        band = radius * (0.16 if form == "hollow" else 0.18)
        mask = np.exp(-((r - radius * 0.58) ** 2) / (2.0 * band * band))
        return ((mask, rgb, 1.0),)
    if form in ("sink", "pool"):
        sigma = radius * (0.62 if form == "sink" else 0.46)
        return ((_disc(xs, ys, x, y, sigma), rgb, 1.0),)

    # --- sigil forms: quiet underglow + crisp pressed glyph ---------
    birth = 0.0
    age = float(bloom.get("age") or 99.0)
    if age < RIPPLE_T:
        birth = 1.0 - age / RIPPLE_T          # a fresh press shines
    dx = xs - x
    dy = ys - y
    dist = np.sqrt(dx * dx + dy * dy)
    # the press seat — a finite soft shadow the sigil is set into, so
    # a mark reads on bright desktops as well as dark ones. The seat
    # ends inside the composited patch: no hard edge, ever.
    seat = np.clip((radius * 1.30 - dist) / (radius * 0.40), 0.0, 1.0)
    seat = seat * seat * (3.0 - 2.0 * seat)
    taper = np.clip((radius * 1.35 - dist) / (radius * 0.25), 0.0, 1.0)
    layers = [
        (seat, (0.02, 0.02, 0.05), 0.26 + 0.10 * attn),
        (_disc(xs, ys, x, y, radius * 0.55) * taper, rgb,
         0.50 + 0.24 * attn),
    ]
    gather = _gather(bloom.get("tube"), xs, ys, x, y)
    if gather is not None:
        layers.append((gather, rgb2,
                       (0.44 + 0.56 * attn + 0.50 * birth) * tw))
    if bloom.get("kind") in _MOTES or form in _MOTES:
        ang = float(bloom.get("spin") or 0.0) * 1.35
        orb = radius * 0.74
        m = 0.30 + 0.40 * attn
        layers.append((_disc(xs, ys, x + math.cos(ang) * orb,
                             y + math.sin(ang) * orb, 4.6), rgb2, m))
        layers.append((_disc(xs, ys, x - math.cos(ang) * orb,
                             y - math.sin(ang) * orb, 4.6), rgb2, m))
    rip = _ripple_layer(bloom, xs, ys, x, y, radius)
    if rip is not None:
        layers.append((rip[0], rgb2, rip[1]))
    return tuple(layers)


def _over(patch, mask, rgb, alpha):
    a = np.clip(mask * float(alpha), 0.0, 1.0).astype(np.float32)
    if float(a.max()) < 0.004:
        return False
    src = np.array(rgb, dtype=np.float32) * a[..., None]
    dst = patch.astype(np.float32) * (1.0 / 255.0)
    inv = 1.0 - a
    out_rgb = src + dst[..., :3] * inv[..., None]
    out_a = a + dst[..., 3] * inv
    # out_rgb is RGB; the patch is premultiplied BGRA.
    premul_rgb = np.minimum(out_rgb, out_a[..., None])
    patch[..., 0] = np.clip(premul_rgb[..., 2] * 255.0, 0, 255).astype(np.uint8)
    patch[..., 1] = np.clip(premul_rgb[..., 1] * 255.0, 0, 255).astype(np.uint8)
    patch[..., 2] = np.clip(premul_rgb[..., 0] * 255.0, 0, 255).astype(np.uint8)
    patch[..., 3] = np.clip(out_a * 255.0, 0, 255).astype(np.uint8)
    return True


def composite_blooms(frame, origin, blooms) -> bool:
    """Composite premultiplied blooms into a BGRA frame. World origin is top-left."""
    if frame is None or not blooms:
        return False
    h, w = frame.shape[:2]
    ox, oy = float(origin[0]), float(origin[1])
    wrote = False
    for bloom in blooms:
        alpha = float(bloom.get("alpha") or 0.0)
        if alpha < 0.004:
            continue
        radius = max(8.0, float(bloom.get("radius") or 8.0))
        age = float(bloom.get("age") or 99.0)
        reach = radius * 1.15
        if bloom.get("form") in ("ring", "hollow", "sink", "constellation"):
            reach = radius * 1.45
        elif bloom.get("form") not in _GEOMETRY:
            # sigil + halo + the landing ripple's reach while young
            reach = max(radius * 1.35,
                        min(radius * 1.9, RIPPLE_MAX) + 16.0
                        if age < RIPPLE_T else radius * 1.35)
        x = float(bloom["x"]) - ox
        y = float(bloom["y"]) - oy
        x0 = max(0, int(math.floor(x - reach)))
        y0 = max(0, int(math.floor(y - reach)))
        x1 = min(w, int(math.ceil(x + reach)))
        y1 = min(h, int(math.ceil(y + reach)))
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        xs = np.arange(x0, x1, dtype=np.float32)[None, :]
        ys = np.arange(y0, y1, dtype=np.float32)[:, None]
        local = dict(bloom)
        local["x"] = x
        local["y"] = y
        patch = frame[y0:y1, x0:x1]
        for layer in _fields(local, xs, ys):
            mask, rgb = layer[0], layer[1]
            mul = layer[2] if len(layer) > 2 else 1.0
            if _over(patch, mask, rgb, alpha * mul):
                wrote = True
    return wrote
