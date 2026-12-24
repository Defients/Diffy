"""The ears — ambient hearing for Dïffy. Opt-in, nothing kept.

Three layers, each degrading honestly:

  capture    — `sounddevice` (PortAudio) if it is installed; without it
               the ears simply report unavailable and everything else
               still works. The callback only pushes raw blocks onto a
               bounded queue — all analysis happens on the app's thread
               inside `poll`, so there is no locking to get wrong.
  prosody    — a pure-numpy analyzer: adaptive noise floor, voice
               activity, pitch, and spectral shape. It reads *how* a
               voice sounds (bright, tired, rising, laughing) and a few
               nonverbal vocal gestures (whistle, clap, shush, hum) —
               no speech recognition, nothing transcribed.
  keywords   — optional Vosk grammar-restricted spotting. Only the
               small cue vocabulary below can ever be emitted, and only
               when a local model folder exists in the data directory
               (<data>/vosk-model). Utterance audio is handed to the
               recognizer on close and dropped immediately after.

The microphone window in memory is ~1.5 s of features plus the open
utterance's PCM when a spotter is active. Nothing is written to disk.
Capture is suspended by the app for pause/hide/lock/quiet hours — the
same holds that silence the voice.
"""
from __future__ import annotations

import json
import math
import os
import time
from collections import deque
from dataclasses import dataclass

import numpy as np

from .contracts import AnimationIntent

SR = 16000                    # Hz — mono capture + analysis rate
FRAME = 512                   # samples per analysis frame (32 ms)
FLOOR_MIN = 6e-4              # rms — absolute noise-floor minimum
_UTT_END_FRAMES = 12          # ~390 ms of quiet closes an utterance
_UTT_MAX_FRAMES = 140         # ~4.5 s — force-close, then analyze
_UTT_MIN_FRAMES = 9           # ~290 ms — shorter openings are blips

# One bounded vocabulary. A cue word maps to the heard-kind the brain
# already understands — keywords behave exactly like vocal gestures.
# The sentiment kinds (warmth/hostile/unease/somber) additionally feed
# the mood-coloring channels via render.mood_glow.WORD_TINT.
WORD_CUES = {
    "diffy": "call", "zwoop": "call", "hello": "call", "hi": "call",
    "hey": "call", "come": "call",
    "dance": "dance", "spin": "dance", "play": "dance",
    "sleep": "sleep", "nap": "sleep", "shh": "shh",
    "good": "praise", "cute": "praise", "wow": "praise", "yes": "praise",
    "love": "warmth", "like": "warmth", "beautiful": "warmth",
    "adore": "warmth", "hug": "warmth", "kiss": "warmth",
    "sweet": "warmth", "pretty": "warmth", "amazing": "warmth",
    "wonderful": "warmth", "friend": "warmth", "buddy": "warmth",
    "hate": "hostile", "stupid": "hostile", "ugly": "hostile",
    "bad": "hostile", "dumb": "hostile", "idiot": "hostile",
    "angry": "hostile", "annoying": "hostile", "awful": "hostile",
    "terrible": "hostile", "boring": "hostile",
    "scary": "unease", "afraid": "unease", "spooky": "unease",
    "ghost": "unease", "creepy": "unease", "monster": "unease",
    "worried": "unease", "nervous": "unease", "dark": "unease",
    "sad": "somber", "sorry": "somber", "lonely": "somber",
    "cry": "somber", "tired": "somber", "bored": "somber",
    "miss": "somber", "hurt": "somber", "sick": "somber",
}
SPOTTER_WORDS = sorted(WORD_CUES) + ["[unk]"]

