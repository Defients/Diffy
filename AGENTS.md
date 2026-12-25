# AGENTS

Windows desktop pet. Python package `diffy/` (legacy name `zwoop/`),
launched via `diffy/__main__.py` / `run_diffy.pyw`.

## Environment

- Windows only for the app; simulation/curiosity/stardust logic is
  platform-free and testable headless.
- System Python: `C:\Python315\python` (3.15.0), NumPy 2.5.x, Tk.
  The `.venv` is stale — use the system interpreter.

## Commands

- Tests: `python -m unittest discover -s tests` (~650 tests, ~2 min)
- Bench: `python tools/bench.py` (trails, stardust, sim cost)
- Stardust contact sheet: `python tools/stardust_preview.py`
- Debug console + focus reticles: `python -m diffy --debug`
  (`ui/debug_console.py` window, `render/debug_marks.py` reticles)

## Conventions

- Fixed-step sim (`diffy/sim/`) owns body/brain/regard; `DiffyApp`
  (`diffy/app.py`) owns overlays, pacing, and subsystem wiring.
- New subsystems construct inside `try/except` so a fault degrades,
  never kills the body; render islands isolate particle faults.
- Settings live in `diffy/config.py` `DEFAULTS` as normalized sections;
  `ui/settings_bridge.py` is the only UI→app path; Nest pages live in
  `ui/control_nest.py` (CosmoTech theme via `nest_theme`/`cosmotech`).
- Privacy: no raw screen text/values leave the perception layer;
  opt-in gates for pixels, OCR, learning, and journal writes.
- PROJECT HOME: `diffy/sim/home.py` (`HomeMap`, `home.json` beside
  config) stores kind-prefixed monitor-relative cells only — never
  coordinates, titles, or pixels. `diffy/room.py` (`ExpressionRoom`)
  owns expression holds per frame; `diffy/ui/home_map.py` is its
  Nest inspector. Baselines: `docs/HOME_BASELINE.md`,
  `tools/home_baseline.py` (rng fingerprints must not drift).
- Tests must not consume simulation rng; deterministic seeds in
  curiosity/stardust engines.
- DEN: `diffy/den/` — opt-in desktop home (off by default; `--den` or
  `den.enabled`+`den.open`). Orchestrator `runtime.py`; scripted beats in
  `scene.py` (meet) and `builder.py` (blueprint-parameterized build
  director, any invention). Persistence `den.json` beside config
  (schema 3) — den-local/monitor-relative coords only.
  Objects v2: loose `Piece`s plus standing `Invention`s
  (`objects.py`); the compositional grammar lives in `den/craft.py`
  (materials, motifs, blueprints, effect dims) and `den/render.py`
  draws inventions generically from effect descriptors — never
  per-blueprint draw functions. The snap moment persists immediately
  so a mid-build exit reopens whole. Creature-side creation decisions
  live in `creature/create.py` (species hand + treasury + history ->
  plan); autonomous expeditions in `creature/motivation.py` +
  `app._maybe_expedition` (idle-gated, owner-paced); creation stories
  in `creature/story.py` surface in the Nest Den page.
  The milestone vertical slice is `tests/test_milestone.py` — the
  product-defining integration gate.
  Keepsakes (Phase 3): moments crystallize into small persistent
  objects — `den/keepsake.py` (eligibility pure, entry-id unique,
  20h cooldown, cap 12), `den/painting.py` (memory painting v1:
  traded contour or sigil-form arrangement, deterministic per
  entry), `den/pressing.py` (the quiet crystallization beat —
  body_center must come from the runtime, the Brain has no body).
  Discovery: presence-gated show-off regard + Nest listing with
  let-go affordance; discarded entry ids join `keepsake_released`
  and never re-crystallize. Acceptance: `tests/test_keepsake_flow.py`.
  Apprentices (Phase 5): `den/actors/` — registry.py (identity/form
  specs; reference apprentice is Zi), mind.py (reduced utility mind —
  NEVER a full Brain), actor.py (composes SoftBody directly, 9
  particles, steps at 60 Hz — half cadence is where the budget lives,
  ≤30% of companion per-second cost enforced in test). den.json
  schema 3 (tools/outcrops/apprentice record — migration additive).
  `den/mentorship.py` — observe mass → imitate (invention-visit
  errands) → assist (build piece claims, PATIENCE window so fumbles
  can never obstruct). Snap honesty: `ToyWorld.assemble(participants=)`
  consumes only pieces physically at the bench — carried pieces across
  the room survive; pieces carried INTO the snap count as delivered
  (reconciled in runtime before provenance). Harvest economy:
  outcrops strike → ore piece → carried to bench; veins sometimes
  regrow on den open (seeded, cap 2). Acceptance:
  `tests/test_apprenticeship.py` — deterministic replay, honest
  assisted_by provenance, corrupt/absent resilience, budget proof.
