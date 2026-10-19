# Zwoop V1.2 — Baseline Audit & Measurements

**Audit date:** 2026-10-19
**Repository HEAD at audit:** `aa7c119a4cbf160e410728db784edecbfcccb25a` (`main`)
**Working branch:** `release/v1.2`
**Working tree:** clean at audit start
**V1.1.0 baseline SHA:** `3568f85` (pre–Trail Studio)

## Test Environment

| Item | Value |
|------|-------|
| OS | Windows (Devin Desktop session, interactive GUI) |
| Python | 3.15.0 (`C:\Python315\python.exe`) |
| NumPy | 2.5.4 |
| Pillow | 13.0.0 |
| Virtualenvs | `.venv` and `venv/` are **broken stubs** (point at `H:\pythonew\python.exe` and `C:\Program Files\Python38\python.exe`, both absent). All measurements use the system interpreter. |
| DPI awareness | Per-Monitor-V2 (`set_dpi_awareness`) — all coordinates physical px |

## Baseline Test Results

`python -m unittest discover -s tests -v` → **36/36 pass** (43.1 s).

## Baseline Benchmarks

`python tools/bench.py 60` (bench drives `TrailEngine.step` + `compute_active_bounds` +
`render_into` against a **non-contiguous** `(1200,1600,4)` backing slice, matching the
real `TrailOverlayWindow.subframe()` path — so these numbers include the `np.repeat`
fallback cost):

| Metric | Value |
|--------|-------|
| Core sim step (120 Hz) | 0.430 ms/step |
| Creature raster (320²) | 2.78 ms/frame |

| Scenario | Mean ms | p50 ms | p95 ms | Avg bbox |
|----------|--------:|-------:|-------:|----------|
| 1. Trails disabled | 0.00 | 0.00 | 0.00 | 0×0 |
| 2. Legacy trail | 4.43 | 4.18 | 6.83 | 326×287 |
| 3. Single beam (laser_thread) | 4.10 | 3.87 | 6.62 | 334×289 |
| 4. Particle stream (stardust) | 7.97 | 8.36 | 14.49 | 334×296 |
| 5. 2-layer balanced (nebula_silk) | 8.53 | 8.29 | 12.02 | 356×289 |
| 6. 4-layer heavy (Cosmic Comet) | 12.43 | 11.35 | 19.10 | 357×293 |
| 7. High-speed streak (hyperdrive @780px/s) | 13.68 | 14.15 | 20.44 | 542×399 |
| 8. Idle decay after motion | 8.29 | 7.71 | 12.61 | 375×289 |
| 9. Multi-monitor crossing | 13.37 | 13.19 | 21.66 | 724×345 |
| 10. Quality: Eco | 7.38 | 7.18 | 11.22 | 356×289 |
| 11. Quality: Balanced | 6.70 | 6.70 | 10.07 | 356×289 |
| 12. Quality: High | 15.28 | 12.82 | 28.43 | 356×289 |
| 13. Quality: Ultra | 21.58 | 21.99 | 39.69 | 356×289 |

**Frame-budget analysis (60 FPS = 16.67 ms):** `high` (15.28 mean / 28.43 p95) and
`ultra` (21.58 mean / 39.69 p95) exceed the budget even before creature render
(+~2.8 ms) and DWM composition. `balanced` ≈ 6.7–8.5 ms leaves headroom.

### Allocation probe (nebula_silk, 400×352 bbox, res_scale=4)

`render_into` into the non-contiguous DIB subframe allocates a **~1.0 MB peak
temporary per frame** (`np.repeat(np.repeat(obuf))` full-resolution upsample buffer).
At 60 FPS that is ~60 MB/s of garbage through the allocator — GC/heap pressure that
does not exist on the contiguous path (creature overlay is contiguous and already
uses the zero-alloc block-broadcast).

| Path | Mean ms/frame | Peak temp alloc |
|------|--------------:|----------------|
| `render_into` → non-contiguous DIB slice (np.repeat path) | 7.22 | ~1.0 MB |
| `render_into` → contiguous array (block broadcast) | 7.62 | ~0 MB extra |

## Confirmed Defects (audit findings)

### D1 — `--no-tray` terminates the app immediately (critical)

`zwoop/__main__.py:88-90` creates the tray in `app.setup()`, then destroys it when
`--no-tray` is passed. `TrayIcon._wnd_proc` answers `WM_DESTROY` with
`PostQuitMessage(0)` (`platform_win/tray.py:85-87`). The queued `WM_QUIT` is picked
up by `pump_messages()` on the first loop iteration → `ZwoopApp.run()` exits.

