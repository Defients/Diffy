"""THE MILESTONE — the Memory-to-Creation vertical slice, end to end.

The product-defining gate, headless and deterministic: a fresh
creature is adopted, shares a real moment with its owner, is left
alone — and on the owner's return something exists that did not exist
before, made of what the life so far held, standing where the
creature put it, telling the story of why it is there.

Every subsystem is the real one: the sim, the runtime, the experience
book, the identity, the creative mind, the app's own expedition and
planning code bound onto a stub exactly as the wiring tests do. Only
the platform edges (idle clock, windows) are doubled.
"""

import json
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from diffy.creature.identity import CreatureIdentity
from diffy.creature.motivation import MIN_OWNER_IDLE_S
from diffy.den.runtime import DenRuntime
from diffy.den.store import DenStore
from diffy.experience.store import ExperienceBook
from diffy.sim.brain import Params
from diffy.sim.region import Rect, Region
from diffy.sim.world import Sim

DT = 1.0 / 60.0
H = 1.0 / 120.0


class _Cfg:
    def __init__(self, data):
        self._data = data

    @property
    def data(self):
        return self._data

    def get(self, dotted, default=None):
        node = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node


def _cfg():
    return _Cfg({
        # behavior/motion mirror config DEFAULTS exactly — post-reform
        # params rebuilds exercise the production path, not the except
        "behavior": {"activity": 0.6, "curiosity": 0.6, "shyness": 0.3,
                     "expressiveness": 0.7, "preferred_distance": 160.0,
                     "interest_radius": 460.0, "scare_radius": 170.0,
                     "rest_after_idle": 240.0, "maneuver_cooldown": 6.0,
                     "adaptive": True},
        "motion": {"style": "expressive", "anticipation": 0.7,
                   "anticipation_time": 1.0, "follow_through": 0.7,
                   "elasticity": 0.7, "recovery_softness": 0.5,
                   "per_maneuver": {}},
        "creature": {"size": 1.0, "particle_count": 13,
                     "base_radius": 31.0},
        "interaction": {"enabled": True, "level": "playful"},
        "spatial": {"avoid_windows": True},
        "nest": {"quick_mode": "roam"},
        "den": {"enabled": True, "open": False, "form": None,
                "expeditions": True},
        "curiosity": {"enabled": True},
        "learning": {"enabled": False},
        "games": {"enabled": False},
        "diffy": {"permissions": {"app_activity": False}},
    })


def _drive(rt, sim, seconds, tstate):
    """Advance the world — the same double-step the den suite uses."""
    for _ in range(int(seconds / DT)):
        tstate["t"] += DT
        sim.step(H)
        sim.step(H)
        rt.tick(tstate["t"], DT, sim)


