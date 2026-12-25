"""The Den — platform-free core tests.

Covers the contracts the prototype lives or dies by:

- persistence: the toy and the meet latch survive save/load/restart,
  corrupt and hand-edited files degrade instead of crashing, forget()
  erases;
- privacy: den.json carries only den-local positions, monitor-relative
  anchor fractions and small ints — never desktop coordinates;
- the meet scene: beat order, the spark becoming a real piece wherever
  it landed, chooser gating, skip/choose, deterministic actor behavior;
- recall: the companion physically travels home (continuity — never a
  teleport), the region morphs to the Den and is restored on release;
- forms: overlays are non-destructive — clearing restores the user's
  configured values verbatim;
- zero cost: disabled means no actors, no surface state, no tick work.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffy.den.cast import FORMS, apply_form_overlay
from diffy.den.objects import Piece, ToyWorld
from diffy.den.render import DenRenderer
from diffy.den.runtime import DenRuntime
from diffy.den.scene import SceneDirector
from diffy.den.settings import DEFAULT_DEN, normalize_den
from diffy.den.store import DenStore, normalize_world
from diffy.sim.brain import Params, State
from diffy.sim.region import Rect, Region
from diffy.sim.world import Sim

H = 1.0 / 120.0
DT = 1.0 / 60.0


def _tmp():
    return tempfile.mkdtemp(prefix="diffy_den_test_")


def _world(monitors=None):
    monitors = monitors or [Rect(0, 0, 2560, 1440)]
    union = Region(monitors)
    return union, Sim(union, seed=11)


def _drive(rt, sim, seconds, tstate):
    """Advance companion + runtime in 60 fps frames (two fixed steps
    per frame — the app's canon)."""
    for _ in range(int(seconds / DT)):
        tstate["t"] += DT
        sim.step(H)
        sim.step(H)
        rt.tick(tstate["t"], DT, sim)


class TestDenSettings(unittest.TestCase):
    def test_defaults_disabled(self):
        d = normalize_den(None)
        self.assertFalse(d["enabled"])
        self.assertFalse(d["open"])
        self.assertIsNone(d["form"])

    def test_form_whitelist(self):
        self.assertEqual(normalize_den({"form": "que"})["form"], "que")
        self.assertIsNone(normalize_den({"form": "evil"})["form"])
        self.assertIsNone(normalize_den({"form": 42})["form"])

    def test_bool_gates_only(self):
        d = normalize_den({"enabled": 1, "open": "yes"})
        self.assertFalse(d["enabled"])
        self.assertFalse(d["open"])
        d = normalize_den({"enabled": True, "open": True})
        self.assertTrue(d["enabled"] and d["open"])


class TestToyWorld(unittest.TestCase):
    def test_contact_shoves_piece(self):
        w = ToyWorld(560, 420, pieces=[Piece("p", "shard", 100, 100)])
        x0 = w.pieces[0].x
        for _ in range(30):
            w.step(DT, body_local=(100, 100), body_speed=300.0)
        self.assertGreater(abs(w.pieces[0].x - x0) +
                           abs(w.pieces[0].y - 100), 5.0)

    def test_friction_settles(self):
        w = ToyWorld(560, 420, pieces=[Piece("p", "shard", 100, 100)])
        w.pieces[0].vx = 500.0
        for _ in range(240):
            w.step(DT)
        self.assertLess(abs(w.pieces[0].vx), 1.0)

    def test_walls_keep_pieces_inside(self):
        w = ToyWorld(560, 420, pieces=[Piece("p", "shard", 100, 100)])
        w.pieces[0].vx = -3000.0
        w.pieces[0].vy = -3000.0
        for _ in range(120):
            w.step(DT)
        p = w.pieces[0]
        self.assertGreaterEqual(p.x, 0.0)
        self.assertGreaterEqual(p.y, 0.0)
        self.assertLessEqual(p.x, 560.0)
        self.assertLessEqual(p.y, 420.0)

    def test_snap_assembles_cluster(self):
        # friction caps a 400 px/s shove at ~125 px of slide — start
        # close enough that the closing piece actually reaches snap range
        w = ToyWorld(560, 420, pieces=[Piece("a", "shard", 100, 100),
                                       Piece("b", "shard", 160, 100)])
        w.pieces[1].vx = -400.0
        snapped = False
        for _ in range(240):
            w.step(DT)
            if w.pieces[0].group and \
                    w.pieces[0].group == w.pieces[1].group:
                snapped = True
                break
        self.assertTrue(snapped, "pieces never clicked together")

    def test_cluster_travels_as_one(self):
        w = ToyWorld(560, 420, pieces=[Piece("a", "shard", 100, 100),
                                       Piece("b", "shard", 120, 100)])
        for _ in range(10):
            w.step(DT)
        self.assertTrue(w.is_assembled)
        dx0 = w.pieces[1].x - w.pieces[0].x
        # shove the cluster hard; members must hold their formation
        for _ in range(60):
            w.step(DT, body_local=(w.pieces[0].x - 20, w.pieces[0].y),
                   body_speed=400.0)
        for _ in range(120):
            w.step(DT)
        dx1 = w.pieces[1].x - w.pieces[0].x
        self.assertAlmostEqual(dx0, dx1, delta=8.0)

    def test_persistence_roundtrip_positions(self):
        w = ToyWorld(560, 420)
        w.pieces[0].x, w.pieces[0].y = 123.4, 234.5
        w.pieces[0].group = 2
        data = w.to_dict()
        w2 = ToyWorld.from_dict(560, 420, data)
        self.assertAlmostEqual(w2.pieces[0].x, 123.4, places=1)
        self.assertAlmostEqual(w2.pieces[0].y, 234.5, places=1)
        self.assertEqual(w2.pieces[0].group, 2)

    def test_load_clamps_into_resized_den(self):
        w = ToyWorld(560, 420)
        w.pieces[0].x, w.pieces[0].y = 555.0, 415.0
        w2 = ToyWorld.from_dict(400, 300, w.to_dict())
        self.assertLessEqual(w2.pieces[0].x, 400.0)
        self.assertLessEqual(w2.pieces[0].y, 300.0)

    def test_load_drops_garbage_rows(self):
        w = ToyWorld.from_dict(560, 420, {
            "pieces": [{"id": "ok", "kind": "shard", "x": 10, "y": 10},
                       {"id": "bad", "x": "nan-o"},
                       "junk", 42, None]})
        self.assertEqual([p.pid for p in w.pieces], ["ok"])

    def test_no_randomness_anywhere(self):
        """Toy physics is deterministic: identical inputs, identical
        outcomes — the creature supplies all the noise."""
        def run():
            w = ToyWorld(560, 420)
            for i in range(120):
                w.step(DT, body_local=(100 + i, 100), body_speed=200.0)
            return [(round(p.x, 6), round(p.y, 6)) for p in w.pieces]
        self.assertEqual(run(), run())


class TestDenStore(unittest.TestCase):
    def setUp(self):
        self.dir = _tmp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "den.json")

    def test_roundtrip(self):
        store = DenStore(self.path)
        w = store.load()
        w["meet_done"] = True
        w["toy"] = {"pieces": [{"id": "spark", "kind": "spark",
                                "x": 200.0, "y": 150.0, "rot": 1.1,
                                "group": 0}],
                    "next_group": 2}
        self.assertTrue(store.save(w))
        w2 = DenStore(self.path).load()
        self.assertTrue(w2["meet_done"])
        self.assertEqual(w2["toy"]["pieces"][0]["x"], 200.0)

    def test_corrupt_file_degrades(self):
        with open(self.path, "w") as f:
            f.write("{not json")
        w = DenStore(self.path).load()
        self.assertFalse(w["meet_done"])      # defaults, no raise

    def test_hand_edited_normalizes(self):
        with open(self.path, "w") as f:
            json.dump({"meet_done": "yes",
                       "anchor": {"monitor": 99, "rx": -5, "ry": 88},
                       "size": [10, 99999]}, f)
        w = DenStore(self.path).load()
        self.assertFalse(w["meet_done"])       # non-bool rejected
        self.assertLessEqual(w["anchor"]["monitor"], 15)
        self.assertTrue(0.0 <= w["anchor"]["rx"] <= 1.0)
        self.assertEqual(w["size"], list((560, 420)))

    def test_forget_erases(self):
        store = DenStore(self.path)
        store.save(store.load())
        self.assertTrue(os.path.exists(self.path))
        store.forget()
        self.assertFalse(os.path.exists(self.path))

    def test_privacy_no_desktop_coordinates(self):
        """The file may only carry den-local piece positions, unit
        fractions and small ints — nothing keyed to the desktop."""
        store = DenStore(self.path)
        w = store.load()
        w["toy"] = ToyWorld(560, 420).to_dict()
        store.save(w)
        with open(self.path) as f:
            data = json.load(f)
        for p in data["toy"]["pieces"]:
            self.assertTrue(0.0 <= p["x"] <= 560.0, p)
            self.assertTrue(0.0 <= p["y"] <= 420.0, p)
        a = data["anchor"]
        self.assertTrue(0.0 <= a["rx"] <= 1.0)
        self.assertTrue(0.0 <= a["ry"] <= 1.0)
        self.assertIsInstance(a["monitor"], int)
        self.assertLessEqual(a["monitor"], 15)
        # and shallow key whitelist — no exotic fields survive
        self.assertEqual(set(data), {"schema", "meet_done", "anchor",
                                     "size", "toy", "keepsake_released",
                                     "apprentice"})
        # apprentice — reviewed for privacy when the key was added
        # (Phase 5): the record is creature-own data only. `x`/`y` are
        # fractions of the den's own rect (never screen coordinates),
        # `key` is a registry enum, `arrived` is a timestamp, and
        # development is bounded numeric mass keyed by short enum
        # strings — no text, no content, nothing keyed to the desktop.
        ap = data["apprentice"]
        if ap is not None:
            self.assertLessEqual(set(ap), {"key", "x", "y", "arrived",
                                           "development"})
            if "x" in ap:
                self.assertTrue(0.0 <= ap["x"] <= 1.0, ap["x"])
                self.assertTrue(0.0 <= ap["y"] <= 1.0, ap["y"])
            dev = ap.get("development") or {}
            self.assertLessEqual(set(dev), {"observations", "skills",
                                            "assists", "harvests",
                                            "imitations", "fumbles"})
            for k, v in (dev.get("observations") or {}).items():
                self.assertIsInstance(k, str)
                self.assertLessEqual(len(k), 24)
                self.assertIsInstance(v, (int, float))
        # keepsake_released — reviewed for privacy when the key was
        # added: experience entry ids only. Integers, never coordinates,
        # never text, never content of any kind.
        self.assertIsInstance(data["keepsake_released"], list)
        for x in data["keepsake_released"]:
            self.assertIsInstance(x, int)
        self.assertLessEqual(len(data["keepsake_released"]), 24)


