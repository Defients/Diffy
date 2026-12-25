"""VITATRIX Phase 0 — the creature identity core.

Under test: the species registry's well-formedness, the precedence
contract (species baseline UNDER owner configuration), the adoption
machinery (one-way identity, nothing forced, species-None fully
valid), non-destructive form expression (amendment 2 machinery),
persistence defense, and the absence of user data in the record.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffy.creature.identity import CreatureIdentity, DEFAULT_NAME, MAX_NAME
from diffy.creature.species import (
    SPECIES, SPECIES_KEYS, apply_species_baseline, clamp_params)


def _params(**kw):
    base = dict(activity=0.6, curiosity=0.6, shyness=0.3,
                expressiveness=0.7, preferred_distance=160.0,
                interest_radius=460.0, scare_radius=170.0,
                rest_after_idle=240.0, maneuver_cooldown=6.0,
                anticipation=0.7, anticipation_time=1.0,
                follow_through=0.7, recovery_softness=0.5)
    base.update(kw)
    return SimpleNamespace(**base)


class TestSpeciesRegistry(unittest.TestCase):
    def test_three_starters_present(self):
        self.assertEqual(set(SPECIES_KEYS), {"que", "piv", "glim"})

    def test_every_channel_wellformed(self):
        for key, spec in SPECIES.items():
            self.assertTrue(spec["name"])
            self.assertTrue(spec["blurb"])
            sil = spec["silhouette"]
            self.assertGreaterEqual(sil["n_outer"], 6)
            self.assertTrue(0.5 <= sil["size_bias"] <= 1.5)
            self.assertTrue(0.1 <= spec["reaction_s"] <= 4.0)
            self.assertTrue(spec["theme"])
            for k, v in spec["baseline"].items():
                self.assertIsInstance(v, float)
            for channel in ("curiosity", "motion", "voice", "crafting"):
                self.assertIn(channel, spec)
                self.assertIsInstance(spec[channel], dict)

    def test_species_are_meaningfully_distinct(self):
        # every species must differ from every other in at least several
        # baseline dimensions — three skins of one animal is not three
        # species
        keys = list(SPECIES_KEYS)
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                diffs = 0
                for chan in ("baseline", "curiosity", "motion", "voice"):
                    for k in set(SPECIES[a][chan]) | set(SPECIES[b][chan]):
                        if SPECIES[a][chan].get(k) != SPECIES[b][chan].get(k):
                            diffs += 1
                self.assertGreaterEqual(diffs, 5,
                                        "%s vs %s too similar" % (a, b))
        # and their silhouettes must not be identical
        rings = {SPECIES[k]["silhouette"]["n_outer"] for k in keys}
        self.assertGreater(len(rings), 1)
        # reaction signatures distinct — timing IS personality
        reacts = {SPECIES[k]["reaction_s"] for k in keys}
        self.assertEqual(len(reacts), 3)


class TestBaselinePrecedence(unittest.TestCase):
    def test_none_species_changes_nothing(self):
        p = _params()
        before = vars(p).copy()
        apply_species_baseline(p, None)
        apply_species_baseline(p, "not_a_species")
        self.assertEqual(vars(p), before)

    def test_baseline_applies_species_seeds(self):
        # multiplicative composition around neutral 1.0: que scales
        # activity up 1.25x and cooldowns down 0.55x, whatever the base
        p = _params()
        base_activity = p.activity
        base_cool = p.maneuver_cooldown
        apply_species_baseline(p, "que")
        self.assertAlmostEqual(p.activity, base_activity * 1.25)
        self.assertAlmostEqual(p.maneuver_cooldown, base_cool * 0.55)

    def test_owner_ordering_and_extremes_survive(self):
        # sovereignty in the sense that matters: a zeroed knob stays
        # zeroed (a species can never resurrect what the owner killed),
        # and the owner's relative ordering is preserved
        p = _params(activity=0.0)
        apply_species_baseline(p, "que")
        self.assertEqual(p.activity, 0.0)
        lo, hi = _params(activity=0.2), _params(activity=0.6)
        apply_species_baseline(lo, "piv")
        apply_species_baseline(hi, "piv")
        self.assertLess(lo.activity, hi.activity)

    def test_motion_channel_composes_too(self):
        # both behavior channels apply as multipliers — glim's theatrics
        # stretch anticipation timing whatever the configured style
        p = _params()
        base = p.anticipation_time
        apply_species_baseline(p, "glim")
        self.assertAlmostEqual(p.anticipation_time, base * 1.35, places=5)

    def test_clamped_envelope_never_exceeded(self):
        # a stacked hot personality x species can never leave the
        # documented envelope
        p = _params(activity=0.95, anticipation=0.95)
        apply_species_baseline(p, "glim")
        self.assertLessEqual(p.activity, 1.0)
        self.assertLessEqual(p.anticipation, 1.0)

    def test_clamps_hold(self):
        p = _params(activity=99.0, maneuver_cooldown=-5.0)
        clamp_params(p)
        self.assertEqual(p.activity, 1.0)
        self.assertEqual(p.maneuver_cooldown, 0.5)


class TestIdentity(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="diffy_creature_test_")
        self.path = os.path.join(self.dir, "creature.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_unadopted_is_complete_and_valid(self):
        c = CreatureIdentity(self.path)
        self.assertFalse(c.adopted)
        self.assertIsNone(c.species)
        self.assertEqual(c.name, DEFAULT_NAME)
        # nothing written — the machinery is inert until adoption
        self.assertFalse(os.path.exists(self.path))

    def test_adoption_is_one_way(self):
        c = CreatureIdentity(self.path)
        self.assertTrue(c.adopt("piv"))
        self.assertTrue(c.adopted)
        self.assertEqual(c.species, "piv")
        # a second adoption can never rewrite who the creature is
        self.assertFalse(c.adopt("que"))
        self.assertEqual(c.species, "piv")
        self.assertFalse(c.adopt("not_a_species"))

    def test_adoption_with_name(self):
        c = CreatureIdentity(self.path)
        c.adopt("glim", name="  Zest   of the   Lamp  ")
        self.assertEqual(c.name, "Zest of the Lamp")

    def test_rename_bounded(self):
        c = CreatureIdentity(self.path)
        c.rename("x" * 100)
        self.assertLessEqual(len(c.name), MAX_NAME)
        c.rename("   ")
        self.assertNotEqual(c.name.strip(), "")

    def test_attain_and_express(self):
        c = CreatureIdentity(self.path)
        c.adopt("piv")
        # cannot express a form never attained — presentation follows
        # development, never the reverse (amendment 2 machinery)
        self.assertFalse(c.express("piv_aurora"))
        self.assertTrue(c.attain("piv_aurora"))
        self.assertTrue(c.express("piv_aurora"))
        self.assertEqual(c.evolution["branch"], "piv_aurora")
        # and can return to the base form — non-destructively
        self.assertTrue(c.express(None))
        self.assertIsNone(c.evolution["branch"])
        # attainment itself is permanent history
        self.assertIn("piv_aurora", c.evolution["attained"])
        # duplicate attain is idempotent
        self.assertTrue(c.attain("piv_aurora"))
        self.assertEqual(c.evolution["attained"].count("piv_aurora"), 1)

    def test_roundtrip_preserves_individual(self):
        c = CreatureIdentity(self.path)
        c.adopt("que", name="Blitz")
        c.attain("que_apex")
        c.express("que_apex")
        cid, seed, born = c.cid, c.seed, c.born
        c.save()
        self.assertTrue(os.path.exists(self.path))
        again = CreatureIdentity(self.path)
        self.assertEqual(again.cid, cid)
        self.assertEqual(again.seed, seed)
        self.assertEqual(again.born, born)
        self.assertEqual(again.species, "que")
        self.assertEqual(again.name, "Blitz")
        self.assertEqual(again.evolution["branch"], "que_apex")
        self.assertIn("que_apex", again.evolution["attained"])

    def test_individuals_are_distinct(self):
        a = CreatureIdentity()
        b = CreatureIdentity()
        self.assertNotEqual(a.cid, b.cid)
        self.assertNotEqual(a.seed, b.seed)

    def test_hand_edited_file_drops_bad_values(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({"schema": 1, "id": "d-goodid1234", "name": "  ",
                       "species": "dragon", "born": -5, "seed": "junk",
                       "evolution": {"branch": "never_attained",
                                     "stage": 99,
                                     "attained": ["real_branch"]}}, fh)
        c = CreatureIdentity(self.path)
        self.assertEqual(c.cid, "d-goodid1234")
        self.assertEqual(c.name, DEFAULT_NAME)          # blank rejected
        self.assertIsNone(c.species)                    # unknown species
        self.assertGreater(c.born, 0)                   # negative rejected
        self.assertIsNone(c.evolution["branch"])        # unattained branch
        self.assertEqual(c.evolution["stage"], 8)       # clamped

    def test_corrupt_file_quarantined(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("{nah")
        c = CreatureIdentity(self.path)
        self.assertFalse(c.adopted)
        self.assertTrue(os.path.exists(self.path + ".unreadable"))

    def test_record_carries_no_user_data(self):
        c = CreatureIdentity(self.path)
        c.adopt("piv", name="Sparkle")
        c.save()
        with open(self.path, encoding="utf-8") as fh:
            payload = json.load(fh)
        # the entire vocabulary of the file — anything beyond this is
        # a contract violation
        self.assertEqual(set(payload), {"schema", "id", "name", "species",
                                        "born", "seed", "evolution"})
        # pending — reviewed when added (Phase 4): a registry branch
        # key or None. Not user data — it names a form from the
        # composable registry, the same vocabulary as branch/attained.
        self.assertEqual(set(payload["evolution"]),
                         {"branch", "stage", "attained", "pending"})
        pend = payload["evolution"]["pending"]
        self.assertTrue(pend is None or
                        (isinstance(pend, str) and len(pend) <= 40
                         and " " not in pend))

    def test_describe_is_inspectable(self):
        c = CreatureIdentity(self.path)
        c.adopt("glim")
        data = c.describe()
        self.assertTrue(data["adopted"])
        self.assertEqual(data["species"], "glim")
        self.assertIn("age", data)
        self.assertIn("evolution", data)


if __name__ == "__main__":
    unittest.main()
