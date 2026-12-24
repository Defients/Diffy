"""The music ear — listens along on a line you pick. Opt-in, nothing kept.

Two layers, each degrading honestly, same contract as the ears:

  capture    — `sounddevice` (PortAudio) if it is installed; without it
               the listener simply reports unavailable. The callback
               only pushes downmixed blocks onto a bounded queue — all
               analysis happens on the app's thread inside `poll`, so
               there is no locking to get wrong. Any input line works:
               Stereo Mix, a virtual cable, VoiceMeeter, or a mic near
               the speakers. Lines that refuse 16 kHz are resampled
               here with linear interpolation — plenty for rhythm.
  rhythm     — a pure-numpy analyzer: adaptive noise floor, spectral-
               flux onsets, an inter-onset tempo estimate, and a
               musicality score (level, harmonicity, bass, rhythm) that
               keeps a podcast or a fan from reading as a song. It
               hears *that* music is playing and roughly how it feels —
               never which song it is. No PCM is kept, ever.

What reaches the creature is the same heard-cue pathway as the ears:
"music" marks the song arriving (and re-marks every few seconds while
it plays), a "beat" rides each onset so the body can bob along, and a
big return of energy after a lull reads as "dance" — the same
invitation the spoken word sends. Capture suspends on the same
privacy holds that silence the voice.
"""
from __future__ import annotations

import math
import time
from collections import deque

import numpy as np

from .contracts import AnimationIntent
from .ears import FRAME, FLOOR_MIN, SR, HeardEvent, input_devices

_ONSET_END_FRAMES = 78        # ~2.5 s of quiet ends the song
_SCORE_HI_FRAMES = 47         # ~1.5 s convincing before the song is on
_SCORE_LO_FRAMES = 125        # ~4 s unmusical ends it without silence
_PING_EVERY = 5.0             # s — keep-alive while the song plays
_DANCE_COOL = 25.0            # s between big-moment invitations
_BEAT_MIN_GAP = 0.16          # s — absolute floor between beat events
_TEMPO_EVERY = 0.6            # s — tempo re-estimate cadence
_BASS_HZ = 250.0              # "bass presence" ceiling at 16 kHz mono
_HANN = np.hanning(FRAME)

# A mood word for the status line and the mind's permitted notes.
_PHRASE = {"playful": "an upbeat groove", "happy": "music",
           "thoughtful": "a mellow tune"}


