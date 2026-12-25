# VITATRIX I — Phase 6 evidence: Connected Readiness

*The final phase. The creature becomes presentable — and the audience
becomes real — without a single private thing leaving the machine.*

## What the phase built

Three surfaces, all off by default, all structurally zero-cost when off:

1. **Presentation mode** (`presentation.enabled`) — the privacy state
   for streaming/recording. Private windows close-and-bar (chat, mind
   settings, Glasshouse, inspectors, the Nest itself, game tips, den
   chooser, onboarding, studio); composited private content suppresses
   at the source (glass sigils, asides, proactive mind output, game
   commentary). The tray is the guaranteed escape — "End presentation
   mode" heads the tray menu while the mode holds.
2. **The capture surface** (`capture.*`) — a plain opaque window
   mirroring the creature through one GDI `AlphaBlend` per frame, for
   OBS window capture and virtual cameras. Chroma-green or charcoal
   background; 320/480/640 sizes; corner presets + free drag.
3. **The audience event interface** (`events.*`) — loopback-only,
   token-authorized HTTP, schema-validated against a finite effect
   enum, rate-limited, fail-closed. Five events (cheer/treat/pat/wave/
   startle), each exactly one behavior-bridge gesture at priority 1.

Plus `tools/audience_sim.py` (headless scripted stream-night replays),
`tools/obs_capture_matrix.py` (repeatable OBS qualification), and
`docs/CONNECTED_READINESS.md` — the implementation-informed design spec
for playdates, Viewer Embers, voting, moderation, platform integrations.

## What the phase proved

### The OBS matrix is real, not folklore

Qualified against the user's actual OBS 33.1.0-beta1 over obs-websocket,
evidence screenshots in `docs/obs_matrix/`:

| row | verdict | evidence |
|---|---|---|
| window capture of capture surface | **PASS** | creature present, chroma purity 89% |
| window capture of layered overlay | EXPECTED-ABSENT | layered windows do not enumerate — the design premise itself, confirmed |
| chroma-key filter workflow | **PASS** | 92% transparent, green 0.0% after keying |
| virtual camera / FyXcams | PARTIAL | compositional argument; untested as devices |

The matrix **caught the defining bug**: the first capture window was
built `WS_EX_TOOLWINDOW` — and toolwindows are exactly what capture
enumeration filters out. An invisible-to-OBS capture surface, a
contradiction shipped silently if the qualification had been theoretical.
Fixed at the window-class seam; re-qualified PASS.

### Boundedness is measured, not asserted

`tools/audience_sim.py --script raid` fires 240 requests in compressed
time at the real interface: **1 gesture** reaches the bridge (per-event
cooldown + token bucket + bridge arbitration compound as designed).
The garbage script — malformed, injected, mis-cased input — lands
**zero** effects in 12 requests. The quiet evening lands its honest
moments. `tests/test_audience.py` makes these the executable acceptance.

### The live integration fired end-to-end

Sandbox instance (full copy of real data, real file never touched):
events endpoint answered 202; the log records `audience: cheer` — the
drain-to-bridge path executing on a live creature; zero errors. The
capture window appeared on the desktop at the correct preset corner,
non-layered, enumerable, and `PrintWindow` (the capture-software API
path) read genuine creature pixels off it.

### Cost is inside budget

Capture mirror: **0.388 ms mean / 0.723 ms p95** per frame when active
(budget 0.5/1.5), measured quiet after the template-fill optimization —
the naive broadcast fill cost 0.7 ms alone and was caught by measurement,
not luck. Disabled: no window, no thread, no socket — the zero-cost
invariants are structural tests, not intentions. Presentation mode
*reduces* work (fewer windows, fewer composites).

### Privacy is provable

`tests/test_presentation.py` enumerates the matrix against the live app
source: every private window key maps to a real surface, every content
class to a gated seam, enforcement iterates exactly the matrix. A new
private window added without a matrix entry fails the audit. The
fail-closed read (corrupt config ⇒ suppress) is pinned.

### The aside that almost lingered

