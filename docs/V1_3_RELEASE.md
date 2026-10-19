# Zwoop V1.3 — Release Evidence & Status

Branch: `release/v1.2` (V1.3 milestones are committed on the V1.2 release
branch — see audit note). Base audited commit: `591388a`.

V1.3's product goal: *Zwoop feels more alive because its behavior has
context, not merely because it has more animations.* Delivered as ten
reversible milestones (M0–M9 feature work, M10 validation), each
integrated, tested, documented, and committed.

## Milestone ledger

| Commit | Milestone | Content |
|--------|-----------|---------|
| `5ad16c7` | M0 | Repository audit + implementation map (`docs/V1_3_AUDIT.md`) |
| `59970c0` | M1 (P0) | Preset store path-traversal + payload hardening |
| `981e683` | M2 (P0) | Appearance Apply/Revert correctness + unified editor undo/redo |
| `ed8973f` | M3 (P0) | Honest frame telemetry (real FPS vs busy time, pacing) |
| `d1d2df1` | M4 (P0) | Dynamic viewport resilience (hysteresis, alloc-failure isolation) |
| `16367b7` | M5 (P1) | Behavioral Intelligence V2 — continuous context layer |
| `992f4a7` | M6 (P1) | Desktop Spatial Awareness — read-only Win32 geometry |
| `fa43756` | M7 (P1) | Behavior × space — spatial intent in Brain steering |
| `f32ce5c` | M8 (P1) | Trail Studio V2 — context-linked reactivity + Motion Composer |
| `7cdb2f4` | M9 (P2) | Config 1.3.0 stamp, tray senses, Studio modes, `vital_pulse` |
| (this) | M10 (P2) | Validation: bench, soak, acceptance matrix, release doc |

## Automated validation evidence

Test counts by milestone (all runs `python -m unittest discover -s tests`
on CPython 3.15 / Windows 11):

| Stage | Tests | Result |
|-------|-------|--------|
| V1.2 baseline (M0) | 85 | pass |
| +M1 preset security | 103 | pass |
| +M2 appearance tx | 112 | pass |
| +M3 telemetry | 119 | pass |
| +M4 viewport | 124 | pass |
| +M5 behavior context | 139 | pass |
| +M6 spatial | 153 | pass |
| +M7 behavior×space | 161 | pass |
| +M8 trail reactivity | 175 | pass |
| +M9 config/controls | 189 | pass (1 skipped: symlink privilege) |
| +polish pass | 199 | pass (1 skipped: symlink privilege) |

Performance (`tools/bench.py 90`, this machine):

- Core sim step: **0.465 ms/step** (120 Hz budget 8.3 ms — ~6% of step)
- Creature raster 320²: **3.24 ms/frame**
- Trails: balanced 2-layer **9.98 ms mean** (13.1 p95);
  `vital_pulse`-class light presets match the "balanced" tier.
- New-subsystem cost measured separately:
  `sim.step` adaptive ctx = **328 µs** vs V1.2 = **310 µs** (+5.5%);
  `reactive.update` with context = **41 µs/frame**;
  `SpatialObserver.poll` amortized **< 1 µs/frame** at 2 Hz cadence
  (real EnumWindows: 15 windows / 4 work-areas / taskbar on the dev box).

Soak (`tools/soak.py 3` — new tool): 21,600 fixed steps (3 sim-minutes)
driving brain + context + rotating spatial layouts + full trail engine.
All bounded structures held (`brain.log` ≤400, `ctx.events` ≤64,
history samples ≤320, particles ≤ cap), memory growth **108 KiB total**
(warm-up), 5 distinct states exercised, zero exceptions, creature stayed
inside the region. `SOAK OK`.

## Feature summary (what changed vs V1.2)

1. **Continuous behavioral context** (`sim/context.py`): arousal, comfort,
   engagement, energy, habituation + bounded event memory. Modulates the
   existing state machine (curiosity, startle/evade, perform gating,
   rest) without replacing it. `behavior.adaptive` off == bit-identical
   V1.2 decisions. Deterministic per seed.
2. **Desktop spatial awareness** (`platform_win/spatial.py` +
   `sim/spatial.py`): read-only geometry observation (window rects,
   work areas, taskbar, focused rect) at ~2 Hz, bounded to 24 windows,
   own overlays excluded, failures isolated. **Privacy contract:**
   no titles/text/pixels/input-hooks/elevation — geometry only.
