# Phase 0 Baseline — PROJECT HOME

Recorded before Phase 1 (Expression Room) / Phase 2 (HomeMap) work.
Re-run commands at the bottom; deterministic given the recorded seeds.

## Environment

- `C:\Python315\python` — Python 3.15.0, NumPy 2.5.4, Tk OK
- HEAD `41eff84` ("Regard — where Zwoop is looking"), 86 uncommitted
  paths (zwoop→diffy rename + unreleased feature waves — intentionally
  uncommitted, do not commit during the evolution)

## Tests

`python -m unittest discover -s tests`
**660 tests — OK (skipped=1), ~112 s.** Zero pre-existing failures; any
red after Phase 1+ is a regression, not legacy noise.

Expected log noise (degradation-path tests, not failures):
"OCR unavailable after 4 restarts", "spatial observation failed: enum
blew up", "viewport resize ... simulated GDI alloc failure".

## Bench (`python tools/bench.py 80`)

| Metric | Value |
|---|---|
| Core sim step (120 Hz) | 0.939 ms/step (~11% of 8.33 ms budget) |
| Creature raster 320px | 1.66 ms/frame |
| Trails disabled | ~0.00 |
| legacy_zwoop | 4.60 mean / 6.41 p95 |
| laser_thread | 3.96 / 6.65 |
| stardust preset | 7.80 / 13.91 |
| nebula_silk (2L) | 9.35 / 15.14 |
| Cosmic Comet 4L | 17.60 / 27.36 |
| hyperdrive 780px/s | 16.10 / 21.79 |
| idle decay | 8.55 / 12.31 |
| multi-monitor | 19.64 / 25.10 |
| quality eco/bal/high/ultra | 9.28 / 9.52 / 17.87 / 18.39 |
| STARDUST trail-only | 0.77 / 1.31 |
| STARDUST burst storm (320) | 3.06 / **3.66 p95** — known >3 ms soft target |
| STARDUST residue+const. | 3.07 / 4.01 |

Regression budget for Phases 2–4: med/p95 within 5% of these numbers;
home ops must be ~free per tick (anchors capped at 64).

## Home-adjacent behavior trace (`python tools/home_baseline.py`)

Seeds: `Sim(REGION, Params(), center=…, seed=5)`, h=1/120, idle=400.

- **A — perch on idle REST (windows present):** WANDER→REST at t≈0.5;
  waypoint→(939,266) — the top edge of nearest window (perch_y=300,
  hover 34). `perch_point` = nearest top-edge/taskbar floor, distance
  only, no memory. rng fp `…8077432`.
- **B — session haunt wins when free + closer:** haunt (1500,1100)
  affinity 1.0, creature (1450,950), nearest perch ~693 px → waypoint
  = haunt cell center (1500,1100), perch_y=None (mid-air rest at a
  remembered spot). rng fp `…79652858`.
- **B2 — covered haunt rejected:** haunt inside a window rect →
  `_tired_haunt` returns None (`sp.covered(point, margin=-18)`), falls
  back to window perch (737,266), perched=True. rng fp `…9290909`.
- **C — welcome latch:** idle_peak 150 ≥ 120, drops <4 → `_welcome_t`
  → chirp utterance + `wave` PERFORM (source="return") ~0.1 s after
  return. rng fp `…2489324`.
- **D — REST with spatial off:** falls back to near-position waypoint
  (940,526); V1.2 path unchanged. rng fp `…8077432` (identical to A —
  spatial adds no rng draws on this path).

### Baseline semantics to preserve

- Haunt storage: `regard.haunts` dict, 200-px cells, affinities decay
  `exp(-dt/180 s)`, floor 0.04, cap 32 — session-only today.
- Haunt→rest competition (`brain.py:3597-3625`): perch computed first
  (600 px, then 1100 px), haunt wins iff affinity ≥0.35, distance <320,
  free, closer than perch.
- `_visited`: 320-px novelty cells, cap 96 (drop oldest 24).
- Welcome: `_idle_peak ≥ max(120, rest_after_idle·0.5)` then <4 →
  one-shot latch; rng-gated `wave` vs chirp+impulse answer.

## Hygiene done in Phase 0

- `tools/bench.py` imports switched `zwoop.*` → `diffy.*` (the lazy
  `zwoop/__init__.py` alias already made it work; the fix removes the
  fragile dependency). Other tools (`soak.py`, `rastershot.py`,
  `screenshot.py`, `size_shot.py`, `studio_shot.py`) still import
  `zwoop.*` via the shim — same deferred cleanup applies later.
