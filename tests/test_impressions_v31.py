"""v3.1 glass upgrade — sites, slots, attention, sigils, ripple."""
import math
import unittest

import numpy as np


def _bounds_rect(x0=0, y0=0, x1=1920, y1=1080):
    class B:
        @staticmethod
        def contains(x, y, margin=0.0):
            return (x0 + margin <= x <= x1 - margin and
                    y0 + margin <= y <= y1 - margin)
    return B()


class TestDifferenceSite(unittest.TestCase):

    def test_window_kinds_press_at_focused_edge(self):
        from diffy.impressions import difference_site
        from diffy.sim.region import Rect
        focused = Rect(200, 100, 1200, 700)
        # cursor beside the window's right edge -> mark lands just
        # outside the right border, not on the creature, not the cursor
        site = difference_site("long_dwell", cursor=(1250, 400),
                               focused=focused, body=(900, 900))
        self.assertAlmostEqual(site[0], 1230.0)
        self.assertAlmostEqual(site[1], 400.0)

    def test_site_uses_nearest_edge(self):
        from diffy.impressions import difference_site
        from diffy.sim.region import Rect
        focused = Rect(200, 100, 1200, 700)
        site = difference_site("rapid_switching", cursor=(700, 50),
                               focused=focused, body=(700, 900))
        self.assertAlmostEqual(site[0], 700.0)
        self.assertAlmostEqual(site[1], 70.0)     # top edge - offset

    def test_window_kind_without_focus_falls_to_cursor(self):
        from diffy.impressions import difference_site
        site = difference_site("alternation", cursor=(500, 500),
                               focused=None, body=(100, 100))
        self.assertEqual(site, (500, 500))

    def test_idle_kinds_press_beside_the_hand(self):
        from diffy.impressions import difference_site
        from diffy.sim.region import Rect
        site = difference_site("extended_idle", cursor=(640, 480),
                               focused=Rect(0, 0, 100, 100),
                               body=(10, 10))
        self.assertEqual(site, (640, 480))

    def test_other_kinds_press_at_the_creature(self):
        from diffy.impressions import difference_site
        from diffy.sim.region import Rect
        site = difference_site("learning_confirmed", cursor=(640, 480),
                               focused=Rect(0, 0, 100, 100),
                               body=(300, 700))
        self.assertEqual(site, (300, 700))

    def test_degenerate_focus_rect_ignored(self):
        from diffy.impressions import difference_site
        from diffy.sim.region import Rect
        site = difference_site("long_dwell", cursor=(500, 500),
                               focused=Rect(10, 10, 30, 20),
                               body=(100, 100))
        self.assertEqual(site, (500, 500))        # cursor fallback


class TestSlotting(unittest.TestCase):

    def _glass(self):
        from diffy.impressions import Glass
        g = Glass()
        g.bounds = _bounds_rect()
        return g

    def test_marks_never_stack(self):
        g = self._glass()
        for i in range(6):
            g.press_difference(category="long_dwell", action="journal",
                               score=0.7, fact="", signature=f"s{i}",
                               pos=(960, 540), t=float(i))
        xs = [(it.x, it.y) for it in g.items]
        for i in range(len(xs)):
            for j in range(i + 1, len(xs)):
                d = math.hypot(xs[i][0] - xs[j][0], xs[i][1] - xs[j][1])
                self.assertGreater(d, 70.0,
                                   f"marks {i},{j} stacked at d={d:.0f}")

    def test_mark_avoids_the_hand(self):
        g = self._glass()
        g.set_attention((960, 540))
        g.press_difference(category="rest", action="journal", score=0.5,
                           fact="", signature="rest", pos=(960, 540), t=1.0)
        it = g.items[-1]
        self.assertGreater(
            math.hypot(it.x - 960, it.y - 540), 70.0,
            "mark landed on the hand")

    def test_slots_stay_inside_bounds(self):
        g = self._glass()
        g.bounds = _bounds_rect(0, 0, 800, 600)
        for i in range(8):
            g.press_difference(category="return_visit", action="journal",
                               score=0.7, fact="", signature=f"s{i}",
                               pos=(790, 590), t=float(i))
        for it in g.items:
            # slotting aims for the glyph's margin; in a packed corner
            # the anchor is kept — either way the mark's center stays
            # on real desktop
            self.assertTrue(
                g.bounds.contains(it.x, it.y, 0.0),
                f"mark escaped bounds at ({it.x:.0f},{it.y:.0f})")
        # and the packing really did spread them, not stack them
        xs = [(it.x, it.y) for it in g.items]
        spread = max(math.hypot(xs[i][0] - xs[j][0],
                                xs[i][1] - xs[j][1])
                     for i in range(len(xs)) for j in range(i))
        self.assertGreater(spread, 90.0)

    def test_deterministic_layout(self):
        from diffy.impressions import Glass
        def layout():
            g = Glass()
            g.bounds = _bounds_rect()
            for i in range(4):
                g.press_difference(category="sundial" if False else
                                   "long_dwell", action="journal",
                                   score=0.7, fact="", signature=f"s{i}",
                                   pos=(960, 540), t=float(i))
            return [(round(it.x, 3), round(it.y, 3)) for it in g.items]
        self.assertEqual(layout(), layout())

    def test_clear_resets_attention(self):
        g = self._glass()
        g.set_attention((1, 2))
        g.clear()
        self.assertIsNone(g._attention)


