"""The voice — Dïffy's calls are synthesized, soft, and entirely optional.

A call is a short, bounded tone phrase rendered to an in-memory WAV and
played through Windows multimedia when it is available. Nothing is recorded,
nothing is downloaded, and the vocabulary is a small fixed set of
utterance shapes parameterized by felt state. A traded line can
literally be heard: a flown contour maps to a little melody, so a
remembered motif returns as a tune, not just a shape.

Voice is opt-in — off until a person turns it on in the Nest. Quiet
mode, quiet hours, a locked session, a paused or hidden creature, a
busy desktop, and the app's own pacing all hold it. Per-kind cooldowns
and a session budget keep it sparse: a call answers a moment, it never
chatters. Rendering is pure math — deterministic given the rng — and
playback is a replaceable seam that fails silent.
"""
from __future__ import annotations

import io
import math
import time
import wave
from collections import deque

import numpy as np


SR = 22050                    # Hz — mono 16-bit render rate
MAX_CALL_S = 1.7              # no utterance is ever longer than this
_PENTA = (0, 2, 4, 7, 9)      # a gentle scale a traded line can sing in


# ------------------------------------------------------------------ synth
def _syllable(sig, syl, sr):
    """Render one syllable into the accumulator.

    A syllable is a phase-continuous frequency glide through a soft
    three-partial voice, with a small vibrato and an optional amplitude
    tremolo (the purr). Attack and release are raised cosines so no
    note ever clicks.
    """
    n = max(8, int(syl["dur"] * sr))
    ts = np.arange(n, dtype=np.float64) / sr
    f0, f1 = float(syl["f0"]), float(syl["f1"])
    f_inst = f0 + (f1 - f0) * (ts / max(syl["dur"], 1e-6))
    vib = float(syl.get("vib", 0.0))
    if vib > 0.0:
        f_inst = f_inst * (2.0 ** (vib * np.sin(2 * math.pi * 5.4 * ts)
                                   / 12.0))
    phase = 2.0 * math.pi * np.cumsum(f_inst) / sr
    bright = float(np.clip(syl.get("bright", 0.5), 0.0, 1.0))
    tone = (np.sin(phase) + bright * 0.45 * np.sin(2.0 * phase)
            + bright * bright * 0.16 * np.sin(3.0 * phase))
    am = float(syl.get("am", 0.0))
    if am > 0.0:
        tone = tone * (0.72 + 0.28 * np.sin(2.0 * math.pi * am * ts))
    a = max(2, int(syl.get("attack", 0.012) * sr))
    r = max(2, int(syl.get("release", 0.05) * sr))
    env = np.ones(n, dtype=np.float64)
    if a < n:
        env[:a] = 0.5 - 0.5 * np.cos(math.pi * np.arange(a) / a)
    if r < n:
        env[n - r:] = 0.5 + 0.5 * np.cos(math.pi * np.arange(r) / r)
    elif n <= a + r:
        env = np.minimum(env[:n], 0.5 - 0.5 *
                         np.cos(2 * math.pi * np.arange(n) / n))
    i0 = int(syl["t"] * sr)
    i1 = min(len(sig), i0 + n)
    if i1 > i0:
        sig[i0:i1] += tone[:i1 - i0] * env[:i1 - i0] * float(syl["gain"])


