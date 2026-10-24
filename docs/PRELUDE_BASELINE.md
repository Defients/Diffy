# PROJECT PRELUDE — Baseline Audit (V1.4.0)

**Source authority:** working tree @ `release/v1.2` + uncommitted V1.4.0 changes.
`Zwoop_v1-4.zip` `zwoop/` source verified **byte-identical** (37/37 files, MD5)
to the working tree — the tree is authoritative; the ZIP additionally bundles
`venv/`, `build/`, `buildpyenv/`, `dist/` artifacts (23.5K of 23.7K entries).
Original archive left untouched.

**Version:** `zwoop.__version__ = 1.4.0`, `config DEFAULTS.version = 1.4.0`,
`pyproject.toml = 1.4.0` — consistent.

**Test baseline:** 242 tests, 0 failures, 1 skip (~49 s, system Python 3.15 +
NumPy 2.5.4; both repo venvs are stale — `.venv`→`H:\pythonew`, `venv`→py38,
do not use). Tests are `unittest`-style; run via module loop or pytest.

---

## 1. Behavior map (verified by source inspection + deterministic tests)

| System | File | Mechanism |
|---|---|---|
| States | `sim/brain.py` | WANDER/CURIOUS/EVADE/STARTLE/PERFORM/RECOVER/REST; decisions on `DECISION_DT=0.12 s` cadence, `MIN_DWELL=0.5 s` |
| Context | `sim/context.py` | energy/comfort/arousal/engagement + per-stimulus habituation (`STIMULI` fixed set, `events` deque 64) |
| Maneuvers | `sim/steering.py` | `Maneuver{name,duration,windup,cruise,max_accel,_fn}`; 9 factories; force-driven `arrive()` steering only, never teleport |
| Body | `sim/body.py` | 1 core + 12 ring particles; radial/ring/cross springs; `brace` (rest −22%, k +60%); `SomaticState` transient modulation; canonical `_p_base`/`_spring_rest_base` |
| Cursor | `sim/perception.py` | EMA vel (90 ms half-life), jerk→`cursor_sudden` at 2600 px/s² |
| Spatial | `sim/spatial.py` + `platform_win/spatial.py` | read-only window rects @0.5 s cadence; coverage cost (focused ×1.5), `nearest_free`, `sample_waypoint` best-of-7, `perch_point`, `taskbar_ledges`, `detect_window_sweep` |
| Trails | `trails/engine.py` + `reactive.py` | reads `snap["state"/"maneuver"/"behavior"/"somatic"/"vel"/"speed"/"edge_hit"]`; `:windup` suffix dims intensity 0.85 |
| Studio | `ui/trail_studio.py` | tabs: Presets/Appearance/Basic/Advanced/Manage + preview dock; undo/redo, apply/commit split |

## 2. Anticipation audit (§1.2 findings)

Present today: `Maneuver.windup` (0.05–0.3 s) drives `out.brace = t/windup`
→ uniform isotropic compression + `extra_damping=5`; `RECOVER` = fixed
damping 2.6 + up-drift.

**Where it falls short (source-derived, consistent with V1.4 review):**

1. **Not spatially oriented.** `brace` compresses radially; the body never
   leans/reaches toward the launch direction. No `direction` term exists.
2. **No ORIENT stage.** During windup `out.drive` stays 0 — the creature
   brakes in place rather than aligning toward the trajectory tangent.
3. **Anticipation decoupled from intent.** Windup duration comes from the
   maneuver factory, not from an intent object; nothing else can read or
   modulate it.
4. **Follow-through is generic.** `RECOVER` is maneuver-agnostic — no
   overshoot, trailing lag, or elastic settle tied to the action.
5. **Interrupted subtly.** Windup brace is correct but brief and uniform —
   visible mainly as a small slow-down rather than readable preparation.

## 3. Confirmed defects

### D1 — Click lost between decision ticks (§2 confirmed)
`Brain.update` consumes `perc.user_clicked` into a local every sim step,
but `_decide` (the only consumer of the poke reaction) runs only when
`t_since_decision ≥ 0.12 s`. At 120 Hz sim, ~14/15 of click-bearing steps
silently drop the reaction. Habituation still records the poke (runs every
step in `_detect_stimuli`), so the context *sees* it — only the tactile
response dies. **Fix: deterministic latched event delivery (EventBus).**

### D2 — Reflex latency (§2.2)
`cursor_sudden` / window-sweep / evade triggers also live inside `_decide`
— an urgent recoil can wait up to 120 ms for the next planning tick.
**Fix: split `_reflex()` (every step) from `_decide()` (cadence).**

### D3 — Contact = bare center-distance (§3)
`feed_click` pokes within `max(95, ring_radius*2.2)` of center; somatic
touch uses `ring*1.35`/`ring*2.4` — three different thresholds, no
silhouette, no hysteresis. **Fix: shared `ContactSensor` w/ bands.**

### D4 — Toggle semantics (§4)
`behavior.adaptive=False` silently disables poke hops, circle dances, and
all stimulus detection (`_detect_stimuli` early-returns; `_decide` poke
branch requires `ctx.enabled`). Interaction ≠ adaptive intelligence.
**Fix: explicit `interaction.enabled`; adaptive modulates, never gates.**

`spatial.enabled=False` + `avoid_windows=True`: model cleared → `_sp()`
is None → avoid inert (correct already). `avoid_windows=False` +
`enabled=True`: observation continues, avoidance off (correct).

### D5 — Minor
- `REST` perch entry is instantaneous (no approach/brake/settle sequence).
- `Sim.feed_click` return value used by tests; keep contract.

## 4. Timing / determinism baseline

- Sim: fixed 120 Hz, accumulator ≤30 steps/frame, backlog dropped w/ count.
- Decision cadence 120 ms — the *only* rate-limiting gate for reactions.
- Determinism: single `np.random.Generator` shared body+brain; somatic
  path uses zero rng (verified `test_somatic`, `test_determinism_preserved`).
- All histories bounded (log 400, events 64, cursor 40, profiler 240).

## 5. Verification status

| Claim | Method |
|---|---|
| Source identity ZIP↔tree | MD5 compare — verified |
| Test suite green | Executed — 242 pass |
| Click-drop defect | Source trace — confirmed (test added in V1.4.1) |
| Windows runtime | Not executed this audit (headless code path only) |
| Perf numbers | No live capture; sim cost ~µs/step in tests |