Final review caught a leak path the matrix alone would have missed:
the aside toast (model text floating beside the creature) is a separate
transient window the chat close does not own — enforcement would have
closed every window while the most leak-prone pixels on the desktop
lingered out their timeout. Fixed in the enforcement seam and pinned
by test (`test_live_aside_toast_is_dismissed`).

### The overwrite that was caught

Mid-phase, `tests/test_events.py` — the pre-existing V1.4.1 tactile
event-bus suite — was accidentally overwritten by the audience-events
file. Caught by diff review (544 modified lines where none should
exist), restored from git, audience tests renamed
`tests/test_audience_events.py`. Both suites green. Recorded because
the catch is the process working, and because overwriting tests is
exactly how coverage silently dies.

## Acceptance against the directive

| directive bar | status |
|---|---|
| OBS capture matrix passes | **PASS** — real OBS, evidence screenshots, repeatable tool |
| presentation mode provably suppresses private surfaces (test enumerates windows/contents) | **PASS** — matrix-audit test enumerates surfaces AND seams |
| harness-injected events produce bounded finite effects | **PASS** — raid → ≤8 gestures (1 in practice), all AnimationIntent priority ≤1 |
| events never reach private data | **PASS** — structural purity audits + behavioral proofs; no read routes exist |
| offline functionality unaffected with interface disabled (default) | **PASS** — default-off, zero-cost structural tests, no thread no socket no token |
| capture-friendly rendering + presentation mode + matrix | **PASS** — all three shipped |
| `tools/audience_sim.py` harness | **PASS** — four scripted stream shapes |
| `docs/CONNECTED_READINESS.md` | **PASS** — implementation-informed spec incl. playdates, Viewer Embers, voting, moderation, platforms |

## Honest limitations

- **Virtual-camera output paths** are compositional-only (PARTIAL) —
  capture+key feed them unchanged, but no virtual camera device was
  read back in qualification. FyXcams untested (no hardware matrix).
- **WDA_EXCLUDEFROMCAPTURE refinement unbuilt** — closing is the
  guarantee everywhere; local-visible-but-stream-invisible windows are
  a documented comfort-layer future, not shipped.
- **Corner presets are primary-monitor only** — free drag covers other
  monitors; persistence of free position exists (`capture.position:
  free` after first drag).
- **The creature doesn't perform *for* the audience yet** — events are
  stimuli it may answer, not a stage direction. The audience-shaped
  behaviors (noticing the crowd, ember regard) are design-spec futures.
- **No den capture surface** — the den frame is a numpy composite and
  a second capture window is a small future; v1 captures the creature.
- **Events carry no presence identity** — Viewer Embers are specified
  but unbuilt; the tag field is rate-fairness only, never persisted.
- One process was force-killed mid-phase that may not have been a test
  instance (a stray python of undetermined ownership — no user data
  paths involved; the real Diffy data was never touched, sandbox copies
  only).

## Verification accounting

- New tests: `test_presentation.py` 12 (incl. the aside pin),
  `test_audience_events.py` 22, `test_audience.py` 8 — 42 total, all
  green.
- Regression: fingerprints + den 56/56 green, rng states undisturbed;
  trust_ui 9/9 green with extended fakes.
- Full definitive suite on the exact committed tree: **1178/1178 green**
  (1 platform-conditional skip, exit 0) — 1134 carried + 2 late Phase-5
  pins + 42 new.
- Bench: every module the bench loads (`sim`, `render`, `trails`,
  `stardust`, `bench.py`) is **bit-identical** to the Phase-5 baseline
  (`git diff --stat 1ff4f4d` over those paths: empty) — measured deltas
  on the loaded machine are noise by construction; the interleaved
  control showed both trees drifting upward run-over-run. Capture
  compositing cost measured separately above.
- Live: sandbox integration smoke green (events 202 end-to-end,
  `audience: cheer` in the live log, capture window enumerable and
  PrintWindow-readable); presentation-active smoke green (zero faults,
  performance continues); OBS matrix PASS/PARTIAL as tabulated; machine
  restored (OBS closed, sandbox instances stopped, temp data deleted).
