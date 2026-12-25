"""The creative grammar — amendment 4's contract, tested.

What must be true: bounded composition, never random, never catalog.
Deterministic selection; meaningful variation traced to species,
history and treasury; conservation of structure budgets; defensive
loading that trusts nothing.
"""

import unittest

from diffy.den.craft import (BLUEPRINTS, EFFECTS, MATERIALS,
                             MOTIF_PRIMITIVES, STRUCTURES,
                             blueprint, choose_motif, clean_invention,
                             compose_materials, effect_params,
                             select_blueprint)


class TestGrammarShape(unittest.TestCase):
    def test_every_blueprint_is_coherent(self):
        for key, bp in BLUEPRINTS.items():
            self.assertIn(bp["structure"], STRUCTURES)
            self.assertIn(bp["effect"], EFFECTS)
            members = STRUCTURES[bp["structure"]]["members"]
            budget = sum(bp["materials"].values())
            self.assertEqual(members, budget,
                             "%s recipe does not fill its structure" % key)
            for m in bp["materials"]:
                self.assertIn(m, MATERIALS)

    def test_weather_machine_is_in_the_space(self):
        # the reference implementation, re-expressed as data: it must
        # exist as an ordinary point in the grammar, not a special case
        bp = blueprint("weather_machine")
        self.assertIsNotNone(bp)
        self.assertEqual(bp["structure"], "triad")
        self.assertEqual(bp["effect"], "weather")
        self.assertEqual(EFFECTS["weather"]["interaction"], "tap")

    def test_effects_declare_rendering_channels(self):
        for key, eff in EFFECTS.items():
            self.assertTrue(eff["channels"])
            self.assertIn(eff["interaction"], ("tap", "proximity", "orbit"))


class TestComposition(unittest.TestCase):
    def test_composition_is_deterministic(self):
        aff = {"ember": 1.2, "shard": 1.0, "silk": 0.8}
        base = {"shard": 2, "ember": 1}
        a = compose_materials(base, aff, seed_shift=0)
        b = compose_materials(base, aff, seed_shift=0)
        self.assertEqual(a, b)

    def test_conservation_always(self):
        aff = {"ember": 1.2, "shard": 1.0, "silk": 1.1}
        for key, bp in BLUEPRINTS.items():
            for seed in range(6):
                out = compose_materials(bp["materials"], aff, seed)
                self.assertEqual(sum(out.values()),
                                 sum(bp["materials"].values()))

    def test_species_taste_pulls_composition(self):
        # an ember-loving species shifts its recipe toward ember;
        # a silk-loving one tilts the same recipe elsewhere — same
        # blueprint, perceptibly different objects
        base = {"shard": 2, "ember": 1}
        que = compose_materials(base, {"ember": 1.4, "shard": 0.9,
                                       "silk": 0.8}, seed_shift=0)
        piv = compose_materials(base, {"ember": 0.8, "shard": 1.1,
                                       "silk": 1.3}, seed_shift=0)
        self.assertGreaterEqual(que.get("ember", 0), piv.get("ember", 0))
        self.assertNotEqual(que, piv)

    def test_history_rotates_variation(self):
        aff = {"ember": 1.2, "shard": 1.0, "silk": 1.0}
        base = {"shard": 2, "ember": 1}
        outs = {compose_materials(base, aff, seed_shift=s).__str__()
                for s in range(3)}
        self.assertGreater(len(outs), 1,
                           "a prolific maker repeats exactly")


