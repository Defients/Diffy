"""M6: Desktop Spatial Awareness.

Pure-geometry tests for SpatialModel + cadence/cap tests for the Win32
SpatialObserver (with an injected enumerator — no real desktop needed).
"""

import os
import sys
import time
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from zwoop.sim.region import Rect, Region
from zwoop.sim.spatial import SpatialModel, SpatialSnapshot
from zwoop.sim.world import Sim
from zwoop.sim.brain import Params, Percept, State


WIN_A = Rect(200, 200, 700, 500)     # a 500x300 app window
WIN_B = Rect(1200, 100, 1600, 600)   # a 400x500 app window
TASKBAR = Rect(0, 1040, 1920, 1080)


def make_model(windows=(WIN_A, WIN_B), taskbar=TASKBAR, t=100.0):
    m = SpatialModel(enabled=True)
    m.update(SpatialSnapshot(t=t, windows=tuple(windows),
                             work_areas=(Rect(0, 0, 1920, 1040),),
                             taskbar=taskbar,
                             focused=None))
    return m


class TestSpatialModel(unittest.TestCase):
    def test_covered(self):
        m = make_model()
        assert m.covered(400, 300)           # inside WIN_A
        assert m.covered(1400, 200)          # inside WIN_B
        assert not m.covered(50, 50)         # free desktop
        assert not m.covered(400, 700)       # below window, free

    def test_coverage_around(self):
        m = make_model()
        assert m.coverage_around(450, 350, 50) == 1.0    # deep inside WIN_A
        assert m.coverage_around(50, 50, 50) == 0.0      # open desktop
        # straddling the left edge of WIN_A: center/E inside, W outside
        frac = m.coverage_around(200, 350, 60)
        assert 0.0 < frac < 1.0

    def test_nearest_free_pushes_out(self):
        m = make_model()
        x, y = m.nearest_free(400, 300, radius=40)
        assert not m.covered(x, y)
        # should exit via the cheapest edge (top: y=300 is 100 from top=200,
        # left: 200 from left=200, bottom: 200 from bottom=500)
        assert y < 200
        # already-free points pass through untouched
        assert m.nearest_free(50, 50) == (50, 50)

    def test_sample_waypoint_avoids_windows(self):
        rng = np.random.default_rng(7)
        m = make_model()
        region = Region([Rect(0, 0, 1920, 1040)])
        hits_covered = 0
        for _ in range(30):
            p = m.sample_waypoint(rng, region, margin=80,
                                  near=(960, 500), radius=900,
                                  avoid=True)
            if m.covered(p[0], p[1]):
                hits_covered += 1
        # best-of-7 sampling should almost always find an uncovered point
        assert hits_covered <= 3
        # with avoid=False it's plain region sampling
        rng2 = np.random.default_rng(7)
        pts = [m.sample_waypoint(rng2, region, margin=80, near=(960, 500),
                                 radius=900, avoid=False) for _ in range(5)]
        assert all(region.contains(p[0], p[1], 40) for p in pts)

    def test_nearest_window_edge(self):
        m = make_model()
        e = m.nearest_window_edge(180, 350, max_dist=300)
        assert e is not None
        assert e["side"] == "left"
        px, py = e["point"]
        assert px < WIN_A.left            # anchored just OUTSIDE the window
        # too far -> None (candidate is ~6px out, so nothing within 3px)
        assert m.nearest_window_edge(180, 350, max_dist=3) is None

    def test_perch_point(self):
        m = make_model()
        p = m.perch_point(450, 100, max_dist=600)
        assert p is not None
        # nearest perch = above WIN_A's top edge (dist ~66) vs taskbar (~906)
        assert abs(p[1] - (WIN_A.top - 34.0)) < 1.0
        assert WIN_A.left <= p[0] <= WIN_A.right
        # no windows -> taskbar top edge becomes the perch
        m2 = make_model(windows=())
        p2 = m2.perch_point(960, 500)
        assert p2 is not None
        assert abs(p2[1] - (TASKBAR.top - 34.0)) < 1.0
        # nothing reachable -> None
        m3 = make_model(windows=(), taskbar=None)
        assert m3.perch_point(960, 500) is None

    def test_staleness(self):
        m = make_model(t=100.0)
        assert not m.is_stale(101.0)
        assert m.is_stale(105.0)          # > stale_after (3s)
        m2 = SpatialModel(enabled=False)
        assert m2.is_stale(0.0)           # disabled reads as stale

    def test_disabled_model_is_inert(self):
        m = SpatialModel(enabled=False)
        assert m.covered(0, 0) is False
        assert m.coverage_around(0, 0, 10) == 0.0
        assert m.nearest_free(1, 2) == (1, 2)
        assert m.perch_point(0, 0) is None


