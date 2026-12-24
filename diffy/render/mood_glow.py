"""Adaptive mood coloring — felt state + heard sentiment -> palette.

Opt-in (``render.mood_coloring``, default off). When on, the orb's five
role colors stop following the configured theme and instead track two
things:

- **Mood** — the current ``DiffyMoodEngine`` state supplies a base
  palette, scaled by its intensity as it decays back toward neutral.
- **Word pressure** — sentiment cue words heard through the ears push
  channel weights (warmth / hostile / unease / somber). One mention
  *nudges* the color; repeats deepen it — a stray word can never slam the
  palette, and the pressure fades with a ~28 s half-life, so the effect
  is honest about being temporary.

Output is a smooth-lerped ``{role: rgb01}`` dict consumed through
``Rasterizer.set_palette_override`` — THEMES and the user's saved custom
palette are never touched.
"""

from __future__ import annotations

import colorsys
import math

from .theme import THEME_KEYS


def _hsl(h: float, s: float, l: float) -> tuple:
    return colorsys.hls_to_rgb(h % 1.0, min(max(l, 0.0), 1.0),
                               min(max(s, 0.0), 1.0))


def _pal(h: float, s: float = 0.9, l_deep: float = 0.18,
         l_mid: float = 0.5, l_core: float = 0.82, l_rim: float = 0.72,
         h_spark: float | None = None, l_spark: float = 0.7,
         s_spark: float = 0.95) -> dict:
    """One coherent 5-role palette off a hue — same shape every bundled
    theme uses: dark saturated base, bright body, pale-luminous core and
    rim, a small accent jump."""
    return {
        "deep":  _hsl(h, s, l_deep),
        "mid":   _hsl(h, s, l_mid),
        "core":  _hsl(h, s * 0.6, l_core),
        "rim":   _hsl(h, s * 0.45, l_rim),
        "spark": _hsl(h_spark if h_spark is not None else h + 0.08,
                      s_spark, l_spark),
    }


# Felt-state palettes — one per mood name. Neutral doubles as the
# everything-faded resting face.
MOOD_PALETTES = {
    "neutral":     _pal(0.75, s=0.80, l_mid=0.42, l_core=0.72),
    "curious":     _pal(0.52, s=0.85),
    "happy":       _pal(0.13, s=0.92, l_mid=0.52, h_spark=0.06),
    "playful":     _pal(0.83, s=0.90, h_spark=0.45),
    "mischievous": _pal(0.38, s=0.85, h_spark=0.83),
    "sleepy":      _pal(0.66, s=0.75, l_deep=0.10, l_mid=0.30,
                        l_core=0.55, l_rim=0.50, l_spark=0.5),
    "confused":    _pal(0.08, s=0.55, l_mid=0.44, h_spark=0.55),
    "thoughtful":  _pal(0.48, s=0.70, l_mid=0.44, h_spark=0.60),
    "excited":     _pal(0.97, s=0.95, l_mid=0.55, h_spark=0.08),
}

# Word-pressure palettes — what the strongest sentiment channel blends
# toward. Deliberately a little stronger than the mood set: words said
# *to* it are clearer signals than a passing mood.
CHANNEL_PALETTES = {
    "warmth":  _pal(0.95, s=0.92, l_mid=0.55, l_core=0.85, h_spark=0.07),
    "hostile": _pal(0.995, s=0.80, l_deep=0.09, l_mid=0.33,
                    l_core=0.60, l_rim=0.48, h_spark=0.03, s_spark=0.9),
    "unease":  _pal(0.72, s=0.50, l_mid=0.38, l_core=0.62,
                    l_rim=0.55, h_spark=0.55, l_spark=0.6, s_spark=0.7),
    "somber":  _pal(0.58, s=0.60, l_deep=0.10, l_mid=0.36,
                    l_core=0.58, l_rim=0.50, h_spark=0.62, s_spark=0.7),
}