class MusicAnalyzer:
    """Stateful frame pipeline: line samples in, heard-events out.

    Deterministic given the input — inject blocks in tests and the same
    events come out every time. The floor adapts to the line so the
    same thresholds hold on a quiet cable and next to a loud speaker.
    """

    def __init__(self, sensitivity: float = 0.5):
        self.sensitivity = float(np.clip(sensitivity, 0.0, 1.0))
        self.floor = 0.0025               # rms — line-noise estimate
        self._carry = np.zeros(0, dtype=np.float32)
        self._prev = None                 # last magnitude spectrum
        self._env = deque(maxlen=48)      # flux history ~1.5 s
        self._onsets = deque()            # (t, strength) last ~8 s
        self._level = 0.0                 # slow EMA of active rms
        self._recent = 0.0                # ~0.4 s EMA — the loud right now
        self._baseline = 0.0              # ~4 s EMA — what it felt lately
        self._fed = None                  # t of the first frame seen
        self._flat = 0.45                 # spectral flatness EMA
        self._bass = 0.0                  # bass energy-fraction EMA
        self._cent = 1800.0               # spectral centroid EMA
        self._quiet = 0                   # consecutive quiet frames
        self._score_hi = 0
        self._score_lo = 0
        self.score = 0.0                  # musicality 0..1
        self.bpm = 0.0                    # tempo estimate, 0 = unsure
        self.conf = 0.0                   # tempo confidence 0..1
        self.playing = False              # a song is on the line
        self._since = 0.0                 # t the song turned on
        self._ping = -1e9                 # last "music" event t
        self._beat_t = -1e9               # last "beat" event t
        self._dance_t = -1e9              # last "dance" event t
        self._tempo_next = 0.0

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
            if ev:
                out.extend(ev)
            t += FRAME / SR
        return out

    def _frame(self, x: np.ndarray, t: float) -> list[HeardEvent]:
        if self._fed is None:
            self._fed = t
        rms = float(np.sqrt(np.mean(x * x)) + 1e-12)
        quiet = rms < self.floor * 2.0
        if quiet:
            self.floor += (rms - self.floor) * 0.05
            self._quiet += 1
            self._level *= 1.0 - 0.02     # the felt level relaxes
            self._recent *= 1.0 - 0.04
        else:
            self._quiet = 0
            self._level += (rms - self._level) * 0.10
            self._recent += (rms - self._recent) * 0.08
        self.floor = max(FLOOR_MIN, self.floor * (1.0 - 0.0003))
        # The baseline trails the recent level through dips and lulls —
        # a song's return is measured against what the line had been
        # feeling, not against where the song started.
        self._baseline += (self._recent - self._baseline) * 0.008

        mag = np.abs(np.fft.rfft(x * _HANN))
        tot = float(mag.sum()) + 1e-12
        prev = mag if self._prev is None else self._prev
        flux = float(np.clip(mag - prev, 0.0, None).sum() / tot)
        self._prev = mag
        freqs = np.fft.rfftfreq(FRAME, 1.0 / SR)
        cent = float((freqs * mag).sum() / tot)
        flat = min(1.0, float(math.exp(np.log(mag + 1e-10).mean())
                              / (mag.mean() + 1e-12)))
        bass = float((mag[:self._bass_bin()] ** 2).sum()
                     / ((mag ** 2).sum() + 1e-12))
        self._flat += (flat - self._flat) * 0.10
        self._bass += (bass - self._bass) * 0.08
        self._cent += (cent - self._cent) * 0.06
        self._env.append(flux)

        # Onset: a flux spike well above the recent envelope, on a frame
        # that is itself above the floor — quiet hiss never drums.
        onset = 0.0
        if len(self._env) > 8:
            med = float(np.mean(self._env))
            thr = max(med * (2.1 - 0.9 * self.sensitivity), 0.045)
            if flux > thr and rms > self.floor * 3.0 and rms > 0.006:
                onset = float(np.clip(flux / (thr * 3.0), 0.2, 1.0))
                self._onsets.append((t, onset))
        while self._onsets and t - self._onsets[0][0] > 8.0:
            self._onsets.popleft()

        if t >= self._tempo_next and self._level > self.floor * 3.0:
            self._tempo_next = t + _TEMPO_EVERY
            self.bpm, self.conf = self._tempo()

        s_level = self._rel_level()
        s_harm = float(np.clip((0.60 - self._flat) / 0.40, 0.0, 1.0))
        s_bass = float(np.clip(self._bass / 0.22, 0.0, 1.0))
        self.score = (0.34 * s_level + 0.26 * s_harm
                      + 0.18 * s_bass + 0.22 * self.conf)
        self._score_hi = self._score_hi + 1 if self.score > 0.52 else 0
        self._score_lo = self._score_lo + 1 if self.score < 0.30 else 0

        out = []
        if not self.playing:
            if self._score_hi >= _SCORE_HI_FRAMES:
                self.playing = True
                self._since = self._ping = t
                self._score_lo = 0
                # The arrival is "music"'s moment, not "dance"'s — seed
                # the baseline at the level the song came in on, so a
                # drop must be a real return *within* the song.
                self._baseline = self._recent
                out.append(self._music_ev(t))
        elif self._quiet >= _ONSET_END_FRAMES or \
                self._score_lo >= _SCORE_LO_FRAMES:
            self._music_off()
        else:
            if t - self._ping >= _PING_EVERY:
                self._ping = t
                out.append(self._music_ev(t))
            # A big moment: sustained energy returns far above what the
            # line had been feeling — a drop after a lull, a chorus out
            # of a breakdown. The recent-window EMA keeps a single loud
            # hit from passing for one; the baseline seeding on song
            # arrival keeps the start itself from reading as a return.
            if (self._recent > self._baseline * 2.0
                    and self._recent > self.floor * 6.0
                    and t - self._fed > 3.0
                    and t - self._dance_t > _DANCE_COOL):
                self._dance_t = t
                out.append(HeardEvent(
                    kind="dance", t=t, intensity=0.9, mood="playful",
                    intent=AnimationIntent.BOUNCE))
            if onset > 0.0 and t - self._beat_t >= self._beat_gap():
                self._beat_t = t
                out.append(HeardEvent(kind="beat", t=t, intensity=onset))
        return out

    # -------------------------------------------------------- analysis
    @staticmethod
    def _bass_bin() -> int:
        return max(2, int(_BASS_HZ * FRAME / SR))

    def _rel_level(self) -> float:
        """0..1 — how far the felt level sits above the floor."""
        rel = (self._level + 1e-12) / (self.floor + 1e-12)
        return float(np.clip(
            (20.0 * math.log10(max(rel, 1e-6)) - 7.0) / 14.0, 0.0, 1.0))

    def _tempo(self) -> tuple[float, float]:
        """(bpm, confidence) from recent inter-onset intervals.

        Each interval votes at its own rate and its octave neighbors —
        eighth-note hats and half-time feel fold onto the same beat.
        Confidence is the leading bin's share, stretched a little: a
        clear groove should fully count, a smear should not."""
        ons = list(self._onsets)
        if len(ons) < 4:
            return 0.0, 0.0
        bins = np.zeros(38)               # 50..200 bpm, 4-wide bins
        total = 0.0
        for i in range(1, len(ons)):
            ioi = ons[i][0] - ons[i - 1][0]
            w = 0.5 * (ons[i][1] + ons[i - 1][1])
            for d in (ioi * 0.5, ioi, ioi * 2.0):
                if not 0.28 <= d <= 1.25:
                    continue
                k = int((60.0 / d - 50.0) / 4.0)
                if 0 <= k < bins.size:
                    bins[k] += w
                    total += w
        if total <= 0.0:
            return 0.0, 0.0
        pk = int(np.argmax(bins))
        lo, hi = max(0, pk - 1), min(bins.size, pk + 2)
        idx = np.arange(lo, hi)
        centers = 50.0 + (idx + 0.5) * 4.0
        bpm = float((centers * bins[lo:hi]).sum()
                    / (bins[lo:hi].sum() + 1e-12))
        conf = float(np.clip(bins[pk] / total * 1.6, 0.0, 1.0))
        return bpm, conf

    def _beat_gap(self) -> float:
        if self.bpm > 0.0:
            return max(0.55 * (60.0 / self.bpm), _BEAT_MIN_GAP)
        return 0.22

    # ---------------------------------------------------------- events
    def _music_mood(self) -> str:
        if self.bpm >= 112.0 or (self._cent > 2300.0
                                 and self._rel_level() > 0.5):
            return "playful"
        if self._rel_level() < 0.45 and self._cent < 1600.0:
            return "thoughtful"
        return "happy"

    def _music_ev(self, t: float) -> HeardEvent:
        inten = float(np.clip(
            0.30 + 0.45 * self._rel_level() + 0.25 * self.conf,
            0.0, 0.95))
        return HeardEvent(kind="music", t=t, intensity=inten,
                          mood=self._music_mood())

    def _music_off(self):
        self.playing = False
        self._score_hi = self._score_lo = 0
        self.bpm = self.conf = 0.0
        self._onsets.clear()

    def describe(self) -> str:
        """The honest one-liner: what the line is doing right now."""
        if not self.playing:
            return "quiet"
        desc = _PHRASE.get(self._music_mood(), "music")
        if self.bpm > 0.0:
            desc += f" (~{int(round(self.bpm))} BPM)"
        return desc

    def reset(self):
        self._carry = np.zeros(0, dtype=np.float32)
        self._prev = None
        self._env.clear()
        self._onsets.clear()
        self._level = self._recent = self._baseline = 0.0
        self._fed = None
        self._quiet = self._score_hi = self._score_lo = 0
        self._music_off()


