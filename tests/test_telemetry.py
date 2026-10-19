"""V1.3 P0 — performance telemetry correctness.

The core regression: V1.2 reported ``fps = 1000 / busy_ms``, which called a
4 ms frame "250 fps" even though the paced loop presented at 60 fps.
FrameProfiler must report the REAL present-to-present rate, honest busy
time, and explicit pacing/overrun/catch-up metrics.
"""

from __future__ import annotations

import os
import tempfile
import unittest

from zwoop.app import ZwoopApp
from zwoop.config import Config
from zwoop.sim.telemetry import FrameProfiler
from zwoop.trails import validate_trails_config


def _paced_frames(prof: FrameProfiler, n: int, busy_s: float,
                  budget_s: float, t0: float = 100.0) -> float:
    """Simulate a paced loop: each iteration does `busy_s` of work then
    waits out the remainder of `budget_s`."""
    t = t0
    for _ in range(n):
        prof.frame_begin(t)
        t += busy_s
        prof.frame_end(t, budget_s)
        prof.presented(t)
        t += max(0.0, budget_s - busy_s)   # pacing wait
    return t


class TestFrameProfiler(unittest.TestCase):
    def test_real_fps_is_presentation_rate_not_busy_inverse(self):
        """THE regression: 4 ms busy at 60 fps pacing must read ~60 fps,
        not 250."""
        prof = FrameProfiler()
        _paced_frames(prof, 120, busy_s=0.004, budget_s=1.0 / 60.0)
        m = prof.metrics()
        self.assertAlmostEqual(m["real_fps"], 60.0, delta=1.0)
        self.assertAlmostEqual(m["busy_ms"], 4.0, delta=0.05)
        self.assertGreater(m["idle_fraction"], 0.7)
        self.assertEqual(m["overruns"], 0)

    def test_overrun_frames_counted(self):
        prof = FrameProfiler()
        _paced_frames(prof, 10, busy_s=0.020, budget_s=1.0 / 60.0)
        m = prof.metrics()
        self.assertEqual(m["overruns"], 10)
        # real rate collapses to the busy-bound rate (wait clamps at 0)
        self.assertAlmostEqual(m["real_fps"], 50.0, delta=2.0)
        self.assertLess(m["idle_fraction"], 0.05)

    def test_interval_p95_catches_jitter(self):
        prof = FrameProfiler()
        t = 0.0
        for i in range(60):
            prof.frame_begin(t)
            busy = 0.002 if i % 10 else 0.015     # one slow frame in ten
            t += busy
            prof.frame_end(t, 1 / 60)
            prof.presented(t)
            t += max(0.0, 1 / 60 - busy)
        m = prof.metrics()
        self.assertGreater(m["interval_p95_ms"], m["interval_ms"])

    def test_catchup_drops_recorded(self):
        prof = FrameProfiler()
        prof.record_catchup(25)
        prof.record_catchup(5)
        prof.record_catchup(0)
        self.assertEqual(prof.metrics()["catchup_drops"], 30)

    def test_subsystem_emas_and_bounds(self):
        prof = FrameProfiler(capacity=32)
        for i in range(200):
            prof.record_subsystem("sim", 0.5 + (0.5 if i > 100 else 0.0))
        m = prof.metrics()
        self.assertIn("sim", m["subsystems_ms"])
        self.assertGreater(m["subsystems_ms"]["sim"], 0.5)
        # history stays bounded
        self.assertLessEqual(len(prof._busy_ms), 32)
        self.assertLessEqual(len(prof._interval_s), 32)

    def test_reset_drops_sleep_gap_from_interval_stats(self):
        prof = FrameProfiler()
        _paced_frames(prof, 30, 0.004, 1 / 60, t0=0.0)
        # hidden for 5s, then reset + resume
        prof.reset()
        _paced_frames(prof, 30, 0.004, 1 / 60, t0=100.0)
        m = prof.metrics()
        self.assertAlmostEqual(m["real_fps"], 60.0, delta=1.0)
        self.assertAlmostEqual(m["interval_ms"], 16.67, delta=0.3)


class TestLiveStatsHonesty(unittest.TestCase):
    def test_live_stats_reports_measured_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = ZwoopApp.__new__(ZwoopApp)
            app.cfg = Config(os.path.join(tmp, "cfg.json"))
            app.trail_engine = None
            app.sim = None
            app.overlay = None
            app.frame_prof = FrameProfiler()
            _paced_frames(app.frame_prof, 90, 0.006, 1 / 60)
            app.frame_prof.record_subsystem("sim", 0.45)
            app.frame_prof.record_subsystem("raster", 2.4)

            st = app._live_stats()
            self.assertAlmostEqual(st["fps"], 60.0, delta=1.0)
            self.assertAlmostEqual(st["busy_ms"], 6.0, delta=0.1)
            self.assertNotAlmostEqual(st["fps"], 1000.0 / st["busy_ms"],
                                      delta=50.0)
            self.assertAlmostEqual(st["sim_ms"], 0.45, delta=0.01)
            self.assertAlmostEqual(st["raster_ms"], 2.4, delta=0.01)
            for key in ("busy_p95_ms", "interval_ms", "overruns",
                        "catchup_drops", "idle_fraction"):
                self.assertIn(key, st)


if __name__ == "__main__":
    unittest.main()
