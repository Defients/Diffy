"""VITATRIX Phase 1 — the adoption flow.

The ceremony path (adopt_species) is the only way identity is ever
written; the costume path (set_den_form) can never write it. Species
supersedes form everywhere once identity exists. These tests exercise
the app methods through stubbed selves, the established pattern.
"""

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from diffy.creature.identity import CreatureIdentity
from diffy.experience.store import ExperienceBook


class _CfgStub:
    def __init__(self, data=None):
        self._data = data or {}
        self.saved = False

    @property
    def data(self):
        return self._data

    def get(self, dotted, default=None):
        node = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict):
                return default
            node = node.get(part)
        return default if node is None else node

    def set(self, dotted, value):
        node = self._data
        parts = dotted.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value

    def save(self):
        self.saved = True


def _stub(tmpdir, adopted_species=None, cfg_data=None):
    """A minimal honest app surface for the adoption methods."""
    from diffy.app import DiffyApp
    creature = CreatureIdentity(os.path.join(tmpdir, "creature.json"))
    if adopted_species:
        creature.adopt(adopted_species)
        creature.save()
    xp = ExperienceBook(os.path.join(tmpdir, "experience.json"))
    rebuilt = []
    visuals = []

    def _rebuild():
        rebuilt.append(1)

    cfg = _CfgStub(cfg_data or {"den": {"enabled": True, "form": None}})
    stub = SimpleNamespace(
        creature=creature, experience=xp, cfg=cfg,
        den=None, raster=None, sim=None,
        _bump=lambda: None)
    # _apply_form_visuals early-returns when raster/sim are None — but
    # we want to observe the call, so bind a recording shim instead
    stub._apply_form_visuals = lambda: (visuals.append(1), _rebuild())
    return stub, DiffyApp, creature, xp, visuals


class TestAdoptionCeremony(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="diffy_adopt_test_")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_adoption_writes_identity_immediately(self):
        stub, DiffyApp, creature, xp, _ = _stub(self.dir)
        from diffy.app import DiffyApp as App
        self.assertTrue(App.adopt_species(stub, "piv"))
        self.assertEqual(creature.species, "piv")
        self.assertTrue(creature.adopted)
        # persisted NOW, not at some later flush — reload from disk
        again = CreatureIdentity(os.path.join(self.dir, "creature.json"))
        self.assertEqual(again.species, "piv")
        self.assertEqual(again.cid, creature.cid)   # same individual

    def test_adoption_records_the_first_milestone(self):
        stub, DiffyApp, creature, xp, _ = _stub(self.dir)
        DiffyApp.adopt_species(stub, "que")
        kinds = [r["kind"] for r in xp.entries]
        self.assertIn("adopted", kinds)
        row = [r for r in xp.entries if r["kind"] == "adopted"][0]
        self.assertEqual(row["tier"], "milestone")
        self.assertTrue(row["refs"].get("first"))
        self.assertEqual(row["refs"].get("species"), "que")

    def test_adoption_retires_the_costume(self):
        stub, DiffyApp, creature, xp, _ = _stub(
            self.dir, cfg_data={"den": {"enabled": True, "form": "glim"}})
        DiffyApp.adopt_species(stub, "piv")
        self.assertIsNone(stub.cfg.get("den.form"))

    def test_adoption_is_one_way(self):
        stub, DiffyApp, creature, xp, _ = _stub(self.dir, adopted_species="piv")
        self.assertFalse(DiffyApp.adopt_species(stub, "que"))
        self.assertEqual(creature.species, "piv")

    def test_adoption_rejects_unknown_species(self):
        stub, DiffyApp, creature, xp, _ = _stub(self.dir)
        self.assertFalse(DiffyApp.adopt_species(stub, "evu"))
        self.assertFalse(DiffyApp.adopt_species(stub, None))
        self.assertFalse(creature.adopted)

    def test_adoption_without_identity_record_is_refused(self):
        stub, DiffyApp, creature, xp, _ = _stub(self.dir)
        stub.creature = None
        self.assertFalse(DiffyApp.adopt_species(stub, "piv"))

    def test_visuals_refresh_on_adoption(self):
        stub, DiffyApp, creature, xp, visuals = _stub(self.dir)
        DiffyApp.adopt_species(stub, "glim")
        self.assertTrue(visuals)      # params rebuilt + palette applied