class TestMilestone(unittest.TestCase):
    """One universe, walked all the way through. Parameterized inner
    runs compare universes that differ only in what was shared."""

    @staticmethod
    def _inventions(rt):
        """What stands in the room — nothing when the room never even
        opened, which in the negative tests is itself the proof."""
        if rt.toy is None:
            return []
        return rt.toy.inventions

    def _universe(self, seed, species, shared, tmp):
        """Build a fresh creature's world. `shared` is the moment to
        replay: ("duet", contour) files a treasury-backed duet, or a
        plain discovery."""
        union = Region([Rect(0, 0, 2560, 1440)])
        sim = Sim(union, Params(), seed=seed)
        # the creature starts out in the wide world, away from the den
        sim.body.center[...] = np.array([420.0, 320.0])
        den_path = os.path.join(tmp, "den.json")
        xp_path = os.path.join(tmp, "experience.json")
        creature_path = os.path.join(tmp, "creature.json")
        rt = DenRuntime(DenStore(den_path))
        rt.enabled = True
        rt.world["meet_done"] = True     # the meeting already happened
        # ...and the meeting leaves what it leaves: the caught spark
        # resting on the bench beside the two shards that were always
        # there — the post-ceremony arrangement, honestly
        rt.world["toy"] = {"pieces": [
            {"id": "shard_a", "kind": "shard", "x": 169.0, "y": 324.0,
             "rot": 0.2, "group": 0},
            {"id": "shard_b", "kind": "shard", "x": 426.0, "y": 331.0,
             "rot": 2.1, "group": 0},
            {"id": "spark", "kind": "spark", "x": 300.0, "y": 250.0,
             "rot": 1.1, "group": 0}], "next_group": 1}
        xp = ExperienceBook(xp_path)
        # permission inheritance exactly as the app wires it — the
        # discovery kind only files because curiosity is on
        xp.set_permissions({
            "curiosity.enabled": True,
            "learning.enabled": False,
            "games.enabled": False,
            "diffy.permissions.app_activity": False,
        })
        creature = CreatureIdentity(creature_path)
        creature.adopt(species, name="Momo")

        # ---- wire exactly what the app wires
        from diffy.app import DiffyApp

        class _Tap(list):
            """The production loop clears events after consuming them;
            the harness keeps a copy of everything that flowed."""
            def __init__(self, sink):
                super().__init__()
                self._sink = sink

            def clear(self):
                self._sink.extend(self)
                super().clear()

        events_sink = []
        rt.events = _Tap(events_sink)
        rt._test_sink = events_sink
        app = SimpleNamespace(
            sim=sim, experience=xp, creature=creature, home=None,
            den=rt, cfg=_cfg(),
            _expedition_last=0.0, _expedition_eval_next=0.0,
            region=union)
        app._creation_plan = lambda toy: DiffyApp._creation_plan(app, toy)
        app._restock_kinds = lambda n: DiffyApp._restock_kinds(app, n)
        app._motif_points_for = lambda k: DiffyApp._motif_points_for(app, k)
        app._maybe_expedition = lambda now, rt_: \
            DiffyApp._maybe_expedition(app, now, rt_)
        app._tick_den = lambda now, dt: DiffyApp._tick_den(app, now, dt)
        app._open_den_chooser = lambda: None
        app.den_window = None
        app._den_save_next = 0.0
        rt.set_creation_provider(app._creation_plan)
        rt.set_species_provider(lambda: creature.species)
        rt.set_restock_provider(app._restock_kinds)
        rt.set_motif_resolver(app._motif_points_for)
        app._keepsake_candidate = lambda: DiffyApp._keepsake_candidate(app)
        rt.set_keepsake_provider(app._keepsake_candidate)
        app._owner_present = lambda: DiffyApp._owner_present(app)
        rt.set_presence_provider(app._owner_present)
        rt.set_ceremony_reform(
            lambda branch: DiffyApp._evolution_reform(app, branch))
        app._bump = lambda: None      # UI refresh — no UI in the harness
        app._build_params = lambda: DiffyApp._build_params(app)
        app._maybe_ceremony = lambda rt_: \
            DiffyApp._maybe_ceremony(app, rt_)
        app._evolution_assessment = lambda: \
            DiffyApp._evolution_assessment(app)
        app._reform_body_live = lambda spec: \
            DiffyApp._reform_body_live(app, spec)

        # ---- the audition completes: adoption is the first milestone
        xp.note("adopted", time.time())

        # ---- the shared moment
        if shared[0] == "duet":
            contour = shared[1]
            pts = contour
            key = xp.note_motif(pts, time.time())
            xp.note("duet", time.time(), refs={"motif": key} if key else {})
        else:
            xp.note("discovery", time.time())

        return {"rt": rt, "sim": sim, "xp": xp, "creature": creature,
                "app": app, "union": union, "paths":
                {"den": den_path, "xp": xp_path, "creature": creature_path}}

    def _owner_leaves_and_returns(self, u, idle_s):
        """The owner away interval: expeditions evaluate against the
        idle clock, the creature may commute, the build may play. Then
        the owner returns (idle resets) and the world keeps ticking."""
        rt, sim, app, union = u["rt"], u["sim"], u["app"], u["union"]
        tstate = {"t": 0.0}
        rects = [union.rects[0]]
        with mock.patch("diffy.app.idle_seconds", return_value=idle_s):
            for _ in range(int(150.0 / DT)):
                tstate["t"] += DT
                sim.step(H)
                sim.step(H)
                app._tick_den(tstate["t"], DT)   # the production loop
        return list(rt._test_sink), tstate

    def test_the_whole_arc(self):
        """fresh -> adopted -> one duet -> away -> MADE -> persists ->
        story answers why."""
        tmp = tempfile.mkdtemp()
        contour = np.array([[i * 2.0, 100.0 + i * 1.5] for i in range(32)])
        u = self._universe(seed=5, species="piv",
                           shared=("duet", contour), tmp=tmp)
        events, _ = self._owner_leaves_and_returns(
            u, idle_s=MIN_OWNER_IDLE_S + 60.0)
        names = list(events)
        # the arc in order: the trip, the making, the completion
        self.assertIn("expedition_started", names)
        self.assertIn("build_snap", names)
        self.assertIn("build_done", names)
        self.assertLess(names.index("expedition_started"),
                        names.index("build_snap"))
        # something stands that did not stand before
        rt = u["rt"]
        self.assertEqual(len(rt.toy.inventions), 1)
        inv = rt.toy.inventions[0]
        # the design carries the life: the traded contour IS the motif
        self.assertEqual(inv.motif["type"], "traded")
        self.assertIn(inv.motif["key"], u["xp"].motifs)
        # the making entered memory
        kinds = [r["kind"] for r in u["xp"].entries]
        self.assertIn("invention", kinds)
        # the creation record answers why
        self.assertEqual(inv.created.get("species"), "piv")
        self.assertTrue(inv.created.get("inspiration"))
        # -------- persists across restart: close the session exactly
        # as shutdown would (final flush), then reopen the world
        x0, y0 = inv.x, inv.y
        rt.close(sim=u["sim"])
        rt2 = DenRuntime(DenStore(u["paths"]["den"]))
        rt2.enabled = True
        rt2.set_form_provider(lambda: None)
        sim2 = Sim(u["union"], Params(), seed=9)
        rt2.open(sim2, u["union"], [u["union"].rects[0]])
        self.assertEqual(len(rt2.toy.inventions), 1)
        inv2 = rt2.toy.inventions[0]
        self.assertEqual(inv2.bp, inv.bp)
        self.assertAlmostEqual(inv2.x, x0, delta=0.5)
        self.assertEqual(inv2.motif, inv.motif)
        # -------- the story answers why, in plain words
        from diffy.creature.story import creation_story
        story = creation_story(inv2.to_dict(), creature_name="Momo",
                               adoption_t=u["creature"].born)
        self.assertIsNotNone(story)
        self.assertIn("Momo", story)
        self.assertIn("line", story)         # the traded line honored

    def test_design_varies_with_the_shared_experience(self):
        """Two universes, identical except the moment shared: the
        objects must differ — the memory is IN the making."""
        tmp_a, tmp_b = tempfile.mkdtemp(), tempfile.mkdtemp()
        contour = np.array([[i * 2.0, 100.0 + i * 1.5] for i in range(32)])
        ua = self._universe(seed=5, species="piv",
                            shared=("duet", contour), tmp=tmp_a)
        ub = self._universe(seed=5, species="piv",
                            shared=("discovery",), tmp=tmp_b)
        self._owner_leaves_and_returns(ua, MIN_OWNER_IDLE_S + 60.0)
        self._owner_leaves_and_returns(ub, MIN_OWNER_IDLE_S + 60.0)
        ia = self._inventions(ua["rt"])[0]
        ib = self._inventions(ub["rt"])[0]
        differ = (ia.bp != ib.bp or ia.motif != ib.motif or
                  ia.materials != ib.materials or ia.params != ib.params)
        self.assertTrue(differ, "identical objects from different lives")
        # specifically: the duet universe carries the traded contour,
        # the discovery universe cannot — it has no treasury
        self.assertEqual(ia.motif["type"], "traded")
        self.assertNotEqual(ib.motif["type"], "traded")

    def test_species_make_differently_end_to_end(self):
        tmp_q, tmp_g = tempfile.mkdtemp(), tempfile.mkdtemp()
        contour = np.array([[i * 2.0, 100.0 + i * 1.5] for i in range(32)])
        uq = self._universe(seed=5, species="que",
                            shared=("duet", contour), tmp=tmp_q)
        ug = self._universe(seed=5, species="glim",
                            shared=("duet", contour), tmp=tmp_g)
        self._owner_leaves_and_returns(uq, MIN_OWNER_IDLE_S + 60.0)
        self._owner_leaves_and_returns(ug, MIN_OWNER_IDLE_S + 60.0)
        iq = self._inventions(uq["rt"])[0]
        ig = self._inventions(ug["rt"])[0]
        differ = (iq.bp != ig.bp or iq.params != ig.params or
                  iq.materials != ig.materials)
        self.assertTrue(differ, "que and glim made the same object")

    def test_no_shared_life_no_expedition(self):
        """the negative space of the milestone: adoption alone is not
        creative pressure. Left alone with nothing shared, the
        creature simply lives — nothing is made."""
        tmp = tempfile.mkdtemp()
        u = self._universe(seed=5, species="piv",
                           shared=("discovery",), tmp=tmp)
        # undo the shared moment: a book holding only the adoption
        u["xp"].entries = [e for e in u["xp"].entries
                           if e["kind"] == "adopted"]
        u["xp"].counts = {"adopted": 1}
        events, _ = self._owner_leaves_and_returns(
            u, idle_s=MIN_OWNER_IDLE_S + 60.0)
        self.assertNotIn("expedition_started", list(events))
        self.assertEqual(len(self._inventions(u["rt"])), 0)

    def test_owner_present_no_expedition(self):
        """the permission of presence: the same ready urge never fires
        while the owner is at the machine."""
        tmp = tempfile.mkdtemp()
        contour = np.array([[i * 2.0, 100.0 + i * 1.5] for i in range(32)])
        u = self._universe(seed=5, species="piv",
                           shared=("duet", contour), tmp=tmp)
        events, _ = self._owner_leaves_and_returns(u, idle_s=30.0)
        self.assertNotIn("expedition_started", list(events))
        self.assertEqual(len(self._inventions(u["rt"])), 0)

    def test_permission_off_no_expedition(self):
        tmp = tempfile.mkdtemp()
        contour = np.array([[i * 2.0, 100.0 + i * 1.5] for i in range(32)])
        u = self._universe(seed=5, species="piv",
                           shared=("duet", contour), tmp=tmp)
        u["app"].cfg._data["den"]["expeditions"] = False
        events, _ = self._owner_leaves_and_returns(
            u, idle_s=MIN_OWNER_IDLE_S + 60.0)
        self.assertNotIn("expedition_started", list(events))


if __name__ == "__main__":
    unittest.main()
