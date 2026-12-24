"""DebugMarks — the world-space focus-reticle layer.

Headless: point extraction from snapshot-shaped dicts + stub sims,
bounds quantization/union/clipping, and premultiplied-BGRA stamping —
no Tk, no Win32, no rng (the pulse runs on sim time).
"""

from __future__ import annotations

import os
import sys
import unittest
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from diffy.render.debug_marks import DebugMarks, KIND_RGB


def _snap(**kw):
    d = {"waypoint": None, "regard": {}, "curiosity": {},
         "center": np.array([400.0, 400.0]), "t": 1.0}
    d.update(kw)
    return d


def _sim(brain=None, perc=None):
    return SimpleNamespace(brain=brain, last_percept=perc)


class TestPoints(unittest.TestCase):
    def test_empty_when_unfocused(self):
        dm = DebugMarks()
        self.assertEqual(dm.points(_snap(), None), [])
        self.assertEqual(dm.last_points, [])

    def test_all_kinds(self):
        dm = DebugMarks()
        brain = SimpleNamespace(_ledge_goal=(820.0, 9.0, "sidle"),
                                _perch_y=188.0, _ledge={"top": 188.0})
        perc = SimpleNamespace(contact="touch",
                               contact_pos=np.array([410.0, 390.0]))
        pts = dm.points(_snap(
            waypoint=np.array([500.0, 300.0]),
            regard={"focus": (700.0, 200.0)},
            curiosity={"point": (900.0, 400.0)}),
            _sim(brain, perc))
        kinds = {p["kind"] for p in pts}
        self.assertEqual(kinds, {"waypoint", "regard", "curiosity",
                                 "ledge", "contact"})
        by = {p["kind"]: p for p in pts}
        self.assertEqual((by["ledge"]["x"], by["ledge"]["y"]),
                         (820.0, 188.0))
        self.assertEqual(by["curiosity"]["rgb"], KIND_RGB["curiosity"])

    def test_ledge_y_falls_back_to_ledge_top(self):
        dm = DebugMarks()
        brain = SimpleNamespace(_ledge_goal=(50.0, 9.0, "peek"),
                                _perch_y=None, _ledge={"top": 77.0})
        pts = dm.points(_snap(), _sim(brain, None))
        self.assertEqual(len(pts), 1)
        self.assertEqual((pts[0]["x"], pts[0]["y"]), (50.0, 77.0))

    def test_ledge_skipped_without_y(self):
        dm = DebugMarks()
        brain = SimpleNamespace(_ledge_goal=(50.0, 9.0, "peek"),
                                _perch_y=None, _ledge=None)
        self.assertEqual(dm.points(_snap(), _sim(brain, None)), [])

    def test_contact_only_on_touch(self):
        dm = DebugMarks()
        for band, want in (("touch", 1), ("near", 0), ("prox", 0),
                           ("none", 0)):
            perc = SimpleNamespace(contact=band,
                                   contact_pos=np.array([1.0, 2.0]))
            pts = dm.points(_snap(), _sim(None, perc))
            self.assertEqual(len(pts), want, band)

    def test_garbage_values_ignored(self):
        dm = DebugMarks()
        pts = dm.points(_snap(
            waypoint=(float("nan"), 5.0),
            regard={"focus": ("a",)},
            curiosity={"point": None}), None)
        self.assertEqual(pts, [])


