# Curiosity × Stardust

**DCE — Diffy Curiosity Engine** and **STARDUST — Expressive Particle
Engine**. Two complementary extensions that turn Diffy from a largely
cursor-reactive creature into one that notices things on its own, and
whose particles say what it is noticing.

Design objective: *Diffy behaves like a small creature experiencing and
discovering a shared digital environment — not an animated object
orbiting the cursor.* The desired moment is *the user notices Diffy
noticing something.*

## Architecture map

Existing systems extended, not replaced:

| Existing | Role | Extension |
|---|---|---|
| `sim/brain.py` | movement intent owner | `attend(point, salience, mode, kind, cid)` — `glance` saccade, `study` hold (~2.5 s), `investigate` latch that competes in `_score_beats` and spends a `peek` maneuver; `curiosity_done` deque reports `arrived`/`aborted` |
| `sim/regard.py` | gaze owner | `study(point, t, until, salience)` — a timed held-gaze mode alongside `notice`/`track` |
| `difference/` | permission-gated observation | journal store receives gated curiosity entries; `read_foreground_app`/`sanitize_app_id` reused for exclusion gating |
| `impressions.py` (Glass) | session marks | untouched — stardust routes through the same trail overlay surface |
| `trails/` | trail renderer | untouched — STARDUST is a second renderer on the same subframe, isolated on its own error island |
| `config.py` | settings | `curiosity` and `stardust` normalized top-level sections, atomic JSON writes |
| `ui/control_nest.py` | Nest | `creature → stardust` and `senses → curiosity` sub-pages |
| `ui/settings_bridge.py` | UI facade | set/preview/commit methods, preset, feedback, exclusions, inspector snapshot |
| `learning/` | consented learning | untouched — curiosity affinities are separate, bounded, reversible |

New modules:

- `curiosity/` — pure, Win32-free: `settings`, `events`, `model`
  (Candidate, InterestMap, scoring, gates), `perception` (vectorized
  FrameAnalyzer), `numbers` (token parsing, sensitive-text suppression),
  `predict` (next-glance), `attention` (Director state machine),
  `memory` (habituation, affinities, impressions, journal gate),
  `engine` (orchestrator).
- `stardust/` — `settings`, `profiles` (8 emotion profiles differing in
  shape, speed, spread, drift, gravity, swirl, radial, turbulence,
  rhythm, density, lifetime, size — not only colour), `engine`
  (structure-of-arrays pool, 320 cap, quantized bounds, premultiplied
  BGRA `render_into`).
- `platform_win/screen_sampler.py` — daemon worker producing
  `Frame(rect, scale, rgb)` tiles via GDI `StretchBlt`; focused region
  and creature monitor sampled on bounded schedules; own windows and
  excluded regions masked before analysis; capture cadence adapts to
  measured capture cost.
- `platform_win/ocr.py` — persistent hidden PowerShell JSON-lines
  worker using Windows OCR (WinRT); bounded crop count/rate/size,
  timeouts, restart backoff, honest `unavailable` status.
- `ui/curiosity_inspector.py` — CosmoTech toplevel, ~2 Hz refresh.

## Event model

One typed queue inside the engine (`curiosity/events.py`): observation
(`candidateDetected`), decision (`targetSelected`, `movementImpulse`,
`investigationStarted/Ended`), signals (`numericalAnomaly`,
`anticipationStarted/Resolved`, `preferenceUpdated`,
`emotionalStateChanged`), expression (`burstRequested`,
`residueRequested`, `constellationRequested`). App-side routing is a
single seam in `DiffyApp._route_curiosity_events`: impulses go to
`brain.attend`, everything else goes to stardust. `preview` events are
isolated — they can emit particles but never reach the brain, the
journal, or learning.

## Scoring

`model.score` = weighted component sum **normalized by the strongest
weight**, then × affinity × habituation × (1 − repetition) × √confidence
× intensity. The normalization matters: with the spec's starting
weights a single signal used to cap at ~0.19 against a 0.32–0.62
selection floor, so nothing was ever selectable. Now a perfect signal
of the top-weighted type scores ~1.0; low-weighted types keep their
ceiling (a pure cursor burst scores ≈0.28 and cannot self-select).
Component weights stay meaningful as per-type priority, and the
transform is monotone so candidate ranking is unchanged.

Hard gates (privacy exclusions, own windows, blocked brain states,
focus/game/cover/reduced-motion) are applied before scoring and can
never be overridden by a score.

## Attention lifecycle

`Director` states: OBSERVE → ORIENT → INVESTIGATE → REACT → RELEASE →
REST. Hysteresis `(1.35, 0.08)`, hold minimums, per-candidate
repetition penalty, cooldown, frequency-scaled selection floor
(0.62→0.32), 6 s arrival timeout, TTL on the brain's interest latch.
Modes: `glance` (saccade), `study` (held gaze — also used when the
target sits inside the active window while the user is busy), and
`investigate` (a `peek` toward the target, free-space adjusted, then
withdraw). User-active focus protection: no investigate mode while the
user is working inside the focused window.

## Perception tiers

1. **Lightweight** — cursor bursts, window/focus deltas (geometry only,
   no titles/text), progress slots.
2. **Targeted** — low-res `Frame` analysis: change masks, blobs
   (motion/novel/pattern/transition), texty-region hints that queue
   bounded OCR crops.
3. **Optional OCR** — numeric tokens only; words are dropped unless
   they are allowlisted units beside a number; `sensitive_text` voids
   the whole batch and blocks interpretation briefly. Numbers are kept
   as relative/ratio events — never the raw value, never journaled as
   text.