- New tool: `tools/home_baseline.py` (this trace).

## Re-run

    C:\Python315\python -m unittest discover -s tests
    C:\Python315\python tools\bench.py 80
    C:\Python315\python tools\home_baseline.py

## Phase 2 state — HomeMap live (recorded after Phase 2)

**700 tests — OK (skipped=1), ~114 s.** (668 after Phase 1 + 32 home
tests.) All five rng fingerprints above unchanged — the new seams
consumed zero rng and changed zero behavior.

- `diffy/sim/home.py` — `HomeMap`: bounded place memory beside
  `config.json` as `home.json`. Kind-prefixed monitor-relative ~96 px
  cells (`p:m0:12:7`, `h:…`, `w:…`), fond decayed by observation age
  (HL 4 d, floor 0.02, cap 64), visit episodes, per-day totals
  (active_s/rests; duets/pets reserved), bond channel (HL 14 d).
  `DEFAULT_HOME` + `normalize_home` live there too.
- Write seam: `Regard._note_place(pos, amount, kind)` —
  perched REST + `settled_at` → `"perch"`; comfort/rest idle →
  `"haunt"`. Session `haunts` unchanged (same 32-cap, 180 s τ).
- `sim.home =` property wires `brain.home` + `regard.home` in one
  assignment; all three default None → zero-cost disabled path.
- Config: `home.{enabled,persist,windows_opt_in,fondness}` +
  `diffy.home` master. Own-body memory defaults ON; window
  familiarity is opt-in only (app feeds `note_window` per spatial
  poll under `home.windows_opt_in`).
- App: construct-in-try in `setup()`, monitor-refresh on layout
  change, 30 s dirty flush before the pause check, tick + REST-entry
  counting in the live branch, `flush()` in `shutdown()`.
- Controls: `app.set_home(k, v, persist=)`, `app.pause_home()`,
  `app.forget_home()` — the last also clears `regard.haunts` (total
  erasure) and deletes `home.json`.
- Tests: `tests/test_home.py` — 32 tests incl. the privacy scan
  (kind-prefixed keys only, no coordinate fields anywhere), the
  no-rng invariant, and the regard seam kinds.

## Phase 3 state — the creature reads its map (recorded after Phase 3)

**717 tests — OK (skipped=1), ~117 s.** All five rng fingerprints
above STILL identical — every new read path is rng-free and
behavior-inert when `home` is None or empty.

- `HomeMap.anchor_point(key)` reprojects a cell to absolute px under
  the CURRENT monitor layout — spatial-semantic memory: a spot "on
  the right monitor" survives resolution changes; an anchor on a
  removed monitor is simply unreachable (returns None) until it
  returns.
- `HomeMap.best_anchor(x, y, max_dist, kinds)` — strongest-fond in
  range, same semantics as `Regard._best_haunt`.
- `Regard._best_place(pos)` merges session haunts + home anchors:
  fond → affinity `min(1, fond·2.0)` (`HOME_FOND_TO_AFF`), session
  wins ties. Gaze "haunt" mode, `haunt_target`, and the rest pick all
  read through it — so a revisited spot (fond ≳0.11) can draw the
  eyes, and a familiar one (≳0.18, aff ≥0.35) can draw the body.
- `_tired_haunt` → `regard.place_target` (3-tuple, origin-aware);
  returns the legacy 2-tuple. Covered/out-of-region **home** anchors
  fire `_notice_missing_home` — one 0.32-salience glance, 45 s
  cooldown, then normal fallback (the missing-spot beat). Session
  haunts still fail quietly.
- `SpatialModel.appeared_windows(tol=10)` — the appeared/moved set,
  factored out of `detect_env_change` (which now calls it). Model-gap
  guard preserved; empty-prev-inside-gap still counts as re-appearance
  (original semantics — a regression was caught by test_spatial and
  fixed).
- Familiar-window greeting (opt-in only): app feed calls
  `home.familiar_window(rect)` for each appeared window — center +
  fond ≥ `FAMILIAR_WINDOW_MIN` (0.10) → `regard.notice(center, ~0.3+)`,
  `GREET_CD` 90 s per cell, `_greeted` session-only and bounded.
- Rest-pick competition rule UNCHANGED: the merged place point wins
  iff affinity ≥0.35, distance <320, free, closer than perch.
- 17 new tests: reprojection/orphans, best_anchor range+kind,
  place-merge origins/tie/floor/fault, `_tired_haunt` home path +
  covered→missing-glance + session-covered-no-glance + legacy pick,
  end-to-end familiar-beats-far-perch, appeared_windows, env_change
  parity, familiar_window threshold/cooldown/opt-in absence.

