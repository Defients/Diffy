"""The crystallization acceptance — Phase 3's defining contract.

Per the directive: a scripted shared experience yields a keepsake
within bounded time without user prompting; keepsakes persist, never
duplicate, never spam; the whole thing replays headless through
production code paths.
"""
import os
import tempfile
import time
import unittest

import numpy as np

from diffy.den.objects import ToyWorld
from diffy.den.runtime import DenRuntime
from diffy.den.store import DenStore
import tests.test_milestone as _ms
from diffy.creature.motivation import MIN_OWNER_IDLE_S

DT = _ms.DT
H = _ms.H



class TestCrystallization(unittest.TestCase):
    """Whole universes again — the keepsake arc rides the same harness
    as the milestone, because crystallization lives downstream of the
    same shared life."""

    def setUp(self):
        self.harness = _ms.TestMilestone()

    def _drive(self, u, idle_s, seconds=150.0):
        rt, sim, app = u["rt"], u["sim"], u["app"]
        tstate = {"t": 0.0}
        from unittest import mock
        with mock.patch("diffy.app.idle_seconds", return_value=idle_s):
            for _ in range(int(seconds / DT)):
                tstate["t"] += DT
                sim.step(H)
                sim.step(H)
                app._tick_den(tstate["t"], DT)
        return list(rt._test_sink), tstate

    def test_a_traded_line_becomes_an_object(self):
        """The arc extended: adopted, one duet with a real contour,
        owner away — the room gains not only what the creature built
        but what the moment became. The keepsake carries the line."""
        tmp = tempfile.mkdtemp()
        contour = np.array([[i * 2.0, 100.0 + i * 1.5] for i in range(32)])
        u = self.harness._universe(seed=5, species="piv",
                                   shared=("duet", contour), tmp=tmp)
        events, _ = self._drive(u, idle_s=MIN_OWNER_IDLE_S + 60.0)

        rt = u["rt"]
        keeps = rt.toy.keepsakes if rt.toy is not None else []
        self.assertTrue(keeps,
                        "no keepsake crystallized — events: %s" % events)
        k = keeps[0]
        # the origin is honest: the duet entry, this very universe's
        self.assertEqual(k.origin["kind"], "duet")
        duet_entry = [e for e in u["xp"].entries
                      if e["kind"] == "duet"][0]
        self.assertEqual(k.origin["entry_id"], duet_entry["id"])
        # memory painting v1: the traded line IS the texture
        self.assertEqual(k.texture.get("form"), "contour")
        self.assertTrue(k.texture.get("points"))
        # the autobiographical loop closes: the life remembers
        kinds = [e["kind"] for e in u["xp"].entries]
        self.assertIn("keepsake", kinds)
        # and the event stream told the app exactly once
        ks_events = [e for e in events if e.startswith("keepsake:")]
        self.assertEqual(len(ks_events), 1)

    def test_persists_across_restart(self):
        """Close and reopen: the keepsake stands where it was pressed,
        carrying the same origin and texture. Memory objects are the
        most continuity-critical things in the room."""
        tmp = tempfile.mkdtemp()
        contour = np.array([[i * 2.0, 100.0 + i * 1.5] for i in range(32)])
        u = self.harness._universe(seed=5, species="piv",
                                   shared=("duet", contour), tmp=tmp)
        self._drive(u, idle_s=MIN_OWNER_IDLE_S + 60.0)
        rt = u["rt"]
        keeps = rt.toy.keepsakes
        self.assertTrue(keeps)
        k0 = keeps[0]
        x0, y0, origin0, tex0 = k0.x, k0.y, dict(k0.origin), dict(k0.texture)

        rt.close(sim=u["sim"])
        rt2 = DenRuntime(DenStore(u["paths"]["den"]))
        rt2.enabled = True
        rt2.open(u["sim"], u["union"], [u["union"].rects[0]])
        keeps2 = rt2.toy.keepsakes
        self.assertEqual(len(keeps2), len(keeps))
        k2 = keeps2[0]
        self.assertAlmostEqual(k2.x, x0, delta=0.5)
        self.assertAlmostEqual(k2.y, y0, delta=0.5)
        self.assertEqual(k2.origin, origin0)
        self.assertEqual(k2.texture, tex0)

    def test_the_moment_is_never_offered_twice(self):
        """The uniqueness invariant where it actually lives: after the
        pressing, the provider — the selection half — must never hand
        the same moment to the room again. Not next tick, not after a
        reload. Structural, not luck."""
        tmp = tempfile.mkdtemp()
        contour = np.array([[i * 2.0, 100.0 + i * 1.5] for i in range(32)])
        u = self.harness._universe(seed=5, species="piv",
                                   shared=("duet", contour), tmp=tmp)
        self._drive(u, idle_s=MIN_OWNER_IDLE_S + 60.0)
        self.assertEqual(len(u["rt"].toy.keepsakes), 1)
        # immediately after: nothing more to press from this book —
        # and to be sure it is UNIQUENESS blocking rather than the
        # cooldown, backdate the pressing beyond the cooldown's reach:
        # the same moment must still never be offered again
        u["rt"].toy.keepsakes[0].born -= 21.0 * 3600.0
        self.assertIsNone(u["app"]._keepsake_candidate())
        # and across a reload of the world itself — the crystallized
        # set rides the save, not the session
        u["rt"].close(sim=u["sim"])
        rt2 = DenRuntime(DenStore(u["paths"]["den"]))
        rt2.enabled = True
        rt2.open(u["sim"], u["union"], [u["union"].rects[0]])
        u["app"].den = rt2
        self.assertEqual(len(rt2.toy.keepsakes), 1)
        self.assertIsNone(u["app"]._keepsake_candidate())

    def test_a_lineless_duet_never_crystallizes(self):
        """The negative space of meaning: a duet where no line was
        traded is proximity, not exchange — nothing precipitates,
        however long the owner is away."""
        tmp = tempfile.mkdtemp()
        contour = np.array([[i * 2.0, 100.0 + i * 1.5] for i in range(32)])
        u = self.harness._universe(seed=5, species="piv",
                                   shared=("duet", contour), tmp=tmp)
        # strip the motif ref — the same duet, minus the line
        for e in u["xp"].entries:
            if e["kind"] == "duet":
                e["refs"] = {}
        self._drive(u, idle_s=MIN_OWNER_IDLE_S + 60.0)
        keeps = u["rt"].toy.keepsakes if u["rt"].toy is not None else []
        self.assertEqual(len(keeps), 0)

    def test_placement_respects_the_room(self):
        """The pressing lands in the lattice — inside the room, clear
        of what already stands. Pure geometry, deterministic."""
        world = ToyWorld(560, 420)
        entry = {"id": 1, "kind": "homecoming", "t": 1.0}
        k = world.press_keepsake(entry, {"form": "rings"}, 100.0)
        self.assertTrue(20.0 <= k.x <= 540.0)
        self.assertTrue(20.0 <= k.y <= 400.0)
        # a second pressing never lands on the first
        k2 = world.press_keepsake({"id": 2, "kind": "homecoming", "t": 2.0},
                                  {"form": "rings"}, 200.0)
        self.assertGreater(abs(k2.x - k.x) + abs(k2.y - k.y), 20.0)
        # roundtrip through the save format
        world2 = ToyWorld.from_dict(560, 420, world.to_dict())
        self.assertEqual(len(world2.keepsakes), 2)
        self.assertEqual(world2.keepsakes[0].origin["entry_id"], 1)


if __name__ == "__main__":
    unittest.main()
