"""Win32 platform layer for curiosity: ScreenSampler + OcrWorker.

All tests are skipped off Windows. The sampler tests capture real
screen tiles; the OCR live test recognizes a rendered "2,000" through
the actual PowerShell/WinRT path (skipped when PIL is unavailable).
"""

from __future__ import annotations

import io
import os
import sys
import time
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

WIN32 = sys.platform == "win32"

if WIN32:
    from diffy.platform_win.screen_sampler import (
        CROP_MAX_H, CROP_MAX_W, ScreenSampler)
    from diffy.platform_win.ocr import OcrWorker, bmp_encode
    from diffy.platform_win.monitors import enum_monitors

try:
    from PIL import Image, ImageDraw, ImageFont
    HAVE_PIL = True
except Exception:
    HAVE_PIL = False


def wait_for(fn, timeout, step=0.05):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


@unittest.skipUnless(WIN32, "win32 only")
class TestScreenSampler(unittest.TestCase):
    def setUp(self):
        self.mons = [tuple((m.left, m.top, m.right, m.bottom))
                     for m in enum_monitors()]
        m = self.mons[0]
        self.tile = (m[0] + 40, m[1] + 40,
                     min(m[0] + 440, m[2] - 20),
                     min(m[1] + 340, m[3] - 20))

    def _sampler(self, **kw):
        kw.setdefault("focused_rect", lambda: self.tile)
        kw.setdefault("creature_monitor", lambda: 0)
        kw.setdefault("can_capture", lambda: True)
        return ScreenSampler(self.mons, **kw)

    def test_produces_downsampled_frame_and_stops(self):
        s = self._sampler()
        try:
            s.start()
            frames = wait_for(s.latest, 3.0)
            self.assertTrue(frames, "no frame within 3 s")
            f = frames[0]
            self.assertEqual(f.scale, s.scale)
            w, h = f.rect[2] - f.rect[0], f.rect[3] - f.rect[1]
            self.assertEqual(f.rgb.shape, (h // s.scale, w // s.scale, 3))
            self.assertEqual(f.rgb.dtype, np.uint8)
            self.assertIn(f.source, ("tile", "monitor"))
            st = s.stats()
            self.assertIn(st["status"], ("ok", "blocked"))
        finally:
            s.stop()
        self.assertFalse(s.running)

    def test_blocked_policy_suppresses_capture(self):
        s = self._sampler(can_capture=lambda: False)
        s.start()
        try:
            time.sleep(0.8)
            self.assertEqual(s.latest(), [])
            self.assertEqual(s.stats()["status"], "blocked")
        finally:
            s.stop()

    def test_adaptive_interval_tracks_capture_cost(self):
        def slow(rect, w, h):
            time.sleep(0.030)                    # ~30 ms per capture
            return b"\x7f" * (w * h * 4 // 64)   # len checked only >=
        s = self._sampler()
        s._capture_fn = lambda rect, w, h: (
            time.sleep(0.030), b"\x7f" * ((w // 8) * (h // 8) * 4))[1]
        s.start()
        try:
            time.sleep(2.5)
            # 30 ms of capture targets <=40 ms/s duty: interval must be
            # well above the 0.33 s floor (~0.75 s per capture)
            self.assertGreater(s._interval, 0.5)
            self.assertLessEqual(s._interval, 3.0)
            self.assertLess(s.stats()["duty"], 0.2)
        finally:
            s.stop()

    def test_crop_fullres_and_clipped(self):
        got = []
        s = self._sampler(crop_sink=lambda i, w, h, b, o:
                          got.append((i, w, h, b, o)))
        s.start()
        try:
            big = (self.tile[0], self.tile[1],
                   self.tile[0] + 3000, self.tile[1] + 900)
            cid = s.request_crop(big)
            self.assertIsNotNone(cid)
            hit = wait_for(lambda: got or None, 3.0)
            self.assertTrue(hit, "crop never delivered")
            _id, w, h, bgra, origin = hit[0]
            self.assertLessEqual(w, CROP_MAX_W)
            self.assertLessEqual(h, CROP_MAX_H)
            self.assertEqual(len(bgra), w * h * 4)
            self.assertEqual(origin, (self.tile[0], self.tile[1]))
        finally:
            s.stop()

    def test_crop_blocked_rect_dropped(self):
        s = self._sampler(blocked=lambda: [self.tile])
        self.assertIsNone(s.request_crop(self.tile))

    def test_blocked_region_masked_in_frames(self):
        s = self._sampler(blocked=lambda: [self.tile])
        s._capture_fn = lambda rect, w, h: \
            b"\xff" * ((w // 8) * (h // 8) * 4)
        s.start()
        try:
            frames = wait_for(s.latest, 3.0)
            self.assertTrue(frames)
            self.assertTrue((frames[0].rgb == 0).all())
        finally:
            s.stop()


@unittest.skipUnless(WIN32, "win32 only")
class TestOcrWorker(unittest.TestCase):
    def test_bmp_encode_layout(self):
        bgra = bytes(range(16))
        bmp = bmp_encode(2, 2, bgra)
        self.assertEqual(bmp[:2], b"BM")
        import struct
        _sig, size, _r1, _r2, off = struct.unpack("<2sIHHI", bmp[:14])
        self.assertEqual(off, 54)
        self.assertEqual(size, 54 + 16)
        (hsz, w, h, planes, bpp, comp, _img, _x, _y,
         _cu, _ci) = struct.unpack("<IiiHHIIiiII", bmp[14:54])
        self.assertEqual((hsz, w, h, planes, bpp, comp),
                         (40, 2, 2, 1, 32, 0))
        self.assertEqual(bmp[54:], bgra)

    def test_submit_disabled_and_queue_bound(self):
        w = OcrWorker()
        w.set_enabled(False)
        self.assertFalse(w.submit(1, 2, 2, b"\x00" * 16, (0, 0)))
        w.set_enabled(True)
        for i in range(5):
            self.assertTrue(w.submit(i, 2, 2, b"\x00" * 16, (0, 0)))
        self.assertEqual(len(w._queue), 2)      # bounded, newest wins
        self.assertEqual(w._queue[-1][0], 4)

    def test_rate_limits_and_restart_budget(self):
        t = [1000.0]
        w = OcrWorker(clock=lambda: t[0])

        class FakeProc:
            def __init__(self):
                self.stdin = io.BytesIO()

            def poll(self):
                return None

        w._proc = FakeProc()
        w.submit(1, 2, 2, b"\x00" * 16, (0, 0))
        w.submit(2, 2, 2, b"\x00" * 16, (0, 0))
        w._maybe_send(t[0])                      # newest (id 2) goes out
        self.assertIsNotNone(w._in_flight)
        self.assertEqual(w._in_flight[0], 2)
        self.assertEqual(len(w._queue), 0)       # stale dropped
        t[0] += 0.4                              # < 0.8 s gap
        w._in_flight = None
        w.submit(3, 2, 2, b"\x00" * 16, (0, 0))
        w._maybe_send(t[0])
        self.assertIsNone(w._in_flight)          # rate limited
        t[0] += 0.5
        w._maybe_send(t[0])
        self.assertIsNotNone(w._in_flight)
        # restart budget: >3 restarts inside 10 min -> unavailable
        for i in range(4):
            w._note_restart(t[0] + i)
        self.assertEqual(w._status, "OCR unavailable")

    @unittest.skipUnless(HAVE_PIL, "PIL not importable")
    def test_live_ocr_recognizes_number(self):
        w, h = 420, 140
        img = Image.new("RGB", (w, h), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font = None
        for name in ("segoeui.ttf", "arial.ttf"):
            try:
                font = ImageFont.truetype(name, 96)
                break
            except OSError:
                continue
        draw.text((30, 14), "2,000", fill=(0, 0, 0), font=font)
        arr = np.asarray(img, dtype=np.uint8)
        bgra_top = np.dstack([arr[..., ::-1],
                              np.full((h, w), 255, np.uint8)])
        bgra = np.ascontiguousarray(bgra_top[::-1]).tobytes()  # bottom-up
        worker = OcrWorker()
        try:
            worker.start()
            self.assertTrue(worker.submit(1, w, h, bgra, (500, 300)))
            words = wait_for(worker.results, 8.0)
            self.assertTrue(words, "no OCR result within 8 s")
            joined = " ".join(t for t, _r in words)
            self.assertIn("2,000", joined)
            for _t, r in words:
                self.assertGreaterEqual(r[0], 500.0)   # desktop coords
                self.assertGreaterEqual(r[1], 300.0)
            self.assertGreater(worker.latency_ms, 0.0)
        finally:
            reader = worker._reader
            worker.shutdown()
        self.assertEqual(worker._proc, None)
        self.assertFalse(reader.is_alive())


if __name__ == "__main__":
    unittest.main()