_KIND_INTENT = {
    "whistle": AnimationIntent.CURIOUS_HOVER,
    "clap": AnimationIntent.STARTLED_REACT,
    "shh": AnimationIntent.SLEEPY_DRIFT,
    "hum": AnimationIntent.THOUGHTFUL_IDLE,
    "laugh": AnimationIntent.HAPPY_HOP,
    "call": AnimationIntent.CURIOUS_HOVER,
    "dance": AnimationIntent.BOUNCE,
    "sleep": AnimationIntent.SLEEPY_DRIFT,
    "praise": AnimationIntent.HAPPY_HOP,
    "warmth": AnimationIntent.HAPPY_HOP,
    "hostile": AnimationIntent.STARTLED_REACT,
    "unease": AnimationIntent.CURIOUS_HOVER,
    "somber": AnimationIntent.THOUGHTFUL_IDLE,
}
_KIND_MOOD = {
    "whistle": "curious", "shh": "sleepy", "hum": "thoughtful",
    "laugh": "happy", "call": "curious", "dance": "playful",
    "sleep": "sleepy", "praise": "happy",
    "warmth": "happy", "hostile": "confused", "unease": "curious",
    "somber": "thoughtful",
}
# How long a cue kind must wait before it can be heard again (seconds).
_KIND_COOLDOWN = {
    "speech": 6.0, "laugh": 4.0, "whistle": 2.5, "clap": 1.2,
    "shh": 4.0, "hum": 5.0, "call": 3.0, "dance": 4.0, "sleep": 6.0,
    "praise": 4.0,
    # sentiment kinds cool fast — word pressure itself (mood_glow) needs
    # repeats to build, so re-hearing them quickly is the whole point
    "warmth": 1.5, "hostile": 1.5, "unease": 1.5, "somber": 1.5,
}
_LABEL = {
    "speech": "voice", "laugh": "laughter", "whistle": "a whistle",
    "clap": "a clap", "shh": "a shush", "hum": "a hum",
    "call": "a call", "dance": "the word 'dance'",
    "sleep": "the word 'sleep'", "praise": "a compliment",
    "warmth": "a kind word", "hostile": "a harsh word",
    "unease": "a spooky word", "somber": "a sad word",
}
_NOTE_PHRASE = {
    "speech": "was speaking", "laugh": "laughed", "whistle": "whistled",
    "clap": "clapped", "shh": "shushed", "hum": "hummed",
    "call": "called out", "dance": "asked for a dance",
    "sleep": "said it's time to rest", "praise": "gave a compliment",
    "warmth": "said something kind", "hostile": "said something harsh",
    "unease": "said something spooky", "somber": "said something sad",
}
_HANN = np.hanning(FRAME)


def input_devices(sd) -> list:
    """[(index, name)] of input-capable devices, deduped by name —
    Windows reports the same line once per host API. Shared by the
    ears and the music listener; empty list on any driver hiccup."""
    out, seen = [], set()
    for i, d in enumerate(sd.query_devices()):
        if int(d.get("max_input_channels", 0)) < 1:
            continue
        name = str(d.get("name", f"input {i}")).strip()
        if name in seen:
            continue
        seen.add(name)
        out.append((i, name))
    return out


@dataclass(frozen=True)
class HeardEvent:
    """One thing the ears made of the room. `kind` is a brain-level
    heard-kind; `pcm` is transient — only attached to speech events
    while a keyword spotter is active, and dropped right after."""
    kind: str
    t: float
    intensity: float = 0.5
    mood: str = ""
    intent: AnimationIntent | None = None
    word: str = ""
    pcm: bytes = b""