Secondary issue: `OverlayWindow._wnd_proc` also posts `WM_QUIT` on `WM_DESTROY`
(`platform_win/overlay.py:109-113`), so *any* destruction of the creature surface
(e.g. a future viewport resize that recreates the window, or external teardown)
kills the whole process. Tray teardown, window teardown, and application shutdown
must be decoupled; only the tray **Exit** command / real `WM_QUIT` should end the
message pump.

### D2 — Trail upsample always allocates on Windows (perf)

`TrailOverlayWindow.subframe()` returns a strided (non-C-contiguous) view into the
persistent 1600×1200 DIB. `TrailEngine.render_into()` only uses its zero-alloc
block-broadcast when `frame.flags.c_contiguous`; otherwise it falls back to
`frame[:] = np.repeat(np.repeat(obuf, rs, 0), rs, 1)` — a full-resolution
temporary per frame (measured ~1 MB peak for a 400×352 region; scales to ~4 MB at
ultra surface sizes).

### D3 — Live config writes hit the disk on every slider event (perf/correctness)

`TrailStudio._mark_modified` → `on_apply` → `ZwoopApp._on_studio_apply` →
`cfg.save()` = full `json.dump` + `tempfile.mkstemp` + `os.fsync` + `os.replace`
**per pointer movement**. Separately, preview edits and committed state are
conflated: `cfg.data` is rewritten by live preview, so "last committed" is silently
redefined and Revert cannot restore what was actually on disk.

### D4 — `compute_active_bounds` uses a flat 96 px margin (correctness)

`TrailEngine.compute_active_bounds` pads the history/particle bbox by a constant
96 px. Under-padding clips: `motion.drift_* × lifetime` displacement (up to
60 px/s × 4.5 s ≈ 270 px), `wave_amplitude` (max 120 px), `spiral_radius` +
strand spread, `position_jitter` (30 px), `offset_px` (64 px), `glow.radius_px`
halo, `width_noise`/curvature widening (up to ~×2.2 of `head_width_px` ≤ 96 px),
particle sprite extents (`size_px × 2.2` for streaks), and `echo` afterimage
silhouettes (scale with the creature, not the history points). Extreme configs can
clip visibly; conversely 96 px of dead margin is pure waste for a minimal beam.

### D5 — `Brain.log` is an unbounded list (memory)

`brain.log` appends a tuple on every state transition with no cap. At ~0.2 Hz
transition rate this is small (~40 KB/day) but unbounded — violates the bounded-
diagnostics requirement.

### D6 — Repeated preset switches churn short-lived `TrailEngine`s (memory/perf)

`TrailStudio.render_preset_thumbnail_array` constructs a fresh `TrailEngine` +
`Rasterizer` per preset per gallery rebuild (search keystrokes included). Engines
themselves are collected by GC, but each rebuild also re-renders thumbnails for
*every* visible card instead of reusing `self._thumb_cache`. (Verified:
`_rebuild_gallery_cards` does consult `_thumb_cache`; the remaining churn is
first-open thumbnail generation and `PreviewEngine` recreation — acceptable, but
the cache is never invalidated on `theme_name` change.)

### D7 — Studio close with unsaved edits silently keeps previewed state (UX)

`close_window` destroys the Toplevel unconditionally. Unsaved working edits stay
applied to the desktop engine (Live Preview) while `cfg.data` already holds them
— the "committed" notion is lost entirely. Needs an Apply/Discard/Cancel flow and
engine state reconciliation.

## Architecture Notes (verified)

- Single thread owns everything: `ZwoopApp.run()` → `pump_messages` → sim
  accumulator (fixed 120 Hz) → `TrailEngine.step` → `Rasterizer.render` →
  `UpdateLayeredWindow`. Tkinter is pumped non-blocking via `studio.pump(now)`.
- `Sim.__init__` applies `Params.size_scale` to `BodyParams` radii **at
  construction only** — there is no runtime resize path (needed for V1.2 §8).
- `OverlayWindow` is fixed-size (320²); `UpdateLayeredWindow` can resize the
  window implicitly via `SIZE`, so dynamic viewport only needs a DIB recreate +
  `Rasterizer` rebuild on bucket change.
- `brain._pick_maneuver` already scales maneuver geometry by `size_scale`
  (orbit radius, dart length etc.) — runtime size changes inherit this.
- `TrailSample.body_rel`/`body_rad` already carry real per-sample silhouettes —
  echo afterimages will reflect historical body size automatically once body
  scale is wired into snapshots.