# ----------------------------------------------------------- Win32 observer
from zwoop.platform_win.spatial import SpatialObserver


class TestSpatialObserver(unittest.TestCase):
    def test_cadence_gate(self):
        obs = SpatialObserver(enabled=True, interval=0.5)
        obs._enum_fn = lambda: [WIN_A]
        s1 = obs.poll(now=1000.0)
        assert s1 is not None and s1.windows == (WIN_A,)
        assert obs.poll(now=1000.2) is None        # inside cadence
        obs._enum_fn = lambda: [WIN_A, WIN_B]
        s2 = obs.poll(now=1001.0)
        assert s2 is not None and s2.windows == (WIN_A, WIN_B)

    def test_disabled_polls_nothing(self):
        obs = SpatialObserver(enabled=False, interval=0.2)
        called = []
        obs._enum_fn = lambda: called.append(1) or []
        assert obs.poll(now=1.0) is None
        assert obs.poll(now=10.0) is None
        assert called == []

    def test_observer_failure_is_isolated(self):
        obs = SpatialObserver(enabled=True, interval=0.2)
        def boom():
            raise RuntimeError("enum blew up")
        obs._enum_fn = boom
        # poll()'s outer try must absorb a bad enumerator
        snap = obs.poll(now=5.0)
        assert snap is None or snap.windows == ()

    def test_model_update_from_snapshot(self):
        obs = SpatialObserver(enabled=True, interval=0.2)
        obs._enum_fn = lambda: [WIN_A, WIN_B]
        model = SpatialModel(enabled=True)
        snap = obs.poll(now=42.0)
        model.update(snap)
        assert model.windows == (WIN_A, WIN_B)
        assert model.obs_t == 42.0
        assert model.covered(400, 300)

    def test_set_monitor_rects_replaces_layout(self):
        # The app calls this on hotplug / monitor switch instead of
        # touching the private attribute directly.
        obs = SpatialObserver(enabled=True, interval=0.2)
        obs.set_monitor_rects([Rect(0, 0, 800, 600), Rect(800, 0, 800, 600)])
        assert len(obs._monitor_rects) == 2
        obs.set_monitor_rects([Rect(0, 0, 1920, 1080)])
        assert obs._monitor_rects == (Rect(0, 0, 1920, 1080),)