class MusicListener:
    """Capture facade: owns the stream and the analyzer.

    `poll` is the only hot-path call — it drains captured blocks through
    the analyzer and returns whatever was heard since last frame. All
    failure modes land in `status_text` instead of raising.
    """

    def __init__(self, sensitivity: float = 0.5, device=-1):
        self.enabled = False
        self._held = True
        # device spec mirrors the ears: -1/""/None = default input,
        # int = index, str = device name (names survive reshuffling)
        if isinstance(device, str) and device.strip():
            self._device = device.strip()
        elif isinstance(device, int) and device >= 0:
            self._device = device
        else:
            self._device = None
        self.analyzer = MusicAnalyzer(sensitivity)
        self._q: deque = deque(maxlen=512)     # ~16 s of 32 ms blocks
        self._stream = None
        self._sd = None                        # None=untried False=absent
        self._ch = 1                           # opened channel count
        self._sr = SR                          # opened sample rate
        self._warn = ""                        # a resolve warning, if any
        self._dev_name = ""                    # resolved line, for status
        self.status_text = "Music ear is off."
        self._notes: deque = deque(maxlen=6)   # (t, phrase)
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

    def set_device(self, spec):
        """Choose the line: an input index, a device name, or -1/""/None
        for the system default. Reopens a live stream."""
        if isinstance(spec, str) and spec.strip():
            self._device = spec.strip()
        elif isinstance(spec, int) and spec >= 0:
            self._device = spec
        else:
            self._device = None
        self._warn = ""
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
        """[(index, name)] of input-capable lines, deduped by name.
        Cached briefly — PortAudio walks every host API per query."""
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
            self._warn = \
                f"Line '{self._device}' not found — using the default."
        return None

    def _sync(self):
        want = self.enabled and not self._held
        if want and self._stream is None:
            self._open()
        elif not want and self._stream is not None:
            self._close_stream()
        if not self.enabled:
            self.status_text = "Music ear is off."

    def _open(self):
        if self._ensure_sd() is False:
            self.status_text = \
                "Needs the sounddevice package (pip install sounddevice)."
            return
        dev = self._resolve_device()
        info = {}
        try:
            if dev is not None:
                info = dict(self._sd.query_devices(dev))
            else:
                info = dict(self._sd.query_devices(kind="input"))
        except Exception:
            pass
        self._dev_name = str(info.get("name", "")).strip()
        max_in = max(1, int(info.get("max_input_channels", 2) or 2))
        try:
            def_sr = int(round(float(info.get("default_samplerate", SR))))
        except (TypeError, ValueError):
            def_sr = SR
        # Stereo first (downmixed on arrival), then mono, then whatever
        # the line natively offers; 16 kHz first, then the line's own
        # rate (poll resamples). The first combination that opens wins.
        tried, combos = set(), []
        for ch in (min(2, max_in), 1, max_in):
            for sr in (SR, def_sr):
                if (ch, sr) not in tried:
                    tried.add((ch, sr))
                    combos.append((ch, sr))
        for ch, sr in combos:
            try:
                self._stream = self._sd.InputStream(
                    samplerate=sr, channels=ch, dtype="float32",
                    device=dev, callback=self._callback)
                self._stream.start()
                self._ch, self._sr = ch, sr
                self.analyzer.reset()
                return
            except Exception:
                continue
        self._stream = None
        self.status_text = "The music line could not be opened."

    def _close_stream(self):
        stream, self._stream = self._stream, None
        try:
            stream.stop()
            stream.close()
        except Exception:
            pass

    def _callback(self, indata, frames, _t, _status):
        try:
            if indata.shape[1] > 1:
                self._q.append(indata.mean(axis=1).astype(np.float32))
            else:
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
            if self._sr != SR:
                block = self._resample(block)
            for ev in self.analyzer.feed(block, now):
                out.append(ev)
                if ev.kind == "music":
                    self._notes.append(
                        (ev.t, _PHRASE.get(ev.mood, "music")))
        self._refresh_status(now)
        return out

    def _resample(self, x: np.ndarray) -> np.ndarray:
        """Opened at the line's own rate -> land it on SR by linear
        interpolation. Endpoint-preserving, so block seams stay put."""
        n = x.size
        if n < 2:
            return x.astype(np.float32)
        newn = max(2, int(round(n * SR / self._sr)))
        return np.interp(np.linspace(0.0, n - 1.0, newn),
                         np.arange(n), x).astype(np.float32)

    def _refresh_status(self, now: float):
        if not self.enabled:
            self.status_text = "Music ear is off."
        elif self._sd is False:
            self.status_text = \
                "Needs the sounddevice package (pip install sounddevice)."
        elif self._held:
            self.status_text = "Held — paused, hidden, locked, or quiet hours."
        elif self._stream is None:
            self.status_text = "The music line could not be opened."
        else:
            on = f" on {self._dev_name}" if self._dev_name else ""
            desc = self.analyzer.describe()
            self.status_text = (f"Listening{on} — {desc}."
                                if desc != "quiet"
                                else f"Listening{on} — quiet.")
            if self._warn:
                self.status_text += " " + self._warn

    def note(self, now: float) -> str:
        """One honest line for the model's permitted observations."""
        fresh = [(t, p) for (t, p) in self._notes if now - t < 15.0]
        if not fresh:
            return ""
        t, p = fresh[-1]
        bpm = int(round(self.analyzer.bpm))
        bpm_txt = f" (~{bpm} BPM)" if bpm > 0 else ""
        return ("Music line — tempo and loudness only, nothing is "
                "recorded: " + p + bpm_txt +
                f" was playing ~{max(0, int(now - t))} s ago.")

    def close(self):
        self._close_stream()
        self._q.clear()