class TestBounds(unittest.TestCase):
    def test_no_points_returns_union(self):
        dm = DebugMarks()
        self.assertIsNone(dm.bounds([], (400, 400), 1600, 1200))
        self.assertEqual(dm.bounds([], (400, 400), 1600, 1200,
                                   union_with=(0, 0, 64, 64)),
                         (0, 0, 64, 64))

    def test_quantized_covers_points(self):
        dm = DebugMarks()
        pts = [{"kind": "waypoint", "x": 500.0, "y": 300.0,
                "rgb": KIND_RGB["waypoint"]},
               {"kind": "regard", "x": 700.0, "y": 200.0,
                "rgb": KIND_RGB["regard"]}]
        x, y, w, h = dm.bounds(pts, (400, 400), 1600, 1200)
        self.assertEqual(x % 16, 0)
        self.assertEqual(y % 16, 0)
        self.assertEqual(w % 16, 0)
        self.assertLessEqual(x, 500 - 34)
        self.assertGreaterEqual(x + w, 700 + 34)
        self.assertLessEqual(y, 200 - 34)
        self.assertGreaterEqual(y + h, 300 + 34)
        # anchored on the creature center — it must be inside too
        self.assertLessEqual(x, 400)
        self.assertGreaterEqual(x + w, 400)

    def test_clipped_to_caps(self):
        dm = DebugMarks()
        pts = [{"kind": "waypoint", "x": 5000.0, "y": 5000.0,
                "rgb": KIND_RGB["waypoint"]}]
        x, y, w, h = dm.bounds(pts, (400, 400), 800, 600)
        self.assertLessEqual(w, 800)
        self.assertLessEqual(h, 600)

    def test_union_with_existing(self):
        dm = DebugMarks()
        pts = [{"kind": "waypoint", "x": 900.0, "y": 900.0,
                "rgb": KIND_RGB["waypoint"]}]
        x, y, w, h = dm.bounds(pts, (400, 400), 1600, 1200,
                               union_with=(100, 100, 200, 200))
        self.assertLessEqual(x, 100)
        self.assertLessEqual(y, 100)
        self.assertGreaterEqual(x + w, 900 + 34)


class TestRenderInto(unittest.TestCase):
    def _frame(self, w=200, h=200):
        return np.zeros((h, w, 4), dtype=np.uint8)

    def test_stamps_ring(self):
        dm = DebugMarks()
        pts = [{"kind": "waypoint", "x": 100.0, "y": 100.0,
                "rgb": KIND_RGB["waypoint"]}]
        fr = self._frame()
        self.assertTrue(dm.render_into(fr, (0, 0), t=1.0, points=pts))
        self.assertGreater(int(fr[:, :, 3].max()), 100)
        # the stamp writes inside the footprint only
        self.assertEqual(int(fr[:50, :, 3].max()), 0)

    def test_empty_returns_false(self):
        dm = DebugMarks()
        fr = self._frame()
        self.assertFalse(dm.render_into(fr, (0, 0), t=1.0, points=[]))
        self.assertFalse(dm.render_into(None, (0, 0), t=1.0,
                                        points=[{"kind": "waypoint",
                                                 "x": 0, "y": 0,
                                                 "rgb": (1, 2, 3)}]))

    def test_edge_clipping(self):
        dm = DebugMarks()
        pts = [{"kind": "waypoint", "x": -10.0, "y": 199.0,
                "rgb": KIND_RGB["waypoint"]}]
        fr = self._frame()
        self.assertTrue(dm.render_into(fr, (0, 0), t=0.5, points=pts))
        self.assertGreater(int(fr[:, :, 3].max()), 0)

    def test_outside_frame_skipped(self):
        dm = DebugMarks()
        pts = [{"kind": "waypoint", "x": 5000.0, "y": 5000.0,
                "rgb": KIND_RGB["waypoint"]}]
        fr = self._frame()
        self.assertFalse(dm.render_into(fr, (0, 0), t=0.5, points=pts))
        self.assertEqual(int(fr[:, :, 3].max()), 0)

    def test_uses_last_points_when_omitted(self):
        dm = DebugMarks()
        dm.last_points = [{"kind": "contact", "x": 60.0, "y": 60.0,
                           "rgb": KIND_RGB["contact"]}]
        fr = self._frame()
        self.assertTrue(dm.render_into(fr, (0, 0), t=0.0))
        self.assertGreater(int(fr[:, :, 3].max()), 0)

    def test_premultiplied_invariant(self):
        """Composite keeps rgb <= alpha (premultiplied contract)."""
        dm = DebugMarks()
        pts = [{"kind": "regard", "x": 100.0, "y": 100.0,
                "rgb": KIND_RGB["regard"]}]
        fr = self._frame()
        dm.render_into(fr, (0, 0), t=1.0, points=pts)
        self.assertTrue((fr[:, :, :3] <= fr[:, :, 3:4]).all())


if __name__ == "__main__":
    unittest.main()