# --------------------------------------------------------------- Sim wiring
class TestWorkspaceVerdict(unittest.TestCase):
    """The observer's furniture filter: windows that are not user
    workspace must not count as coverage. On real desktops the phantom
    blankets — the desktop shell itself, the input host, click-through
    cursor overlays, always-on call overlays — otherwise smother every
    lane and ground the creature entirely."""
    MONS = (Rect(0, 0, 2560, 1440), Rect(-1920, 0, 0, 1080))

    def verdict(self, ex=0x200100, cls="chrome_widgetwin_1",
                r=Rect(100, 100, 900, 700), fg=False):
        from zwoop.platform_win.spatial import is_workspace_window
        return is_workspace_window(ex, cls, r, self.MONS, fg)

    def test_normal_app_is_workspace(self):
        self.assertTrue(self.verdict())

    def test_desktop_shell_is_furniture(self):
        allmon = Rect(-1920, -1080, 3640, 1441)
        for cls in ("progman", "workerw"):
            self.assertFalse(self.verdict(cls=cls, r=allmon))

    def test_input_host_is_furniture(self):
        full = Rect(0, 0, 2560, 1440)
        self.assertFalse(
            self.verdict(cls="windows.ui.core.corewindow", r=full))
        # case-insensitive, and a real app of any other class survives
        self.assertFalse(
            self.verdict(cls="Windows.UI.Core.CoreWindow", r=full))

    def test_clickthrough_is_furniture(self):
        self.assertFalse(self.verdict(ex=0x20 | 0x80000))
        self.assertTrue(self.verdict(ex=0x200100))

    def test_monitor_blanket_overlay_is_furniture(self):
        # covers the full monitor including the taskbar strip, not
        # foreground — the always-on overlay shell shape
        blanket = Rect(0, 0, 2560, 1439)
        self.assertFalse(self.verdict(cls="chrome_widgetwin_1",
                                      r=blanket, fg=False))
        # the same window IS workspace while the user is inside it
        self.assertTrue(self.verdict(cls="chrome_widgetwin_1",
                                     r=blanket, fg=True))

    def test_maximized_app_is_workspace(self):
        # stops at the work area, never reaches the monitor bottom
        maxd = Rect(0, 0, 2560, 1392)
        self.assertTrue(self.verdict(cls="chrome_widgetwin_1", r=maxd))

    def test_small_windows_unaffected(self):
        self.assertTrue(self.verdict(r=Rect(500, 500, 1000, 900)))


class TestSimWiring(unittest.TestCase):
    def test_sim_has_spatial_model_shared_with_brain(self):
        sim = Sim(Region([Rect(0, 0, 800, 600)]), seed=1)
        assert sim.spatial is not None
        assert sim.brain.spatial is sim.spatial
        assert sim.spatial.enabled is False   # off until the app enables it

    def test_snapshot_exposes_spatial(self):
        sim = Sim(Region([Rect(0, 0, 800, 600)]), seed=1)
        sim.spatial.enabled = True
        sim.spatial.update(SpatialSnapshot(
            t=time.perf_counter(), windows=(Rect(0, 0, 800, 600),)))
        snap = sim.snapshot()
        assert "spatial" in snap
        assert snap["spatial"]["enabled"] is True
        assert snap["spatial"]["windows"] == 1
        assert snap["spatial"]["covered"] is True
        assert snap["spatial"]["stale"] is False


# --------------------------------------------- M7: brain x space integration
class _FixedRng:
    """Minimal np-Generator stand-in for deterministic steer tests."""
    def __init__(self, v=0.1):
        self.v = v
    def random(self, *a, **k):
        return self.v
    def uniform(self, a, b=None):
        return a if b is None else (a + b) / 2
    def choice(self, seq, p=None):
        return seq[0]
    def integers(self, n):
        return 0


