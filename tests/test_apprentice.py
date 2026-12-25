"""Apprentice substrate — the reduced mind, the actor, the objects.

The substrate's own contracts, pinned before the acceptance suite:
the utility loop arbitrates honestly, the body stays finite, carry
mechanics round-trip, ownership persists, schema 3 migrates additively,
and the whole thing costs what the budget says it must.
"""

import tempfile
import unittest
from pathlib import Path

import numpy as np

from diffy.den.actors import Apprentice, APPRENTICES
from diffy.den.actors.mind import ApprenticeMind, IDLE, OBSERVE
from diffy.den.objects import ToyWorld, Piece, Tool, Outcrop
from diffy.den.store import DenStore, normalize_world
from diffy.sim.region import Region

W, H = 560, 420
RECT = (0, 0, W, H)


def _view(**kw):
    v = {"rect": RECT, "region": Region(), "pieces": {},
         "companion": None, "teachable": None, "outcrop": None}
    v.update(kw)
    return v


def _actor(seed=313):
    return Apprentice("zi", center=(W * 0.5, H * 0.7), rng_seed=seed)


class TestRegistry(unittest.TestCase):
    def test_zi_is_who_he_is(self):
        spec = APPRENTICES["zi"]
        self.assertEqual(spec["name"], "Zi")
        # young geometry: small, few particles — never confusable with
        # a starter species at a glance
        self.assertLess(spec["actor"]["size"], 0.55)
        self.assertLessEqual(spec["actor"]["n_outer"], 10)
        # his tool is part of him
        self.assertEqual(spec["tool"], "pickaxe")
        # fallibility is a physical parameter, exactly as the decision
        # record promised
        self.assertIn("fumble_rate", spec)
        self.assertGreater(spec["fumble_rate"], 0.0)

    def test_stages_are_ordered(self):
        th = APPRENTICES["zi"]["stages"]
        self.assertLess(float(th["imitate_at"]), float(th["assist_at"]))


