"""Frame telemetry — honest presentation-rate, busy-time and pacing metrics.

V1.2 conflated "frames per second" with "milliseconds of work per frame":
``fps`` was computed as 1000/busy_ms, which overstates the real rate the
moment a frame leaves idle time on the table, and understates it when the
loop runs late. This module separates the three quantities:

  * ``busy_ms``      — work actually performed inside one iteration
                       (perception + sim + trails + raster + present)
  * ``interval_s``   — present-to-present cadence; the REAL frame rate
  * ``overruns``     — frames whose busy time exceeded the pacing budget
  * ``catchup_drops``— fixed-step sim backlog discarded after a stall

Subsystem costs are tracked as EMAs; per-frame history lives in bounded
ring buffers. Pure Python, no Win32 — fully unit-testable.
"""

from __future__ import annotations

from collections import deque
from typing import Any


class FrameProfiler:
    """Bounded per-frame telemetry for the render loop."""

    EMA_ALPHA = 0.1

    def __init__(self, capacity: int = 240):
        # ~4 s of history at 60 fps — enough for a stable p95 without being
        # a memory or staleness hazard.
        self._busy_ms: deque[float] = deque(maxlen=capacity)
        self._interval_s: deque[float] = deque(maxlen=capacity)
        self.frames: int = 0
        self.overruns: int = 0
        self.catchup_drops: int = 0
        self._frame_start: float | None = None
        self._last_present: float | None = None
        self._sub_ms: dict[str, float] = {}

    # ------------------------------------------------------ loop hooks
    def frame_begin(self, now: float) -> None:
        self._frame_start = now

    def frame_end(self, now: float, budget_s: float) -> float:
        """Close the frame; returns measured busy ms."""
        if self._frame_start is None:
            return 0.0
        busy_ms = max(0.0, (now - self._frame_start) * 1000.0)
        self._busy_ms.append(busy_ms)
        if busy_ms > budget_s * 1000.0:
            self.overruns += 1
        self._frame_start = None
        return busy_ms

    def presented(self, now: float) -> None:
        """Mark the instant a finished frame becomes visible.

        The real frame rate is count(presents)/span(presents), which folds
        in pacing waits — unlike a busy-time inversion.
        """
        if self._last_present is not None and now > self._last_present:
            self._interval_s.append(now - self._last_present)
        self._last_present = now
        self.frames += 1

    def record_subsystem(self, name: str, ms: float) -> None:
        prev = self._sub_ms.get(name)
        self._sub_ms[name] = (
            float(ms) if prev is None
            else prev + self.EMA_ALPHA * (float(ms) - prev))

    def record_catchup(self, dropped_steps: int) -> None:
        if dropped_steps > 0:
            self.catchup_drops += int(dropped_steps)

    # --------------------------------------------------------- queries
    @staticmethod
    def _percentile(sorted_vals: list[float], q: float) -> float:
        if not sorted_vals:
            return 0.0
        idx = min(len(sorted_vals) - 1,
                  max(0, int(q * (len(sorted_vals) - 1) + 0.5)))
        return sorted_vals[idx]

    def metrics(self) -> dict[str, Any]:
        busy = sorted(self._busy_ms)
        iv = sorted(self._interval_s)
        n_iv = len(iv)
        span = sum(self._interval_s)
        real_fps = (n_iv / span) if span > 0 else 0.0
        busy_mean = (sum(busy) / len(busy)) if busy else 0.0
        iv_mean_ms = (sum(iv) / n_iv * 1000.0) if iv else 0.0
        idle_frac = (
            max(0.0, 1.0 - busy_mean / iv_mean_ms)
            if iv_mean_ms > 1e-6 else 0.0)
        return {
            "frames": self.frames,
            "real_fps": real_fps,
            "interval_ms": iv_mean_ms,
            "interval_p95_ms": self._percentile(iv, 0.95) * 1000.0,
            "busy_ms": busy_mean,
            "busy_p95_ms": self._percentile(busy, 0.95),
            "idle_fraction": idle_frac,
            "overruns": self.overruns,
            "catchup_drops": self.catchup_drops,
            "subsystems_ms": dict(self._sub_ms),
            "window_frames": len(self._busy_ms),
        }

    def reset(self) -> None:
        """Restart measurement (e.g. after a long hidden period so stale
        intervals don't poison the rate estimate)."""
        self._busy_ms.clear()
        self._interval_s.clear()
        self._frame_start = None
        self._last_present = None