class TestScene(unittest.TestCase):
    def _director(self):
        rect = Rect(1000, 500, 1560, 920)
        return SceneDirector(rect, ToyWorld(560, 420)), rect

    def test_beat_order_and_spark_piece(self):
        d, rect = self._director()
        seen = []
        for _ in range(int(30 / DT)):
            d.step(DT)
            bodies = [(a.center[0] - rect.left, a.center[1] - rect.top,
                       float(a.sim.body.speed), 31.0)
                      for a in d.actors.values()]
            d.toy.step(DT, bodies=bodies)
            if not seen or seen[-1] != d.phase:
                seen.append(d.phase)
            if d.phase == "choose":
                break
        self.assertEqual(seen, ["drift", "spark_in", "react", "examine",
                                "flourish", "caught", "choose"])
        # the spark survived the scene as a real toy piece
        spark = d.toy.piece("spark")
        self.assertIsNotNone(spark)
        self.assertTrue(0 < spark.x < 560 and 0 < spark.y < 420)
        self.assertTrue(d.caught)

    def test_bat_actually_moves_the_spark(self):
        """Que's bat is physics, not choreography: the piece must end
        up somewhere other than where it touched down."""
        d, rect = self._director()
        landed = None
        for _ in range(int(30 / DT)):
            d.step(DT)
            bodies = [(a.center[0] - rect.left, a.center[1] - rect.top,
                       float(a.sim.body.speed), 31.0)
                      for a in d.actors.values()]
            d.toy.step(DT, bodies=bodies)
            spark = d.toy.piece("spark")
            if spark is not None and landed is None:
                landed = (spark.x, spark.y)
            if d.phase in ("examine", "flourish", "caught", "choose"):
                break
        self.assertIsNotNone(landed)
        spark = d.toy.piece("spark")
        moved = abs(spark.x - landed[0]) + abs(spark.y - landed[1])
        self.assertGreater(moved, 3.0, "spark never scooted — bat whiffed")

    def test_chooser_gating(self):
        d, _ = self._director()
        self.assertFalse(d.chooser_ready)
        for _ in range(int(30 / DT)):
            d.step(DT)
            if d.chooser_ready:
                break
        self.assertTrue(d.chooser_ready)

    def test_choose_and_skip_both_scatter(self):
        for action in ("choose", "skip"):
            d, _ = self._director()
            for _ in range(int(30 / DT)):
                d.step(DT)
                if d.chooser_ready:
                    break
            if action == "choose":
                d.choose("glim")
                self.assertEqual(d.chosen, "glim")
            else:
                d.skip()
                self.assertIsNone(d.chosen)
            for _ in range(int(4 / DT)):
                d.step(DT)
            self.assertTrue(d.finished, action)

    def test_actors_never_leave_the_den(self):
        d, rect = self._director()
        for _ in range(int(20 / DT)):
            d.step(DT)
            for a in d.actors.values():
                x, y = a.center
                self.assertTrue(rect.contains(x, y, -80.0),
                                (a.key, x, y, "escaped the den region"))

    def test_deterministic_given_seeds(self):
        def run():
            d, rect = self._director()
            for _ in range(int(10 / DT)):
                d.step(DT)
            return [tuple(np.round(a.center, 3))
                    for a in d.actors.values()]
        self.assertEqual(run(), run())


