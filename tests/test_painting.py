"""Memory painting v1 — derivation purity, forms, bounded variation."""
import unittest

from diffy.den.painting import paint


def _entry(eid, kind, sig=None):
    return {"id": eid, "kind": kind, "sig": sig or ("sig%d" % eid),
            "t": 100.0, "tier": "episode", "refs": {}}


class TestPainting(unittest.TestCase):
    def test_traded_contour_becomes_the_texture(self):
        pts = [[0.1, 0.2], [0.5, 0.5], [0.9, 0.8], [0.3, 0.7],
               [0.4, 0.1], [0.6, 0.3], [0.2, 0.9], [0.8, 0.4]]
        tex = paint(_entry(1, "duet"), treasury_pts=pts)
        self.assertEqual(tex["form"], "contour")
        self.assertEqual(len(tex["points"]), len(pts))
        # compressed into a small frame — the largest coordinate is bounded
        biggest = max(max(abs(p[0]), abs(p[1])) for p in tex["points"])
        self.assertLessEqual(biggest, 0.6)
        # centered — the composition hovers around its own middle
        cx = sum(p[0] for p in tex["points"]) / len(tex["points"])
        self.assertAlmostEqual(cx, 0.0, places=2)

    def test_contour_overrides_the_form_table(self):
        # even a homecoming — whose table form is rings — paints as the
        # contour when one exists: the line itself always wins
        pts = [[0.1 + i * 0.1, 0.5] for i in range(8)]
        tex = paint(_entry(2, "homecoming"), treasury_pts=pts)
        self.assertEqual(tex["form"], "contour")

    def test_kind_forms_without_contours(self):
        self.assertEqual(paint(_entry(3, "homecoming"))["form"], "rings")
        self.assertEqual(paint(_entry(4, "discovery"))["form"], "scatter")
        self.assertEqual(paint(_entry(5, "game_session"))["form"], "sundial")
        self.assertEqual(paint(_entry(6, "mystery"))["form"], "rings")

    def test_determinism_is_absolute(self):
        e = _entry(7, "discovery")
        a, b = paint(e), paint(dict(e))
        self.assertEqual(a, b)
        # and a different entry paints differently somewhere
        c = paint(_entry(8, "discovery"))
        self.assertNotEqual((a["hue"], a["points"]), (c["hue"], c["points"]))

    def test_variation_is_bounded(self):
        # fifty different homecomings: all recognizably rings, hues
        # inside a narrow band around the family color
        hues = [paint(_entry(100 + i, "homecoming"))["hue"]
                for i in range(50)]
        base = (1.00, 0.78, 0.45)
        for h in hues:
            for channel, b in zip(h, base):
                self.assertAlmostEqual(channel, b, delta=0.12)
            self.assertTrue(all(0.15 <= c <= 1.0 for c in h))

    def test_points_exist_for_every_form(self):
        for kind in ("duet", "homecoming", "discovery", "game_session"):
            tex = paint(_entry(9, kind))
            self.assertTrue(tex["points"], kind)
            self.assertTrue(all(len(p) == 2 for p in tex["points"]))

    def test_warmth_stays_in_band(self):
        for i in range(30):
            tex = paint(_entry(200 + i, "duet"))
            self.assertTrue(0.3 <= tex["warmth"] <= 0.8, tex["warmth"])

    def test_garbage_is_empty_not_explosive(self):
        self.assertEqual(paint(None), {})
        self.assertEqual(paint({"no": "kind"})["form"], "rings")


if __name__ == "__main__":
    unittest.main()
