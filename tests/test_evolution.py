"""Evolution cores — registry composition and eligibility purity."""
import math
import unittest

from diffy.evolution.forms import (BRANCHES, branch_spec, branches_for,
                                   compose_silhouette, apply_branch_baseline,
                                   composed_voice, composed_crafting,
                                   composed_taste)
from diffy.evolution import eligibility as elig
from diffy.creature.species import SPECIES
from diffy.sim.brain import Params


class TestRegistry(unittest.TestCase):
    def test_one_branch_per_starter(self):
        for sp in ("que", "piv", "glim"):
            branches = branches_for(sp)
            self.assertEqual(len(branches), 1, sp)
            self.assertEqual(list(branches.values())[0]["species"], sp)

    def test_keys_are_semantic_and_stable_shape(self):
        for key, spec in BRANCHES.items():
            sp, concept = key.split(".")
            self.assertEqual(spec["species"], sp)
            self.assertTrue(concept)
            self.assertIsInstance(spec["name"], str)
            self.assertIn("silhouette", spec)
            self.assertIn("emergence", spec)

    def test_unknown_branch_is_neutral_everywhere(self):
        spec = branch_spec("que.nonexistent")
        self.assertIsNone(spec)
        sil = compose_silhouette({"n_outer": 8, "ring_ratio": 1.35}, "bogus")
        self.assertEqual(sil["n_outer"], 8)
        self.assertEqual(sil["ring_ratio"], 1.35)

    def test_silhouette_composition_deltas_and_clamps(self):
        base = SPECIES["que"]["silhouette"]
        out = compose_silhouette(base, "que.edge")
        self.assertEqual(out["n_outer"], base["n_outer"] - 2)
        self.assertAlmostEqual(out["ring_ratio"],
                               base["ring_ratio"] + 0.18, places=5)
        # species base itself is never mutated
        self.assertEqual(SPECIES["que"]["silhouette"]["n_outer"], 8)
        # body stability envelope holds
        self.assertGreaterEqual(out["n_outer"], 6)

    def test_baseline_composition_multiplicative_and_clamped(self):
        p = Params(activity=0.5, maneuver_cooldown=10.0)
        apply_branch_baseline(p, "que.edge")
        self.assertAlmostEqual(p.activity, 0.5 * 1.12, places=5)
        self.assertAlmostEqual(p.maneuver_cooldown, 10.0 * 0.72, places=5)
        # unknown branch — untouched
        p2 = Params(activity=0.5)
        apply_branch_baseline(p2, "bogus")
        self.assertAlmostEqual(p2.activity, 0.5, places=7)

    def test_branch_never_zeroes_owner_extremes(self):
        p = Params(activity=0.0)
        apply_branch_baseline(p, "glim.crown")
        self.assertEqual(p.activity, 0.0)

    def test_voice_and_crafting_compose_not_replace(self):
        v = composed_voice({"pitch": 1.1}, "que.edge")
        self.assertAlmostEqual(v["pitch"], 1.1 * 0.95, places=5)
        c = composed_crafting(
            {"materials": {"ember": 1.2, "shard": 1.0, "silk": 0.8}},
            "que.edge")
        # species lean deepened, not replaced: ember was 1.2, now more
        self.assertGreater(c["materials"]["ember"], 1.2)
        # silk never zeroes — it leans down, bounded
        self.assertGreater(c["materials"]["silk"], 0.2)
        t = composed_taste({"motion": 1.2}, "que.edge")
        self.assertAlmostEqual(t["motion"], 1.2 * 1.15, places=5)