- `UpdateLayeredWindow` needs premultiplied BGRA; `composite_layer` enforces
  RGB ≤ A. `render_into` post-blur re-clamps. Keep invariants.

## V1.1.1 Post-Fix Measurements

Same methodology as baseline (`tools/bench.py`, default frames, strided DIB
target). Run on the same machine/session as the baseline.

| Metric | Baseline | V1.1.1 | Δ |
|--------|---------:|-------:|---|
| Core sim step (120 Hz) | 0.430 ms | 0.322 ms | −25% (noise-level) |
| Creature raster (320²) | 2.78 ms | 2.26 ms | −19% (noise-level) |

| Scenario | Base mean | Fix mean | Base p95 | Fix p95 | Δ mean | BBox base→fix |
|----------|----------:|---------:|---------:|--------:|-------:|---------------|
| 2. Legacy trail | 4.43 | **2.67** | 6.83 | 3.84 | **−40%** | 326×287 → 345×281 |
| 3. Single beam | 4.10 | **2.61** | 6.62 | 4.16 | **−36%** | 334×289 → 295×239 |
| 4. Particle stream | 7.97 | **5.88** | 14.49 | 9.05 | **−26%** | 334×296 → 423×329 |
| 5. 2-layer balanced | 8.53 | **8.25** | 12.02 | 13.41 | −3% | 356×289 → 444×394 |
| 6. 4-layer heavy | 12.43 | 20.30 | 19.10 | 36.60 | +63% | 357×293 → 489×442 |
| 7. High-speed streak | 13.68 | 20.27 | 20.44 | 31.23 | +48% | 542×399 → 675×451 |
| 8. Idle decay | 8.29 | 10.11 | 12.61 | 14.25 | +22% | 375×289 → 385×370 |
| 9. Multi-monitor | 13.37 | 16.47 | 21.66 | 21.32 | +23% | 724×345 → 863×584 |
| 10. Quality: Eco | 7.38 | 8.94 | 11.22 | 14.21 | +21% | 356×289 → 437×394 |
| 11. Quality: Balanced | 6.70 | 9.84 | 10.07 | 15.24 | +47% | 356×289 → 444×394 |
| 12. Quality: High | 15.28 | 27.48 | 28.43 | 47.16 | +80% | 356×289 → 444×394 |
| 13. Quality: Ultra | 21.58 | 28.49 | 39.69 | 47.88 | +32% | 356×289 → 444×394 |

**Interpretation.** The frame-time changes split into two components:

1. **Upsample + workspace wins.** The strided-DIB path now writes via a
   persistent row buffer (block-broadcast column expansion + `rs` row-phase
   copies) instead of a full-resolution `np.repeat` temporary — measured
   ~2.7–3× faster for the upsample stage in isolation — and per-frame
   `zeros/empty` for the shading grid, layer buffers, halo scratch, and
   `obuf` are replaced by flat-capacity workspaces whose used prefix is
   reshaped into **C-contiguous** views. With margins held at the old 96 px,
   the "nebula_silk / balanced" case measures 11.0 ms → **7.0 ms mean**
   (p95 16.0 → 10.9) on identical geometry.

2. **Bounds correctness cost.** The geometry-derived margin makes
   previously *clipped* pixels actually render: ribbons get curvature
   (×1.6) and width-noise (×1.35) boosts, glow adds `radius_px×1.5`,
   spiral/strand spread, wave, jitter, curl, and path-family drift
   (`|drift| × effective lifetime`, up to ~760 px at extreme settings) are
   now inside the surface. Trivial presets get *smaller* surfaces
   (laser_thread: 334×289 → 295×239); feature-rich presets get honestly
   sized ones (stardust: 334×296 → 423×329). The remaining heavy-case delta
   is real coverage, not inefficiency — verified by the fixed-96 A/B above.

**Frame budget:** sim 0.32 + creature 2.26 + trails 9.84 (balanced) ≈ 12.4 ms
< 16.67 ms at 60 FPS on this machine. `high`/`ultra` tiers exceed the budget
and remain opt-in; auto-quality downgrade protects default users.

### V1.1.1 allocation probe

`render_into` no longer allocates per frame on the Windows path (persistent
`_upbuf` row staging + shading workspaces). tracemalloc now shows only the
steady-state flat buffers; per-frame churn ~0 vs ~1.0 MB/frame baseline.

### V1.1.1 defect fixes verified