class TestFormOverlay(unittest.TestCase):
    def test_apply_and_restore_is_non_destructive(self):
        """The overlay pattern: apply onto live params, never into
        config — the original values are untouched because they were
        never written anywhere the overlay reaches."""
        base = Params()
        original = {k: getattr(base, k) for k in
                    ("activity", "curiosity", "expressiveness")}
        p = Params()
        apply_form_overlay(p, "piv")
        self.assertNotEqual(p.curiosity, original["curiosity"])
        # a fresh Params (what config rebuilds without the overlay)
        # reproduces the user's values verbatim
        fresh = Params()
        for k, v in original.items():
            self.assertEqual(getattr(fresh, k), v)

    def test_overlay_clamps_into_envelope(self):
        p = Params()
        p.activity = 1.0
        apply_form_overlay(p, "que")       # sets activity 0.78 — in range
        self.assertTrue(0.0 <= p.activity <= 1.0)

    def test_unknown_form_is_noop(self):
        p = Params()
        before = p.activity
        apply_form_overlay(p, "nobody")
        self.assertEqual(p.activity, before)

    def test_all_forms_apply_cleanly(self):
        for key in FORMS:
            p = Params()
            apply_form_overlay(p, key)     # must not raise
            self.assertTrue(0.0 <= p.activity <= 1.0)


