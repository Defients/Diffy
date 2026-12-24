"""Phase-0 baseline: home-adjacent behavior trace.

Scripted headless scenarios that fingerprint the behaviors PROJECT HOME
will extend — perch choice on REST, session-haunt pull, the welcome
latch, and the rng stream position after each scripted segment.

    python tools/home_baseline.py

Deterministic given the seeds; prints a labeled log to diff against
after Phase 2/3 work (acceptance: non-home stimuli keep identical rng
streams and decision traces).
"""

import sys

sys.path.insert(0, ".")

import numpy as np

from diffy.sim.region import Region, Rect
from diffy.sim.world import Sim
from diffy.sim.brain import Params
from diffy.sim.spatial import SpatialSnapshot

import time

H = 1.0 / 120.0
REGION = Region([Rect(0, 0, 2560, 1440)])
WINDOWS = (Rect(420, 300, 1380, 920), Rect(1680, 220, 2380, 720))
WORK = (Rect(0, 0, 2560, 1400),)          # 40px taskbar ledge, bottom


def fresh_spatial(sim):
    sim.spatial.update(SpatialSnapshot(
        t=time.perf_counter(), windows=WINDOWS, work_areas=WORK))


def rng_fp(sim):
    st = sim.rng.bit_generator.state["state"]
    return f"state={st['state']} inc={st['inc']}"


def drain_utters(brain):
    out = [getattr(u, "kind", str(u)) for u in brain.utterances]
    brain.utterances.clear()
    return out


def run(sim, steps, cursor=None, idle=None, spatial=False, log=None):
    """Advance `steps` fixed steps. Returns (state_log, utter_log)."""
    states, utters = [], []
    if idle is not None:
        sim.set_user_idle(idle)
    if spatial:
        sim.spatial.enabled = True
    for i in range(steps):
        if spatial and i % 200 == 0:
            fresh_spatial(sim)
        sim.feed_cursor(cursor)
        out = sim.step(H)
        s = sim.brain.state.name
        if not states or states[-1][0] != s:
            states.append((s, round(sim.t, 2)))
        u = drain_utters(sim.brain)
        if u:
            utters.extend((round(sim.t, 2), k) for k in u)
        if log is not None:
            log.append((round(sim.t, 3), s,
                        None if sim.brain.waypoint is None else
                        (int(sim.brain.waypoint[0] // 100),
                         int(sim.brain.waypoint[1] // 100)),
                        getattr(out, "maneuver", None)))
    return states, utters


def show(label, sim, states, utters):
    b = sim.brain
    print(f"--- {label}")
    print(f"  t={sim.t:.2f}s  states={states}")
    print(f"  utterances={utters}")
    print(f"  waypoint={b.waypoint}  perch_y={b._perch_y}  "
          f"ledge={b._ledge['kind'] if b._ledge else None} "
          f"perched={sim.body.perched}")
    print(f"  haunts={ {k: round(v, 3) for k, v in b.regard.haunts.items()} }")
    print(f"  visited_cells={len(b._visited)}  energy={b.ctx.energy:.2f} "
          f"comfort={b.ctx.comfort:.2f}")
    print(f"  rng {rng_fp(sim)}")


def scenario_perch_choice():
    print("=== A: perch choice on idle REST (windows present) ===")
    sim = Sim(REGION, Params(), center=(900, 500), seed=5)
    states, utters = run(sim, 1200, cursor=None, idle=400.0,
                         spatial=True)
    exp = sim.spatial.perch_point(900, 500, region=REGION)
    print(f"  expected nearest perch_point(900,500)={exp}")
    show("A result", sim, states, utters)
    return sim


def scenario_haunt_pull():
    print("=== B: session haunt vs perch (seeded haunt nearby) ===")
    # Haunt must sit in FREE space — _tired_haunt rejects covered cells.
    # Creature at (1450,950); haunt (1500,1100) free, ~158px away;
    # nearest real perch (window A top ~ (1340,266)) is ~693px away, so
    # the haunt should outrank the ledge on the rest pick.
    sim = Sim(REGION, Params(), center=(1450, 950), seed=5)
    sim.spatial.enabled = True
    fresh_spatial(sim)
    hx, hy = 1500, 1100
    for _ in range(3):
        sim.brain.regard.settled_at((hx, hy), 0.5)
    sim.brain.ctx.energy = 0.30          # below Regard.ENERGY_HAUNT (0.50)
    states, utters = run(sim, 1200, cursor=None, idle=400.0,
                         spatial=True)
    haunt = sim.brain.regard.haunt_target(sim.body.center)
    print(f"  seeded haunt={haunt[0] if haunt else None} "
          f"affinity={haunt[1] if haunt else 0:.2f}")
    print(f"  covered at haunt={sim.spatial.covered(hx, hy, margin=-18)}")
    show("B result", sim, states, utters)
    return sim


def scenario_haunt_rejected():
    print("=== B2: seeded haunt INSIDE a window is rejected ===")
    sim = Sim(REGION, Params(), center=(700, 500), seed=5)
    sim.spatial.enabled = True
    fresh_spatial(sim)
    hx, hy = 780, 560                    # inside window A — covered
    for _ in range(3):
        sim.brain.regard.settled_at((hx, hy), 0.5)
    sim.brain.ctx.energy = 0.30
    states, utters = run(sim, 1200, cursor=None, idle=400.0,
                         spatial=True)
    print(f"  covered at haunt={sim.spatial.covered(hx, hy, margin=-18)}")
    show("B2 result", sim, states, utters)
    return sim


def scenario_welcome():
    print("=== C: welcome latch on homecoming ===")
    sim = Sim(REGION, Params(), center=(900, 500), seed=5)
    states, utters = run(sim, 600, cursor=(1100, 600), idle=150.0)
    peak = sim.brain._idle_peak
    states2, utters2 = run(sim, 900, cursor=(1100, 600), idle=0.0)
    print(f"  idle_peak before return={peak:.1f} (latch needs >=120)")
    show("C result", sim, states + states2, utters + utters2)
    return sim


def scenario_no_windows():
    print("=== D: REST with spatial off (V1.2 path) ===")
    sim = Sim(REGION, Params(), center=(900, 500), seed=5)
    states, utters = run(sim, 1200, cursor=None, idle=400.0)
    show("D result", sim, states, utters)
    return sim


if __name__ == "__main__":
    a = scenario_perch_choice()
    b = scenario_haunt_pull()
    b2 = scenario_haunt_rejected()
    c = scenario_welcome()
    d = scenario_no_windows()
    print("=== fingerprints (rng stream positions) ===")
    for name, sim in (("A", a), ("B", b), ("B2", b2), ("C", c), ("D", d)):
        print(f"  {name}: {rng_fp(sim)}")
    print("baseline complete")