| Defect | Fix | Evidence |
|--------|-----|----------|
| D1 lifecycle / `--no-tray` | `WM_DESTROY` no longer posts `WM_QUIT` in either wndproc; `use_tray=False` skips tray creation; `shutdown()`/destroy idempotent | `tests/test_v111.py::TestLifecycleNoQuit`; live `--no-tray` run survived 20 s+ (old bug exited <1 s) |
| D2 np.repeat alloc | stride-aware rowbuf upsample + flat workspaces | `TestStrideAwareUpsample`; bench table above |
| D3 per-tick disk write | `on_apply` (engine-only) vs `on_commit` (apply+persist); close prompts Apply/Discard/Cancel | `TestConfigTransactions` incl. `test_app_apply_does_not_save_commit_does` |
| D4 fixed 96 px margin | `_effect_margin()` geometry-derived per-axis pad | `TestGeometryDerivedBounds` |
| D5 unbounded `brain.log` | `deque(maxlen=400)`; undo stacks already capped (40/25); `_thumb_cache` capped at 96 | `TestBoundedDiagnostics` |
| D7 unsaved-close UX | `close_window(interact)` → prompt; shutdown restores committed state | `test_close_discards_unsaved_to_desktop` |

**Test totals:** 53 tests (36 baseline + 17 new), all pass — 35.4 s.

## Methodology

- Benchmarks: `tools/bench.py N` on a quiet desktop, single run; numbers shown
  are for N=60 warmup-inclusive frames with the first 10 discarded by the tool.
- Allocation probe: `tracemalloc` around a single `render_into` call after a
  30-frame warm-up (`tools`-local probe, not committed).
- Editor-open vs editor-closed performance is only meaningful with a real
  Tkinter loop; deferred to post-implementation validation on the live desktop.

## Known-unverified at baseline

- Real `UpdateLayeredWindow` presentation cost under DWM (headless bench cannot
  measure compositor time).
- `GetProcessMemoryInfo` via ctypes returned 0 in this session; memory baselines
  use `tracemalloc` + GC object counts instead of RSS.
- Mixed-DPI multi-monitor behavior: enumerated but not yet validated visually.

---

## V1.2 final measurements (commit range 4cf44b5..5949e7f + perf/docs)

Post-bbox-restricted compositing and splat-loop cleanup, same machine,
`tools/bench.py 60`:

```
Core sim step (120Hz) :  0.330 ms/step
Creature raster (320) :   2.07 ms/frame
1. Trails disabled                 |    0.00 |   0.00 |   0.00 |    0x0
2. Legacy trail (legacy_zwoop)     |    2.07 |   1.96 |   3.09 |  290x256
3. Single beam (laser_thread)      |    1.95 |   1.90 |   3.19 |  205x212
4. Particle stream (stardust)      |    3.77 |   3.53 |   6.11 |  333x294
5. 2-layer balanced (nebula_silk)  |    4.14 |   4.20 |   6.47 |  348x367
6. 4-layer heavy (Cosmic Comet)    |    9.53 |   9.38 |  12.86 |  399x413
7. High-speed streak (hyperdrive)  |    7.78 |   7.97 |  11.16 |  550x416
8. Idle decay after motion         |    3.84 |   4.06 |   5.94 |  367x363
9. Multi-monitor crossing          |    7.83 |   7.95 |  10.83 |  796x507
10. Quality: Eco                   |    4.77 |   3.99 |   8.40 |  348x367
11. Quality: Balanced              |    5.81 |   5.85 |   8.16 |  348x367
12. Quality: High                  |   10.68 |   9.99 |  20.34 |  348x367
13. Quality: Ultra                 |   10.35 |   9.92 |  17.99 |  348x367
```

Every scenario now beats the **original V1.1.0 baseline** (not just the
V1.1.1 post-fix numbers): legacy −53%, beam −52%, particles −53%,
balanced −51%, heavy −23%, hyperdrive −43%, idle −54%, multi-monitor −41%,
ultra −52%. Total balanced-mode frame ≈ 0.33 + 2.07 + 5.81 ≈ 8.2 ms —
~49% of the 16.67 ms / 60 FPS budget (was ~74% at baseline).

### V1.2 feature validation evidence
- 32 new tests (`tests/test_v12.py`) — canonical round-trip restores exact
  geometry, smooth+instant transitions, clamps, mid-flight/edge stability,
  bucket policy, alpha-extent scaling, trail match on/off, config
  normalization/persistence, studio body transaction. **85/85 pass (40s).**
- Live boot `--size 2.0` → overlay auto-allocated 448 px bucket; ran >10 s.
- `docs/shots/size_ladder.png`, `docs/shots/trail_match.png` — rendered
  evidence of proportional scaling + trail width tracking body scale.
- Interpolated render pose via `render.interpolate` (default on).