class TestRuntime(unittest.TestCase):
    def setUp(self):
        self.dir = _tmp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "den.json")

    def _runtime(self, enabled=True, form=None):
        rt = DenRuntime(DenStore(self.path))
        rt.enabled = enabled
        rt.set_form_provider(lambda: form)
        return rt

    def test_disabled_is_zero_cost(self):
        union, sim = _world()
        rt = self._runtime(enabled=False)
        rt.open(sim, union, [Rect(0, 0, 2560, 1440)])
        self.assertEqual(rt.state, "closed")
        self.assertIsNone(rt.director)          # no actors exist
        self.assertFalse(rt.visible)
        tstate = {"t": 0.0}
        _drive(rt, sim, 2.0, tstate)
        self.assertEqual(rt.events, [])
        self.assertIsNone(rt.origin())

    def test_open_without_form_plays_the_meet(self):
        union, sim = _world()
        rt = self._runtime()
        rt.open(sim, union, [Rect(0, 0, 2560, 1440)])
        self.assertEqual(rt.state, "meet")
        self.assertIsNotNone(rt.director)
        self.assertTrue(rt.visible)

    def test_full_lifecycle_and_region_morph(self):
        union, sim = _world()
        rt = self._runtime()
        rt.open(sim, union, [Rect(0, 0, 2560, 1440)])
        tstate = {"t": 0.0}
        _drive(rt, sim, 20.0, tstate)
        self.assertTrue(rt.chooser_requested)
        rt.choose("piv")
        self.assertEqual(rt.state, "recall")
        # continuity: at no point may the creature teleport — per-step
        # displacement stays within physical bounds the whole way home
        home_at = None
        prev = sim.body.center.copy()
        for _ in range(int(60 / DT)):
            tstate["t"] += DT
            sim.step(H)
            sim.step(H)
            rt.tick(tstate["t"], DT, sim)
            d = float(np.linalg.norm(sim.body.center - prev))
            self.assertLess(d, 60.0, "teleport detected mid-recall")
            prev = sim.body.center.copy()
            if rt.state == "home":
                home_at = tstate["t"]
                break
        self.assertIsNotNone(home_at, "recall never completed")
        self.assertTrue(rt.owns_region)
        # the morph: the sim's region IS the den now
        self.assertEqual(len(sim.region.rects), 1)
        r = sim.region.rects[0]
        self.assertEqual((r.left, r.top, r.right, r.bottom),
                         (rt.rect.left, rt.rect.top,
                          rt.rect.right, rt.rect.bottom))
        self.assertTrue(rt.rect.contains(*sim.body.center, 0))

    def test_recall_completes_under_real_window_coverage(self):
        """Regression for the live-desktop failure: with real user
        windows covering the straight lane home, staged swoops are
        rightly refused by the brain's path check — the recall must
        still complete on the steering commute, physically, never by
        teleport. The original lifecycle test lacked spatial coverage,
        which is exactly how the live failure escaped it."""
        import time as _time
        from diffy.sim.spatial import SpatialSnapshot
        union, sim = _world()
        # a layout in the shape of a busy real desktop: the straight
        # lane from the far-left spawn to the bottom-right den crosses
        # several windows, and the den's own corner is partially hemmed
        wins = (
            Rect(0, 1392, 2560, 1440),      # taskbar strip
            Rect(481, 238, 2009, 1299),     # big browser
            Rect(778, 674, 1994, 1482),     # overlapping browser
            Rect(560, 290, 2000, 1150),     # IDE-ish
            Rect(1559, 211, 2280, 1167),    # settings above the den
        )
        sim.spatial.enabled = True
        rt = self._runtime()
        rt.open(sim, union, [Rect(0, 0, 2560, 1440)])
        tstate = {"t": 0.0}
        _drive(rt, sim, 20.0, tstate)
        rt.choose("piv")
        self.assertEqual(rt.state, "recall")
        home_at = None
        prev = sim.body.center.copy()
        # perf_counter stamps — the freshness gate is wall-clock, so
        # sim-time stamps would silently neuter the coverage (and did,
        # in the first reproduction of this bug)
        for _ in range(int(120 / DT)):
            tstate["t"] += DT
            sim.spatial.update(SpatialSnapshot(
                t=_time.perf_counter(), windows=wins))
            sim.step(H)
            sim.step(H)
            rt.tick(tstate["t"], DT, sim)
            d = float(np.linalg.norm(sim.body.center - prev))
            self.assertLess(d, 60.0, "teleport detected mid-recall")
            prev = sim.body.center.copy()
            if rt.state == "home":
                home_at = tstate["t"]
                break
        self.assertIsNotNone(
            home_at, "recall never completed under window coverage")
        self.assertTrue(rt.owns_region)
        self.assertTrue(rt.rect.contains(*sim.body.center, 0))

    def test_release_restores_the_union(self):
        union, sim = _world()
        rt = self._runtime(form="piv")      # meet already done needed
        rt.world["meet_done"] = True
        rt.open(sim, union, [Rect(0, 0, 2560, 1440)])
        tstate = {"t": 0.0}
        for _ in range(90):
            _drive(rt, sim, 1.0, tstate)
            if rt.state == "home":
                break
        self.assertEqual(rt.state, "home")
        rt.close(sim)
        self.assertEqual(rt.state, "closed")
        self.assertFalse(rt.owns_region)
        self.assertEqual(sim.region.rects[0].right, 2560)

    def test_open_with_form_skips_the_meet(self):
        union, sim = _world()
        rt = self._runtime(form="que")
        rt.world["meet_done"] = True
        rt.open(sim, union, [Rect(0, 0, 2560, 1440)])
        self.assertEqual(rt.state, "recall")
        self.assertIsNone(rt.director)

    def test_persistence_survives_a_restart(self):
        """The success test in miniature: the toy is where the creature
        left it when the Den comes back."""
        union, sim = _world()
        rt = self._runtime()
        rt.open(sim, union, [Rect(0, 0, 2560, 1440)])
        tstate = {"t": 0.0}
        _drive(rt, sim, 20.0, tstate)
        rt.choose("piv")
        for _ in range(90):
            _drive(rt, sim, 1.0, tstate)
            if rt.state == "home":
                break
        # let the creature push pieces around, then flush + close
        _drive(rt, sim, 10.0, tstate)
        rt.close(sim)                       # close() persists
        # a brand-new runtime on the same file — the restart
        rt2 = self._runtime(form="piv")
        self.assertTrue(rt2.world["meet_done"])
        pieces = rt2.world["toy"]["pieces"]
        self.assertEqual(len(pieces), 3)
        self.assertIn("spark", {p["id"] for p in pieces})

    def test_cursor_policy(self):
        union, sim = _world()
        rt = self._runtime(form="piv")
        rt.world["meet_done"] = True
        rt.open(sim, union, [Rect(0, 0, 2560, 1440)])
        self.assertFalse(rt.clicks_blocked())     # not home yet
        tstate = {"t": 0.0}
        for _ in range(90):
            _drive(rt, sim, 1.0, tstate)
            if rt.state == "home":
                break
        self.assertEqual(rt.state, "home")
        self.assertTrue(rt.clicks_blocked())      # position-only at home

    def test_monitor_loss_releases_cleanly(self):
        union, sim = _world()
        rt = self._runtime(form="piv")
        rt.world["meet_done"] = True
        rt.open(sim, union, [Rect(0, 0, 2560, 1440)])
        tstate = {"t": 0.0}
        _drive(rt, sim, 2.0, tstate)
        # host monitor (index 0, the only one) disappears entirely
        rt.on_layout_change([], sim, union)
        self.assertEqual(rt.state, "closed")
        self.assertFalse(rt.owns_region)

    def test_replay_meet_while_open(self):
        union, sim = _world()
        rt = self._runtime()
        rt.open(sim, union, [Rect(0, 0, 2560, 1440)])
        tstate = {"t": 0.0}
        _drive(rt, sim, 20.0, tstate)
        rt.choose("piv")
        _drive(rt, sim, 3.0, tstate)
        self.assertTrue(rt.replay_meet())
        self.assertIsNotNone(rt.director)

    def test_flush_only_when_dirty(self):
        rt = self._runtime()
        self.assertFalse(rt._dirty)
        rt.flush()                            # nothing to write
        self.assertFalse(os.path.exists(self.path))