class TestAttention(unittest.TestCase):

    def test_marks_wake_near_the_hand(self):
        from diffy.impressions import Glass
        g = Glass()
        g.bounds = _bounds_rect()
        g.press_difference(category="long_dwell", action="journal",
                           score=0.7, fact="", signature="a",
                           pos=(400, 400), t=0.0)
        g.press_difference(category="long_dwell", action="journal",
                           score=0.7, fact="", signature="b",
                           pos=(1500, 400), t=0.0)
        g.now = 3.0
        g.set_attention((g.items[0].x, g.items[0].y))
        blooms = g.snapshot()["blooms"]
        by_kind = {id(b["x"]): b for b in blooms}
        near = blooms[0]
        far = next(b for b in blooms
                   if math.hypot(b["x"] - blooms[0]["x"],
                                 b["y"] - blooms[0]["y"]) > 500)
        self.assertGreater(near["hot"], 0.9)
        self.assertEqual(far["hot"], 0.0)

    def test_world_feeds_attention(self):
        from diffy.sim.world import Sim
        from diffy.sim.region import Region, Rect
        sim = Sim(Region([Rect(0, 0, 1920, 1080)]), seed=3)
        sim.feed_cursor(np.array([500.0, 500.0]))
        self.assertIsNotNone(sim.glass._attention)
        sim.feed_cursor(None)
        self.assertIsNone(sim.glass._attention)

    def test_world_contains_is_live(self):
        from diffy.sim.world import Sim
        from diffy.sim.region import Region, Rect
        sim = Sim(Region([Rect(0, 0, 800, 600)]), seed=3)
        self.assertTrue(sim.contains(400, 300))
        sim.region = Region([Rect(1000, 1000, 1800, 1600)])
        # bounds go through sim.contains -> always the live region
        self.assertFalse(sim.glass.bounds.contains(400, 300, 10))


class TestSigils(unittest.TestCase):

    def test_every_kind_gets_a_patch(self):
        from diffy.impressions import Glass, _KIND, _GEOMETRY
        g = Glass()
        g.bounds = _bounds_rect()
        for kind in _KIND:
            if kind in _GEOMETRY:
                continue
            g.press_difference(category=kind, action="journal",
                               score=0.7, fact="", signature="t:" + kind,
                               pos=(500, 500), t=0.0)
        for it in g.items:
            self.assertIsNotNone(it.tube, it.kind)
            self.assertTrue(np.isfinite(it.tube).all(), it.kind)
            self.assertLessEqual(float(it.tube.max()), 1.0 + 1e-6,
                                 it.kind)
            self.assertGreater(float(it.tube.max()), 0.3, it.kind)

    def test_sigil_is_deterministic_per_signature(self):
        from diffy.impressions import _render_glyph
        a = _render_glyph("sundial", 12345, 80.0)
        b = _render_glyph("sundial", 12345, 80.0)
        c = _render_glyph("sundial", 54321, 80.0)
        np.testing.assert_array_equal(a, b)
        self.assertFalse(np.array_equal(a, c))

    def test_forms_are_distinct(self):
        from diffy.impressions import _render_glyph
        seen = []
        for form in ("sundial", "bolt", "moon", "rings", "ghost",
                     "seal", "swap", "return", "drip", "sprout",
                     "mend", "press"):
            seen.append(_render_glyph(form, 7, 70.0))
        for i in range(len(seen)):
            for j in range(i + 1, len(seen)):
                self.assertFalse(np.array_equal(seen[i], seen[j]),
                                 f"{i} == {j}")

    def test_blooms_carry_render_state(self):
        from diffy.impressions import Glass
        g = Glass()
        g.bounds = _bounds_rect()
        g.press_difference(category="rapid_switching", action="journal",
                           score=0.7, fact="", signature="s", pos=(500, 500),
                           t=0.0)
        g.now = 0.5
        bloom = g.snapshot()["blooms"][0]
        for key in ("kind", "age", "hot", "tw", "spin", "tube"):
            self.assertIn(key, bloom)
        self.assertEqual(bloom["kind"], "rapid_switching")
        self.assertAlmostEqual(bloom["age"], 0.5)

    def test_sigil_layers_composite(self):
        from diffy.impressions import Glass, composite_blooms, _fields
        g = Glass()
        g.bounds = _bounds_rect()
        g.press_difference(category="rapid_switching", action="journal",
                           score=0.7, fact="", signature="s", pos=(400, 300),
                           t=0.0)
        g.now = 0.5
        bloom = g.snapshot()["blooms"][0]
        xs = np.arange(0, 800, dtype=np.float32)[None, :]
        ys = np.arange(0, 600, dtype=np.float32)[:, None]
        layers = _fields(bloom, xs, ys)
        # halo + sigil + 2 motes + ripple while young
        self.assertGreaterEqual(len(layers), 5)
        frame = np.zeros((600, 800, 4), np.uint8)
        self.assertTrue(composite_blooms(frame, (0, 0), [bloom]))
        self.assertGreater(int((frame[..., 3] > 0).sum()), 500)

    def test_legacy_bloom_forms_still_render(self):
        from diffy.impressions import composite_blooms
        frame = np.zeros((400, 400, 4), np.uint8)
        drew = composite_blooms(frame, (0, 0), [
            {"x": 200, "y": 200, "form": "spark", "radius": 40,
             "alpha": 0.5, "rgb": (1, 1, 1), "rgb2": (1, 0, 0),
             "spin": 1.0},
            {"x": 100, "y": 100, "form": "pool", "radius": 40,
             "alpha": 0.5, "rgb": (1, 1, 1)},
        ])
        self.assertTrue(drew)
        self.assertGreater(int((frame[..., 3] > 0).sum()), 100)


if __name__ == "__main__":
    unittest.main()