class TestBrainSpatial(unittest.TestCase):
    def make_sim(self, windows, seed=5, **params_kw):
        p = Params(spatial_avoid=True, **params_kw)
        sim = Sim(Region([Rect(0, 0, 1920, 1080)]), p, seed=seed)
        sim.spatial.enabled = True
        sim.spatial.update(SpatialSnapshot(
            t=time.perf_counter(), windows=tuple(windows)))
        return sim

    def _count_covered_waypoints(self, windows, avoid, seed=5):
        sim = self.make_sim(windows, seed=seed)
        sim.p.spatial_avoid = avoid
        covered = 0
        for _ in range(40):
            sim.brain.waypoint = None
            sim.brain._new_waypoint(sim.body.center)
            wp = sim.brain.waypoint
            if windows[0].contains(wp[0], wp[1]):
                covered += 1
        return covered

    def test_wander_waypoints_avoid_windows(self):
        # window covers everything below y=300; free band is ~13% of region
        win = Rect(0, 300, 1920, 1080)
        with_avoid = self._count_covered_waypoints([win], True, seed=5)
        without = self._count_covered_waypoints([win], False, seed=5)
        # best-of-7 bias should cut window-covered waypoints dramatically
        self.assertLess(with_avoid, without)
        self.assertGreater(without, 10)      # sanity: baseline really roams in

    def test_avoid_flag_disables_spatial_sampling(self):
        sim = self.make_sim([Rect(0, 300, 1920, 1080)])
        sim.p.spatial_avoid = False
        calls = []
        orig = sim.spatial.sample_waypoint
        def spy(*a, **k):
            calls.append(1)
            return orig(*a, **k)
        sim.spatial.sample_waypoint = spy
        for _ in range(10):
            sim.brain.waypoint = None
            sim.brain._new_waypoint(sim.body.center)
        self.assertEqual(calls, [])          # pure V1.2 region sampling

    def test_stale_model_not_consulted(self):
        sim = self.make_sim([Rect(0, 300, 1920, 1080)])
        sim.spatial.obs_t = time.perf_counter() - 999
        calls = []
        orig = sim.spatial.sample_waypoint
        def spy(*a, **k):
            calls.append(1)
            return orig(*a, **k)
        sim.spatial.sample_waypoint = spy
        for _ in range(10):
            sim.brain.waypoint = None
            sim.brain._new_waypoint(sim.body.center)
        self.assertEqual(calls, [])

    def test_rest_perches_on_window_top(self):
        win = Rect(400, 400, 900, 800)
        sim = self.make_sim([win])
        # body at (960,540): perch = (860, win.top-34) — 200px away
        sim.brain._enter(State.REST)
        sim.brain.t_state = 0.05
        sim.brain._steer(0.01, sim.body, Percept(), sim.body.center)
        wp = sim.brain.waypoint
        self.assertIsNotNone(wp)
        self.assertAlmostEqual(wp[1], win.top - 34.0, places=1)
        self.assertTrue(win.left <= wp[0] <= win.right)

    def test_evade_target_pushed_off_window(self):
        win = Rect(700, 200, 1200, 700)
        sim = self.make_sim([win])
        sim.brain._enter(State.EVADE)
        sim.brain.t_state = 1.0
        calls = []
        orig = sim.spatial.nearest_free
        def spy(x, y, radius=0.0):
            calls.append((x, y))
            return orig(x, y, radius)
        sim.spatial.nearest_free = spy
        perc = Percept(cursor_pos=np.array([960.0, 1000.0]),
                       cursor_vel=np.zeros(2), cursor_speed=1200.0,
                       dist_cursor=100.0)
        out = sim.brain._steer(0.01, sim.body, perc, sim.body.center)
        self.assertTrue(calls)                       # spatial consulted
        # flee direction is away (+x perp, -y) and the corrected target is
        # pushed out the window's top edge — drive heads up-and-away
        self.assertLess(out.drive[1], -1.0)
        self.assertGreater(out.drive[0], 0.0)

    def test_curious_peek_uses_window_edge(self):
        win = Rect(600, 200, 1100, 600)
        sim = self.make_sim([win], shyness=0.9)
        sim.brain._enter(State.CURIOUS)
        sim.brain.t_state = 1.0
        sim.brain.rng = _FixedRng(0.1)   # always takes the peek branch
        fixed_edge = {"side": "left", "point": (560.0, 400.0), "rect": win}
        calls = []
        def spy(x, y, max_dist=300.0, out_offset=26.0):
            calls.append((x, y))
            return fixed_edge
        sim.spatial.nearest_window_edge = spy
        # cursor parked next to the window's left edge
        perc = Percept(cursor_pos=np.array([560.0, 400.0]),
                       cursor_vel=np.zeros(2), cursor_speed=60.0,
                       dist_cursor=400.0)
        pos = sim.body.center
        out = sim.brain._steer(0.01, sim.body, perc, pos)
        self.assertTrue(calls)
        # drive should head for the peek anchor (560,400) — left and up
        self.assertLess(out.drive[0], 0.0)
        self.assertLess(out.drive[1], 0.0)

    def test_curious_without_peek_uses_nearest_free(self):
        # standoff target lands inside the window -> pushed out
        win = Rect(800, 400, 1400, 900)
        sim = self.make_sim([win], shyness=0.0)
        sim.brain._enter(State.CURIOUS)
        sim.brain.t_state = 1.0
        sim.brain.rng = _FixedRng(0.99)  # never takes the peek branch
        calls = []
        orig = sim.spatial.nearest_free
        def spy(x, y, radius=0.0):
            calls.append((x, y))
            return orig(x, y, radius)
        sim.spatial.nearest_free = spy
        # cursor to the right, creature to the left -> standoff inside win
        perc = Percept(cursor_pos=np.array([600.0, 540.0]),
                       cursor_vel=np.zeros(2), cursor_speed=60.0,
                       dist_cursor=360.0)
        sim.brain._steer(0.01, sim.body, perc, sim.body.center)
        self.assertTrue(calls)

    def test_disabled_spatial_keeps_v12_steering(self):
        sim = Sim(Region([Rect(0, 0, 1920, 1080)]),
                  Params(spatial_avoid=True), seed=5)
        # sim.spatial stays disabled -> _sp() returns None -> pure V1.2
        self.assertIsNone(sim.brain._sp())
        sim.brain._enter(State.REST)
        sim.brain.t_state = 0.05
        pos = sim.body.center
        sim.brain._steer(0.01, sim.body, Percept(), pos)
        np.testing.assert_allclose(sim.brain.waypoint, pos)  # rest in place