class TestEligibility(unittest.TestCase):
    def _counts(self, **kw):
        return dict(kw)

    def test_empty_life_is_unripe(self):
        a = elig.evaluate("que", {}, 0)
        self.assertFalse(a["ripe"])
        self.assertEqual(elig.clue_level(a), 0)
        self.assertIsNotNone(a["branch"])   # the path exists, just far

    def test_unadopted_creature_evaluates_nothing(self):
        a = elig.evaluate(None, {"duet": 100}, 3)
        self.assertIsNone(a["branch"])
        self.assertFalse(a["ripe"])

    def test_rich_rounded_life_ripens(self):
        # a que who discovers, builds, and trades lines — with the
        # relationship gate honestly held
        counts = {"discovery": 12, "den_build": 3, "invention": 2,
                  "duet": 14, "echo": 6, "keepsake": 1}
        a = elig.evaluate("que", counts, 1)
        self.assertTrue(a["gate"])
        self.assertTrue(a["ripe"], a["dimensions"])
        self.assertEqual(a["branch"], "que.edge")
        self.assertEqual(elig.clue_level(a), 3)

    def test_relationship_gate_is_load_bearing(self):
        # same dimensional richness, but no traded line and no keepsake
        counts = {"discovery": 12, "den_build": 3, "invention": 2,
                  "duet": 14, "echo": 6}
        a = elig.evaluate("que", counts, 0)
        self.assertFalse(a["gate"])
        self.assertFalse(a["ripe"])
        # dimensions alone would have ripened — the gate is what holds
        self.assertTrue(all(v >= elig.RIPE
                            for v in a["dimensions"].values()))
        # and the clue never shows "ripe" for an unshared life
        self.assertLess(elig.clue_level(a), 3)

    def test_grinding_one_dimension_never_ripens(self):
        # two hundred discoveries, nothing else — saturation caps the
        # one farmed dimension and the others stay flat
        counts = {"discovery": 200}
        a = elig.evaluate("que", counts, 1)
        bold = a["dimensions"]["boldness"]
        self.assertGreater(bold, 0.95)      # saturated, honestly
        self.assertLess(a["dimensions"]["resolution"], 0.05)
        self.assertFalse(a["ripe"])

    def test_saturation_diminishing_returns(self):
        few = {"discovery": 2}
        many = {"discovery": 8}
        huge = {"discovery": 64}
        r_few = elig.evaluate("que", few, 0)["dimensions"]["boldness"]
        r_many = elig.evaluate("que", many, 0)["dimensions"]["boldness"]
        r_huge = elig.evaluate("que", huge, 0)["dimensions"]["boldness"]
        early_gain = r_many - r_few
        late_gain = r_huge - r_many
        self.assertGreater(early_gain, late_gain)

    def test_monotone_in_counts(self):
        # ripeness can never decrease as life accumulates — regression
        # toward one's own becoming is impossible by construction
        base = {"discovery": 4, "duet": 3}
        more = {"discovery": 5, "duet": 3, "den_build": 1}
        a1 = elig.evaluate("que", base, 0)
        a2 = elig.evaluate("que", more, 0)
        for dim in a1["dimensions"]:
            self.assertLessEqual(a1["dimensions"][dim],
                                 a2["dimensions"][dim] + 1e-12)

    def test_deterministic_replay(self):
        counts = {"discovery": 7, "den_build": 2, "duet": 9, "pet": 5}
        a1 = elig.evaluate("piv", counts, 2)
        a2 = elig.evaluate("piv", dict(counts), 2)
        self.assertEqual(a1, a2)

    def test_species_isolation(self):
        # piv's life does not ripen que's branch
        counts = {"discovery": 40, "duet": 40, "pet": 40,
                  "dream_woven": 10, "homecoming": 10}
        a = elig.evaluate("piv", counts, 1)
        self.assertEqual(a["branch"], "piv.lumen")
        self.assertTrue(a["ripe"])
        qa = elig.evaluate("que", counts, 1)
        self.assertEqual(qa["branch"], "que.edge")

    def test_no_wallclock_no_rng(self):
        import inspect
        src = inspect.getsource(elig)
        self.assertNotIn("time.time", src)
        self.assertNotIn("random", src)

    def test_clue_tiers_honest(self):
        low = elig.evaluate("glim", {"duet": 1}, 0)
        mid = elig.evaluate("glim", {"duet": 4, "homecoming": 2,
                                     "den_build": 1}, 0)
        self.assertLessEqual(elig.clue_level(low), 1)
        self.assertGreaterEqual(elig.clue_level(mid),
                                elig.clue_level(low))


if __name__ == "__main__":
    unittest.main()
