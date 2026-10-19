# Zwoop V1.3 — Repository Audit & Implementation Map

**Audit date:** 2026-10-19
**HEAD at audit:** `591388a` (`release/v1.2`) — V1.2.0
**Working tree:** clean
**Authoritative repo:** `gitlab.com/Defients/zwoop` (remote `gitlab/main`); `.github/workflows/ci.yml` is a GitHub Actions workflow kept for the `origin` mirror — GitLab CI must be added for the authoritative remote.

## Baseline (verified live on this machine, Python 3.15.0 + NumPy 2.5.4)

| Metric | Result |
|--------|--------|
| Test suite | **85/85 pass** (42.7 s) |
| Core sim step (120 Hz) | 0.459 ms/step |
| Creature raster (320²) | 2.44 ms/frame |
| Trails, balanced (nebula_silk) | ~4.4 ms mean / 5.8 p95 |
| Total default frame | ≈ 7.3 ms busy of 16.67 ms budget |

## Architecture (verified)

Single thread owns everything: `ZwoopApp.run()` → `pump_messages` →
`studio.pump` → monitor-topology check (1.5 s) → perception → fixed-step sim
(120 Hz accumulator, interpolation for render pose) → `TrailEngine.step` +
`render_into` (bounded DIB sub-slice) → `Rasterizer.render` →
`UpdateLayeredWindow` → pacing via `MsgWaitForMultipleObjectsEx`.

- **State ownership:** `Brain` is the sole owner of intent; `SoftBody` owns
  physics; `TrailEngine` owns trail state; `Config` owns persistence.
  `TrailStudio` holds working/committed editor state.
- **Coordinates:** all virtual-desktop physical px (Per-Monitor-V2).
- **Determinism:** one `np.random.Generator` (seeded) flows through
  Sim → Brain + SoftBody + TrailEngine particle systems.

## Confirmed defects carried into V1.3 (P0)

| ID | Severity | Defect | Evidence |
|----|----------|--------|----------|
| P0-1 | High | **Preset ID → path traversal.** `validate_preset_dict` accepts any non-empty ≤80-char id; `PresetStore.save_custom`/`delete_custom` join `id + ".json"` into `user_dir`. `..`, `/`, `\`, drive letters, NTFS ADS (`:`), Windows reserved names (CON/AUX/COM1…), trailing dots/spaces all reach the filesystem. Hostile `import_file` → `save_custom` writes/deletes arbitrary `*.json` outside the preset dir. | `zwoop/trails/presets.py:852-898`, `schema.py:1157-1162` |
| P0-2 | High | **Theme revert mismatch.** `_on_body_apply` calls `raster.set_theme` only when preview theme ≠ **saved config** theme. Preview ember (cfg=cosmos) → Revert to cosmos skips `set_theme` → renderer stays ember while config says cosmos. `Rasterizer` records no theme name. | `app.py:299-301`, `rasterizer.py:84-90` |
| P0-3 | Medium | **Undo/Redo excludes body state.** `undo_stack` snapshots only `(working_cfg, working_preset)`; size/theme/opacity/match_trails edits are invisible to undo. `undo()`/`redo()` also never push `working_body` to `on_body_apply`. `toggle_solo_layer` skips `_record_undo()`. | `trail_studio.py:325-445, 694-702` |
| P0-4 | Medium | **FPS mislabel.** `_live_stats` reports `fps = 1000 / frame_ms` where `frame_ms` is the EMA of *busy processing* — not measured presentation rate. No pacing/deadline or percentile telemetry exists. | `app.py:277-290, 414-417` |
| P0-5 | Low | **Import robustness.** `import_file` size-checks via `getsize` then re-opens (TOCTOU); no JSON nesting-depth bound; `export_file` `os.makedirs(dirname)` crashes on a bare filename; `reload_user_presets` follows symlinks/reparse points. | `presets.py:772-794, 900-923` |
| P0-6 | Info | Viewport resilience *appears* sound (bucket + asymmetric hysteresis + 0.3 s cooldown); needs regression tests for rapid/hidden resize before declaring done. | `app.py:222-253` |

## Other findings folded into the plan

- `sync_from_app` handles tray→studio reconciliation correctly; keep API.
- `awareness.poll` already gates its own cadence — reuse that pattern for the spatial observer.
- `Region` is the right seam for spatial awareness: waypoint sampling +
  soft-edge steering already exist. Obstacles become an additional pure-geometry
  model consumed by the brain — **no Win32 calls in sim**.
- `ReactiveController` reads only `snap` fields → V2 signals ride on the
  existing snapshot (`snap["behavior"]`) with no renderer↔brain coupling.
- `TrailOverlayWindow.present_rect` re-orders z only on visibility
  transitions; fine.

## V1.3 implementation map

| Milestone | Modules touched | New modules | Risk |
|-----------|-----------------|-------------|------|
| M1 preset security | `schema.py`, `presets.py` | `tests/test_preset_security.py` | Low — validation-only |
| M2 editor transactions | `rasterizer.py`, `app.py`, `trail_studio.py` | — | Medium — UI-adjacent |
| M3 telemetry | `app.py`, `trail_studio.py` | `zwoop/sim/telemetry.py` (pure) | Low |
| M4 viewport | `app.py` + tests | — | Low |
| M5 behavior V2 | `brain.py`, `world.py`, `config.py`, `steering.py` | `zwoop/sim/context.py` (state dims + memory), `tests/test_behavior_v2.py` | High — core loop |
| M6 spatial | `defs.py`, `app.py` | `platform_win/spatial.py`, `sim/spatial.py`, `tests/test_spatial.py` | High — Win32 surface |
| M7 integration | `brain.py`, `steering.py`, `app.py` | — | High |
| M8 trail V2 | `reactive.py`, `schema.py`, `engine.py`, `trail_studio.py` | — | Medium |
| M9 config/UX | `config.py`, `app.py`, `tray.py`, `trail_studio.py` | presets in `presets.py` | Medium |
| M10 validation | docs, `tools/` | `.gitlab-ci.yml`, soak tool | — |

**Rollback strategy:** one commit per milestone on `release/v1.2` → merge to
`release/v1.3` branch at the end. Behavioral V2 and spatial awareness are
individually gated by config (`behavior.adaptive`, `spatial.enabled`) defaulting
to safe values; V1.2 code paths remain reachable when disabled.
