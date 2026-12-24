"""Low-resolution screen sampling for curiosity — in-memory only.

PRIVACY CONTRACT (hard rules, enforced by design — not config):
  * samples are downscaled `scale`x and live only in memory — never
    written to disk, never sent anywhere
  * own windows and excluded regions are masked inside every frame
    before it leaves this module; a crop request touching a masked
    rect is dropped entirely
  * nothing is captured while `can_capture()` reports a blocked state
    (locked / paused / hidden / fullscreen-covered / excluded or known
    game foreground — the app owns that policy and may flip it any tick)
  * StretchBlt without CAPTUREBLT: layered overlays (ours included)
    are never read into a sample

Budget contract: capture work stays under ~4% of one core (<=40 ms of
capture per wall second); the cycle interval adapts between 0.33 s and
3 s. A full virtual-desktop StretchBlt is ~100 ms and is NEVER issued —
only bounded tiles: the focused window every cycle, the creature's
monitor every other cycle, the rest round-robin about every 6 s.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from collections import deque

import numpy as np

from .defs import (BITMAPINFO, BITMAPINFOHEADER, DIB_RGB_COLORS, BI_RGB,
                   SRCCOPY, gdi32, user32)
from ..curiosity.perception import Frame

log = logging.getLogger("diffy.screen_sampler")

HALFTONE = 4
CROP_MAX_W = 640
CROP_MAX_H = 240
_CROP_QUEUE = 2
_OUT_FRAMES = 4
_MONITOR_STALE_S = 6.0
_INTERVAL_MIN = 0.33
_INTERVAL_MAX = 3.0
_DUTY_BUDGET_MS = 40.0                 # capture ms per wall second


def _rect4(r):
    try:
        return (int(r[0]), int(r[1]), int(r[2]), int(r[3]))
    except (TypeError, IndexError, KeyError):
        return (int(r.left), int(r.top), int(r.right), int(r.bottom))


def _clip(r, bounds):
    l = max(r[0], bounds[0])
    t = max(r[1], bounds[1])
    rr = min(r[2], bounds[2])
    b = min(r[3], bounds[3])
    if rr - l < 8 or b - t < 8:
        return None
    return (l, t, rr, b)


def _intersects(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


class ScreenSampler:
    """Daemon worker producing downsampled `Frame`s of the desktop.

    All callbacks run on the worker thread and must be cheap:
      focused_rect()      -> (l,t,r,b)|None  focused window, every cycle
      creature_monitor()  -> index|None      monitor under the creature
      blocked()           -> iterable[rect]  own + excluded rects (masked)
      can_capture()       -> bool            policy gate, checked per cycle
      crop_sink(id, w, h, bgra, origin)      full-res crop result (BGRA
                                             bottom-up, BMP-ready)
    """

    def __init__(self, monitors=(), *, scale=8, focused_rect=None,
                 creature_monitor=None, blocked=None, can_capture=None,
                 crop_sink=None):
        self.scale = max(2, int(scale))
        self.focused_rect = focused_rect
        self.creature_monitor = creature_monitor
        self.blocked = blocked
        self.can_capture = can_capture
        self.crop_sink = crop_sink
        self._monitors = [_rect4(m) for m in (monitors or ())]
        self._lock = threading.Lock()
        self._out = deque(maxlen=_OUT_FRAMES)
        self._crops = deque()
        self._crop_id = 0
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._gdi = None                # worker-owned GDI handles
        self._capture_fn = None         # injectable for tests
        self._interval = _INTERVAL_MIN
        self._cycle = 0
        self._mon_last = {}
        # rolling 2 s window of (t, capture_ms) for duty accounting
        self._ms_hist = deque(maxlen=64)
        self._fps_hist = deque(maxlen=32)
        self._status = "off"

    # ---------------------------------------------------- public API
    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="diffy-screen-sampler", daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout=3.0):
        """Join the worker and free every GDI handle it owns."""
        self._stop.set()
        self._wake.set()
        t = self._thread
        if t is not None:
            t.join(timeout)
            if not t.is_alive():
                self._thread = None
        self._status = "off"

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def set_monitors(self, rects):
        with self._lock:
            self._monitors = [_rect4(m) for m in (rects or ())]
            self._mon_last.clear()

    def latest(self) -> list:
        """Frames produced since the last call (max 4), oldest first."""
        with self._lock:
            out = list(self._out)
            self._out.clear()
        return out

    def request_crop(self, rect):
        """Enqueue a full-resolution BitBlt of `rect` (desktop coords).

        Clipped to <= 640x240 px; dropped when it intersects a blocked
        rect or the queue is full (newest wins). Returns the request id
        or None."""
        r = _rect4(rect)
        r = (r[0], r[1], min(r[2], r[0] + CROP_MAX_W),
             min(r[3], r[1] + CROP_MAX_H))
        if r[2] - r[0] < 8 or r[3] - r[1] < 8:
            return None
        for b in self._blocked_rects():
            if _intersects(r, b):
                return None
        with self._lock:
            self._crop_id += 1
            cid = self._crop_id
            self._crops.append((cid, r))
            while len(self._crops) > _CROP_QUEUE:
                self._crops.popleft()
        self._wake.set()
        return cid

    def stats(self) -> dict:
        now = time.perf_counter()
        ms = sum(m for t, m in self._ms_hist if now - t <= 2.0)
        frames = sum(1 for t in self._fps_hist if now - t <= 5.0)
        avg = (ms / max(1, sum(1 for t, _ in self._ms_hist
                               if now - t <= 2.0)))
        return {"fps": round(frames / 5.0, 2),
                "capture_ms_avg": round(avg, 2),
                "duty": round(ms / 2000.0, 4),
                "status": self._status}

    # ------------------------------------------------------ internals
    def _blocked_rects(self):
        try:
            if self.blocked is None:
                return ()
            return [_rect4(r) for r in self.blocked()]
        except Exception:
            return ()

    def _call(self, fn, default=None):
        try:
            return default if fn is None else fn()
        except Exception:
            return default

    # -------------------------------------------------------- worker
    def _run(self):
        try:
            self._gdi = _Gdi()
            self._status = "ok"
            while not self._stop.is_set():
                self._wake.wait(self._interval)
                self._wake.clear()
                if self._stop.is_set():
                    break
                # crops first — OCR latency matters more than tiles
                self._drain_crops()
                if not self._call(self.can_capture, True):
                    self._status = "blocked"
                    continue
                self._status = "ok"
                self._cycle += 1
                t0 = time.perf_counter()
                for rect, source in self._tiles():
                    frame = self._capture_tile(rect, source)
                    if frame is not None:
                        with self._lock:
                            self._out.append(frame)
                        self._fps_hist.append(time.perf_counter())
                ms = (time.perf_counter() - t0) * 1000.0
                self._ms_hist.append((time.perf_counter(), ms))
                # duty <= 40 ms/s -> interval >= ms/40 s, clamped
                self._interval = min(_INTERVAL_MAX,
                                     max(_INTERVAL_MIN, ms / _DUTY_BUDGET_MS))
        except Exception:
            log.exception("screen sampler crashed")
            self._status = "error"
        finally:
            g, self._gdi = self._gdi, None
            if g is not None:
                g.close()

    def _tiles(self):
        """This cycle's (rect, source) list — bounded per SPEC 11."""
        mons = list(self._monitors)
        if not mons:
            return []
        tiles = []
        fr = self._call(self.focused_rect)
        if fr is not None:
            fr = _rect4(fr)
            mon = self._monitor_of(fr, mons)
            clipped = _clip(fr, mons[mon]) if mon is not None else None
            if clipped is not None:
                tiles.append((clipped, "tile"))
                self._mon_last[mon] = time.perf_counter()
        # the monitor under the creature every 2nd cycle
        if self._cycle % 2 == 0:
            mi = self._call(self.creature_monitor)
            if isinstance(mi, int) and 0 <= mi < len(mons):
                tiles.append((mons[mi], "monitor"))
                self._mon_last[mi] = time.perf_counter()
        # everything else round-robin, about every 6 s
        now = time.perf_counter()
        stale = None
        for i, m in enumerate(mons):
            age = now - self._mon_last.get(i, -1e9)
            if age >= _MONITOR_STALE_S and \
                    all(not _intersects(m, t[0]) for t in tiles):
                if stale is None or \
                        age > now - self._mon_last.get(stale, -1e9):
                    stale = i
        if stale is not None:
            tiles.append((mons[stale], "monitor"))
            self._mon_last[stale] = now
        return tiles

    @staticmethod
    def _monitor_of(rect, mons):
        cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
        for i, m in enumerate(mons):
            if m[0] <= cx <= m[2] and m[1] <= cy <= m[3]:
                return i
        return None

    def _drain_crops(self):
        while True:
            with self._lock:
                if not self._crops:
                    return
                cid, rect = self._crops.popleft()
            if not self._call(self.can_capture, True):
                continue
            if self._gdi is None:
                return
            w, h = rect[2] - rect[0], rect[3] - rect[1]
            t0 = time.perf_counter()
            try:
                if self._capture_fn is not None:
                    data = self._capture_fn(rect, w, h)
                else:
                    data = self._gdi.blit_crop(rect)
            except Exception as e:
                log.warning("screen crop failed: %s", e)
                data = None
            self._ms_hist.append((time.perf_counter(),
                                  (time.perf_counter() - t0) * 1000.0))
            if data is None:
                continue
            sink = self.crop_sink
            if sink is not None:
                try:
                    sink(cid, w, h, data, (rect[0], rect[1]))
                except Exception:
                    log.exception("crop sink failed")

    def _capture_tile(self, rect, source):
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        dw, dh = max(1, w // self.scale), max(1, h // self.scale)
        try:
            if self._capture_fn is not None:
                bgra = self._capture_fn(rect, dw * self.scale,
                                        dh * self.scale)
            elif self._gdi is not None:
                bgra = self._gdi.blit_downsampled(rect, dw, dh)
            else:
                return None
        except Exception as e:
            log.warning("screen capture failed: %s", e)
            return None
        if bgra is None or len(bgra) < dw * dh * 4:
            return None
        arr = np.frombuffer(bgra, dtype=np.uint8,
                            count=dw * dh * 4).reshape(dh, dw, 4)
        rgb = np.ascontiguousarray(arr[..., :3][..., ::-1])
        self._mask(rgb, rect)
        return Frame(rect=rect, scale=self.scale, rgb=rgb,
                     t=time.perf_counter(), source=source)

    def _mask(self, rgb, rect):
        """Blank blocked desktop regions inside a downsampled tile."""
        s = self.scale
        for b in self._blocked_rects():
            if not _intersects(rect, b):
                continue
            x0 = max(0, (b[0] - rect[0]) // s)
            y0 = max(0, (b[1] - rect[1]) // s)
            x1 = min(rgb.shape[1], (b[2] - rect[0] + s - 1) // s)
            y1 = min(rgb.shape[0], (b[3] - rect[1] + s - 1) // s)
            if x1 > x0 and y1 > y0:
                rgb[y0:y1, x0:x1] = 0


class _Gdi:
    """Worker-owned GDI objects; everything is released on close()."""

    def __init__(self):
        self.hdc_screen = user32.GetDC(None)
        self.mem = gdi32.CreateCompatibleDC(self.hdc_screen)
        self.crop_dc = gdi32.CreateCompatibleDC(self.hdc_screen)
        gdi32.SetStretchBltMode(self.mem, HALFTONE)
        self._dibs = {}                 # (w,h) -> (hbmp, old, ptr)

    def close(self):
        for w, h, hbmp, old in list(self._dibs.values()):
            gdi32.SelectObject(self.mem, old)
            gdi32.DeleteObject(hbmp)
        self._dibs.clear()
        if self.mem:
            gdi32.DeleteDC(self.mem)
            self.mem = None
        if self.crop_dc:
            gdi32.DeleteDC(self.crop_dc)
            self.crop_dc = None
        if self.hdc_screen:
            user32.ReleaseDC(None, self.hdc_screen)
            self.hdc_screen = None

    def _dib(self, dc, w, h, top_down):
        """Reusable DIB section of one size per (w,h) — bounded cache."""
        key = (w, h)
        hit = self._dibs.get(key)
        if hit is not None:
            return hit
        if len(self._dibs) >= 8:        # evict the oldest, stay bounded
            k, (_w, _h, hbmp, old) = next(iter(self._dibs.items()))
            gdi32.SelectObject(self.mem, old)
            gdi32.DeleteObject(hbmp)
            self._dibs.pop(k)
        bi = BITMAPINFO()
        hdr = bi.bmiHeader
        hdr.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        hdr.biWidth = w
        hdr.biHeight = -h if top_down else h
        hdr.biPlanes = 1
        hdr.biBitCount = 32
        hdr.biCompression = BI_RGB
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(
            dc, ctypes.byref(bi), DIB_RGB_COLORS, ctypes.byref(bits),
            None, 0)
        if not hbmp or not bits:
            if hbmp:
                gdi32.DeleteObject(hbmp)
            raise OSError("CreateDIBSection failed")
        old = gdi32.SelectObject(dc, hbmp)
        entry = (w, h, hbmp, old)
        self._dibs[key] = entry
        return entry

    def blit_downsampled(self, rect, dw, dh):
        """StretchBlt `rect` into a dw x dh top-down DIB -> BGRA bytes."""
        w, h, hbmp, _old = self._dib(self.mem, dw, dh, top_down=True)
        if not gdi32.StretchBlt(
                self.mem, 0, 0, w, h,
                self.hdc_screen, rect[0], rect[1],
                rect[2] - rect[0], rect[3] - rect[1], SRCCOPY):
            return None
        return self._read_bits(self.mem, hbmp, w, h, top_down=True)

    def blit_crop(self, rect):
        """Full-res BitBlt into a fresh exact-size bottom-up DIB.

        Crops are rare (OCR rate-limited), so the DIB is not cached —
        an exact-size bitmap keeps GetDIBits rows perfectly aligned.
        Returns bottom-up BGRA bytes: the exact pixel array a
        positive-height BI_RGB BMP expects."""
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        bi = BITMAPINFO()
        hdr = bi.bmiHeader
        hdr.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        hdr.biWidth = w
        hdr.biHeight = h                    # bottom-up
        hdr.biPlanes = 1
        hdr.biBitCount = 32
        hdr.biCompression = BI_RGB
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(
            self.crop_dc, ctypes.byref(bi), DIB_RGB_COLORS,
            ctypes.byref(bits), None, 0)
        if not hbmp or not bits:
            if hbmp:
                gdi32.DeleteObject(hbmp)
            return None
        old = gdi32.SelectObject(self.crop_dc, hbmp)
        try:
            if not gdi32.BitBlt(self.crop_dc, 0, 0, w, h,
                                self.hdc_screen, rect[0], rect[1],
                                SRCCOPY):
                return None
            return self._read_bits(self.crop_dc, hbmp, w, h,
                                   top_down=False)
        finally:
            gdi32.SelectObject(self.crop_dc, old)
            gdi32.DeleteObject(hbmp)

    @staticmethod
    def _read_bits(dc, hbmp, w, h, top_down):
        bi = BITMAPINFO()
        hdr = bi.bmiHeader
        hdr.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        hdr.biWidth = w
        hdr.biHeight = -h if top_down else h
        hdr.biPlanes = 1
        hdr.biBitCount = 32
        hdr.biCompression = BI_RGB
        buf = (ctypes.c_ubyte * (w * h * 4))()
        got = gdi32.GetDIBits(dc, hbmp, 0, h, buf, ctypes.byref(bi),
                              DIB_RGB_COLORS)
        if got != h:
            return None
        return bytes(buf)