class TestMotifChoice(unittest.TestCase):
    def test_traded_contour_outranks_primitives(self):
        # the memory-to-creation channel: when the treasury holds a
        # line the owner's hand once drew, the making carries it
        motif = choose_motif({"arc": 1.2}, ["m_ab12"], seed=0)
        self.assertEqual(motif["type"], "traded")
        self.assertEqual(motif["key"], "m_ab12")

    def test_primitives_when_treasury_empty(self):
        motif = choose_motif({"spiral": 1.3, "arc": 0.8}, [], seed=0)
        self.assertIn(motif["type"], MOTIF_PRIMITIVES)
        self.assertIsNone(motif["key"])

    def test_motif_choice_deterministic(self):
        a = choose_motif({"arc": 1.0}, ["m_1", "m_2"], seed=3)
        b = choose_motif({"arc": 1.0}, ["m_1", "m_2"], seed=3)
        self.assertEqual(a, b)


class TestSelection(unittest.TestCase):
    def test_unmade_outranks_repeats(self):
        avail = ("weather_machine", "constellation_vessel")
        pick = select_blueprint(avail, {"weather": 1.5}, {"weather_machine"}, 0)
        self.assertEqual(pick, "constellation_vessel")

    def test_nothing_available_makes_nothing(self):
        self.assertIsNone(select_blueprint((), {}, set(), 0))

    def test_selection_deterministic(self):
        avail = tuple(BLUEPRINTS)
        a = select_blueprint(avail, {"weather": 1.0}, set(), 7)
        b = select_blueprint(avail, {"weather": 1.0}, set(), 7)
        self.assertEqual(a, b)


class TestEffectParams(unittest.TestCase):
    def test_params_trace_to_composition(self):
        warm = effect_params("weather_machine", {"ember": 3},
                             {"type": "arc", "key": None})
        cool = effect_params("weather_machine", {"silk": 3},
                             {"type": "arc", "key": None})
        self.assertGreater(warm["warmth"], cool["warmth"])
        self.assertGreater(cool["pale"], warm["pale"])

    def test_motif_tilts_behavior(self):
        arc = effect_params("constellation_vessel", {"shard": 4},
                            {"type": "arc", "key": None})
        spiral = effect_params("constellation_vessel", {"shard": 4},
                               {"type": "spiral", "key": None})
        self.assertNotEqual(arc["speed"], spiral["speed"])


class TestDefensiveLoading(unittest.TestCase):
    def test_good_row_survives(self):
        row = {"iid": "inv_1", "blueprint": "weather_machine",
               "x": 100.0, "y": 200.0, "rot": 0.5,
               "materials": {"shard": 2, "ember": 1},
               "motif": {"type": "traded", "key": "m_ab12"},
               "params": {"warmth": 0.7},
               "created": {"t": 1700000000.0, "species": "piv",
                           "inspiration": {"duet": 3}, "bond": 0.4}}
        out = clean_invention(row, 560, 420)
        self.assertIsNotNone(out)
        self.assertEqual(out["motif"]["key"], "m_ab12")
        self.assertEqual(out["created"]["species"], "piv")

    def test_unknown_blueprint_dropped(self):
        row = {"iid": "inv_1", "blueprint": "death_ray", "x": 1, "y": 2}
        self.assertIsNone(clean_invention(row, 560, 420))

    def test_out_of_bounds_dropped(self):
        row = {"iid": "inv_1", "blueprint": "weather_machine",
               "x": -50.0, "y": 200.0}
        self.assertIsNone(clean_invention(row, 560, 420))

    def test_bad_materials_revert_to_recipe(self):
        row = {"iid": "inv_1", "blueprint": "weather_machine",
               "x": 100, "y": 100, "materials": {"unobtanium": 3}}
        out = clean_invention(row, 560, 420)
        self.assertEqual(out["materials"],
                         dict(BLUEPRINTS["weather_machine"]["materials"]))

    def test_garbage_params_stripped(self):
        row = {"iid": "inv_1", "blueprint": "weather_machine",
               "x": 100, "y": 100,
               "params": {"warmth": 0.7, "evil": float("nan"),
                          "huge": 1e30, "text": "strings are not params"}}
        out = clean_invention(row, 560, 420)
        self.assertEqual(out["params"], {"warmth": 0.7})


if __name__ == "__main__":
    unittest.main()
