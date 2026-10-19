# Changelog

All notable changes to **Zwoop — The Living Desktop Creature** are documented in this file.

## [1.3.0] — Living Context (Behavioral Intelligence V2 + Spatial Awareness)

*Zwoop feels more alive because its behavior has context, not merely
because it has more animations.*

### Added
- **Continuous behavioral context** (`sim/context.py`): arousal, comfort,
  engagement, energy, and stimulus habituation with bounded event memory.
  The context *modulates* the existing state machine — curiosity pull,
  startle/evade sensitivity, energy-gated performances, rest — and is
  fully neutral when `behavior.adaptive` is off (pure V1.2 decisions).
- **Desktop spatial awareness** (`platform_win/spatial.py` +
  `sim/spatial.py`): read-only window-geometry observation at ~2 Hz
  (window rects, per-monitor work areas, taskbar, focused window).
  Bounded to the topmost 24 windows; cloaked/minimized/own windows
  filtered. **Privacy:** geometry only — no titles, text, pixels, input
  hooks, or elevation.
- **Spatial intent**: waypoints prefer uncovered desktop, shy Zwoop
  peeks from behind window edges, evades flee to open space, and rest
  perches above a window's or the taskbar's top edge. Disabled or stale
  observation == V1.2 steering.
- **Context-linked trails** (`trails/reactive.py`): four new response
  links — `arousal_to_glow`, `energy_to_dim`, `engagement_to_swell`,
  `habituation_to_fade` — folded into the bounded modulation targets.
- **Controls**: tray "Senses" submenu (adaptive behavior / desktop
  awareness / avoid windows — live + persisted); Trail Studio
  Simple/Expert modes (`studio.expert_mode`, persisted); "Motion
  Composer" sliders on the Studio Basic tab; new bundled preset
  **Vital Pulse** (26 presets) tuned for the context links.

### Fixed
- Preset store: path-traversal and payload-abuse hardening (strict IDs,
  realpath containment, bounded JSON, symlink skips).
- Appearance transaction: Apply/Revert now correct when the preview
  theme differs from the saved one; body appearance participates in the
  same unified undo/redo history as trail edits.
- Telemetry: dashboard FPS is real frame-rate, not `1000/busy_ms`.
- Viewport: asymmetric grow/shrink cooldowns; GDI alloc failures keep
  the old surface instead of wedging the overlay.
- `behavior_modifiers` user overrides now actually merge over preset
  behavior (was dead code) without flattening preset custom values.
- Polish pass: personality switches keep `sim.p`/`brain.p` as the same
  Params object (size/avoid/adaptive writes no longer orphan), preserve
  non-preset behavior keys (`adaptive`, tunables), and sync the context
  gate — previously a switch silently re-enabled adaptive behavior.
- Config load coerces non-dict top-level sections back to defaults
  instead of crashing on corrupt/hand-edited files; spatial work areas
  refresh on tray monitor switches; Studio undo now covers Basic-tab
  sliders/toggles, layer enable, and gradient-stop drags (one gesture =
  one undo step), and Expert-tab scale sweeps no longer flood the
  40-entry undo stack; `--version` reports 1.3.0.

### Compatibility
- V1.2 `config.json` files load unchanged — new `spatial`/`studio`
  sections materialize via deep-merge; version stamps `1.3.0`.
- All personality presets honored; exactly one creature; click-through
  overlays unchanged; Windows 10/11 (Win10 1607+ API floor).

### Validation
- 199 automated tests pass (1 skipped — symlink privilege); see
  `docs/V1_3_RELEASE.md` for the full evidence matrix, benchmark
  numbers, and soak results.

## [1.2.0] — Live Body Size + Render Velocity

### Added
- **Live body-size control (50–200% normal, 35–300% expert):**
  `SoftBody.set_scale()` re-derives geometry from a canonical baseline —
  no cumulative drift, exact round-trip restoration — with a ~280 ms
  smoothstep transition; physics stays stable mid-flight and at edges.
- **Dynamic creature viewport:** bucketed DIB/rasterizer rebuilds
  (192–880 px) driven by worst-case body extent; asymmetric hysteresis +
  cooldown prevent churn. No clipping at 200%.
- **Trail-body matching** (`creature.match_trails`): stroke widths,
  offsets, particle sizes and echo silhouettes follow live body scale.
- **UI:** Trail Studio *Appearance* tab (size slider + %, presets,
  match-trails, theme, opacity), tray *Zwoop Size* submenu, `--size` flag,
  live desktop-stats dashboard, adaptive preview scheduling.
- **Persistence:** `creature.size` + `creature.match_trails` migrate
  safely; invalid values clamp on load.

### Changed / Performance
- Glow and layer compositing now run on each layer's active pixel bbox —
  trail render cost drops ~40–55% across the bench matrix (hyperdrive
  13.7→7.8 ms, balanced-2L 8.5→4.1 ms, ultra-quality 21.6→10.4 ms).
- Render pose interpolates between fixed sim steps (`render.interpolate`).