# Heard word -> (channel, gain). Only words already present in
# ``mind.ears.WORD_CUES`` belong here — a word that can't be spotted
# can never press a channel.
WORD_TINT = {
    "love": ("warmth", 0.34), "like": ("warmth", 0.28),
    "beautiful": ("warmth", 0.34), "adore": ("warmth", 0.34),
    "hug": ("warmth", 0.30), "kiss": ("warmth", 0.32),
    "sweet": ("warmth", 0.30), "pretty": ("warmth", 0.30),
    "amazing": ("warmth", 0.32), "wonderful": ("warmth", 0.32),
    "friend": ("warmth", 0.28), "buddy": ("warmth", 0.28),
    "hate": ("hostile", 0.36), "stupid": ("hostile", 0.32),
    "ugly": ("hostile", 0.32), "bad": ("hostile", 0.28),
    "dumb": ("hostile", 0.32), "idiot": ("hostile", 0.34),
    "angry": ("hostile", 0.32), "annoying": ("hostile", 0.30),
    "awful": ("hostile", 0.32), "terrible": ("hostile", 0.32),
    "boring": ("hostile", 0.28),
    "scary": ("unease", 0.34), "afraid": ("unease", 0.34),
    "spooky": ("unease", 0.32), "ghost": ("unease", 0.32),
    "creepy": ("unease", 0.34), "monster": ("unease", 0.30),
    "worried": ("unease", 0.30), "nervous": ("unease", 0.30),
    "dark": ("unease", 0.26),
    "sad": ("somber", 0.32), "sorry": ("somber", 0.30),
    "lonely": ("somber", 0.32), "cry": ("somber", 0.34),
    "tired": ("somber", 0.28), "bored": ("somber", 0.28),
    "miss": ("somber", 0.26), "hurt": ("somber", 0.32),
    "sick": ("somber", 0.30),
}

WORD_HALFLIFE_S = 28.0   # channel weight half-life — pressure lingers
_MIN_CHANNEL = 0.12      # below this a channel can't tint at all
_MAX_BLEND = 0.88        # a word can recolor, never fully repaint
_LERP_RATE = 3.0         # palette chase rate (per second)


class MoodGlow:
    """Stateful mood -> palette mixer. Pure math, no IO."""

    def __init__(self):
        self.channels = {k: 0.0 for k in CHANNEL_PALETTES}
        self._cur = dict(MOOD_PALETTES["neutral"])
        self.applied = False            # currently driving the raster?
        self._last_word = ""

    # ------------------------------------------------------------ input
    def hear_word(self, word: str):
        """One spotted cue word presses its channel a little; repeats
        press harder. Unknown words are simply ignored."""
        hit = WORD_TINT.get(str(word).strip().lower())
        if hit is None:
            return
        chan, gain = hit
        self.channels[chan] = min(1.0, self.channels[chan] + gain)
        self._last_word = str(word).strip().lower()

    # ------------------------------------------------------------- tick
    def decay(self, dt: float):
        """Channel half-life — also runs while the feature is off so a
        word heard an hour ago can't recolor the orb the moment it is
        switched on."""
        k = math.exp(-dt * math.log(2.0) / WORD_HALFLIFE_S)
        for c in self.channels:
            self.channels[c] *= k

    def tick(self, now: float, dt: float, mood_name: str,
             mood_intensity: float) -> dict:
        self.decay(dt)
        mood_pal = MOOD_PALETTES.get(mood_name, MOOD_PALETTES["neutral"])
        k = max(0.0, min(1.0, mood_intensity / 0.85))
        base = _lerp_pal(MOOD_PALETTES["neutral"], mood_pal, k)
        chan = max(self.channels, key=self.channels.get)
        w = self.channels[chan]
        target = _lerp_pal(base, CHANNEL_PALETTES[chan],
                           min(_MAX_BLEND, w)) \
            if w >= _MIN_CHANNEL else base
        a = min(1.0, dt * _LERP_RATE)
        self._cur = _lerp_pal(self._cur, target, a)
        return {r: tuple(v) for r, v in self._cur.items()}

    def status(self) -> str:
        """Short honest line for the settings surface."""
        chan = max(self.channels, key=self.channels.get)
        if self.channels[chan] >= _MIN_CHANNEL:
            return f"feeling {chan}"
        return ""

    def reset(self):
        for c in self.channels:
            self.channels[c] = 0.0
        self._cur = dict(MOOD_PALETTES["neutral"])
        self._last_word = ""
        self.applied = False


def _lerp_pal(a: dict, b: dict, k: float) -> dict:
    k = max(0.0, min(1.0, k))
    return {r: tuple(float(a[r][i]) + (float(b[r][i]) - float(a[r][i])) * k
                     for i in range(3)) for r in THEME_KEYS}