class TestCostumePath(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="diffy_costume_test_")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_costume_never_adopts(self):
        stub, DiffyApp, creature, xp, _ = _stub(self.dir)
        self.assertTrue(DiffyApp.set_den_form(stub, "piv"))
        self.assertFalse(creature.adopted)     # presentation only
        self.assertEqual(stub.cfg.get("den.form"), "piv")
        kinds = [r["kind"] for r in xp.entries]
        self.assertNotIn("adopted", kinds)

    def test_costume_rack_closes_post_adoption(self):
        stub, DiffyApp, creature, xp, _ = _stub(self.dir, adopted_species="piv")
        self.assertFalse(DiffyApp.set_den_form(stub, "que"))
        self.assertFalse(DiffyApp.set_den_form(stub, None))
        self.assertEqual(creature.species, "piv")   # untouched

    def test_costume_unknown_key_refused(self):
        stub, DiffyApp, creature, xp, _ = _stub(self.dir)
        self.assertFalse(DiffyApp.set_den_form(stub, "evu"))


class TestSpeciesSupersedesForm(unittest.TestCase):
    """The precedence integration in _build_params."""

    def _build(self, species, form):
        from diffy.app import DiffyApp
        creature = SimpleNamespace(species=species)
        cfg = _CfgStub({
            "behavior": {"activity": 0.6, "curiosity": 0.5, "shyness": 0.3,
                         "expressiveness": 0.6, "preferred_distance": 150.0,
                         "interest_radius": 300.0, "scare_radius": 100.0,
                         "rest_after_idle": 30.0, "maneuver_cooldown": 6.0,
                         "adaptive": True},
            "motion": {}, "creature": {"size": 1.0},
            "spatial": {"avoid_windows": True},
            "interaction": {"enabled": True, "level": "playful"},
            "nest": {"quick_mode": "roam"},
            "den": {"enabled": True, "form": form},
        })
        stub = SimpleNamespace(cfg=cfg, creature=creature)
        return DiffyApp._build_params(stub)

    def test_unadopted_form_still_overlay(self):
        p_form = self._build(None, "que")
        p_bare = self._build(None, None)
        # the costume bites for the unadopted creature: que's decisive
        # temperament shortens maneuver cooldowns
        self.assertLess(p_form.maneuver_cooldown, p_bare.maneuver_cooldown)

    def test_adopted_species_suppresses_costume(self):
        # species present + a stale form config: the costume must not
        # double-apply. que-species with a que costume equals que alone.
        p_both = self._build("que", "que")
        p_species = self._build("que", None)
        self.assertAlmostEqual(p_both.maneuver_cooldown,
                               p_species.maneuver_cooldown)
        self.assertAlmostEqual(p_both.activity, p_species.activity)

    def test_species_tempers_configured_personality(self):
        p_neutral = self._build(None, None)
        p_piv = self._build("piv", None)
        # piv curiosity multiplier 1.3 over the configured 0.5
        self.assertAlmostEqual(p_piv.curiosity, 0.5 * 1.3, places=5)
        self.assertGreater(p_piv.curiosity, p_neutral.curiosity)
        # que's decisive cooldown 0.55x over configured 6.0
        p_que = self._build("que", None)
        self.assertAlmostEqual(p_que.maneuver_cooldown, 6.0 * 0.55, places=5)

    def test_species_distinctness_is_measurable_in_params(self):
        piv = self._build("piv", None)
        glim = self._build("glim", None)
        # the divergence matrix in miniature: same config, different
        # species, measurably different animals
        self.assertGreater(piv.curiosity, glim.curiosity)
        self.assertGreater(glim.expressiveness, piv.expressiveness)
        self.assertLess(piv.maneuver_cooldown, glim.maneuver_cooldown)


if __name__ == "__main__":
    unittest.main()