## Phase 4 state — attachment feeds + home warmth (recorded after Phase 4)

**726 tests — OK (skipped=1), ~113 s.** (717 + 9 attachment tests.)
All five rng fingerprints above STILL identical — every feed and the
warmth read are rng-free, and a None/disabled/paused map is inert.

- `HomeMap.BOND = {"return": 0.03, "pet": 0.015, "duet": 0.02}` —
  the bond channel (HL 14 d, already persisted since Phase 2) is now
  fed at three shared-moment seams via `brain._home_note(method,*args)`
  — a fault-guarded one-line boundary so a map fault never interrupts
  a sim step.
- Feeds (each once per semantic event, not per tick):
  - Return — the `_idle_peak >= max(120, rest_after_idle*0.5)` then
    `<4 s` homecoming latch in `_detect_stimuli` → `note_return`
    (bond only — returns are too rare/personal for a day counter).
  - Pet — `gesture_pet` handler → `note_pet` → day `pets` counter +
    bond. One per sustained hold (0.7 s), not per frame.
  - Duet — `note_duet` → day `duets` counter + bond, at *either*
    direction of a completed exchange: `_answer_duet` success
    (creature answers the hand's line) and `gesture_echo` (the hand
    echoes the creature's offer).
- Counters keep counting when `fondness=False` — the gate controls
  bond accrual only, matching the anchor/fondness split. `enabled`
  gates everything.
- `BehavioralContext.home_warmth` — an exogenous comfort input
  (default 0.0) blended into the comfort baseline:
  `base = 0.62 - 0.35*shyness + clip(home_warmth, 0, 0.08)`.
  With bond=1.0 the warmth tops at 0.08 — a creature that has known
  its person long enough rests easier, never euphoric.
- `brain` computes `home_warmth = 0.08 * home.bond_score()` on a 5 s cadence
  (`_warmth_next`) — cheap; paused/disabled → 0.0. The V1.2 /
  no-home path is bit-identical (field defaults 0 → the same
  baseline expression).
- 9 new tests: note_* counters/bond/gates, ctx warmth lift vs.
  baseline drift, `_home_note` fault boundary, end-to-end pet →
  counter+bond (real contact path, 2 s cursor-on-body), welcome →
  bond, warmth cadence + paused→0.

## Phase 5 state — visibility (recorded after Phase 5)

**731 tests — OK (skipped=1), ~107 s.** (726 + 5 visibility tests.)
All five rng fingerprints above STILL identical — nothing in the
read path or UI layer touches sim rng.

- `HomeMap.describe()` — the inspectable mirror: `{enabled, paused,
  persist, fondness, bond, places, days, now}`. Places carry kind /
  monitor head / cell pair / effective fond / visits / last+born
  ages / `live` (unreachable-when-monitor-gone, never wrong);
  sorted by fond, days newest-first capped 14. Same privacy
  contract as the file — there are no coordinates to show.
- `app.home_data()` merges `describe()` + `home.windows_opt_in` +
  live `ctx.home_warmth`; `app.open_home_map()` and the
  `home_inspector` are construct-in-try like every other window.
- `diffy/ui/home_map.py` — `HomeMapInspector`, a CosmoTech
  toplevel on the UIHost (CuriosityInspector pattern, 0.5 s
  refresh): "Right now" (off/paused/watching + bond bar +
  warmth note), "Familiar places" (kind on Display N · fond bar ·
  visits · last-seen age · "gone for now" when a monitor's away),
  "Days" (hours together · rests · pets · duets), "Controls"
  (Pause/Resume + confirmed Forget) + persistence and opt-in
  status lines.
- Bridge: `set_home`, `pause_home`, `forget_home`, `home_data`,
  `open_home_map` + a normalized `home` section (incl. live
  `paused`) in `snapshot()`. UI→app only through the bridge.
- Nest: a "Home memory" section on the Curiosity page — toggles
  (familiar places / keep across restarts / familiar windows /
  let it matter) via `_flip_nested` + sync in `_sync_curiosity`,
  "Open Home Map" link, and a confirmed "Forget home".
- 5 new tests: describe shape/sort/privacy keys, days cap +
  live-flag reprojection, `app.home_data` merge + degrade, bridge
  pass-throughs, stub-app survival. `test_curiosity_ui`'s
  FakeBridge grew the five home methods (it stubs everything the
  view calls — a stub gap was the only Phase 5 regression).