## [1.1.1] — Stability & Persistence
- Fixed `--no-tray` instant-exit (WM_QUIT posted on tray/overlay destroy).
- Idempotent tray/overlay teardown; removed WM_QUIT from WM_DESTROY paths.
- Eliminated ~1 MB/frame `np.repeat` allocation on strided DIB upsamples;
  persistent flat workspaces in trail render + geometry paths.
- Config transactions: slider edits preview without disk writes; Apply
  persists once; Revert/close-with-unsaved restore committed state; tray
  changes reconcile Studio.
- Bounded `Brain.log` (deque, 512) diagnostic history.
- Geometry-derived trail bounds replace fixed 96 px pad (covers drift,
  waves, spirals, glow, offsets, branches, particles, echoes).
- 17 regression tests (`tests/test_v111.py`).

## [1.1.0] — Trail Studio V1.0 (The Living Motion Effects Engine)

### Added
- **World-Space Trail Engine (`zwoop/trails/`):**
  - `TrailHistory` with virtual-desktop world coordinates, FPS-independent time/distance sampling, high-speed Hermite subdivision, and automatic teleport/stall/monitor-change discontinuity detection.
  - **10 Geometry Families (`zwoop/trails/geometry.py`):** `ribbon`, `beam`, `particles`, `smoke`, `sparks`, `segmented`, `spiral`, `echo` (deformation-preserving afterimage silhouettes), `branching` (procedural electric/fractal forks), and `legacy`.
  - **Multi-Layer Compositor:** Up to 4 independent layers per preset with per-layer priority, enable/disable, solo isolation, and explicit premultiplied-alpha blending (`alpha`, `add`, `screen`, `contrast`).
  - **Seeded Vectorized Particle Simulator (`zwoop/trails/particles.py`):** 7 particle shapes (`circle`, `star`, `diamond`, `streak`, `ring`, `puff`, `shard`), air drag, gravity/buoyancy, coherent curl turbulence, boundary bounce/fade, and shared global particle caps.
  - **Behavior & Motion Reactivity (`zwoop/trails/reactive.py`):** Maps speed, acceleration, turning curvature, behavioral state (`WANDER`, `CURIOUS`, `PERFORM`, `RECOVER`, `REST`, `STARTLE`, `EVADE`), and named maneuvers (`dive`, `dart`, `swoop`, `arc`, `figure8`, `corkscrew`) to smooth, attack/release-damped trail modulations and particle bursts.
  - **25 Bundled Presets (`zwoop/trails/presets.py`):** 24 distinct creative presets across 6 collections (*Cosmic*, *Elemental*, *Ethereal*, *Energetic*, *Playful*, *Experimental*) plus *Legacy Zwoop*, managed by `PresetStore` with atomic custom preset save/load, duplicate, rename, delete, favorites, and safe JSON import/export.
  - **Schema & Validation (`zwoop/trails/schema.py`):** Over 80 validated parameters across 9 groups with family applicability metadata and deterministic legacy configuration migration (`migrate_legacy_config`).
  - **Controlled Randomizer (`zwoop/trails/randomizer.py`):** 5 modes (`variation`, `remix`, `wild`, `palette_only`, `motion_only`), 8 lock categories, seeded determinism, undo history, and shareable recipe strings (`ZTS1:...`).
- **Dynamic Bounded Trail Overlay (`TrailOverlayWindow` in `zwoop/platform_win/overlay.py`):**
  - Dedicated click-through `WS_EX_LAYERED` surface positioned immediately behind Zwoop's creature window, updating only the quantized active bounding box of live trail effects and auto-hiding when empty or disabled.
- **Trail Studio UI (`zwoop/ui/trail_studio.py`):**
  - Full CosmoTech dark editor with Preset Gallery (cached real-engine thumbnails), Basic Mode, Advanced Mode (4-layer bar, interactive Multi-Stop Gradient Editor, 9 grouped parameter sub-tabs), Persistent Live Preview Dock across 8 demo flight paths, Management & Randomizer tab, and session Undo/Redo/Apply/Revert.
- **System Tray & CLI Integration:**
  - Added `Open Trail Studio...` and compact `Trails` submenu (Enable/Disable, Presets, Intensity, Quality, Clear) to the tray menu; double-clicking the tray icon opens Trail Studio.
  - Added `--studio` (`-s`) and `--preset` (`--trail-preset`) CLI flags.
- **Validation & Documentation:**
  - Added `tests/test_trail_studio.py` (15 comprehensive test suites; 36 total tests passing).
  - Added `docs/TRAIL_STUDIO_ARCHITECTURE.md`, `docs/TRAIL_STUDIO_USER_GUIDE.md`, `docs/TRAIL_STUDIO_PRESETS.md`, `docs/TRAIL_STUDIO_PERFORMANCE.md`, and `docs/shots/trail_showcase_25.png`.

## [1.0.0] — Resurrection of Kovy into Zwoop
- Replaced broken legacy pywin32/OpenGL stack with pure `ctypes` Win32 layered overlay, fixed-step `120 Hz` soft-body physics in real-time units, utility-driven behavioral brain, and quarter-res metaball rasterizer.
- Fixed tray menu callback wiring and calibrated default creature size to `31 px` base radius (`320×320` overlay).