class ProsodyAnalyzer:
    """Stateful frame pipeline: samples in, heard-events out.

    Deterministic given the input — inject blocks in tests and the same
    events come out every time. The noise floor adapts to the room so
    the same thresholds hold on a quiet desk and next to a fan.
    """

    def __init__(self, sensitivity: float = 0.5, keep_pcm: bool = False):
        self.sensitivity = float(np.clip(sensitivity, 0.0, 1.0))
        self.keep_pcm = bool(keep_pcm)
        self.floor = 0.0025               # rms — room-noise estimate
        self._carry = np.zeros(0, dtype=np.float32)
        self._in_utt = False
        self._utt = []                    # per-frame feature dicts
        self._utt_pcm = []                # raw frames (spotter only)
        self._sil = 0
        self._suppress = 0                # transient verdict window
        self._sup_onset = 0               # onset frames inside it
        self._trans = None                # (t, level) pending clap verdict
        self._last = {}                   # kind -> t of last emission

    # ------------------------------------------------------------ feed
    def feed(self, samples, t: float) -> list[HeardEvent]:
        """Consume a float block (any length); return 0..n events."""
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        if x.size == 0:
            return []
        self._carry = np.concatenate((self._carry, x))
        out = []
        while self._carry.size >= FRAME:
            frame = self._carry[:FRAME]
            self._carry = self._carry[FRAME:]
            ev = self._frame(frame, t)
            if ev is not None:
                out.append(ev)
            t += FRAME / SR
        return out

    def _frame(self, x: np.ndarray, t: float):
        rms = float(np.sqrt(np.mean(x * x)) + 1e-12)
        # The floor tracks quiet frames fast and leaks downward slowly,
        # so a loud room raises it and a quieter hour always finds the
        # bottom again.
        if not self._in_utt:
            self.floor += (rms - self.floor) * 0.06
        self.floor = max(FLOOR_MIN, self.floor * (1.0 - 0.0004))

        feats = self._features(x, rms)
        onset = rms > self.floor * (3.2 - 1.8 * self.sensitivity) or (
            feats["purity"] > 0.40 and rms > self.floor * 2.0)

        # Transient verdict: a candidate bang gets ~100 ms to prove it
        # decayed. Sustained noise (a shush, a plosive run-in) fails the
        # decay check and falls through to the normal utterance path —
        # so "shhh" never reads as a clap.
        if self._suppress > 0:
            if onset:
                self._sup_onset += 1
            self._suppress -= 1
            if self._suppress == 0:
                cand, self._trans = self._trans, None
                if cand is not None and self._sup_onset <= 1 and \
                        self._cool("clap", t):
                    return self._emit("clap", cand[0], cand[1], pcm=None)
            return None
        if (not self._in_utt and onset and rms > self.floor * 6.0
                and rms > 0.020 and feats["flat"] > 0.30):
            self._trans = (t, self._level(rms))
            self._sup_onset = 0
            self._suppress = 3
            return None

        if self._in_utt:
            self._utt.append(feats)
            if self.keep_pcm:
                self._utt_pcm.append(x.copy())
            if onset:
                self._sil = 0
            else:
                self._sil += 1
            if self._sil >= _UTT_END_FRAMES or \
                    len(self._utt) >= _UTT_MAX_FRAMES:
                return self._close(t)
        elif onset:
            self._in_utt = True
            self._utt = [feats]
            self._utt_pcm = [x.copy()] if self.keep_pcm else []
            self._sil = 0
        return None

    # ------------------------------------------------------- features
    def _features(self, x: np.ndarray, rms: float) -> dict:
        mag = np.abs(np.fft.rfft(x * _HANN))
        tot = float(mag.sum()) + 1e-12
        freqs = np.fft.rfftfreq(FRAME, 1.0 / SR)
        centroid = float((freqs * mag).sum() / tot)
        flat = min(1.0, float(math.exp(np.log(mag + 1e-10).mean())
                              / (mag.mean() + 1e-12)))
        dom = int(np.argmax(mag[1:]) + 1)
        lo, hi = max(0, dom - 2), min(mag.size, dom + 3)
        purity = float(np.sqrt(((mag[lo:hi] ** 2).sum())
                               / ((mag ** 2).sum() + 1e-12)))
        f0 = 0.0
        if purity > 0.20 and rms > self.floor * 1.8:
            f0 = self._pitch(x)
        return {"rms": rms, "centroid": centroid, "flat": flat,
                "purity": purity, "f0": f0}

    @staticmethod
    def _pitch(x: np.ndarray) -> float:
        """Normalized-autocorrelation f0, 60–1400 Hz. 0 when unvoiced.

        Takes the first *interior* local maximum within 85% of the
        best. The global argmax lands on later period-multiples (octave
        errors), while the lag floor sits on the plain decay slope for
        low voices — both read as wild pitch jitter. A very high pitch
        whose true peak falls below the lag floor simply resolves one
        octave down, consistently."""
        c = np.correlate(x, x, mode="full")[x.size - 1:]
        if c[0] <= 1e-12:
            return 0.0
        c = c / c[0]
        lo, hi = max(1, int(SR / 1400)), min(int(SR / 60), c.size - 1)
        seg = c[lo:hi]
        if seg.size < 4:
            return 0.0
        pk = [i for i in range(1, seg.size - 1)
              if seg[i] >= seg[i - 1] and seg[i] > seg[i + 1]]
        if not pk:
            return 0.0
        best = max(pk, key=seg.__getitem__)
        if seg[best] <= 0.45:
            return 0.0
        thresh = max(0.45, 0.85 * seg[best])
        j = next(i for i in pk if seg[i] >= thresh)
        # parabolic refinement around the chosen peak
        jf = float(j)
        if 0 < j < seg.size - 1:
            y0, y1, y2 = seg[j - 1], seg[j], seg[j + 1]
            d = y0 - 2.0 * y1 + y2
            if abs(d) > 1e-9:
                jf = float(np.clip(j + 0.5 * (y0 - y2) / d,
                                   j - 1.0, j + 1.0))
        return float(SR / (jf + lo))

    # -------------------------------------------------------- classify
    def _close(self, t: float):
        utt, self._utt = self._utt, []
        pcm = self._utt_pcm if self.keep_pcm else None
        self._utt_pcm, self._in_utt, self._sil = [], False, 0
        # Drop the trailing hush that closed the utterance — it pads the
        # duration, drags down voiced fraction and level, and adds fake
        # valleys to the envelope.
        while utt and utt[-1]["rms"] <= self.floor * 1.5:
            utt.pop()
            if pcm:
                pcm.pop()
        n = len(utt)
        if n < _UTT_MIN_FRAMES:
            rms = max(f["rms"] for f in utt) if utt else 0.0
            flat = max((f["flat"] for f in utt), default=0.0)
            if (n >= 2 and rms > self.floor * 8.0 and flat > 0.30
                    and self._cool("clap", t)):
                return self._emit("clap", t, self._level(rms), pcm=None)
            return None
        dur = n * FRAME / SR
        r = np.array([f["rms"] for f in utt])
        rel = float(r.mean() / self.floor)
        rel_db = 20.0 * math.log10(max(rel, 1e-6))
        voiced = [f for f in utt if f["f0"] > 0.0]
        voiced_frac = len(voiced) / n
        f0s = np.array([f["f0"] for f in voiced]) if voiced else None
        if f0s is not None and f0s.size >= 5:
            # utterance-edge frames carry attack/release junk — drop
            # pitches off the median before judging steadiness
            med0 = float(np.median(f0s))
            keep = f0s[(f0s >= 0.65 * med0) & (f0s <= 1.55 * med0)]
            if keep.size >= 3:
                f0s = keep
        f0_med = float(np.median(f0s)) if f0s is not None else 0.0
        f0_cv = float(f0s.std() / f0s.mean()) \
            if f0s is not None and f0s.size >= 3 else 0.0
        purity_m = float(np.mean([f["purity"] for f in utt]))
        cent_m = float(np.mean([f["centroid"] for f in utt]))
        flat_m = float(np.mean([f["flat"] for f in utt]))
        peaks = self._bursts(r)
        tempo = peaks / dur
        raw = b"".join(f.tobytes() for f in pcm) if pcm else b""
        inten = min(0.95, max(0.35, (rel_db - 4.0) / 16.0))

        # Order matters: a whistle is a voiced utterance too — read the
        # specific shapes before the generic speech fallback.
        if (purity_m > 0.45 and voiced_frac > 0.5 and 650.0 < f0_med < 3200.0
                and f0_cv < 0.20 and self._cool("whistle", t)):
            return self._emit("whistle", t, inten, pcm=None)
        if (voiced_frac < 0.18 and cent_m > 2500.0 and flat_m > 0.30
                and dur > 0.40 and self._cool("shh", t)):
            return self._emit("shh", t, inten, pcm=None)
        if (peaks >= 3 and 1.8 <= tempo <= 9.0 and voiced_frac > 0.25
                and rel_db >= 9.0 and self._duty(r) < 0.5
                and self._cool("laugh", t)):
            return self._emit("laugh", t, min(0.95, inten + 0.15), pcm=None)
        if (voiced_frac > 0.55 and f0_cv < 0.11 and dur > 0.50
                and self._duty(r) >= 0.5 and self._cool("hum", t)):
            return self._emit("hum", t, inten, pcm=None)
        if voiced_frac > 0.20 and self._cool("speech", t):
            mood = self._speech_mood(rel_db, f0_cv, tempo, f0s)
            return self._emit("speech", t, inten, mood=mood, pcm=raw)
        return None

    @staticmethod
    def _bursts(r: np.ndarray) -> int:
        if r.size < 5:
            return 0
        r = np.convolve(r, np.ones(3) / 3.0, mode="same")
        hi = float(r.max())
        n = 0
        for i in range(1, r.size - 1):
            if r[i] >= r[i - 1] and r[i] > r[i + 1] and r[i] > 0.55 * hi:
                n += 1
        return n

    @staticmethod
    def _duty(r: np.ndarray) -> float:
        """Fraction of the envelope spent above 40% of its peak.
        Laughter (ha-ha-ha) leaves real valleys — duty sits under half;
        continuous speech and humming hold a floor and stay above it."""
        if r.size == 0:
            return 1.0
        return float((r > 0.40 * r.max()).mean())

    @staticmethod
    def _speech_mood(rel_db: float, f0_cv: float, tempo: float,
                     f0s: np.ndarray | None) -> str:
        """How a voice sounded -> the closest felt word. This is honest
        prosody: brightness and variety are measured, feelings are only
        ever *suggested*."""
        slope = 0.0
        if f0s is not None and f0s.size >= 6:
            k = max(2, f0s.size // 4)
            head, tail = float(f0s[:k].mean()), float(f0s[-k:].mean())
            slope = (tail - head) / max(head, 1e-6)
        if rel_db >= 14.0 and f0_cv > 0.20:
            return "excited"
        if slope > 0.10:
            return "curious"          # a rising close reads as a question
        if rel_db <= 8.0 and f0_cv < 0.13:
            return "sleepy" if f0s is not None and \
                float(np.median(f0s)) < 170.0 else "thoughtful"
        if tempo >= 3.2 and f0_cv > 0.18:
            return "playful"
        if f0_cv < 0.12 and tempo < 1.8:
            return "thoughtful"
        return "curious"              # someone talking to it is interesting

    # ------------------------------------------------------------ misc
    def _level(self, rms: float) -> float:
        return float(np.clip(
            (20.0 * math.log10(max(rms / self.floor, 1e-6)) - 8.0) / 18.0,
            0.45, 1.0))

    def _cool(self, kind: str, t: float) -> bool:
        return t - self._last.get(kind, -1e9) >= _KIND_COOLDOWN.get(kind, 3.0)

    def _emit(self, kind: str, t: float, intensity: float,
              mood: str = "", word: str = "", pcm=None) -> HeardEvent:
        self._last[kind] = t
        return HeardEvent(
            kind=kind, t=t,
            intensity=float(np.clip(intensity, 0.0, 1.0)),
            mood=mood or _KIND_MOOD.get(kind, ""),
            intent=_KIND_INTENT.get(kind), word=word,
            pcm=pcm if isinstance(pcm, bytes) else b"")

    def reset(self):
        self._carry = np.zeros(0, dtype=np.float32)
        self._utt, self._utt_pcm, self._sil = [], [], 0
        self._in_utt, self._suppress = False, 0
        self._sup_onset, self._trans = 0, None
        self._last.clear()


class KeywordSpotter:
    """Optional Vosk word-cue spotter. Grammar-restricted to WORD_CUES,
    so it can only ever say one of our cues or nothing — and it only
    sees a closed utterance, never a continuous stream."""

    def __init__(self, data_dir: str):
        self.error = ""
        self._rec = None
        if not data_dir:
            return
        try:
            from vosk import KaldiRecognizer, Model  # noqa: F401
        except Exception:
            self.error = "no vosk package"
            return
        model_dir = self._find_model(data_dir)
        if model_dir is None:
            self.error = "no model folder"
            return
        try:
            from vosk import KaldiRecognizer, Model
            model = Model(model_dir)
            self._rec = KaldiRecognizer(
                model, float(SR), json.dumps(SPOTTER_WORDS))
            self._rec.SetWords(True)
        except Exception as exc:
            self._rec = None
            self.error = str(exc)[:120]

    @staticmethod
    def _find_model(data_dir: str):
        root = os.path.join(data_dir, "vosk-model")
        if not os.path.isdir(root):
            return None
        # Accept the folder itself being a model, or holding exactly one.
        for cand in [root] + sorted(
                os.path.join(root, d) for d in os.listdir(root)):
            if os.path.isdir(cand) and (
                    os.path.isdir(os.path.join(cand, "am"))
                    or os.path.isdir(os.path.join(cand, "graph"))
                    or os.path.exists(os.path.join(cand, "model.conf"))):
                return cand
        return None

    @property
    def ready(self) -> bool:
        return self._rec is not None

    def feed(self, pcm_f32: bytes, t: float) -> list[HeardEvent]:
        """One closed utterance -> 0..n cue events. PCM is discarded."""
        if self._rec is None or not pcm_f32:
            return []
        try:
            i16 = (np.clip(np.frombuffer(pcm_f32, dtype=np.float32),
                           -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
            self._rec.AcceptWaveform(i16)
            text = json.loads(self._rec.Result() or "{}").get("text", "")
            self._rec.Reset()
        except Exception:
            return []
        out = []
        seen = set()
        for w in str(text).split():
            kind = WORD_CUES.get(w)
            if kind and kind not in seen and len(out) < 2:
                seen.add(kind)
                out.append(HeardEvent(
                    kind=kind, t=t, intensity=0.8,
                    mood=_KIND_MOOD.get(kind, ""),
                    intent=_KIND_INTENT.get(kind), word=w))
        return out


class DiffyEars:
    """Capture facade: owns the stream, the analyzer, and the spotter.

    `poll` is the only hot-path call — it drains captured blocks through
    the analyzer and returns whatever was heard since last frame. All
    failure modes land in `status_text` instead of raising.
    """

    def __init__(self, data_dir: str = "", sensitivity: float = 0.5,
                 keywords: bool = True, device: int = -1):
        self.enabled = False
        self._held = True
        self._data_dir = data_dir or ""
        # device spec: -1/""/None = system default input, int = index,
        # str = device name (names survive index reshuffling)
        if isinstance(device, str) and device.strip():
            self._device = device.strip()
        elif isinstance(device, int) and device >= 0:
            self._device = device
        else:
            self._device = None
        self._spotter = KeywordSpotter(data_dir) if keywords else None
        self._spotter_active = True
        self.analyzer = ProsodyAnalyzer(
            sensitivity, keep_pcm=self._spotter is not None
            and self._spotter.ready)
        self._q: deque = deque(maxlen=512)     # ~16 s of 32 ms blocks
        self._stream = None
        self._sd = None                        # None=untried False=absent
        self.status_text = "Ears are off."
        self._notes: deque = deque(maxlen=6)   # (t, phrase)
        self._last_label = ""
        self._last_heard = -1e9
        self._dev_cache = (0.0, [])            # (expiry t, [(idx, name)])

    # ------------------------------------------------------------ state
    def set_enabled(self, on: bool):
        self.enabled = bool(on)
        self._sync()

    def set_held(self, held: bool):
        """Suspended by a privacy hold — the stream (and the OS mic
        indicator) fully closes; it is not merely ignored."""
        held = bool(held)
        if held != self._held:
            self._held = held
            self._sync()

    def set_keywords(self, on: bool):
        self._spotter_active = bool(on)
        if on and self._spotter is None:
            self._spotter = KeywordSpotter(self._data_dir)
        self.analyzer.keep_pcm = self._spotter_active and \
            self._spotter is not None and self._spotter.ready

    def set_device(self, spec):
        """Choose the capture source: an input index, a device name, or
        -1/""/None for the system default. Reopens a live stream."""
        if isinstance(spec, str) and spec.strip():
            self._device = spec.strip()
        elif isinstance(spec, int) and spec >= 0:
            self._device = spec
        else:
            self._device = None
        if self._stream is not None:
            self._close_stream()
            self._open()

    def _ensure_sd(self):
        """Import sounddevice once; False sentinel marks its absence."""
        if self._sd is None:
            try:
                import sounddevice as _sd
                self._sd = _sd
            except Exception:
                self._sd = False
        return self._sd

    def list_devices(self) -> list:
        """[(index, name)] of input-capable devices, deduped by name —
        Windows reports the same mic once per host API. Empty when
        sounddevice is missing; the caller renders 'default' itself.

        Enumerations are cached briefly — the settings snapshot calls
        this on a UI cadence and PortAudio walks every host API on each
        query, which can stall (or throw) on driver-heavy machines."""
        now = time.monotonic()
        exp, cached = getattr(self, "_dev_cache", (0.0, []))
        if now < exp:
            return list(cached)
        sd = self._ensure_sd()
        if sd is False:
            return []
        try:
            out = input_devices(sd)
            self._dev_cache = (now + 2.0, out)
            return out
        except Exception:
            return []

    def _resolve_device(self):
        """Spec -> sounddevice argument: None=default, int=index,
        name->first matching input (missing names fall back to default
        and say so, they never silently fail)."""
        sd = self._ensure_sd()
        if sd is False:
            return None
        if isinstance(self._device, int):
            return self._device
        if isinstance(self._device, str):
            for idx, name in self.list_devices():
                if name == self._device:
                    return idx
            for idx, name in self.list_devices():
                if self._device in name:
                    return idx
            self.status_text = \
                f"Mic '{self._device}' not found — using the default."
        return None

    def _sync(self):
        want = self.enabled and not self._held
        if want and self._stream is None:
            self._open()
        elif not want and self._stream is not None:
            self._close_stream()
        if not self.enabled:
            self.status_text = "Ears are off."

    def _open(self):
        if self._ensure_sd() is False:
            self.status_text = \
                "Needs the sounddevice package (pip install sounddevice)."
            return
        try:
            self._stream = self._sd.InputStream(
                samplerate=SR, channels=1, dtype="float32",
                blocksize=FRAME, device=self._resolve_device(),
                callback=self._callback)
            self._stream.start()
            self.analyzer.reset()
        except Exception:
            self._stream = None
            self.status_text = "Microphone could not be opened."

    def _close_stream(self):
        stream, self._stream = self._stream, None
        try:
            stream.stop()
            stream.close()
        except Exception:
            pass

    def _callback(self, indata, frames, _t, _status):
        try:
            self._q.append(indata[:, 0].copy())
        except Exception:
            pass

    # ------------------------------------------------------------- poll
    def poll(self, now: float) -> list[HeardEvent]:
        out = []
        while self._q:
            try:
                block = self._q.popleft()
            except IndexError:
                break
            for ev in self.analyzer.feed(block, now):
                heard = [ev]
                if ev.kind == "speech" and self._spotter is not None \
                        and self._spotter.ready and self._spotter_active \
                        and ev.pcm:
                    heard += self._spotter.feed(ev.pcm, ev.t)
                out.extend(heard)
                for hev in heard:
                    label = _LABEL.get(hev.kind)
                    phrase = _NOTE_PHRASE.get(hev.kind)
                    if label and phrase:
                        self._notes.append((hev.t, phrase))
                        self._last_label = "heard " + label
                        self._last_heard = hev.t
        self._refresh_status(now)
        return out

    def _refresh_status(self, now: float):
        if not self.enabled:
            self.status_text = "Ears are off."
        elif self._sd is False:
            self.status_text = \
                "Needs the sounddevice package (pip install sounddevice)."
        elif self._held:
            self.status_text = "Held — paused, hidden, locked, or quiet hours."
        elif self._stream is None:
            self.status_text = "Microphone could not be opened."
        else:
            self.status_text = "Listening."
            if now - self._last_heard < 8.0 and self._last_label:
                self.status_text += " Just " + self._last_label + "."

    def note(self, now: float) -> str:
        """One honest line for the model's permitted observations."""
        fresh = [(t, p) for (t, p) in self._notes if now - t < 15.0]
        if not fresh:
            return ""
        bits = [f"the person {p} (~{max(0, int(now - t))} s ago)"
                for t, p in fresh[-2:]]
        return ("Ambient hearing — prosody and cues only, nothing is "
                "recorded or transcribed: " + "; ".join(bits) + ".")

    def close(self):
        self._close_stream()
        self._q.clear()