def render(syllables, *, volume=1.0, sr=SR):
    """Render a syllable list to 16-bit mono WAV bytes.

    Bounded: never more than MAX_CALL_S of audio, peak-normalized then
    scaled by volume so a call can approach silence but never clip.
    """
    if not syllables:
        return b""
    total = float(max(s["t"] + s["dur"] for s in syllables)) + 0.06
    total = min(total, MAX_CALL_S)
    sig = np.zeros(int(total * sr), dtype=np.float64)
    for syl in syllables:
        _syllable(sig, syl, sr)
    peak = float(np.abs(sig).max())
    if peak > 1e-6:
        sig = sig / peak
    pcm = np.clip(sig * (0.62 * max(0.0, min(1.0, float(volume)))),
                  -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(pcm16.tobytes())
    return buf.getvalue()


# ------------------------------------------------------------------ calls
def _syl(t, dur, f0, f1, gain=0.9, vib=0.0, bright=0.5, am=0.0,
         attack=0.012, release=0.05):
    return {"t": float(t), "dur": float(dur), "f0": float(f0),
            "f1": float(f1), "gain": float(gain), "vib": float(vib),
            "bright": float(bright), "am": float(am),
            "attack": float(attack), "release": float(release)}


def _chirp(feel, rng, tempo):
    """A bright short up-note — a greeting, an acknowledgment."""
    f = (720.0 + 240.0 * feel) * float(rng.uniform(0.96, 1.05))
    d = 0.10 / tempo
    return [_syl(0.0, d, f, f * 1.42, gain=0.85, vib=0.35,
                 bright=0.4 + 0.5 * feel, release=0.045),
            _syl(d * 1.15, d * 0.62, f * 1.32, f * 1.6, gain=0.5,
                 bright=0.3 + 0.4 * feel, release=0.04)]


def _coo(feel, rng, tempo):
    """Two soft notes — comfort, a small call, a shared memory."""
    f = (470.0 + 130.0 * feel) * float(rng.uniform(0.95, 1.06))
    d = 0.16 / tempo
    return [_syl(0.0, d, f, f * 0.94, gain=0.55, bright=0.25 + 0.3 * feel,
                 attack=0.02, release=0.07),
            _syl(d * 1.25, d * 1.35, f * 0.90, f * 0.80, gain=0.62,
                 bright=0.22 + 0.3 * feel, attack=0.03, release=0.10)]


def _purr(feel, rng, tempo):
    """A low sustained tremble — a sustained rest on the skin."""
    f = (170.0 + 60.0 * feel) * float(rng.uniform(0.94, 1.05))
    d = 0.55 / tempo
    return [_syl(0.0, d * 0.55, f, f * 1.05, gain=0.42, vib=0.15,
                 bright=0.28 + 0.3 * feel, am=21.0 + 6.0 * feel,
                 attack=0.05, release=0.08),
            _syl(d * 0.5, d * 0.62, f * 1.02, f * 0.9, gain=0.4, vib=0.2,
                 bright=0.25 + 0.3 * feel, am=24.0 + 6.0 * feel,
                 attack=0.04, release=0.14)]


def _phrase_profile(phrase, n):
    """A phrase's vertical profile as n pentatonic degrees — the same
    scale a melody sings in — or None when there is no real contour."""
    pts = np.asarray(getattr(phrase, "points", None), dtype=float)
    if (pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 6
            or not np.isfinite(pts).all()):
        return None
    ys = pts[:, 1]
    span = float(ys.max() - ys.min())
    if span < 1e-3:
        return None
    up = (ys.min() - ys) / span              # screen-up -> higher pitch
    idx = np.linspace(0, len(pts) - 1, n).round().astype(int)
    return [_PENTA[int(up[k] * (len(_PENTA) - 1) + 0.5)] for k in idx]


def _trill(feel, rng, tempo, phrase=None):
    """A climbing run of quick notes — delight at a faithful answer.

    Answering an echoed contour sings the line back: the degrees ride
    the drawing's own vertical profile, a fifth up and still climbing,
    so the shape the hand just made is heard instead of a stock
    arpeggio. With no contour in hand the call is exactly the plain
    one — the phrase costs no rng draws and touches no timing."""
    base = (640.0 + 200.0 * feel) * float(rng.uniform(0.95, 1.05))
    steps = 4 + int(rng.integers(0, 2))
    d = 0.062 / tempo
    prof = _phrase_profile(phrase, steps) if phrase is not None else None
    out = []
    for i in range(steps):
        if prof is None:
            f = base * (2.0 ** (_PENTA[i % len(_PENTA)] / 12.0)) * \
                (1.9 ** (i / max(1, steps - 1)))
        else:
            f = base * (2.0 ** ((prof[i] + 7.0) / 12.0)) * \
                (1.35 ** (i / max(1, steps - 1)))
        out.append(_syl(i * d * 1.08, d, f, f * 1.06,
                        gain=0.55 + 0.3 * (i / steps), vib=0.3,
                        bright=0.45 + 0.45 * feel, release=0.035))
    return out


def _warble(feel, rng, tempo):
    """A smooth gliding call — the swoop over to a calling hand."""
    f = (560.0 + 200.0 * feel) * float(rng.uniform(0.95, 1.05))
    d = 0.30 / tempo
    return [_syl(0.0, d * 0.55, f, f * 1.75, gain=0.6, vib=0.5,
                 bright=0.35 + 0.45 * feel, attack=0.025, release=0.04),
            _syl(d * 0.55, d * 0.5, f * 1.75, f * 1.28, gain=0.55,
                 vib=0.65, bright=0.4 + 0.45 * feel, attack=0.02,
                 release=0.11)]


def _yip(feel, rng, tempo):
    """A quick high squeak — a startle, spent rarely."""
    f = (1150.0 + 350.0 * feel) * float(rng.uniform(0.94, 1.08))
    d = 0.07 / tempo
    return [_syl(0.0, d, f, f * 1.55, gain=0.6, bright=0.5 + 0.4 * feel,
                 attack=0.006, release=0.03)]


def _sigh(feel, rng, tempo):
    """A slow descent — accepting distance, settling down."""
    f = (560.0 + 120.0 * feel) * float(rng.uniform(0.96, 1.04))
    d = 0.42 / tempo
    return [_syl(0.0, d, f, f * 0.62, gain=0.42, vib=0.25,
                 bright=0.18 + 0.3 * feel, attack=0.06, release=0.18)]


def _swoop(feel, rng, tempo):
    """A fast rising glide — flung free, or flying home."""
    f = (480.0 + 180.0 * feel) * float(rng.uniform(0.95, 1.06))
    d = 0.22 / tempo
    return [_syl(0.0, d * 0.72, f, f * 2.5, gain=0.55, vib=0.3,
                 bright=0.4 + 0.5 * feel, attack=0.012, release=0.03),
            _syl(d * 0.72, d * 0.45, f * 2.5, f * 1.7, gain=0.42,
                 bright=0.35 + 0.4 * feel, attack=0.015, release=0.09)]


def _murmur(feel, rng, tempo):
    """A low two-tone remark — the awareness channel's quiet voice."""
    f = (390.0 + 110.0 * feel) * float(rng.uniform(0.95, 1.05))
    d = 0.13 / tempo
    return [_syl(0.0, d, f, f * 1.08, gain=0.36, bright=0.2 + 0.3 * feel,
                 attack=0.02, release=0.05),
            _syl(d * 1.3, d * 1.1, f * 1.06, f * 0.92, gain=0.32,
                 bright=0.18 + 0.28 * feel, attack=0.025, release=0.08)]


_CALLS = {
    "chirp": _chirp,
    "coo": _coo,
    "purr": _purr,
    "trill": _trill,
    "warble": _warble,
    "yip": _yip,
    "sigh": _sigh,
    "swoop": _swoop,
    "murmur": _murmur,
}

CALL_KINDS = tuple(_CALLS) + ("melody",)

# The mark's voice color: (semitone shift, brightness delta) applied to
# a call that speaks for an impression. Rest and absence sit low and
# dark; bustle sings a step brighter. A recall sounds like the memory
# it names, while the call's own shape stays its own.
_MARK_TINT = {
    "rest":             (-3.0, -0.06),
    "long_dwell":       (-2.0, -0.04),
    "extended_idle":    (-4.0, -0.08),
    "idle_after_burst": (-1.5, -0.03),
    "familiar_absent":  (-1.0, -0.02),
    "return_visit":     ( 0.0,  0.05),
    "alternation":      ( 1.0,  0.04),
    "rapid_switching":  ( 2.0,  0.07),
    "trace":            ( 0.0,  0.02),
}


def melody_syllables(phrase, rng, *, tempo=1.0, feel=0.6, motif_age=0.0):
    """Turn a flown contour into a small tune.

    Screen height maps to pitch — the top of the line sings high — on
    a pentatonic grid so the melody stays consonant. Eleven knot samples
    of the 49-point phrase become soft notes spanning about a second;
    `tempo` stretches the song to the pace the hand actually drew. The
    line's own handedness survives: reversed contours play their notes
    in reverse order. Local turns linger; motif age gently warms the tune.
    """
    pts = np.asarray(getattr(phrase, "points", None), dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 6 or \
            not np.isfinite(pts).all():
        return None
    seconds = float(getattr(phrase, "seconds", 2.0) or 2.0)
    if not math.isfinite(seconds):
        seconds = 2.0
    knots = 11
    ys = pts[:, 1]
    span = float(ys.max() - ys.min())
    if span < 1e-3:
        return None
    up = (ys.min() - ys) / span              # screen-up -> higher pitch
    idx = np.linspace(0, len(pts) - 1, knots).round().astype(int)
    base = 74 + int(round(4.0 * feel - 2.0))  # a felt creature sings its size
    # A riff's seconds already carry its pace. Compress the reader's
    # full duration range instead of flattening every >1.5 s line to the
    # same tune length. A separate tempo override is applied only once.
    total = float(np.interp(seconds, (0.65, 3.5), (0.8, 1.5))) * \
        float(np.clip(tempo, 0.7, 1.5))
    total = min(total, MAX_CALL_S - 0.06)  # leave the renderer's release tail

    # Work on the unique loop, then restore its duplicated endpoint's
    # turning angle. This avoids a false straight seam at either end.
    closed = np.allclose(pts[0], pts[-1], rtol=0.0, atol=1e-6)
    path = pts[:-1] if closed else pts
    before = path - np.roll(path, 1, axis=0)
    after = np.roll(path, -1, axis=0) - path
    cross = before[:, 0] * after[:, 1] - before[:, 1] * after[:, 0]
    dot = np.einsum("ij,ij->i", before, after)
    curl = np.arctan2(np.abs(cross), dot)
    if closed:
        curl = np.r_[curl, curl[0]]
    else:
        curl[[0, -1]] = 0.0
    curl = curl[idx]
    weights = 0.82 + 0.36 * curl / max(float(curl.max()), 1e-9)
    durations = weights / weights.sum() * total
    starts = np.r_[0.0, np.cumsum(durations[:-1])]

    age_u = min(1.0, max(0.0, (float(motif_age) - 60.0) / 900.0))
    detune = 2.0 ** (-0.15 * age_u / 12.0)
    brightness = (0.3 + 0.4 * feel) * (1.0 - 0.15 * age_u)
    out = []
    for i, k in enumerate(idx):
        step = _PENTA[int(up[k] * (len(_PENTA) - 1) + 0.5)]
        octv = int(up[k] * 1.999)
        midi = base + step + 12 * octv
        f = 440.0 * (2.0 ** ((midi - 69) / 12.0)) * detune
        out.append(_syl(starts[i], durations[i], f, f * 1.01,
                        gain=0.34 + 0.22 * (i == knots - 1), vib=0.3,
                        bright=brightness, attack=0.02,
                        release=0.05))
    return out


def build_call(kind, *, feel=0.6, rng=None, tempo=1.0, phrase=None,
               motif_age=0.0, mark_kind=None, timbre=None):
    """Resolve an utterance into a syllable list; None means unspeakable.

    `mark_kind` colors the call with the remembered mark's mood — a
    recalled bustle sings a step brighter, a long rest a few semitones
    lower. With no mark the call is exactly the plain one: the tint
    costs no draws and touches no timing."""
    if kind == "melody":
        if phrase is None or rng is None:
            return None
        sylls = melody_syllables(phrase, rng, tempo=tempo, feel=feel,
                                 motif_age=motif_age)
    else:
        fn = _CALLS.get(kind)
        if fn is None:
            return None
        args = (float(np.clip(feel, 0.0, 1.0)),
                rng or np.random.default_rng(),
                float(np.clip(tempo, 0.6, 1.6)))
        # Only the trill reads a contour — a faithful echo sings the
        # hand's drawing back. Every other call ignores phrase.
        sylls = fn(*args, phrase=phrase) if kind == "trill" else fn(*args)
    if sylls and timbre:
        # Scale the entire utterance including rests and ramps. The same
        # contour and original random draws survive a change of voice.
        pitch = float(np.clip(timbre.get("pitch", 1.), .4, 2.))
        brightness = float(np.clip(timbre.get("brightness", 1.), .4, 2.))
        stretch = 1. / float(np.clip(timbre.get("tempo", 1.), .4, 2.))
        end = max(s["t"] + s["dur"] for s in sylls)
        stretch = min(stretch, (MAX_CALL_S - .06) / max(.001, end))
        for s in sylls:
            for field in ("t", "dur", "attack", "release"):
                s[field] *= stretch
            s["f0"] *= pitch
            s["f1"] *= pitch
            s["bright"] = min(1., s["bright"] * brightness)
    if sylls is None or mark_kind is None:
        return sylls
    semi, dbright = _MARK_TINT.get(str(mark_kind), (0.0, 0.0))
    if not semi and not dbright:
        return sylls
    mul = 2.0 ** (float(semi) / 12.0)
    return [dict(s, f0=s["f0"] * mul, f1=s["f1"] * mul,
                 bright=float(np.clip(s["bright"] + dbright, 0.0, 1.0)))
            for s in sylls]


# ------------------------------------------------------------------ output
class SoundOut:
    """Nonblocking in-memory WAV playback on Windows.

    Python winsound rejects SND_ASYNC with SND_MEMORY. Use the native
    function and own the buffer until the sound stops or is replaced.
    PlaySound has one channel per process, so pin at process scope too.
    """

    _playing = None

    def __init__(self):
        self.played = 0
        self._play = None
        try:
            import ctypes
            import winsound
            fn = ctypes.WinDLL("winmm").PlaySoundW
            fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
            fn.restype = ctypes.c_int
            self._flags = winsound.SND_ASYNC | winsound.SND_MEMORY | winsound.SND_NODEFAULT
            self._play = fn
        except (ImportError, AttributeError, OSError):
            pass
        self.alive = self._play is not None

    def play(self, wav: bytes) -> bool:
        if not self.alive or not wav:
            return False
        import ctypes
        buf = ctypes.create_string_buffer(wav)
        try:
            if not self._play(buf, None, self._flags):
                return False
        except OSError:
            self.alive = False
            return False
        SoundOut._playing = (self, buf)
        self.played += 1
        return True

    def stop(self) -> None:
        if SoundOut._playing is None or SoundOut._playing[0] is not self:
            return
        try:
            if self._play(None, None, 0):
                SoundOut._playing = None
        except OSError:
            pass


# ------------------------------------------------------------------ voice
class Voice:
    """The creature's call: gated, paced, and easy to silence.

    The brain emits *utterance intents* — small dicts drained by the app
    each frame. `say` is where consent lives: the enable switch, the
    volume, quiet mode and quiet hours, a locked or busy desktop, a
    paused or hidden creature, and the difference between a call the
    hand asked for (responsive) and one the creature started (ambient).
    Cooldowns are per kind so a frequent greeting cannot crowd out a
    rare sigh; the session budget keeps a long afternoon quiet.
    """

    GAP_S = 0.85                      # silence between any two calls
    BUDGET_S = 600.0                  # window for the session budget
    BUDGET_N = 42                     # calls allowed inside the window
    KIND_CD = {
        "chirp": 3.5, "coo": 5.0, "purr": 7.0, "trill": 4.5,
        "warble": 4.5, "yip": 16.0, "sigh": 18.0, "swoop": 5.0,
        "melody": 2.0, "murmur": 26.0,
    }
    AMBIENT_KINDS = ("coo", "sigh", "murmur")   # creature-started calls

    def __init__(self, *, enabled=False, volume=0.45, out=None,
                 rng=None, clock=None):
        self.timbre = {}
        self._sample_until = -1e9
        self.enabled = bool(enabled)
        self.volume = float(np.clip(volume, 0.0, 1.0))
        self.out = out if out is not None else SoundOut()
        self.rng = rng or np.random.default_rng()
        self.clock = clock or time.perf_counter
        self._last_at = -1e9
        self._kind_at = {}
        self._spent = deque()
        # wall-clock end of the last call that actually played — a
        # read-only shimmer hint for the creature shader, nothing more
        self._playing_until = -1e9
        self._started_at = -1e9
        self._last_kind = ""
        self._last_pitch_norm = 0.5
        self._last_bright = 0.5

    # ------------------------------------------------------------- gates
    def sample(self, kind, timbre, *, blocked):
        """Play a requested comparison. Independent of the resident's RNG,
        ambient call budget, voice shimmer and autobiographical events."""
        if (blocked or not self.enabled or self.volume <= .002 or not self.available()
                or kind not in ("chirp", "coo", "warble", "trill") or self.is_playing()):
            return False
        call = build_call(kind, timbre=timbre, rng=np.random.default_rng(1701))
        wav = render(call, volume=self.volume)
        if not self.out.play(wav):
            return False
        self._sample_until = self.clock() + (len(wav) - 44) / (2 * SR)
        return True

    def stop_sample(self):
        if self.clock() < self._sample_until:
            self.out.stop()
        self._sample_until = -1e9

    def _allowed(self, kind, ambient):
        if not self.enabled or self.volume <= 0.002:
            return False
        if not getattr(self.out, "alive", False):
            return False
        if kind not in CALL_KINDS:
            return False
        now = float(self.clock())
        if now < self._sample_until or now - self._last_at < self.GAP_S:
            return False
        if now - self._kind_at.get(kind, -1e9) < self.KIND_CD.get(kind, 5.0):
            return False
        while self._spent and now - self._spent[0] > self.BUDGET_S:
            self._spent.popleft()
        if len(self._spent) >= self.BUDGET_N:
            return False
        return True

    def say(self, kind, *, phrase=None, tempo=1.0, feel=0.6,
            blocked=False, ambient_blocked=False, ambient=None,
            motif_age=0.0, mark_kind=None):
        """Speak if every gate allows. Returns True only when a call
        actually left the creature.

        `ambient` lets an utterance carry its own intent: a kind that is
        normally an answer can be marked creature-started, meeting the
        stricter ambient gate. Nothing can mark an ambient kind back
        down to responsive."""
        ambient = (kind in self.AMBIENT_KINDS) if ambient is None \
            else (bool(ambient) or kind in self.AMBIENT_KINDS)
        if blocked or (ambient and ambient_blocked):
            return False
        if not self._allowed(kind, ambient):
            return False
        sylls = build_call(kind, feel=feel, rng=self.rng, tempo=tempo,
                           phrase=phrase, motif_age=motif_age,
                           mark_kind=mark_kind, timbre=self.timbre)
        if not sylls:
            return False
        wav = render(sylls, volume=self.volume)
        try:
            played = self.out.play(wav)
        except Exception:
            # A dead seam must never raise through the frame loop.
            try:
                self.out.alive = False
            except Exception:
                pass
            return False
        if not played:
            return False
        now = float(self.clock())
        self._last_at = now
        self._kind_at[kind] = now
        self._spent.append(now)
        dur = float(max((s["t"] + s["dur"] for s in sylls), default=0.0))
        self._playing_until = now + min(dur + 0.06, MAX_CALL_S)
        # Render-facing bookkeeping for the call now in the air: its
        # kind, its mean pitch on a normalized band, and its brightness.
        # Derived from syllables already built — no rng, no sim state.
        self._started_at = now
        self._last_kind = str(kind)
        mids = [0.5 * (s["f0"] + s["f1"]) for s in sylls]
        if mids:
            mean_f = sum(mids) / len(mids)
            self._last_pitch_norm = float(
                np.clip((mean_f - 150.0) / 1650.0, 0.0, 1.0))
            self._last_bright = float(np.clip(
                sum(float(s.get("bright", 0.5)) for s in sylls)
                / len(sylls), 0.0, 1.0))
        return True

    def drain(self, utterances, *, blocked=False, ambient_blocked=False,
              on_utterance=None):
        """Speak the queued utterance intents, oldest first.

        `on_utterance` sees each drained intent — even one the gates
        declined — so a remembered mark's words still reach the glass
        when the speaker itself stays silent."""
        spoke = 0
        while utterances:
            ut = utterances.popleft()
            if on_utterance is not None:
                try:
                    on_utterance(ut)
                except Exception:
                    pass
            if self.say(ut.get("kind"), phrase=ut.get("phrase"),
                        tempo=ut.get("tempo", 1.0),
                        feel=ut.get("feel", 0.6),
                        motif_age=ut.get("motif_age", 0.0),
                        mark_kind=ut.get("mark_kind"),
                        blocked=blocked,
                        ambient_blocked=ambient_blocked,
                        ambient=ut.get("ambient")):
                spoke += 1
        return spoke

    def hush(self):
        """Silence immediately and forget the clock — pause/hide/exit."""
        try:
            self.out.stop()
        except Exception:
            pass
        self._last_at = float(self.clock())
        self._sample_until = -1e9
        self._playing_until = -1e9
        self._started_at = -1e9
        self._last_kind = ""

    def voice_state(self, now=None):
        """The renderer's view of the call currently in the air.

        A small wall-clock dict — active flag, utterance kind, a smooth
        raised-cosine progress envelope, the call's normalized pitch and
        mean brightness — so the creature shader can ripple at the
        cadence actually being sung. Pure bookkeeping: no rng, no sim
        state, safe to ask every frame. None when nothing is playing.
        """
        try:
            if now is None:
                now = float(self.clock())
            now = float(now)
        except Exception:
            return None
        if now >= self._playing_until or now < self._started_at:
            return None
        span = max(1e-6, self._playing_until - self._started_at)
        u = min(1.0, max(0.0, (now - self._started_at) / span))
        env = math.sin(math.pi * u) ** 0.75
        return {"active": True, "kind": self._last_kind,
                "envelope": float(env), "pitch": self._last_pitch_norm,
                "bright": self._last_bright}

    def is_playing(self, now=None) -> bool:
        """True while the last emitted call is still sounding.

        Pure wall-clock bookkeeping — no rng, no sim state — so the
        renderer can ask it every frame without costing determinism.
        """
        try:
            if now is None:
                now = float(self.clock())
        except Exception:
            return False
        return float(now) < self._playing_until

    def available(self) -> bool:
        return bool(getattr(self.out, "alive", False))
