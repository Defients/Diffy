"""The creative mind and the generalized build — Phase 2's heart.

Deterministic composition, species-visible difference, the bench as
physical truth, blueprint availability from materials, and the
choreography adapting to what is being made.
"""

import unittest

from diffy.creature.create import (available_blueprints, effect_scores,
                                   plan_creation)
from diffy.den.builder import BuildDirector, SPECIES_PACE
from diffy.den.objects import ToyWorld
from diffy.sim.region import Rect


class TestEffectScores(unittest.TestCase):
    def test_species_taste_reads_through_effect_choice(self):
        # the honest character read: weather is a contemplative object,
        # so subtle Piv rates it highest of all species; bold Que is
        # the creature of the ringing column instead
        que = effect_scores("que")      # bold 1.2, subtle 0.8
        piv = effect_scores("piv")      # bold 0.8, subtle 1.3
        self.assertGreater(que["chime"], piv["chime"])
        self.assertGreater(piv["constellation"], que["constellation"])
        self.assertGreater(piv["weather"], que["weather"])

    def test_unknown_species_is_neutral(self):
        scores = effect_scores("nonexistent")
        self.assertTrue(all(0.5 < v < 1.5 for v in scores.values()))


class TestAvailability(unittest.TestCase):
    def test_starter_bench_builds_triad_not_ring(self):
        # the first making is the weather machine because three pieces
        # are what a triad needs and a ring needs four — emergence,
        # not scripting
        avail = available_blueprints(3)
        self.assertIn("weather_machine", avail)
        self.assertIn("chime_column", avail)      # column: 3 members
        self.assertNotIn("constellation_vessel", avail)

    def test_fuller_bench_unlocks_the_ring(self):
        self.assertIn("constellation_vessel", available_blueprints(4))

    def test_empty_bench_builds_nothing(self):
        self.assertEqual(available_blueprints(0), ())
        self.assertEqual(available_blueprints(1), ())


class TestPlanCreation(unittest.TestCase):
    def _plan(self, species="piv", kinds=("shard", "shard", "spark"),
              **kw):
        args = dict(bench_kinds=list(kinds), treasury_keys=(),
                    history=(), inspiration={"duet": 2}, seed=5,
                    bond=0.4, wall_t=1700000000.0)
        args.update(kw)
        return plan_creation(species, **args)

    def test_deterministic_same_life_same_plan(self):
        a = self._plan()
        b = self._plan()
        self.assertEqual(a, b)

    def test_first_build_on_starter_bench_is_weather(self):
        plan = self._plan()
        self.assertEqual(plan["blueprint"], "weather_machine")

    def test_composition_is_the_bench_truth(self):
        plan = self._plan(kinds=("shard", "spark", "spark"))
        # the spark builds as ember heartwood; nothing else enters
        self.assertEqual(plan["materials"], {"shard": 1, "ember": 2})

    def test_treasury_contour_enters_the_plan(self):
        plan = self._plan(treasury_keys=["m_ab12"])
        self.assertEqual(plan["motif"]["type"], "traded")
        self.assertEqual(plan["motif"]["key"], "m_ab12")

    def test_history_bans_repeats(self):
        first = self._plan()
        second = self._plan(history={first["blueprint"]},
                            kinds=("shard", "shard", "shard", "shard"))
        self.assertNotEqual(second["blueprint"], first["blueprint"])

    def test_species_shape_different_objects(self):
        # same bench, same life — different animals make differently
        que = self._plan(species="que", kinds=("shard", "shard",
                                               "shard", "shard"),
                         history=set(), seed=5)
        glim = self._plan(species="glim", kinds=("shard", "shard",
                                                 "shard", "shard"),
                          history=set(), seed=5)
        # at minimum their effect tunings diverge; usually more
        self.assertTrue(que["params"] != glim["params"] or
                        que["blueprint"] != glim["blueprint"] or
                        que["motif"] != glim["motif"])

    def test_creation_metadata_carries_the_why(self):
        plan = self._plan(inspiration={"duet": 3, "discovery": 1})
        self.assertEqual(plan["created"]["inspiration"],
                         {"duet": 3, "discovery": 1})
        self.assertEqual(plan["created"]["species"], "piv")
        self.assertAlmostEqual(plan["created"]["bond"], 0.4)
        self.assertEqual(plan["created"]["t"], 1700000000.0)

    def test_nothing_buildable_no_plan(self):
        self.assertIsNone(self._plan(kinds=("shard",)))


class TestBuilderV2(unittest.TestCase):
    def _toy(self, n=3):
        w = ToyWorld(560, 420)
        while len(w.pieces) < n:
            from diffy.den.objects import Piece
            w.add_piece(Piece("extra_%d" % n, "shard",
                              200 + n * 30, 300, rot=0.5))
            n -= 1
        return w

    def test_vessel_build_uses_ring_formation(self):
        import numpy as np
        toy = self._toy(4)
        rect = Rect(100, 100, 660, 520)
        plan = {"blueprint": "constellation_vessel",
                "materials": {"shard": 4},
                "motif": {"type": "spiral", "key": None},
                "params": {"warmth": 0.5}, "created": {}}
        bd = BuildDirector(toy, rect, np.random.default_rng(5),
                           plan=plan, species="piv")
        # run the beat headlessly with a fake brain-free guide path
        class FakeBrain:
            t = 0.0
            state = None
            waypoint = None
            class regard:
                @staticmethod
                def notice(*a, **k):
                    return True
            def attend(self, *a, **k):
                return True
        brain = FakeBrain()
        now = 0.0
        while not bd.finished and now < 60.0:
            now += 1 / 60.0
            bd.step(1 / 60.0, now, brain)
        self.assertTrue(bd.snapped)
        self.assertEqual(len(toy.inventions), 1)
        inv = toy.inventions[0]
        self.assertEqual(inv.bp, "constellation_vessel")
        self.assertEqual(inv.motif["type"], "spiral")
        # the proximity test: no tap event, but the waking happened
        self.assertIn("invention_tested", bd.events)
        self.assertNotIn("weather_tap", bd.events)
        self.assertIn("made:constellation_vessel", bd.events)

    def test_species_pace_differs(self):
        self.assertLess(SPECIES_PACE["que"], SPECIES_PACE["piv"])
        self.assertLess(SPECIES_PACE["piv"], SPECIES_PACE["glim"])

    def test_legacy_default_plan_is_weather(self):
        import numpy as np
        toy = self._toy(3)
        rect = Rect(100, 100, 660, 520)
        bd = BuildDirector(toy, rect, np.random.default_rng(5))
        self.assertEqual(bd.plan["blueprint"], "weather_machine")


if __name__ == "__main__":
    unittest.main()