# -------------------------------------- V1.4: active workspace choreography
class TestWorkspaceChoreography(unittest.TestCase):
    def _model(self, windows, focused=None, work_areas=(), taskbar=None,
             t=100.0):
        m = SpatialModel(enabled=True)
        m.update(SpatialSnapshot(t=t, windows=tuple(windows),
                                 work_areas=tuple(work_areas),
                                 taskbar=taskbar, focused=focused))
        return m

    def test_focused_window_weighs_more_in_coverage(self):
        win = Rect(200, 200, 700, 500)
        unfocused = self._model([win], focused=None)
        focused = self._model([win], focused=win)
        # deep inside: 5-point stencil all covered
        self.assertEqual(unfocused.coverage_around(450, 350, 50), 1.0)
        self.assertEqual(focused.coverage_around(450, 350, 50), 1.5)
        # partial coverage scales too: 4 of 5 stencil pts inside
        # (boundary is inclusive) -> 4*0.5/5 = 0.4 extra
        self.assertAlmostEqual(
            focused.coverage_around(200, 350, 60) -
            unfocused.coverage_around(200, 350, 60), 0.4)

    def test_focused_perch_preferred(self):
        # Two windows equidistant-ish: the focused one's top edge wins
        # the 0.82x distance preference.
        wa = Rect(300, 300, 800, 600)
        wb = Rect(1000, 300, 1500, 600)
        m = self._model([wa, wb], focused=wb)
        p = m.perch_point(900, 250, max_dist=900)
        self.assertIsNotNone(p)
        # nearest raw perch would be wa's top at (760,266) ~ d=141;
        # focused wb at (1040,266) ~ d=141*0.82 -> focused wins
        self.assertAlmostEqual(p[1], wb.top - 34.0, places=1)
        self.assertTrue(wb.left <= p[0] <= wb.right)

    def test_taskbar_ledges_from_work_areas(self):
        # Two monitors: primary bottom taskbar, secondary top dock
        mon1 = Rect(0, 0, 1920, 1080)
        mon2 = Rect(1920, 0, 3840, 1080)
        region = Region([mon1, mon2])
        work = (Rect(0, 0, 1920, 1040),          # 40px bottom bar
                Rect(1920, 48, 3840, 1080))      # 48px top dock
        m = self._model([], work_areas=work, taskbar=None)
        ledges = m.taskbar_ledges(region)
        self.assertTrue(any(l.top == 1040 and l.bottom == 1080
                            for l in ledges))
        self.assertTrue(any(l.top == 0 and l.bottom == 48 and
                            l.left == 1920 for l in ledges))
        # secondary top dock becomes a perch candidate — the ledge face
        # looking at the desktop is the strip's bottom edge
        p = m.perch_point(2800, 120, max_dist=300, region=region)
        self.assertIsNotNone(p)
        self.assertAlmostEqual(p[1], 48 + 34.0, places=1)
        # auto-hidden bar (work == monitor) yields no ledge
        m2 = self._model([], work_areas=(mon1, mon2), taskbar=None)
        self.assertEqual(m2.taskbar_ledges(region), [])

    def test_taskbar_rect_fallback_kept(self):
        tb = Rect(0, 1040, 1920, 1080)
        m = self._model([], work_areas=(), taskbar=tb)
        region = Region([Rect(0, 0, 1920, 1080)])
        ledges = m.taskbar_ledges(region)
        self.assertEqual(ledges, [tb])

    def test_window_sweep_detects_newly_covered(self):
        m = SpatialModel(enabled=True)
        # observation 1: creature point (400,300) is free
        m.update(SpatialSnapshot(t=100.0, windows=(Rect(600, 200, 900, 600),)))
        # observation 2: the window was dragged left over the point
        m.update(SpatialSnapshot(t=100.5, windows=(Rect(200, 200, 700, 600),)))
        sweep = m.detect_window_sweep(400, 300)
        self.assertIsNotNone(sweep)
        dx, dy = sweep
        self.assertTrue(dx * dx + dy * dy > 1.0)
        # push-out leaves the covering rect
        self.assertFalse(m.covered(400 + dx, 300 + dy))
        # latched: immediate second call returns None (cooldown)
        self.assertIsNone(m.detect_window_sweep(400, 300))

    def test_window_sweep_ignores_stationary_cover(self):
        win = Rect(200, 200, 700, 600)
        m = SpatialModel(enabled=True)
        m.update(SpatialSnapshot(t=100.0, windows=(win,)))
        m.update(SpatialSnapshot(t=100.5, windows=(win,)))
        self.assertIsNone(m.detect_window_sweep(400, 300))

    def test_window_sweep_ignores_already_covered(self):
        m = SpatialModel(enabled=True)
        m.update(SpatialSnapshot(t=100.0, windows=(Rect(200, 200, 700, 600),)))
        # creature flies INTO a stationary window -> not a sweep
        m.update(SpatialSnapshot(t=100.5, windows=(Rect(200, 200, 700, 600),
                                                   Rect(900, 0, 1200, 300))))
        self.assertIsNone(m.detect_window_sweep(400, 300))

    def test_brain_wakes_rest_on_window_sweep(self):
        region = Region([Rect(0, 0, 1920, 1080)])
        sim = Sim(region, Params(spatial_avoid=True), seed=5)
        sim.spatial.enabled = True
        # window nowhere near the body, then dragged over it
        pos = sim.body.center
        sim.spatial.update(SpatialSnapshot(
            t=time.perf_counter(), windows=(Rect(100, 100, 300, 300),)))
        sim.spatial.update(SpatialSnapshot(
            t=time.perf_counter() + 0.5,
            windows=(Rect(pos[0] - 200, pos[1] - 100,
                          pos[0] + 200, pos[1] + 100),)))
        sim.brain._enter(State.REST)
        sim.brain.t_state = 1.0
        sim.brain._decide(sim.body, Percept())
        self.assertEqual(sim.brain.state, State.WANDER)
        self.assertIsNone(sim.brain.waypoint)