class TestMind(unittest.TestCase):
    def test_idle_wander_moves_the_body(self):
        zi = _actor()
        view = _view()
        start = zi.body.center.copy()
        for _ in range(600):
            zi.step(1 / 120.0, view)
        self.assertGreater(np.linalg.norm(zi.body.center - start), 20.0)

    def test_observe_engages_on_teachable(self):
        zi = _actor()
        view = _view(teachable={"kind": "making", "focus": (W * 0.3, H * 0.5)},
                     companion={"pos": (W * 0.3, H * 0.5), "speed": 100.0})
        for _ in range(400):
            zi.step(1 / 120.0, view)
        self.assertEqual(zi.mind.state, OBSERVE)
        self.assertGreater(zi.mind.gaze.interest, 0.4)

    def test_hysteresis_is_not_flapping(self):
        """Commitment is real: once fetching, the errand holds even
        while a teachable moment flickers nearby."""
        zi = _actor()
        zi.mind.assign({"act": "fetch", "pid": "p1",
                        "target": (W * 0.1, H * 0.8)})
        view = _view(pieces={"p1": {"x": W * 0.9, "y": H * 0.8,
                                    "carried": None}})
        states = []
        for i in range(300):
            # the distraction flickers in and out
            view["teachable"] = {"kind": "making", "focus": (W * 0.5, H * 0.4)} \
                if (i // 20) % 2 else None
            zi.step(1 / 120.0, view)
            states.append(zi.mind.state)
        # fetch dominates once begun — no rapid oscillation
        transitions = sum(1 for a, b in zip(states, states[1:]) if a != b)
        self.assertLess(transitions, 12)

    def test_reasons_are_data(self):
        zi = _actor()
        zi.step(1 / 120.0, _view())
        self.assertIn("state", zi.mind.why)
        self.assertIn("scores", zi.mind.why)

    def test_no_rng_sharing_with_the_world(self):
        """The mind's randomness is its own stream — seeded, repeatable."""
        a = _actor(seed=42)
        b = _actor(seed=42)
        view = _view()
        for _ in range(300):
            a.step(1 / 120.0, dict(view))
            b.step(1 / 120.0, dict(view))
        self.assertTrue(np.allclose(a.body.center, b.body.center,
                                    atol=1e-6))


class TestBody(unittest.TestCase):
    def test_physics_stays_finite_under_excitement(self):
        zi = _actor()
        view = _view(companion={"pos": (W * 0.2, H * 0.3), "speed": 500.0},
                     teachable={"kind": "making", "focus": (W * 0.2, H * 0.3)})
        for i in range(2400):
            zi.step(1 / 120.0, view)
        self.assertTrue(np.all(np.isfinite(zi.body.pos)))
        self.assertTrue(np.all(np.isfinite(zi.body.vel)))

    def test_snapshot_contract(self):
        zi = _actor()
        zi.step(1 / 120.0, _view())
        snap = zi.snapshot()
        for key in ("pos", "radius", "vel", "center", "speed", "deform",
                    "regard", "somatic", "state"):
            self.assertIn(key, snap)
        # the absent channels are honestly absent — no fake inner life
        self.assertEqual(snap["behavior"], {})
        self.assertEqual(snap["intent"], {})
        # regard carries the three channels the shader reads
        self.assertIn("dir", snap["regard"])
        self.assertIn("openness", snap["regard"])
        self.assertIn("interest", snap["regard"])


class TestObjects(unittest.TestCase):
    def test_carried_piece_stands_down_from_physics(self):
        world = ToyWorld(W, H)
        p = world.pieces[0]
        p.carried = "zi"
        x0, y0 = p.x, p.y
        # a heavy body shoving past must not move what small hands hold
        for _ in range(60):
            world.step(1 / 60.0, body_local=(p.x - 5, p.y), body_speed=400.0,
                       now=10.0)
        self.assertEqual((p.x, p.y), (x0, y0))

    def test_tool_round_trip(self):
        world = ToyWorld(W, H)
        world.tools.append(Tool("tool_zi", "pickaxe", 100, 200,
                                owner="zi", rot=0.7))
        world.outcrops.append(Outcrop("oc_1", 30, 380, integrity=3,
                                      yield_kind="ember"))
        d = world.to_dict()
        w2 = ToyWorld.from_dict(W, H, d)
        self.assertEqual(len(w2.tools), 1)
        self.assertEqual(w2.tools[0].owner, "zi")
        self.assertEqual(len(w2.outcrops), 1)
        self.assertEqual(w2.outcrops[0].integrity, 3)
        self.assertEqual(w2.outcrops[0].yield_kind, "ember")

    def test_outcrop_strike_depletes_honestly(self):
        o = Outcrop("oc_1", 10, 10, integrity=2)
        self.assertTrue(o.strike())       # one left, still stands
        self.assertFalse(o.strike())      # the breaking blow
        self.assertFalse(o.strike())      # spent is spent

    def test_carriage_is_session_scoped(self):
        """Carried state never persists: closing the den is the end of
        the workday — everything rests where it lies. If carriage
        survived serialization without a live carrier, the piece would
        stand down from physics forever: a stuck-piece bug by design.
        Ownership persists; carrying does not."""
        world = ToyWorld(W, H)
        p = world.pieces[0]
        p.carried = "zi"
        world.tools.append(Tool("tool_zi", "pickaxe", 100, 200,
                                owner="zi"))
        world.tools[0].carried = "zi"
        d = world.to_dict()
        for row in d["pieces"]:
            self.assertNotIn("carried", row)
        for row in d["tools"]:
            self.assertNotIn("carried", row)
        w2 = ToyWorld.from_dict(W, H, d)
        self.assertIsNone(w2.pieces[0].carried)
        self.assertIsNone(w2.tools[0].carried)
        # but ownership survives — it is who he is, not what he's doing
        self.assertEqual(w2.tools[0].owner, "zi")

    def test_tools_are_bounded(self):
        rows = [{"id": "t%d" % i, "kind": "pickaxe", "x": 1, "y": 1,
                 "rot": 0, "owner": "zi"} for i in range(10)]
        w = ToyWorld.from_dict(W, H, {"pieces": [], "tools": rows,
                                      "outcrops": []})
        self.assertLessEqual(len(w.tools), 4)


class TestVeinHonesty(unittest.TestCase):
    def test_spent_veins_do_not_resurrect_on_reopen(self):
        """Depletion is real: a vein he honestly spent stays spent
        across close/reopen. Reconstruction must not refill the walls —
        regrowth is the only way stone gives again, and it is slow."""
        import tempfile as _tf
        from diffy.den.runtime import DenRuntime
        from diffy.sim.world import Sim
        from diffy.sim.brain import Params
        with _tf.TemporaryDirectory() as tmp:
            store = DenStore(Path(tmp) / "den.json")
            rt = DenRuntime(store, seed=5)
            rt.enabled = True
            sim = Sim(Region(), Params(), center=(1280, 720), seed=11)
            rt.world["meet_done"] = True
            rt.world["toy"] = {"pieces": [], "next_group": 1,
                               "inventions": [], "keepsakes": [],
                               "tools": [], "outcrops": []}
            rt.open(sim, Region(), [])
            rt._spawn_apprentice("zi")
            n0 = len(rt.toy.outcrops)
            self.assertGreater(n0, 0)   # arrival seeds the walls
            # he spends them utterly
            rt.toy.outcrops.clear()
            rt._dirty = True
            rt._persist()
            rt.close(sim)
            # reopen — the record reconstructs him, but the stone
            # remembers being spent
            rt2 = DenRuntime(DenStore(Path(tmp) / "den.json"), seed=5)
            rt2.enabled = True
            sim2 = Sim(Region(), Params(), center=(1280, 720), seed=11)
            rt2.open(sim2, Region(), [])
            self.assertIsNotNone(rt2.apprentice)
            # resurrection would restore BOTH seeded veins; honest
            # regrowth can add at most one, and often none — the
            # invariant that matters is that the walls never refill
            self.assertLessEqual(len(rt2.toy.outcrops), 1,
                                 "spent veins resurrected on reopen")


class TestStore(unittest.TestCase):
    def test_schema_3_migration_is_additive(self):
        """A schema-2 den loses nothing: every piece, invention and
        keepsake carries forward; the apprentice keys arrive empty."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "den.json"
            import json
            legacy = {"schema": 2, "meet_done": True,
                      "anchor": {"monitor": 0, "rx": 0.9, "ry": 0.9},
                      "size": [560, 420],
                      "toy": {"pieces": [
                          {"id": "shard_a", "kind": "shard", "x": 100,
                           "y": 200, "rot": 0.4, "group": 0}],
                          "next_group": 1,
                          "inventions": [], "keepsakes": []},
                      "keepsake_released": [3]}
            path.write_text(json.dumps(legacy))
            store = DenStore(path)
            world = store.load()
            self.assertEqual(world["schema"], 3)
            self.assertEqual(len(world["toy"]["pieces"]), 1)
            self.assertEqual(world["toy"]["pieces"][0]["id"], "shard_a")
            self.assertEqual(world["toy"]["tools"], [])
            self.assertEqual(world["toy"]["outcrops"], [])
            self.assertIsNone(world["apprentice"])
            self.assertEqual(world["keepsake_released"], [3])

    def test_apprentice_record_normalization(self):
        """Hand-edited or corrupt records degrade to honest absence."""
        out = normalize_world({"apprentice": {"key": "zi",
                                              "x": 1.7, "y": -0.5,
                                              "arrived": "junk",
                                              "development": {}}})
        ap = out["apprentice"]
        self.assertIsNotNone(ap)
        self.assertLessEqual(ap["x"], 1.0)
        self.assertGreaterEqual(ap["y"], 0.0)
        # garbage stays garbage-free
        out2 = normalize_world({"apprentice": {"key": 42}})
        self.assertIsNone(out2["apprentice"])
        out3 = normalize_world({"apprentice": "zi"})
        self.assertIsNone(out3["apprentice"])

    def test_apprentice_privacy_shape(self):
        """The record is creature-own data only: enum keys, room
        fractions, counters — no coordinates, titles or text."""
        zi = _actor()
        rec = zi.to_dict(RECT)
        self.assertIn("key", rec)
        self.assertLessEqual(abs(rec["x"]), 1.0)
        self.assertLessEqual(abs(rec["y"]), 1.0)
        # every value in development is a number or a short enum key
        dev = rec["development"]
        for k, v in dev["observations"].items():
            self.assertIsInstance(k, str)
            self.assertLess(len(k), 24)
            self.assertIsInstance(v, (int, float))


if __name__ == "__main__":
    unittest.main()