- Shell gotchas (Git Bash on Windows): `2>nul` creates a literal file
  named `nul` — use `2>/dev/null`. Heredocs mangle backslash line-
  continuations in injected Python — write edit scripts to a file first.
- Spatial observer freshness is wall-clock (`perf_counter`), not sim
  time — headless repros must stamp snapshots with real time or coverage
  silently reads as stale/empty.
- EVOLUTION: `diffy/evolution/` — forms.py registry (species x stage
  channels, keys `<species>.<concept>` stable, display names cosmetic),
  eligibility.py (significance-weighted ever-lived counts, saturating
  1-exp(-m/pivot) per dimension, multi-dimensional + relationship
  gate, monotone, deterministic), ceremony.py (den-native witnessed
  beat). Consent: `evolution.pending` in creature.json, two-step in
  Nest Trust. `sim.reform(body_params)` swaps geometry live — the
  brain reads body per-step so the mind never leaves. Harness note:
  `_tick_den` calls `_maybe_ceremony`/`_build_params`/etc on self —
  the milestone namespace must wire the complete production surface
  or every tick dies silently into the fault-degrades handler.
- VITATRIX: `diffy/experience/` (autobiographical memory — episodes
  expire, milestones/firsts never do; kinds inherit their originating
  permissions inside the store), `diffy/creature/` (persistent identity
  in creature.json, species baselines), `diffy/migrations.py` (schema
  migration framework — quarantine corrupt, never churn). Brain posts
  moments to `brain.experience_events` (bounded, rng-free); the app
  drains in `_drain_experience`. Timebases differ: the pump is
  `perf_counter`, the memory is wall-clock — stamp notes with
  `time.time()`. Trust Ledger: Nest "Trust" page (System hub).
  Regression anchors: `tests/test_fingerprints.py` — rng states must
  not drift; evidence in `docs/VITATRIX_PHASE0.md` / `_PHASE1.md`.
  Species: `diffy/creature/species.py` — multiplicative temperament
  composition (neutral 1.0), silhouette channel n_outer/ring_ratio/
  size_bias tuned at the render gate; adoption only through
  `adopt_species` (the two-step den ceremony), costume path is
  `set_den_form` and never adopts. Drift: experience schema 2, counts
  above resettable baseline → bounded tanh leans in `_build_params`;
  `reset_drift` re-zeros without erasing. Behavioral probes:
  `tests/test_divergence.py` — seed-pooled occupancy, never per-seed
  directional asserts (chaotic sensitivity makes them noise).
- CONNECTED READINESS: `diffy/presentation.py` (privacy matrix —
  windows close-and-bar, composited content suppresses at source;
  tray is the guaranteed escape), `diffy/platform_win/capture_window.py`
  (opaque mirror for OBS — NEVER WS_EX_TOOLWINDOW, that style is what
  capture enumeration filters out), `diffy/events/` (loopback-only
  audience endpoint — finite gesture enum, token, rate-limited,
  fail-closed; BIND_HOST is a constant, never config). Trust rows +
  capture chips in the Nest Trust page. tests/test_events.py is the
  V1.4.1 tactile suite — audience tests live in test_audience_events.py
  (do not overwrite). OBS qualification: tools/obs_capture_matrix.py
  (obs-websocket v5, restores scene after). Spec: docs/CONNECTED_READINESS.md.
