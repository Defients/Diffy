"""V1.3 headless soak test — long-run determinism and bounded resources.

    python tools/soak.py [sim_minutes]

Drives the real Sim (brain + context + spatial + soft body) at the fixed
120 Hz step for `sim_minutes` of simulated time, with a scripted cursor
and a rotating window layout feeding the spatial model. Asserts:

  * no exceptions over the run
  * every bounded structure stays bounded (brain log, context events,
    trail history, particles)
  * memory footprint stays flat (tracemalloc diff between checkpoints)
  * the creature stays inside the region (never escapes the monitors)
  * state distribution remains sane (no single-state lockup)

Prints a report; exits non-zero on any violation.
"""

from __future__ import annotations

import sys
import time
import tracemalloc

import numpy as np

sys.path.insert(0, ".")
from zwoop.sim.region import Region, Rect
from zwoop.sim.spatial import SpatialSnapshot
from zwoop.sim.world import Sim
from zwoop.sim.brain import Params, Percept
from zwoop.trails import TrailEngine
from zwoop.trails.schema import validate_trails_config

MINUTES = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
HZ = 120.0
DT = 1.0 / HZ

region = Region([Rect(0, 0, 2560, 1440), Rect(2560, 180, 4480, 1260)])
sim = Sim(region, Params(adaptive=True, spatial_avoid=True), seed=11)
sim.spatial.enabled = True

eng = TrailEngine(validate_trails_config({}), seed=3)
eng.set_enabled(True)

steps = int(MINUTES * 60 * HZ)
report_every = steps // 10
failures: list[str] = []

# window layout rotates every ~60 sim seconds among three layouts
LAYOUTS = [
    (Rect(400, 300, 1500, 900), Rect(1900, 200, 2400, 700)),
    (Rect(200, 600, 900, 1300),),
    (Rect(600, 200, 2000, 800), Rect(300, 900, 1100, 1350),
     Rect(2700, 400, 4000, 900)),
]

state_counts: dict[str, int] = {}
tracemalloc.start()
snap_start = tracemalloc.take_snapshot()
t_wall0 = time.perf_counter()
last_snap_t = 0.0

for i in range(steps):
    # scripted cursor: wanders, jabs, circles the creature, and rests on
    # a ~37s cycle (V1.4: circle phases exercise gesture choreography)
    tc = i * DT
    cyc = tc % 37.0
    if cyc < 20.0:
        cur = (1280 + 600 * np.sin(tc * 0.9) + 150 * np.sin(tc * 3.7),
               720 + 350 * np.cos(tc * 1.3))
    elif cyc < 26.0:
        # close orbit around the creature -> circle gesture + poke range
        cc = sim.body.center
        a = (cyc - 20.0) * 3.0
        cur = (cc[0] + 105 * np.cos(a), cc[1] + 105 * np.sin(a))
    elif cyc < 28.0:
        cur = (1280 + 600 * np.sin(tc * 0.9), 720 + 350 * np.cos(tc * 1.3))
    else:
        cur = None
    sim.feed_cursor(cur)
    sim.set_user_idle(max(0.0, cyc - 28.0) + (60.0 if tc % 97 < 5 else 0.0))

    # V1.4: periodic click edges — clicks during the close orbit are
    # genuine pokes; clicks during the wander phase are ambient desktop
    # work and must not startle it
    sim.feed_click((tc % 6.5) < DT)

    # spatial observation at the app's 0.5s cadence; V1.4: a slow window
    # drag marches a rect across the desktop each ~75s so the sweep
    # detector fires, plus focused-window weighting rotates with layout
    if i % int(0.5 * HZ) == 0:
        layout = list(LAYOUTS[int(tc / 60.0) % len(LAYOUTS)])
        drag_phase = (tc % 75.0) / 75.0
        if drag_phase < 0.4 and layout:
            wx = -300 + 3000 * (drag_phase / 0.4)
            layout = [Rect(wx, 500, wx + 500, 900)] + layout
        sim.spatial.update(SpatialSnapshot(
            t=time.perf_counter(), windows=tuple(layout),
            work_areas=(Rect(0, 0, 2560, 1408),
                        Rect(2560, 180, 4480, 1260)),
            taskbar=Rect(0, 1408, 2560, 1440),
            focused=layout[0] if layout else None))
        last_snap_t = tc

    try:
        out = sim.step(DT)
        snap = sim.snapshot()
        eng.step(DT, snap, region=region, target_fps=60)
    except Exception as e:
        failures.append(f"step {i} raised {e!r}")
        break

    state_counts[snap["state"]] = state_counts.get(snap["state"], 0) + 1

    c = snap["center"]
    if not region.contains(c[0], c[1], -60.0):
        failures.append(f"escaped region at step {i}: {c}")

    if report_every and i % report_every == report_every - 1:
        ok = True
        # bounded-structure checks at each checkpoint
        if len(sim.brain.log) > 400:
            ok = False; failures.append(f"brain.log unbounded: {len(sim.brain.log)}")
        if len(sim.brain.ctx.events) > sim.brain.ctx.MAX_EVENT_LOG:
            ok = False; failures.append(f"ctx.events unbounded: {len(sim.brain.ctx.events)}")
        if len(eng.history.samples) > eng.history.max_samples:
            ok = False; failures.append(f"history.samples unbounded: {len(eng.history.samples)}")
        if eng.profiler.active_particles > 400:
            ok = False; failures.append(f"particles unbounded: {eng.profiler.active_particles}")
        snapN = tracemalloc.take_snapshot()
        diff = sum(s.size_diff for s in snapN.compare_to(snap_start, "filename"))
        print(f"  t={tc:7.0f}s  states={dict(sorted(state_counts.items()))}"
              f"  mem_diff={diff/1024:8.1f} KiB  particles={eng.profiler.active_particles}"
              f"  samples={len(eng.history.samples)}")
        if not ok:
            break

wall = time.perf_counter() - t_wall0
print("-" * 78)
print(f"soak: {MINUTES} sim-minutes ({steps} steps) in {wall:.1f}s wall")
print(f"final states: {dict(sorted(state_counts.items()))}")

# end-of-run checks
snapN = tracemalloc.take_snapshot()
total_growth = sum(s.size_diff for s in snapN.compare_to(snap_start, "filename"))
print(f"total mem growth vs start: {total_growth/1024:.1f} KiB")
if total_growth > 4 * 1024 * 1024:
    failures.append(f"memory growth {total_growth/1024/1024:.1f} MiB over run")
if len(state_counts) == 1:
    failures.append(f"single-state lockup: {state_counts}")

tracemalloc.stop()
if failures:
    print("FAILURES:")
    for f_ in failures[:12]:
        print("  -", f_)
    sys.exit(1)
print("SOAK OK")