The engine works fully without OCR (`screen.numbers` off) and without
pixels (`screen.watch` off): window geometry, cursor, and focus events
still feed candidates.

## Learning & memory

`Habituation` (repeated unchanged stimuli fade; a `novel` blob recovers
the cid), `AffinityBook` (bounded long-term multipliers, optional
`persist` → `curiosity.json`, decays), `ImpressionLog` (session),
`JournalGate` (only investigated, confident, high-score entries;
per-category/day limits; writes to the Difference journal store as
`curiosity_*` categories). Feedback: `more`/`less`/`ignore_region`
(persists an exclusion rect)/`forget`/`reset` — reachable from the
Inspector's rows and the Nest.

## STARDUST

Fixed 320-particle pool (quality tiers scale the cap), free-slot reuse,
oldest-trail-first overflow — residue is never evicted by normal
particles. Trails emit fractionally along the real velocity:
acceleration streaks, stop scatter, turn wakes; dash vs gentle regimes.
Bursts scale with salience × confidence — a low-confidence OCR hit
cannot throw a party. Residue anchors to the containing window rect and
is refreshed/faded via `update_anchors` every spatial tick; exclusion
changes call `clear_in`. Constellations form only between recently
investigated targets (≥3 related within the window), subtle and fading.
Self-curiosity: the engine occasionally offers its own residue as a
0.3-salience `glance` — expression only, never a DCE candidate, with
cooldowns and busy-state guards, so no reaction loops.

## UX

- **Nest → creature → Stardust**: enable, look sliders (density, size,
  lifetime, glow, trail, bursts), behavior toggles, quality tier,
  Playground (one button per effect class — previews never learn,
  journal, or attend).
- **Nest → senses → Curiosity**: enable, preset seg (Companion /
  Explorer / Focused / Observer + auto "custom"), character sliders
  (intensity, balance, frequency, cooldown), investigate toggle,
  per-signal weights and sensitivities, screen watch/numbers/games
  gates, learning/persist/journal toggles, exclusions list with remove
  + "exclude the app in front", Inspector link.
- **Curiosity Inspector**: current state/mode/emotion, target with
  per-component score bars, eligibility reason, feedback buttons,
  recent discoveries (kind + ratio language only — no screen text),
  affinities with Forget, habituation list, predictor hits/misses
  labelled as guesses, perception status (fps, capture ms, duty),
  stardust stats.

## Privacy

- `screen.watch` defaults **off** — pixels are opt-in.
- Samples are downscaled tiles kept in memory; never written, never
  sent. No `CAPTUREBLT`; layered windows are skipped by GDI naturally.
- Own overlay, trail surface, and UI windows are masked before
  analysis; excluded regions/apps gate before scoring.
- OCR sees bounded crops of changed texty regions only; sensitive-text
  detection voids the batch; numeric values never reach the journal,
  learning, or the inspector (ratios and kinds only).
- Fullscreen/session-lock/paused/hidden/focus-mode suppress all
  perception and expression; reduced-motion calms or silences stardust.

## Performance (measured, Python 3.15, NumPy 2.5.4)

| Path | Median | p95 |
|---|---|---|
| Curiosity tick (10 Hz budget) | ~0.02 ms | ~0.09 ms |
| FrameAnalyzer 48×64 tile, changing regions | ~1.50 ms | ~2.3 ms |
| FrameAnalyzer, full-noise worst case | ~3.04 ms | ~4.2 ms |
| STARDUST trail only (step+render) | ~0.81 ms | ~1.34 ms |
| STARDUST residue+constellation | ~2.94 ms | ~5.1 ms |
| STARDUST burst storm, 320 live | ~3.23 ms | ~4.24 ms |

The burst-storm pathological case exceeds the 3 ms p95 goal — it is
bandwidth-heavy raster work on a saturated pool; ordinary trail and
residue scenarios are at or under target. Disabled subsystems cost a
settings read per tick; the sampler and OCR workers simply stay
stopped.

## Testing

- `tests/test_curiosity.py` — perception, numbers, predictor,
  director lifecycle, gates, presets, engine end-to-end, privacy of
  the inspector dump.
- `tests/test_stardust.py` — pool bounds, profiles, trails, bursts,
  residue/anchors, constellations, self-targets, BGRA validity,
  quantized bounds.
- `tests/test_curiosity_brain.py` — attend modes, interest latch,
  peek commit, rejection determinism (no rng consumed), done queue.
- `tests/test_screen_platform.py` — sampler worker, OCR worker
  (unavailable/restart paths), GDI prototypes.
- `tests/test_curiosity_app.py` — app wiring, policy gates, event
  routing, journal drain, preview isolation, setters/persistence.
- Synthetic scenario probes (numbers jump → selection → investigation
  → wonder burst; looping animation → habituation; 5-minute soak:
  bounded candidates/particles, investigations completed).

## Known limitations

- The sampler cannot see `CAPTUREBLT`-protected or hardware-exclusive
  content; OCR requires Windows OCR (PowerShell/WinRT) and reports
  `unavailable` otherwise — both degrade honestly.
- Next-glance predictions are lightweight heuristics, labelled as
  guesses; hits/misses are informational only. Only genuinely new
  content confirms a guess — pure motion churn expires it as a miss.
- Burst-storm p95 is above the 3 ms soft target (see table).
- Study mode's gaze hold is a fixed ~2.5 s (`regard.study` supports a
  custom `until`; `brain.attend` does not expose it yet).
- Semantic interpretation (an LLM layer) is intentionally absent; the
  engine is complete without it.