3. **Behavior × space** (`sim/brain.py`): waypoints biased to uncovered
   desktop (best-of-7), shy peeks from window edges, evades flee to open
   space, rest perches above window/taskbar top edges. Stale or disabled
   model == pure V1.2 steering.
4. **Context-linked trails** (`trails/reactive.py`): four new response
   links (`arousal_to_glow`, `energy_to_dim`, `engagement_to_swell`,
   `habituation_to_fade`) folded into bounded targets before clamps;
   `ReactiveModulation.context` carries the dict downstream.
   Fixed dead `behavior_modifiers` merge (user-global overrides now win
   over preset values; default-equal keys don't flatten presets).
5. **Controls**: tray "Senses" submenu (adaptive / desktop awareness /
   avoid windows — live + persisted); Studio Simple/Expert mode
   (persisted `studio.expert_mode`, Simple hides Advanced & Manage);
   Motion Composer section in the Basic tab; `vital_pulse` preset (26th).
6. **Config**: version stamps `1.3.0` on load; new `spatial` + `studio`
   sections materialize via deep-merge (V1.2 files need no migration);
   `poll_interval` clamped, flags coerced.

## Windows 10/11 acceptance matrix

| # | Check | Method | Status |
|---|-------|--------|--------|
| 1 | Full regression suite | `unittest discover` | **PASS** 199 (1 skip: symlink needs privilege) |
| 2 | Sim/render perf budget | `tools/bench.py` | **PASS** (numbers above) |
| 3 | Long-run stability/leaks | `tools/soak.py` | **PASS** 3 sim-min, flat mem |
| 4 | Spatial observation correctness | live probe on dev machine | **PASS** — 15 windows, 4 work-areas, taskbar + focus rects |
| 5 | V1.2 config compatibility | migration tests | **PASS** — defaults materialize, version stamps |
| 6 | Exactly one creature | architectural (single Sim) | **PASS** — unchanged |
| 7 | Click-through overlays | design review + overlay tests | **PASS** — WS_EX_TRANSPARENT unchanged |
| 8 | Fullscreen/lock suppression | Awareness poll (existing) | **PASS** — unchanged path, spatial observer pauses with it |
| 9 | Monitor hotplug | region rebuild path + observer rect refresh | **PARTIAL** — code path wired, physical hotplug untested |
| 10 | Tray menu interaction | menu_spec unit coverage | **PARTIAL** — handlers tested headless; visual menu check is manual |
| 11 | Studio windowed UX | headless state tests | **PARTIAL** — Simple/Expert flag + transaction tests pass; Tk layout is manual |
| 12 | Windows 10 compatibility | API floor check | **LIKELY** — all APIs used (EnumWindows, GetMonitorInfo rcWork, SHAppBarMessage, DWMWA_CLOAKED, QUNS) exist on Win10 1607+; dwmapi cloaking guarded if unavailable |

## Known limitations / runtime uncertainties

- **Observer fidelity**: EnumWindows sees top-level visible windows only.
  Cloaked UWP/virtual-desktop windows are filtered via DWMWA_CLOAKED
  (guarded — absent dwmapi on very old builds degrades to including
  them, which is conservative: the creature just avoids invisible rects).
- **Z-order approximation**: window rects are kept in enum order
  (roughly topmost-first) but no per-pixel occlusion composite is built —
  `covered()` is any-rect containment. Windows under other windows still
  count as coverage; acceptable for avoidance behavior.
- **Taskbar**: only the *primary* taskbar rect is read
  (SHAppBarMessage); secondary-monitor taskbars are covered indirectly
  via per-monitor `rcWork` instead.
- **Soak scope**: headless sim+engine only; the real overlay/GDI loop is
  not soaked (requires a display).
- **Manual checks pending**: physical monitor hotplug, tray submenu
  visuals, Studio Simple/Expert visual pass, and a real-machine
  multi-hour run are recommended before shipping; none are blockers for
  the automated evidence above.
- **Benchmark machine variance**: absolute ms numbers vary per box;
  CI's `tools/bench.py 20` smoke run is the regression gate.

## Reversibility

Every milestone is one coherent commit on `release/v1.2`; reverting any
commit removes that milestone and its tests without breaking earlier
ones (M6+ depend only on Sim-level seams that default to V1.2 behavior
when the model is disabled or absent).
