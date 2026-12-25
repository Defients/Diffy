"""Evolution acceptance — the transformation arc through production
code paths. Reuses the milestone harness universe exactly; nothing
here drives the runtime internals directly."""
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

import tests.test_milestone as _ms
from diffy.app import DiffyApp
from diffy.creature.identity import CreatureIdentity
from diffy.evolution import eligibility as elig

DT = _ms.DT
H = _ms.H


def _ripen(book, species):
    """File a rounded shared life — enough for the species' branch to
    ripen honestly, gate included. Entries are real filings: counts
    are the book's own truth, never hand-seeded."""
    now = time.time()
    shape = {
        "que":  {"discovery": 9, "den_build": 2, "invention": 2,
                 "duet": 8, "echo": 3},
        "piv":  {"discovery": 10, "dream_woven": 0, "duet": 11,
                 "echo": 4, "pet": 9, "homecoming": 4},
        "glim": {"homecoming": 9, "game_session": 0, "den_build": 3,
                 "invention": 2, "keepsake": 2, "duet": 8, "echo": 2,
                 "pet": 8},
    }[species]
    for kind, n in shape.items():
        for _ in range(n):
            book.note(kind, now)


class TestTransformation(unittest.TestCase):
    def setUp(self):
        self.harness = _ms.TestMilestone()

    def _drive_present(self, u, seconds=60.0):
        """Owner present the whole time (idle zero): the recall
        commute, the gathering, the light. Returns den events."""
        rt, sim, app, union = u["rt"], u["sim"], u["app"], u["union"]
        tstate = {"t": 0.0}
        with mock.patch("diffy.app.idle_seconds", return_value=0.0):
            for _ in range(int(seconds / DT)):
                tstate["t"] += DT
                sim.step(H)
                sim.step(H)
                app._tick_den(tstate["t"], DT)
        return list(rt._test_sink)

    def _home_universe(self, species="que", ripen=True):
        tmp = tempfile.mkdtemp()
        contour = np.array([[i * 2.0, 100.0 + i * 1.5]
                            for i in range(32)])
        u = self.harness._universe(seed=5, species=species,
                                   shared=("duet", contour), tmp=tmp)
        if ripen:
            _ripen(u["xp"], species)
        # open the den — the owner present, the recall begins
        rt = u["rt"]
        rt.open(u["sim"], u["union"], [u["union"].rects[0]])
        u["tmp"] = tmp
        return u

    # ------------------------------------------------------ the arc
    def test_a_ripe_life_transforms(self):
        u = self._home_universe("que")
        app, cr, sim = u["app"], u["creature"], u["sim"]
        # ripeness honestly assessed through the production surface
        st = DiffyApp.evolution_state(app)
        self.assertTrue(st.get("ripe"), st)
        self.assertEqual(st.get("branch"), "que.edge")
        self.assertEqual(st.get("clue"), 3)
        # consent — the only door
        ok = DiffyApp.consent_evolution(app, "que.edge")
        self.assertTrue(ok)
        n_before = sim.body.n
        events = self._drive_present(u, seconds=90.0)
        names = list(events)
        self.assertIn("ceremony_started", names)
        self.assertIn("ceremony_done", names)
        # the identity carries it — permanently
        self.assertIn("que.edge", cr.evolution["attained"])
        self.assertEqual(cr.evolution["branch"], "que.edge")
        self.assertNotIn("pending", cr.evolution)
        # the body actually transformed — geometry of the new form
        self.assertNotEqual(sim.body.n, n_before)
        # the milestone filed at significance 1.0
        kinds = [e["kind"] for e in u["xp"].entries]
        self.assertIn("evolution", kinds)
        # and it persisted — a reload sees the same individual, evolved
        cr2 = CreatureIdentity(u["paths"]["creature"])
        self.assertEqual(cr2.cid, cr.cid)
        self.assertIn("que.edge", cr2.evolution["attained"])
        self.assertEqual(cr2.evolution["branch"], "que.edge")

    def test_no_consent_no_ceremony(self):
        u = self._home_universe("que")
        events = self._drive_present(u, seconds=90.0)
        self.assertNotIn("ceremony_started", list(events))
        self.assertEqual(u["creature"].evolution["attained"], [])

    def test_consent_never_ambiguous(self):
        u = self._home_universe("piv")
        app = u["app"]
        # wrong branch — refused even when piv's own is ripe
        self.assertFalse(DiffyApp.consent_evolution(app, "que.edge"))
        # unripe species — nothing to consent to at all
        tmp = tempfile.mkdtemp()
        contour = np.array([[i * 1.0, 100.0] for i in range(20)])
        u2 = self.harness._universe(seed=6, species="glim",
                                    shared=("duet", contour), tmp=tmp)
        self.assertFalse(
            DiffyApp.consent_evolution(u2["app"], "glim.crown"))
        # the right branch consents — then attainment refuses re-consent
        self.assertTrue(DiffyApp.consent_evolution(app, "piv.lumen"))
        u["creature"].attain("piv.lumen")   # as if the ceremony completed
        self.assertFalse(DiffyApp.consent_evolution(app, "piv.lumen"))

    def test_consent_survives_restart(self):
        u = self._home_universe("que")
        app = u["app"]
        self.assertTrue(DiffyApp.consent_evolution(app, "que.edge"))
        u["creature"].flush()
        cr2 = CreatureIdentity(u["paths"]["creature"])
        self.assertEqual(cr2.evolution.get("pending"), "que.edge")

    def test_identity_continuity(self):
        u = self._home_universe("que")
        app, cr, xp = u["app"], u["creature"], u["xp"]
        DiffyApp.consent_evolution(app, "que.edge")
        name_before, cid_before = cr.name, cr.cid
        memories_before = len(xp.entries)
        self._drive_present(u, seconds=90.0)
        self.assertEqual(cr.name, name_before)
        self.assertEqual(cr.cid, cid_before)
        # nothing remembered is lost — the transformation ADDS one
        self.assertGreaterEqual(len(xp.entries), memories_before)
        # motifs — the traded line itself — survive
        self.assertTrue(xp.motifs)

    def test_expression_is_nondestructive(self):
        u = self._home_universe("que")
        app, cr, sim = u["app"], u["creature"], u["sim"]
        DiffyApp.consent_evolution(app, "que.edge")
        self._drive_present(u, seconds=90.0)
        self.assertEqual(cr.evolution["branch"], "que.edge")
        n_evolved = sim.body.n
        # remember the first shape — base form returns live
        ok = DiffyApp.express_form(app, None)
        self.assertTrue(ok)
        self.assertIsNone(cr.evolution["branch"])
        self.assertNotEqual(sim.body.n, n_evolved)
        # attainment is untouched — history is history
        self.assertIn("que.edge", cr.evolution["attained"])
        # and the evolved shape can be remembered again
        ok = DiffyApp.express_form(app, "que.edge")
        self.assertTrue(ok)
        self.assertEqual(cr.evolution["branch"], "que.edge")
        self.assertEqual(sim.body.n, n_evolved)
        # never-attained forms cannot be worn
        self.assertFalse(DiffyApp.express_form(app, "piv.lumen"))

    def test_evolved_deltas_only_where_declared(self):
        """Params with and without the branch may differ ONLY in
        channels the registry declares — the acceptance's exact words."""
        from diffy.sim.brain import Params
        from diffy.creature.species import apply_species_baseline
        from diffy.evolution.forms import apply_branch_baseline, BRANCHES
        for branch, spec in BRANCHES.items():
            sp = spec["species"]
            p_base = Params()
            apply_species_baseline(p_base, sp)
            p_evo = Params()
            apply_species_baseline(p_evo, sp)
            apply_branch_baseline(p_evo, branch)
            declared = set((spec.get("baseline") or {}))
            declared |= set((spec.get("motion") or {}))
            declared.discard("style")
            for k in vars(p_base):
                try:
                    a, b = float(getattr(p_base, k)), float(getattr(p_evo, k))
                except (TypeError, ValueError):
                    continue
                if abs(a - b) > 1e-9:
                    self.assertIn(k, declared,
                                  "%s changed undeclared param %s"
                                  % (branch, k))

    def test_same_branch_individuals_stay_distinct(self):
        """Two creatures of the same evolved branch, different lives
        lived — drift composes independently on top of what they are."""
        from diffy.sim.brain import Params
        from diffy.creature.species import apply_species_baseline
        from diffy.evolution.forms import apply_branch_baseline
        from diffy.experience.model import drift_multipliers

        def build(drift_counts):
            p = Params()
            apply_species_baseline(p, "que")
            apply_branch_baseline(p, "que.edge")
            for k, m in drift_multipliers(drift_counts, {}).items():
                try:
                    setattr(p, k, float(getattr(p, k)) * float(m))
                except (TypeError, AttributeError):
                    pass
            return p

        social = build({"duet": 20, "echo": 12, "pet": 15,
                        "homecoming": 8})
        explorer = build({"discovery": 25})
        diffs = sum(1 for k in ("expressiveness", "curiosity",
                                "shyness", "maneuver_cooldown")
                    if abs(getattr(social, k) - getattr(explorer, k))
                    > 0.01)
        self.assertGreaterEqual(diffs, 2)


if __name__ == "__main__":
    unittest.main()
