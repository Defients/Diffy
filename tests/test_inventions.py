"""Objects v2 — inventions in the world.

The transformation is atomic, migration is bit-for-bit, effects answer
through their own state machines, persistence round-trips, and the
legacy weather semantics are unchanged whichever form the machine
takes.
"""

import json
import os
import tempfile
import unittest

from diffy.den.objects import (Invention, ToyWorld, WEATHER_COOLDOWN_S,
                               WEATHER_KIND)
from diffy.den.store import DenStore

DT = 1.0 / 60.0


class TestAssemblyV2(unittest.TestCase):
    def test_assemble_is_atomic(self):
        w = ToyWorld(560, 420)
        inv = w.assemble("weather_machine",
                         materials={"shard": 2, "ember": 1},
                         motif={"type": "spiral", "key": None},
                         params={"warmth": 0.6})
        self.assertIsNotNone(inv)
        self.assertEqual(w.pieces, [])          # nothing half-built
        self.assertIn(inv, w.inventions)
        self.assertEqual(inv.motif["type"], "spiral")

    def test_assemble_empty_bench_makes_nothing(self):
        w = ToyWorld(560, 420, pieces=[])
        self.assertIsNone(w.assemble("weather_machine"))

    def test_unknown_blueprint_makes_nothing(self):
        w = ToyWorld(560, 420)
        self.assertIsNone(w.assemble("perpetual_motion"))
        self.assertEqual(len(w.pieces), 2)      # bench undisturbed

    def test_multiple_inventions_coexist(self):
        w = ToyWorld(560, 420)
        first = w.assemble("weather_machine")
        # restock the bench — a lived-in room keeps making
        from diffy.den.objects import Piece
        w.add_piece(Piece("shard_c", "shard", 100, 100))
        w.add_piece(Piece("shard_d", "shard", 140, 100))
        second = w.assemble("constellation_vessel")
        self.assertIsNotNone(second)
        self.assertNotEqual(first.iid, second.iid)
        self.assertEqual(len(w.inventions), 2)


class TestInventionEffects(unittest.TestCase):
    def _weather_invention(self):
        w = ToyWorld(560, 420)
        inv = w.assemble("weather_machine")
        inv.x, inv.y = 100.0, 100.0
        return w, inv

    def test_weather_invention_tap_semantics(self):
        # the legacy answer exactly: flash then cloud, cooldown-gated
        w, inv = self._weather_invention()
        self.assertTrue(inv.tap(10.0))
        fx = inv.fx(10.05)
        self.assertGreater(fx["flash"], 0.0)
        self.assertFalse(inv.tap(10.5))                     # cooling
        self.assertTrue(inv.tap(10.0 + WEATHER_COOLDOWN_S + 0.5))

    def test_weather_contact_tap_through_physics(self):
        w, inv = self._weather_invention()
        w.step(DT, body_local=(100.0, 100.0), body_speed=300.0,
               body_radius=31.0, now=10.0)
        self.assertEqual(inv.tap_count, 1)
        self.assertEqual(w.weather_tap_count, 1)  # legacy counter mirrors

    def test_weather_fx_adapter_matches_invention(self):
        w, inv = self._weather_invention()
        inv.tap(10.0)
        a = w.weather_fx(10.1)
        b = inv.fx(10.1)
        self.assertAlmostEqual(a["flash"], b["flash"])
        self.assertAlmostEqual(a["cloud"], b["cloud"])

    def test_constellation_glows_with_presence(self):
        w = ToyWorld(560, 420)
        inv = w.assemble("constellation_vessel")
        inv.x, inv.y = 100.0, 100.0
        start = inv.glow
        for _ in range(60):     # one second of company close by
            w.step(DT, body_local=(110.0, 100.0), body_speed=0.0,
                   body_radius=31.0, now=10.0 + _ * DT)
        self.assertGreater(inv.glow, start + 0.1)
        fx = inv.fx(11.0)
        self.assertIn("glow", fx)
        self.assertIn("drift", fx)

    def test_constellation_settles_when_alone(self):
        w = ToyWorld(560, 420)
        inv = w.assemble("constellation_vessel")
        inv.glow = 1.0
        for _ in range(120):    # two seconds of empty room
            w.step(DT, now=10.0 + _ * DT)
        self.assertLess(inv.glow, 1.0)
        self.assertGreaterEqual(inv.glow, 0.15)   # ember floor, never dark

    def test_tap_invention_ignores_soft_brush(self):
        w, inv = self._weather_invention()
        w.step(DT, body_local=(140.0, 100.0), body_speed=10.0,
               body_radius=31.0, now=10.0)
        # a gentle near-pass is not a tap
        self.assertEqual(inv.tap_count, 0)


