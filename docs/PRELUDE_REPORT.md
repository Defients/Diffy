# PROJECT PRELUDE — Final Report

Branch `release/v1.2` · package version **1.5.0** · 299 tests, 0 failures (1 skipped)
Benchmark: `sim.step` mean **0.52 ms**, p99 1.2 ms vs 8.33 ms frame budget (~6 %).

## Commits

| Commit  | Stage |
|---------|-------|
| 37729cf | A — V1.4.1 stabilization (event bus, contact bands, reflex split) |
| 7fda136 | B — V1.5.0 Motion Anticipation (MotionIntent, profiles, phases) |
| b2ce735 | C — Behavioral Director V3 (scored beats, novelty, commitment) |
| dee990a | D — Spatial Intelligence V2 (path clearance, perches, env changes) |
| f35caf4 | E — Interaction Playground (gestures, sessions, levels) |
| 4240d80 | F — Studio Motion tab (knobs, overrides, preview parity) |

## Implemented & tested

**V1.4.1 stabilization**
- Deterministic `StimEvent` bus (priority, TTL, consumed flags) — off-tick
  pokes/cursor events can no longer be dropped.
- Silhouette-aware `ContactSensor` with NONE/PROX/NEAR/TOUCH hysteresis
  bands, measured against rendered skin rather than center distance.
- Reflex-class handling on the same step; decision-class latched to the
  0.12 s planning tick. One-shot percepts (`cursor_sudden`) consumed after use.
- `interact` toggle wired end-to-end (config → brain → tray).

**Motion Anticipation (the headline)**
- `MotionIntent` owns a deliberate action: kind, profile, launch dir,
  phase (orient → anticipate → flight → follow), phase time, abort rules.
- Arbitration reflex > user > maneuver > sequence > ambient; committed
  flight only yields to reflexes; pokes/startles break windups.
- 11 `AnticipationProfile`s (swoop, arc, dive, dart, orbit, peek,
  figure8, corkscrew, recoil, perch, rest): phase durations, lean/gather
  gains, elongation, launch boost, follow amplitude/freq, recovery damping.
- Directional somatics: `anticipate_dir`, `anticipate`, `gather`,
  `elongate`, `anticipate_origin` — bounded rest-length modulation plus
  damped core-lean spring (drift-free: canonical geometry never mutated).
- `SEQUENCE_NEXT` bounded coherent continuations; five runtime knobs +
  four motion styles; per-maneuver overrides reach the brain.
- 16 anticipation tests: phase transitions, directional deformation,
  profile differences, interruption rules, deterministic replay.

**Behavioral Director V3**
- Scored beat selection replaces the fixed-roll cascade; hard rules
  (rest exits, dwell) preserved.
- Multi-beat story plans, habituation/anti-repetition, waypoint novelty,
  commitment and interrupt semantics around active intents.

**Spatial Intelligence V2**
- Swept path clearance (clip-aware, not just centerline), trajectory
  rejection/adjustment across covered regions.
- `detect_env_change`: windows appearing/moving near the creature yield
  a peek anchor — it investigates environmental changes.
- Mid-preparation path revalidation aborts compromised windups;
  longer-range perch seeking; monitor-topology aware free-space sampling.

**Interaction Playground**
- Gestures as latched bus events: **pet** (sustained touch, refires per
  hold), **scoop** (under-lift), **drag** (button held on skin + motion —
  a physical pull, level-independent), **release** (slip-free wiggle).
- Interaction sessions (~6 s, level-scaled) extend on tactile stimuli:
  engagement topped up, curious beat boosted, roam biased toward player.
- `interaction.level` is live: passive/gentle/playful/interactive scale
  play via `_ILEVEL`; reflexes never gated. Tray → Senses → Intensity.
- 12 playground tests incl. phase-offset delivery.

**Studio Motion tab**
- Style combo, five sliders, per-maneuver overrides; same
  working/committed transaction, coalesced undo, Apply/Revert as other tabs.
- `generate_demo_snapshot(motion_ctx)` synthesizes the windup envelope —
  the preview creature gathers and reaches along its heading before bursts.
- Live apply binds knobs to the running sim without saving; commit
  persists `motion.*` and rebuilds params; tray changes sync back.

## Implemented, unverified on real desktop

- Tray submenu rendering ("Motion style", "Intensity") — code paths
  tested via `menu_spec` handlers; actual Windows tray UI not exercised.
- Tkinter Motion-tab widget tree — programmatic API fully tested; the
  tk widgets themselves need a display (headless run not possible here).
- Drag feel at real 120 Hz with a human hand — physics tested at fixed
  dt; subjective weight/oscillation untuned beyond bounds.

## Partial

- **Unified Zwoop Studio**: the unified *transaction model* (one undo
  stack across trails/appearance/motion) and Motion tab are in. Spatial
  awareness + diagnostics + interaction-level editing inside the Studio
  window are not — those controls live in the tray only.
- **Anticipation Editor** (full phase timeline editor): realized as
  per-maneuver overrides for the three shaping gains; phase-duration
  editing per maneuver is not exposed in UI (config-ready).
- Screenshots/motion captures: not captured (no desktop session).

## Not implemented

- `gesture_circle` / `gesture_wave` recognition (events reserved on the
  bus; detectors not built).
- Studio-hosted personality/spatial/interaction tabs (tray covers them).
- Packaging beyond version stamps (`pyproject`/module at 1.5.0; no
  installer/build step run).