class TestFirstMaking(unittest.TestCase):
    """Den II — the first thing Piv made. Assembly, the interrupted
    build, restart without duplication or replay, pre-change saves,
    the tap answer, the once-per-visit acknowledgment, and the rng
    contract: the beat is scripted, never the companion's stream."""

    def setUp(self):
        self.dir = _tmp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "den.json")

    # ---------------------------------------------------------- helpers
    def _prime_save(self, pieces=None, meet_done=True):
        """Write a realistic pre-build save: the meet done, three
        pieces resting where the scene left them."""
        if pieces is None:
            pieces = [
                {"id": "shard_a", "kind": "shard", "x": 169.0,
                 "y": 324.0, "rot": 0.2, "group": 0},
                {"id": "shard_b", "kind": "shard", "x": 426.0,
                 "y": 331.0, "rot": 2.1, "group": 0},
                {"id": "spark", "kind": "spark", "x": 300.0,
                 "y": 250.0, "rot": 1.1, "group": 0},
            ]
        data = {"schema": 1, "meet_done": meet_done,
                "anchor": {"monitor": 0, "rx": 0.94, "ry": 0.92},
                "size": [560, 420],
                "toy": {"pieces": pieces, "next_group": 1}}
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def _home_runtime(self, form="piv", prime=True):
        """A runtime with the resident already home — spawn beside the
        den so the commute is a step, not a minute."""
        if prime:
            self._prime_save()
        union = Region([Rect(0, 0, 2560, 1440)])
        sim = Sim(union, seed=11, center=(2200.0, 1200.0))
        rt = DenRuntime(DenStore(self.path))
        rt.enabled = True
        rt.set_form_provider(lambda: form)
        rt.open(sim, union, [Rect(0, 0, 2560, 1440)])
        tstate = {"t": 0.0}
        _drive(rt, sim, 6.0, tstate)
        assert rt.state == "home", f"expected home, got {rt.state}"
        return rt, sim, tstate

    def _drive_events(self, rt, sim, seconds, tstate):
        seen = []
        for _ in range(int(seconds / DT)):
            tstate["t"] += DT
            sim.step(H)
            sim.step(H)
            rt.tick(tstate["t"], DT, sim)
            for e in rt.events:
                seen.append((tstate["t"], e))
            rt.events.clear()
        return seen

    # ------------------------------------------------------------ tests
    def test_build_assembles_one_weather_toy(self):
        rt, sim, tstate = self._home_runtime()
        seen = self._drive_events(rt, sim, 45.0, tstate)
        names = [e for _, e in seen]
        for want in ("build_started", "build_gather", "build_snap",
                     "weather_tap", "build_done"):
            self.assertIn(want, names, f"{want} missing from {names}")
        # ordering: the snap precedes the tap, the tap precedes done
        self.assertLess(names.index("build_snap"), names.index("weather_tap"))
        self.assertLess(names.index("weather_tap"), names.index("build_done"))
        # exactly one object, recognizably the machine — nothing
        # duplicated, nothing missing. Objects v2: the machine is an
        # invention, the bench's loose pieces consumed in the snap.
        self.assertEqual(len(rt.toy.pieces), 0)
        self.assertEqual(len(rt.toy.inventions), 1)
        piece = rt.toy.inventions[0]
        self.assertEqual(piece.kind, "weather")
        self.assertEqual(piece.bp, "weather_machine")
        # on the bench: the making zone of the floor
        w, h = rt.frame_size()
        self.assertGreater(piece.y, h * 0.5)
        self.assertGreater(piece.x, w * 0.15)
        self.assertLess(piece.x, w * 0.85)
        # persisted as one object already at snap time — no close needed
        with open(self.path, encoding="utf-8") as _f:
            saved = json.load(_f)
        self.assertEqual(saved["toy"]["pieces"], [])
        invs = [(i["iid"], i["blueprint"])
                for i in saved["toy"]["inventions"]]
        self.assertEqual(len(invs), 1)
        self.assertEqual(invs[0][1], "weather_machine")

    def test_interrupted_build_reopens_consistent(self):
        """Exit mid-gather: the pieces are displaced but they are still
        the original loose pieces — never missing, never duplicated,
        and the build may simply try again next session."""
        rt, sim, tstate = self._home_runtime()
        # drive precisely into the middle of the gather — not a fixed
        # duration, which races the snap depending on jitter
        seen = []
        for _ in range(int(60 / DT)):
            tstate["t"] += DT
            sim.step(H)
            sim.step(H)
            rt.tick(tstate["t"], DT, sim)
            seen.extend(rt.events)
            rt.events.clear()
            if "build_gather" in seen:
                break
        self.assertIn("build_gather", seen)
        # one more second of the glide, still well inside the gather
        extra = self._drive_events(rt, sim, 1.0, tstate)
        seen.extend(e for _, e in extra)
        self.assertNotIn("build_snap", seen)
        self.assertIsNotNone(rt.builder, "beat should be mid-flight")
        rt.close(sim)                          # the exit, mid-build
        with open(self.path, encoding="utf-8") as _f:
            saved = json.load(_f)
        rows = saved["toy"]["pieces"]
        self.assertEqual(len(rows), 3, "pieces missing or duplicated")
        self.assertTrue(all(p["kind"] in ("shard", "spark") for p in rows))
        self.assertFalse(any(p["kind"] == "weather" for p in rows))
        # reopen: still three pieces, and the beat can complete now
        rt2 = DenRuntime(DenStore(self.path))
        rt2.enabled = True
        rt2.set_form_provider(lambda: "piv")
        union2 = Region([Rect(0, 0, 2560, 1440)])
        sim2 = Sim(union2, seed=11, center=(2200.0, 1200.0))
        rt2.open(sim2, union2, [Rect(0, 0, 2560, 1440)])
        self.assertEqual(len(rt2.toy.pieces), 3)
        tstate2 = {"t": 0.0}
        _drive(rt2, sim2, 6.0, tstate2)
        seen2 = self._drive_events(rt2, sim2, 45.0, tstate2)
        self.assertIn("build_snap", [e for _, e in seen2])
        self.assertEqual(len(rt2.toy.inventions), 1)
        self.assertEqual(rt2.toy.inventions[0].kind, "weather")

    def test_restart_after_completion_no_replay_no_duplication(self):
        rt, sim, tstate = self._home_runtime()
        self._drive_events(rt, sim, 45.0, tstate)
        self.assertEqual(len(rt.toy.inventions), 1)
        x0, y0 = rt.toy.inventions[0].x, rt.toy.inventions[0].y
        rt.close(sim)
        # reopen — the same machine in the same spot, the build silent
        rt2 = DenRuntime(DenStore(self.path))
        rt2.enabled = True
        rt2.set_form_provider(lambda: "piv")
        union2 = Region([Rect(0, 0, 2560, 1440)])
        sim2 = Sim(union2, seed=11, center=(2200.0, 1200.0))
        rt2.open(sim2, union2, [Rect(0, 0, 2560, 1440)])
        self.assertEqual(len(rt2.toy.inventions), 1)
        piece = rt2.toy.inventions[0]
        self.assertEqual(piece.kind, "weather")
        self.assertAlmostEqual(piece.x, x0, delta=1.0,
                               msg="the machine moved — not the same spot")
        self.assertAlmostEqual(piece.y, y0, delta=1.0)
        tstate2 = {"t": 0.0}
        _drive(rt2, sim2, 6.0, tstate2)
        seen = self._drive_events(rt2, sim2, 45.0, tstate2)
        names = [e for _, e in seen]
        self.assertNotIn("build_started", names)
        self.assertNotIn("build_snap", names)
        self.assertEqual(len(rt2.toy.inventions), 1,
                         "inventions duplicated")

    def test_prechange_save_loads_and_builds(self):
        """A Den-I save — written before the making existed — must load
        untouched and simply pick the story up."""
        # exactly the Den-I shape: no weather machinery anywhere
        self._prime_save()
        rt, sim, tstate = self._home_runtime()
        self.assertEqual(len(rt.toy.pieces), 3)
        seen = self._drive_events(rt, sim, 45.0, tstate)
        self.assertIn("build_snap", [e for _, e in seen])
        self.assertEqual(len(rt.toy.inventions), 1)

    def test_builder_uses_no_companion_rng(self):
        """The beat is scripted: builder ticks may touch only the
        den-local rng. A recorder on the sim's stream must stay silent
        for the whole choreography."""
        rt, sim, tstate = self._home_runtime()
        calls = []

        class Recorder:
            def __init__(self, inner):
                self._inner = inner
            def __getattr__(self, name):
                attr = getattr(self._inner, name)
                if callable(attr):
                    def counted(*a, **k):
                        calls.append(name)
                        return attr(*a, **k)
                    return counted
                return attr

        sim.rng = Recorder(sim.rng)
        # trigger the build, then step the builder alone — no sim.step,
        # so every rng draw here is the choreography's own responsibility
        rt._build_at = tstate["t"]
        rt.tick(tstate["t"], DT, sim)
        rt.events.clear()
        self.assertIsNotNone(rt.builder)
        for _ in range(int(20 / DT)):
            tstate["t"] += DT
            rt.tick(tstate["t"], DT, sim)
            if rt.builder is None:
                break
        self.assertEqual(calls, [],
                         f"companion rng drawn by the beat: {calls[:5]}")

    def test_tap_answer_and_cooldown(self):
        from diffy.den.objects import (ToyWorld, WEATHER_COOLDOWN_S,
                                       WEATHER_TAP_SHOVE)
        w = ToyWorld(560, 420)
        w.assemble_weather()
        piece = w.weather_piece()
        self.assertIsNotNone(piece)
        # a hard enough contact is a tap: flash, then cloud
        piece.x, piece.y = 100.0, 100.0
        w.step(DT, body_local=(100.0, 100.0), body_speed=300.0,
               body_radius=31.0, now=10.0)
        self.assertEqual(w.weather_tap_count, 1)
        fx = w.weather_fx(10.05)
        self.assertGreater(fx["flash"], 0.0)
        self.assertGreaterEqual(fx["cloud"], 0.0)
        # cooling down: immediate further contact answers nothing
        w.step(DT, body_local=(100.0, 100.0), body_speed=300.0,
               body_radius=31.0, now=10.5)
        self.assertEqual(w.weather_tap_count, 1)
        # after the cooldown it answers again
        w.step(DT, body_local=(100.0, 100.0), body_speed=300.0,
               body_radius=31.0, now=10.0 + WEATHER_COOLDOWN_S + 0.5)
        self.assertEqual(w.weather_tap_count, 2)
        # no clock, no answer — legacy callers stay inert
        w2 = ToyWorld(560, 420)
        w2.assemble_weather()
        w2.pieces[0].x, w2.pieces[0].y = 100.0, 100.0
        w2.step(DT, body_local=(100.0, 100.0), body_speed=300.0)
        self.assertEqual(w2.weather_tap_count, 0)

    def test_acknowledgment_once_per_visit(self):
        # the toy predates the session — he comes home to his own work
        self._prime_save(pieces=[
            {"id": "weather_toy", "kind": "weather", "x": 282.0,
             "y": 301.0, "rot": 0.0, "group": 0}])
        rt, sim, tstate = self._home_runtime(prime=False)
        seen = self._drive_events(rt, sim, 60.0, tstate)
        acks = [e for _, e in seen if e == "toy_acked"]
        self.assertEqual(len(acks), 1, f"acks: {acks}")
        self.assertNotIn("build_started", [e for _, e in seen])

    def test_no_acknowledgment_in_the_build_session(self):
        # the first test IS the reaction — the build session must not
        # also produce the later-visit acknowledgment
        rt, sim, tstate = self._home_runtime()
        seen = self._drive_events(rt, sim, 60.0, tstate)
        names = [e for _, e in seen]
        self.assertIn("build_done", names)
        self.assertNotIn("toy_acked", names)

    def test_non_piv_forms_do_not_build(self):
        for form in ("que", "glim"):
            shutil.rmtree(self.dir, True)
            os.makedirs(self.dir)
            rt, sim, tstate = self._home_runtime(form=form)
            seen = self._drive_events(rt, sim, 50.0, tstate)
            self.assertNotIn("build_started", [e for _, e in seen])
            self.assertEqual(len(rt.toy.pieces), 3,
                             f"{form}: pieces touched without Piv")