class TestMigrationBitForBit(unittest.TestCase):
    def _legacy_save(self, path, x=282.0, y=301.0, rot=0.0):
        data = {"schema": 1, "meet_done": True,
                "anchor": {"monitor": 0, "rx": 0.94, "ry": 0.92},
                "size": [560, 420],
                "toy": {"pieces": [
                    {"id": "weather_toy", "kind": "weather",
                     "x": x, "y": y, "rot": rot, "group": 0}],
                    "next_group": 1}}
        with open(path, "w") as f:
            json.dump(data, f)

    def test_weather_migrates_to_invention_exactly(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "den.json")
        self._legacy_save(path)
        world = DenStore(path).load()
        invs = world["toy"]["inventions"]
        self.assertEqual(len(invs), 1)
        inv = invs[0]
        self.assertEqual(inv["blueprint"], "weather_machine")
        self.assertEqual((inv["x"], inv["y"], inv["rot"]),
                         (282.0, 301.0, 0.0))
        self.assertEqual(inv["params"], {"warmth": 0.35, "pale": 0.4,
                                         "temper": 1.0})
        self.assertEqual(world["toy"]["pieces"], [])
        # the chain runs to current: 1→2 converts the machine exactly,
        # 2→3 is purely additive (empty tool/outcrop lists — nothing
        # the legacy world had is touched)
        self.assertEqual(world["schema"], 3)
        self.assertEqual(world["toy"]["tools"], [])
        self.assertEqual(world["toy"]["outcrops"], [])

    def test_loose_pieces_survive_migration_untouched(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "den.json")
        data = {"schema": 1, "meet_done": True,
                "anchor": {"monitor": 0, "rx": 0.94, "ry": 0.92},
                "size": [560, 420],
                "toy": {"pieces": [
                    {"id": "shard_a", "kind": "shard", "x": 169.0,
                     "y": 324.0, "rot": 0.2, "group": 0}],
                    "next_group": 1}}
        with open(path, "w") as f:
            json.dump(data, f)
        world = DenStore(path).load()
        self.assertEqual(len(world["toy"]["pieces"]), 1)
        self.assertEqual(world["toy"]["pieces"][0]["id"], "shard_a")
        self.assertEqual(world["toy"]["inventions"], [])

    def test_migration_is_idempotent(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "den.json")
        self._legacy_save(path)
        store = DenStore(path)
        first = store.load()
        store.save(first)
        second = store.load()
        self.assertEqual(first["toy"], second["toy"])

    def test_migrated_machine_answers_identically(self):
        # behavior bit-for-bit: the migrated invention taps exactly as
        # the legacy piece did — same cooldown, same channels
        d = tempfile.mkdtemp()
        path = os.path.join(d, "den.json")
        self._legacy_save(path)
        world = DenStore(path).load()
        toy = ToyWorld.from_dict(560, 420, world["toy"])
        piece = toy.weather_piece()
        self.assertIsInstance(piece, Invention)
        self.assertTrue(toy.tap_weather(10.0))
        fx = toy.weather_fx(10.05)
        self.assertGreater(fx["flash"], 0.0)
        self.assertFalse(toy.tap_weather(10.5))
        self.assertTrue(toy.tap_weather(10.0 + WEATHER_COOLDOWN_S + 0.5))


class TestPersistenceV2(unittest.TestCase):
    def test_inventions_round_trip(self):
        w = ToyWorld(560, 420)
        inv = w.assemble("constellation_vessel",
                         materials={"shard": 2, "silk": 2},
                         motif={"type": "traded", "key": "m_ab12"},
                         created={"t": 1700000000.0, "species": "que"})
        data = w.to_dict()
        w2 = ToyWorld.from_dict(560, 420, data)
        self.assertEqual(len(w2.inventions), 1)
        inv2 = w2.inventions[0]
        self.assertEqual(inv2.iid, inv.iid)
        self.assertEqual(inv2.motif["key"], "m_ab12")
        self.assertEqual(inv2.created.get("species"), "que")
        # transient effect state must NOT persist
        inv.glow = 0.8
        inv.tap_count = 9
        w3 = ToyWorld.from_dict(560, 420, w.to_dict())
        self.assertEqual(w3.inventions[0].glow, 0.0)
        self.assertEqual(w3.inventions[0].tap_count, 0)

    def test_corrupt_invention_loses_itself_not_the_world(self):
        w = ToyWorld(560, 420)
        data = w.to_dict()
        data["inventions"] = [
            {"iid": "bad", "blueprint": "nonsense", "x": 1, "y": 2},
            "not even a dict",
            {"iid": "ok_1", "blueprint": "weather_machine",
             "x": 100.0, "y": 100.0}]
        w2 = ToyWorld.from_dict(560, 420, data)
        self.assertEqual(len(w2.inventions), 1)
        self.assertEqual(w2.inventions[0].iid, "ok_1")
        self.assertEqual(len(w2.pieces), 2)   # loose pieces untouched

    def test_invention_physics_scoot_and_walls(self):
        w = ToyWorld(560, 420)
        inv = w.assemble("weather_machine")
        inv.x, inv.y = 100.0, 100.0
        inv.vx, inv.vy = 500.0, 0.0
        for _ in range(240):
            w.step(DT, now=1.0 + _ * DT)
        # damped friction brings it to rest inside the room
        self.assertLess(abs(inv.vx), 1.0)
        self.assertTrue(19.0 <= inv.x <= 541.0)
        self.assertTrue(19.0 <= inv.y <= 401.0)


if __name__ == "__main__":
    unittest.main()