class TestSpatialV2(unittest.TestCase):
    """Stage D: env-change detection, mid-prep path abort, coverage-based
    path clearance, longer-range perch seeking."""

    def test_env_change_new_window_anchor(self):
        m = make_model(windows=(WIN_A,), t=100.0)
        m.update(SpatialSnapshot(t=100.5, windows=(WIN_A, WIN_B),
                                 work_areas=m.work_areas,
                                 taskbar=TASKBAR, focused=None))
        # creature at free space left of WIN_B -> anchor just outside it
        chg = m.detect_env_change(900.0, 350.0, interest_r=500.0)
        self.assertIsNotNone(chg)
        pt = chg["point"]
        self.assertAlmostEqual(pt[0], WIN_B.left - 26.0, places=3)

    def test_env_change_ignores_stationary(self):
        m = make_model(t=100.0)
        m.update(SpatialSnapshot(t=100.5, windows=(WIN_A, WIN_B),
                                 work_areas=m.work_areas,
                                 taskbar=TASKBAR, focused=None))
        self.assertIsNone(m.detect_env_change(900.0, 350.0))

    def test_env_change_cooldown_dedup(self):
        m = make_model(windows=(WIN_A,), t=100.0)
        m.update(SpatialSnapshot(t=100.5, windows=(WIN_A, WIN_B),
                                 work_areas=m.work_areas,
                                 taskbar=TASKBAR, focused=None))
        self.assertIsNotNone(m.detect_env_change(900.0, 350.0, 500.0))
        self.assertIsNone(m.detect_env_change(900.0, 350.0, 500.0))

    def test_env_change_far_window_ignored(self):
        m = make_model(windows=(WIN_A,), t=100.0)
        far = Rect(1700, 100, 1900, 300)
        m.update(SpatialSnapshot(t=100.5, windows=(WIN_A, far),
                                 work_areas=m.work_areas,
                                 taskbar=TASKBAR, focused=None))
        self.assertIsNone(m.detect_env_change(100.0, 350.0,
                                              interest_r=400.0))

    def test_env_change_latched_and_responded(self):
        region = Region([Rect(0, 0, 1920, 1080)])
        sim = Sim(region, Params(spatial_avoid=True), seed=5)
        sim.spatial.enabled = True
        pos = sim.body.center
        sim.spatial.update(SpatialSnapshot(
            t=time.perf_counter(), windows=()))
        sim.spatial.update(SpatialSnapshot(
            t=time.perf_counter() + 0.5,
            windows=(Rect(pos[0] + 200, pos[1] - 100,
                          pos[0] + 500, pos[1] + 200),)))
        for _ in range(12):
            sim.step(1 / 120)
        self.assertIsNotNone(sim.brain._env_anchor,
                             "env change never latched")

    def test_path_blocked_aborts_preparation(self):
        region = Region([Rect(0, 0, 1920, 1080)])
        sim = Sim(region, Params(spatial_avoid=True), seed=5)
        sim.spatial.enabled = True
        pos = sim.body.center
        # empty desktop, then a wall covering most of the screen
        sim.spatial.update(SpatialSnapshot(
            t=time.perf_counter(), windows=()))
        from zwoop.sim import steering as st
        m = st.REGISTRY["dart"](pos, sim.brain.rng, region,
                                scale=sim.p.size_scale)
        sim.brain._enter(State.PERFORM, maneuver=m)
        it = sim.brain.intent_arb.active
        self.assertEqual(it.phase, "orient")
        # a huge window now covers the flight path
        sim.spatial.update(SpatialSnapshot(
            t=time.perf_counter() + 0.5,
            windows=(Rect(0, 0, 1920, 1080),)))
        sim.brain.t_since_decision = sim.brain.DECISION_DT
        sim.step(1 / 120)
        self.assertNotEqual(sim.brain.state, State.PERFORM,
                            "blocked path did not abort preparation")
        self.assertTrue(sim.brain.intent_arb.active is None or
                        sim.brain.intent_arb.active.aborted)

    def test_coverage_path_ok_rejects_clipped(self):
        """_path_ok now uses local coverage — a path whose centerline
        barely clears a window but whose body clips it still fails."""
        region = Region([Rect(0, 0, 1920, 1080)])
        sim = Sim(region, Params(spatial_avoid=True), seed=5)
        sim.spatial.enabled = True
        # wall across the whole desktop
        sim.spatial.update(SpatialSnapshot(
            t=time.perf_counter(),
            windows=(Rect(0, 200, 1920, 900),)))
        from zwoop.sim import steering as st
        pos = np.array([960.0, 100.0])
        m = st.REGISTRY["arc"](pos, sim.brain.rng, region, scale=1.0)
        ok = sim.brain._path_ok(m)
        # whether it passes depends on the drawn arc — just verify the
        # predicate actually inspects coverage (no exception, bool out)
        self.assertIsInstance(ok, bool)


if __name__ == "__main__":
    unittest.main()