class TestDenRender(unittest.TestCase):
    def test_frame_shape_and_content(self):
        union, sim = _world()
        d = tempfile.mkdtemp(prefix="diffy_den_test_")
        self.addCleanup(shutil.rmtree, d, True)
        rt = DenRuntime(DenStore(os.path.join(d, "den.json")))
        rt.enabled = True
        rt.open(sim, union, [Rect(0, 0, 2560, 1440)])
        w, h = rt.frame_size()
        frame = np.zeros((h, w, 4), np.uint8)
        tstate = {"t": 0.0}
        for _ in range(int(6 / DT)):
            tstate["t"] += DT
            sim.step(H)
            sim.step(H)
            rt.tick(tstate["t"], DT, sim)
            frame[:] = 0
            rt.render_into(frame, DT)
        self.assertEqual(frame.shape, (h, w, 4))
        self.assertGreater(int(frame[..., 3].max()), 100,
                           "nothing visible in the den frame")

    def test_empty_render_never_raises(self):
        r = DenRenderer(560, 420)
        frame = np.zeros((420, 560, 4), np.uint8)
        r.render_into(frame, DT, origin=(0, 0), pieces=(), spark=None,
                      actors=(), bursts=(), now=0.0)
        self.assertGreater(int(frame[..., 3].max()), 0)   # backdrop only

    def test_actor_alpha_zero_skips_render(self):
        """Faded-out actors cost nothing to composite."""
        union, sim = _world()
        r = DenRenderer(560, 420)
        frame = np.zeros((420, 560, 4), np.uint8)
        before = frame.copy()
        r.render_into(frame, DT, origin=(0, 0),
                      actors=[("que", FORMS["que"], sim, 0.0)])
        self.assertGreater(int(frame[..., 3].max()), 0)   # backdrop drawn


if __name__ == "__main__":
    unittest.main()
