# Zwoop V1.2 — Release Notes

**ZWOOP — ONE CREATURE. INFINITE MOTION. NOW AT ANY SIZE.**

V1.2 turns Zwoop's body size into a first-class live control and makes the
render pipeline measurably faster — every bundled preset now renders well
inside a 60 fps frame budget.

## What shipped

### Live body size (50% – 200%)
- `SoftBody.set_scale()` rebuilds geometry from the **canonical unscaled
  baseline** — ring/core/outer radii and every spring rest length derive
  from baseline × scale. Positions and velocities rescale about the center
  of mass by the *ratio* of new-to-applied scale, so resizing repeatedly
  never compounds and a round trip to 100% restores exact geometry.
- Smooth ~280 ms smoothstep transition; instant mode for startup/tests.
- Physics stays stable mid-flight and at screen edges (regression-tested).
- `Params.size_scale` updates live — maneuver geometry (orbit radii, dart
  distances) follows the body automatically.
- Speed/stiffness/mass stay absolute: the creature keeps its personality
  and responsiveness at any size.

### Dynamic creature viewport
- The creature overlay sizes itself to what the body actually needs:
  worst-case extent `(ring·max_stretch + outer·1.4)·2 + 40px`.
- Bucketed surfaces (192→880 px, all divisible by the 4× res-scale) with
  asymmetric hysteresis — grows eagerly, shrinks only with ≥38% slack —
  plus a 300 ms cooldown. DIB + rasterizer buffers rebuild only on bucket
  transitions, never per-frame.

### Trails match the body (`creature.match_trails`, default on)
- Stroke widths, lateral `offset_px`, and particle sizes multiply by live
  `body_scale`; echo afterimages crop to the stored (already scaled)
  body silhouette — no double-scaling.
- Trail bound margins grow with body scale so wide bodies don't clip.

### Rendering velocity (vs V1.1.0 baseline)
| Scenario | V1.1.0 | V1.2 | Δ |
|---|---|---|---|
| Legacy trail | 4.43 ms | 2.07 ms | −53% |
| Single beam | 4.10 ms | 1.95 ms | −52% |
| Particle stream | 7.97 ms | 3.77 ms | −53% |
| Balanced 2-layer | 8.53 ms | 4.14 ms | −51% |
| Heavy 4-layer | 12.43 ms | 9.53 ms | −23% |
| Hyperdrive | 13.68 ms | 7.78 ms | −43% |
| Idle decay | 8.29 ms | 3.84 ms | −54% |
| Multi-monitor | 13.37 ms | 7.83 ms | −41% |
| Ultra quality | 21.58 ms | 10.35 ms | −52% |

Done by bounding glow blur and layer compositing to each layer's active
pixel region, fusing per-particle clip ops, and lerping the render pose
between fixed sim steps (`render.interpolate`, default on).

### Controls & surfaces
- **Tray → Zwoop Size**: Tiny/Small/Normal/Large/Giant presets + current %
  + jump into Studio.
- **Trail Studio → Appearance tab**: continuous 50–200% slider with live
  %/px readout, preset buttons, match-trails toggle, theme + opacity.
- **--size** CLI flag; `creature.size` persists and is clamped on load.
- **Studio live stats panel** (desktop frame ms/fps, trail render avg+p95,
  quality tier, active samples/particles, body %, viewport px), refreshed
  twice a second; preview rendering now schedules adaptively — heavy
  previews self-throttle instead of stalling the desktop loop.
- Apply/Revert/close-with-unsaved flows now cover appearance state too.

### Engineering
- CI workflow (`.github/workflows/ci.yml`): unittest matrix + bench smoke
  on windows-latest (py3.11–3.13).
- `pyproject.toml` + `requirements.txt` for reproducible installs.
- 32 new V1.2 tests; suite is 85 tests, all passing (~40 s).

## Known limitations
- **Expert range (2.0–3.0×)** is supported but deliberately hidden from
  the UI — the bucket ladder covers up to ~4× effective radius (880 px
  surface); beyond `SIZE_MAX` the size clamps.
- Layered windows can't be captured by ordinary screen-grab APIs
  (BitBlt), so release evidence uses headless renders + live-boot logs
  rather than desktop screenshots.
- Body-size changes while hidden/paused apply when the creature reappears
  (transitions only tick while the sim runs — intentional, saves power).
- Very heavy custom presets (>4 layers, maxed particles) can still exceed
  the auto-quality trail budget; the profiler steps quality down as
  designed.
- Tk studio preview uses a demo creature, not the live body pose —
  preview trails show *your* size via `size_scale`, not the actual
  deformations of the running creature.

## Future opportunities
- Fused/vectorized particle splatting (kernel-atlas scatter) — the last
  big per-particle cost.
- Larger-than-880 px viewport for expert sizes beyond 3×.
- Independent width/height window for extreme ultrawide monitors.
- Packaged single-file build (PyInstaller) — `pyproject.toml` is in place.

## Verification performed
- `python -m unittest discover -s tests -v` — **85/85 pass** (Windows).
- `python tools/bench.py 60` — full 13-scenario matrix (table above).
- `--no-tray` boot verified live (process alive >7 s; exits 0).
- Live boot at `--size 2.0` → auto-selects 448 px viewport.
- `docs/shots/size_ladder.png` + `trail_match.png` — headless evidence.
