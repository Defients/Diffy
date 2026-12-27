# Changelog

## [4.0.0] — 2026-12-27

- A new welcome, Nest and tray bring together three live companion trials,
  adoption, appearance, permissions and the same identity across restarts.
- Dreams can guide the workbench. Companions grow, teach Zi and remember
  what they made together.
- An optional public stage and a separate viewer-command helper let
  streamers share a performance while keeping the private Den off stage.
- Offline and private network playdates support returning friends,
  keepsakes, traditions, requests and reminders. Owners decide what to
  remember and when to connect.
- Windows builds include version details, a corrected login command and
  a safeguard against two launches writing the same profile. The legacy
  module launcher works again. Viewer-command rejections close cleanly.

See the [release notes](docs/RELEASE_4.0.0.md) for installation and checks.

## Earlier development

### Curiosity × Stardust

*The cursor stops being the whole world: Dïffy notices things on its
own — a number that jumps, a window that appears, a bar that fills — and
its stardust says what it is feeling while it looks. Two opt-in,
privacy-gated systems: the Curiosity Engine decides what deserves
attention, and STARDUST makes that attention visible.*

#### Added

- **Diffy Curiosity Engine (`diffy/curiosity/`)** — an autonomous,
  pure-Python attention system that ticks at 10 Hz beside the sim. A
  bounded `InterestMap` scores candidates from screen changes,
  numerical anomalies, new windows, next-glance predictions, cursor
  bursts and learned affinities; a `Director` state machine
  (observe → orient → investigate → react → release → rest) selects
  with hysteresis, cooldowns, repetition penalties and hard privacy
  gates that no score can override.
- **Screen perception, opt-in (`platform_win/screen_sampler.py`)** — a
  daemon sampler produces low-resolution `Frame` tiles via GDI
  `StretchBlt` (no `CAPTUREBLT`), masks Dïffy's own windows and
  configured exclusions before analysis, and adapts cadence to
  measured capture cost. Off by default.
- **Local number reading (`platform_win/ocr.py`)** — a persistent
  hidden PowerShell/Windows-OCR worker reads bounded crops of changed
  texty regions. Only numeric tokens are kept — as ratios and kinds,
  never raw values; sensitive text voids the batch entirely. The
  worker reports `unavailable` honestly and degrades cleanly.
- **Numerical anomalies** — `numbers.py` tracks bounded slots and
  emits relative events: jumps vs recent baseline, records, progress
  and countdown milestones, new/updated values. A static big number
  produces exactly one notice, then habituates.
- **Next-glance prediction** — `predict.py` offers confidence-gated
  guesses (cursor trajectory, window opens, focus moves, progress
  fill) that confirm or expire honestly; the Inspector labels them as
  guesses, never as gaze tracking.
- **Attention modes on the body** — `Regard.study(...)` holds a timed
  gaze; `Brain.attend(point, salience, mode, ...)` maps `glance` to a
  saccade, `study` to held gaze, and `investigate` to a short-lived
  interest latch that can spend a `peek` maneuver — free-space
  adjusted, path-checked, reported back `arrived`/`aborted` through
  `brain.curiosity_done`. Rejected latches consume no simulation rng.
- **Habituation, affinities, feedback** — repeated unchanged stimuli
  fade and can recover on real novelty; bounded per-category
  affinities (optional persistence to `curiosity.json`) evolve with
  evidence and decay; Inspector and Nest expose More / Less /
  Ignore-region / Forget / Reset-learned-curiosity.
- **Discovery journal entries** — a gated trickle of investigated,
  high-confidence moments reaches the Difference journal store as
  `curiosity_*` categories with honest labels ("A number caught its
  eye"), per-category/day limits, and the journal's own opt-in gate.
- **STARDUST (`diffy/stardust/`)** — an expressive particle engine on
  a fixed 320-slot structure-of-arrays pool. Eight emotion profiles
  (wonder, discovery, investigation, excitement, anticipation,
  satisfaction, confusion, rest) differ in shape, speed, spread,
  drift, gravity, swirl, turbulence, rhythm, density and colour.
  Motion-aware trails (acceleration streaks, stop scatter, turn
  wakes, dash vs gentle regimes), salience×confidence-scaled bursts,
  window-anchored interest residue, living constellations between
  genuinely related recent targets, and bounded self-curiosity
  glances that cannot loop. Premultiplied-BGRA `render_into` shares
  the trail overlay on its own error island — a stardust fault can
  never take trails down.
- **Nest pages** — `creature → Stardust` (look sliders, behavior
  toggles, quality, Playground previews that are never learned or
  journaled) and `senses → Curiosity` (presets Companion / Explorer /
  Focused / Observer + custom, character sliders, per-signal weights
  and sensitivities, screen/number/game gates, learning controls,
  exclusion management, Inspector link).
- **Curiosity Inspector (`ui/curiosity_inspector.py`)** — a live
  CosmoTech panel: current state/mode/emotion, per-component score
  bars for the selected target, eligibility reasons, feedback
  buttons, recent discoveries in kind-and-ratio language, affinities,
  habituation, predictor scoreboard, perception costs and stardust
  stats. No screen text or raw values exist at that layer.
- **Settings** — normalized `curiosity` and `stardust` sections in
  `config.py`; slider drags preview live without disk writes and
  persist on release; all new preferences survive restarts.
- **Docs** — `docs/CURIOSITY_STARDUST.md` (architecture, scoring,
  privacy, measured performance, limitations); benchmark rows for the
  three stardust scenarios in `tools/bench.py`; a stardust contact
  sheet generator in `tools/stardust_preview.py` with a refreshed
  `docs/shots/stardust_sheet.png`.

### Expansion (voice shimmer, dream constellations, new moves, wider world)

*The creature gets more expressive in every direction at once: its
voice ripples the skin, its dreams press little skies onto the glass,
its aerial vocabulary grows by three moves and its wardrobe by four
tails, its ears and placements teach it, and it finally knows more
games than one. The Glasshouse moves into the CosmoTech chrome and the
Nest learns to say what learning is doing.*

#### Added
- **Sigils on the glass** — every impression kind now presses its own
  deterministic glyph of light (sundial, bolt, crescent, dashes,
  return-arrow, droplet arcs, rings, sprout, seal, mend, diamond)
  over a soft underglow, replacing the identical blurry discs. Faces
  are SDF-rendered once at press from the mark's signature — no rng,
  no per-frame geometry.
- **Honest mark sites** — a kept difference presses where it was
  noticed: app-pattern marks land at the focused window's nearest
  outside edge, quiet-moment marks beside the hand's resting place,
  learning marks at the creature. Marks golden-angle slot into clear
  space — they never stack, never land under the cursor, never leave
  the desktop.
- **Waking glass** — the glass is quiet at rest: marks idle as faint
  runes and brighten crisply as the hand approaches (`hot` falloff),
  or fully when the creature points one out or rekindles it. Every
  press announces itself with a single landing ripple, then cools.
- **Voice state envelope** (`Voice.voice_state()` / `is_playing()`):
  wall-clock playback bookkeeping — kind, raised-cosine progress
  envelope, normalized pitch, mean brightness — so the renderer can
  shimmer in time with the call actually in the air. No rng, no sim
  state, safe to poll every frame.
- **Harmonic voice resonance** in the rasterizer: while a call plays,
  the creature's rim ripples at the sung cadence, brightened and
  pitched by the utterance — then settles the moment it ends.
- **Dream constellations on the glass** — a new `constellation`
  impression form: 3–5 star knots joined by thin filaments, derived
  deterministically from the dream signature (no rng consumed), pressed
  session-only via `Glass.press_constellation`. Learning dream events
  press one beside the body and coo soft asleep; the practice stage
  draws the asterisms alongside traces and blooms.
- **Three new maneuvers** — `bounce` (a springy floor kiss), `spiral`
  (an inward coil that blooms outward), `weave` (a lateral slalom):
  steering factories, `AnticipationProfile`s, spontaneous-selection
  weights, focused-window gating, sequence/gesture/audio routing, and
  play-mood classification in the adaptive wardrobe — all force-driven,
  all deterministic.
- **Four new trail presets** (30 bundled, 7 collections):
  `constellation_weave` (cosmic), `voice_harmonic` (ethereal),
  `dream_aurora` (ethereal), `kinetic_bounce` (playful) — validated,
  immutable, store-safe like the rest.
- **Reactive trail flavors** — a spiral coils the wake (`spiral_mult`
  boost), a bounce springs the width, a weave sways the sway.
- **Ears & placement → learning** — the `heard_*` cues and
  `gesture_place` join `INTERACTIONS`, each with an honest bounded
  summary ("this does not establish enjoyment"). Kind and event id
  only; no audio features or words ever cross into learning.
- **Wider game registry** — VALORANT, Counter-Strike 2, Dota 2,
  Overwatch 2, Apex Legends, Fortnite, Helldivers 2, Minecraft, Elden
  Ring, Baldur's Gate 3, Cyberpunk 2077, Hades II, and Hollow Knight
  join League of Legends, with match/client process roles and genre
  metadata.
- **Generic session milestones** — feedless games get elapsed check-ins
  (20 / 45 / 60 minutes) through the existing bounded pacing.
- **CosmoTech Glasshouse** — borderless chrome with titlebar, drag,
  size grip, monitor-clamped first map, and a real taskbar button; the
  Controls page is now a wheel-scrollable sheet of CosmoTech switches,
  entries, and buttons; the map gets confirmed-fragment halos, a
  double-ring selection, and a dream badge that keeps "imagined"
  visibly distinct from evidence.
- **Nest learning line** — the Journal and Conversation & Memory pages
  surface record counts and pending questions, and link straight to the
  Glasshouse.
- `tests/test_v30_expansion.py` — 21 tests covering the new maneuvers,
  adaptive/reactive trail behavior, presets, voice state, dream
  constellations, learning vocabulary, and the game registry.

#### Changed
- `test_cursor_approach` — the wider maneuver table shifts the
  deterministic stream, so the property now measures a real ~330 px
  approach inside a 30 s window (verified across seeds).
- Bundled preset invariant raised from 26 to 30.

### Music ear (listen along)

*A second opt-in listener on a line of the user's choosing — Stereo
Mix, a virtual cable, VoiceMeeter, or a mic near the speakers. It
hears the song's groove, never which song it is, and answers through
the same heard-cue pathway as the ears.*

#### Added
- `diffy/mind/music.py` — a pure-numpy `MusicAnalyzer` (adaptive
  floor, spectral-flux onsets, inter-onset tempo estimate, and a
  level/harmonicity/bass/rhythm musicality score that keeps podcasts
  and fans from reading as songs) behind a `MusicListener` capture
  facade: stereo downmix, 16 kHz-or-native-rate open with linear
  resample, honest status text, nothing ever recorded.
- New heard-kinds `"music"` and `"beat"`: the song's arrival (and a
  keep-alive every few seconds) lifts engagement and comfort with a
  soft habituating sway; each onset earns a small alternating bob
  gated by `interact` like every other invitation; a big return of
  energy after a lull rides the existing `heard_dance` pathway.
- Nest controls in the Ears section — a "Listen to music" toggle, a
  "Music line" picker sharing the input-device list, and a live status
  line ("Listening on CABLE Output — an upbeat groove (~124 BPM)").
- `ears.music` / `ears.music_device` config keys — off by default,
  normalized like the mic line; the music ear suspends on the same
  privacy holds and reports a features-only note to the mind.
- `tests/test_music.py` — 25 tests covering the analyzer pipeline,
  tempo and drop detection, `Brain.hear` for the new kinds, facade
  honesty, and config normalization.

### Ears (sim layer)

*The brain learns to hear: a `heard_*` event vocabulary mirrors the
`gesture_*` pathway so sound can reach the felt state and the event
bus — groundwork for the Diffy app's ambient-hearing feature, which
owns the actual microphone.*

#### Added
- `Brain.hear(kind, intensity, pos)` — validates against the bounded
  `HEARD_KINDS` vocabulary (speech, laugh, whistle, clap, shh, hum,
  call, dance, sleep, praise), shifts the felt state (arousal /
  comfort / engagement; settling sounds pull arousal *down*), steers
  the gaze toward the sound's origin, and posts a `heard_<kind>`
  event at gesture priority. No rng is consumed — hearing never
  perturbs the maneuver stream.
- `"sound"` joins the habituation `STIMULI` set: a whistle every
  thirty seconds fades on the same curve as a hello.
- `heard_*` handlers in the gesture-event drain: a call or whistle
  earns a look and possibly a wave/peek; laughter and praise are
  contagious; a clap is a poke through the air; "dance" honors the
  swirl's invitation; shushes and hums settle the body. All responses
  ride the existing `gm`/`_ilevel` gates — `interact` off mutes the
  answer, never the feeling.
- `tests/test_ears.py` — 28 tests covering the analyzer pipeline,
  the cue vocabulary, `Brain.hear`, and ears config normalization.

### Studio Motion Tab (PROJECT PRELUDE, Stage F)

*The anticipation system gets a real control surface: the same
working/committed transaction, live preview, undo, and persistence as
every other Studio tab.*

#### Added
- **Motion tab** in Trail Studio: style preset combo (minimal /
  natural / expressive / theatrical / custom), the five expressiveness
  sliders (anticipation, windup duration, follow-through, elasticity,
  recovery softness), and per-maneuver overrides (lean/gather/elongate
  per maneuver kind, with clear-override).
- Motion state participates in the unified editor transaction:
  coalesced slider-drag undo steps, Apply/Revert commit path,
  `sync_motion()` so tray style changes reflect instantly.
- **Preview parity**: `generate_demo_snapshot` accepts `motion_ctx`
  and synthesizes the windup envelope — the preview creature visibly
  gathers and reaches forward along its heading before bursts, carries
  an `intent` block, and wobbles on follow-through; `elasticity`
  scales in-flight stretch.
- App wiring: `on_motion_apply` binds knobs to the running sim live
  (no config write); `on_motion_commit` persists `motion.*` and
  rebuilds params.
- 8 new Motion-tab tests (28 total in test_trail_studio.py).

### Interaction Playground (PROJECT PRELUDE, Stage E)

*The mouse is a hand now: you can stroke, scoop, and grab Zwoop — and
it remembers that you're playing, staying near and invested instead of
wandering off.*

#### Added
- **Gesture detection** (platform-free, in `_detect_stimuli`):
  - **pet** — a sustained rest on the skin (~0.7 s) reads as stroking:
    the creature leans in, melts (comfort/engagement up), one event per
    continuous hold.
  - **scoop** — a fast under-hand lift earns a hop, and on open
    playgrounds a full swoop.
  - **drag** — button held on the skin while moving: a physical tug
    pulls the body after the hand every step (not gated by level —
    it's physics, not a decision); releasing posts `gesture_release`
    and the creature slips free with a wiggle.
  - All gestures arrive as latched `gesture_*` events on the brain's
    event bus — deterministic delivery, TTL-bounded.
- **Interaction sessions**: pokes and gestures extend a rolling
  session (~6 s, level-scaled). During a session engagement stays
  topped up, the curious beat is boosted, and waypoint selection is
  biased within ~700 px of the player — the creature plays *with* you.
- **`interaction.level` is live now** (it was dead config): passive /
  gentle / playful / interactive scale gesture responses and play
  (dances, dart-hops) via the `_ILEVEL` table — reflexes are never
  gated. Tray → Senses → Intensity submenu.
- `Percept.lmb_down` — left-button state flows into perception for
  drag detection.
- `tests/test_playground.py` — 12 tests: gesture edge cases, level
  gating (passive blocks play, never reflexes), session mechanics,
  drag-pull physics.

### Spatial Intelligence V2 (PROJECT PRELUDE, Stage D)

*The desktop is no longer just an obstacle field — it changes, and
Zwoop notices. A new window earns an investigative peek; a window
opening into a planned flight path aborts the windup.*

#### Added
- **Environment-change detection** (`SpatialModel.detect_env_change`):
  a window that appears or shifts near the creature (distinct from a
  window *sweeping over* it) yields a peek anchor just outside the new
  edge. Geometric rect matching (no handles cross the platform seam),
  deduplicated per observation + cooldown.
- **Env-change response**: the brain latches the anchor as a stimulus
  (habituated like any other) and, while wandering, may commit an
  investigative `peek` — stretch toward the change, approach, look.
- **Mid-preparation path revalidation**: during ORIENT/ANTICIPATE the
  planned trajectory is rechecked each decision tick; a window that
  blocks it aborts the intent cleanly to RECOVER ("path_blocked").
- **Coverage-based path clearance**: `_path_ok` now evaluates local
  coverage (5-point stencil, focused-window weighted) instead of a bare
  centerline test — trajectories that clip window edges are rejected.
- **Longer-range perch seeking**: REST first seeks a ledge within the
  usual radius, then up to ~1100 px — the flight *to* the ledge is part
  of the settle behavior.
- Still-cursor curiosity weight raised (0.05 -> 0.09) to keep the
  V1.2/V1.4 notice-the-user feel under contested beat selection.

### Behavioral Director V3 (PROJECT PRELUDE, Stage C)

*Desires now compete instead of taking turns — Zwoop commits to the
strongest want, explores fresh territory, and occasionally plans a
two-or-three-beat story rather than isolated tricks.*

#### Added
- **Scored candidate beats** (`Brain._score_beats`): the curiosity pull
  and the perform urge are evaluated on one utility scale each decision
  tick and rolled *ranked* — the stronger want commits first. Hard
  rules (rest exits, dwell, reflexes, state holds) remain rules.
- **Waypoint novelty**: the director tracks a bounded map of recently
  visited screen regions (320 px cells, 96-entry cap) and picks the
  least-recently-visited of up to three sampled candidates — wandering
  explores instead of pacing the same patch.
- **Deeper behavioral stories**: sequence planning can now queue a
  third beat (variety-checked, energy-gated), so a swoop may bloom into
  corkscrew into dart — one unfolding intention, not three coin flips.

## [1.5.0] — Motion Anticipation (PROJECT PRELUDE, Stage B)

*The headline PRELUDE feature: Zwoop now shows what it's about to do.
Every deliberate action reads as preparation → commitment → consequence
→ recovery — and all of it emerges from the soft body, not scripted
poses.*

### Added
- **MotionIntent** (`sim/intent.py`): the single authoritative owner of
  an in-progress action (kind, source, priority, direction, origin,
  phase, urgency, interruptibility). An `IntentArbiter` enforces
  priority — reflex > user > committed maneuver > sequence > ambient —
  and protects committed flight from interruption below reflex level.
- **Stage-based anticipation lifecycle** in the PERFORM pipeline:
  ORIENT (turn + drift toward the launch tangent) → ANTICIPATE (brace +
  crouch + reach) → FLIGHT (commit boost + velocity-driven elongation)
  → FOLLOW-THROUGH (decaying elastic wobble along the last travel
  direction) → RECOVER (soft settle back to baseline).
- **Directional somatic shaping** (`sim/body.py`): anticipation is
  expressed as *rest-length modulation* of the radial springs — leading
  spokes lengthen (reach), trailing spokes shorten (crouch), flight
  stretches the axis of travel. Springs are internal, so the shape
  skews without dragging the mass — zero net-force drift, canonical
  geometry untouched. A bounded damped spring leans the core ~0.3
  ring-radii toward the windup origin.
- **Per-kind anticipation profiles** (swoop, arc, dive, dart, orbit,
  peek, figure8, corkscrew, recoil, perch, rest): each action has its
  own prepare timing, lean/gather gains, launch boost, follow-through
  amplitude/frequency and urgency. Reflexes bypass nearly all theatre.
- **"The Exhale"**: REST buoyancy now eases down over ~1.2 s (smoothstep)
  instead of snapping — approach, gentle contact, compression, settle.
- **Behavioral sequences**: after a showy maneuver the brain may queue
  a thematically-linked follow-up (swoop→corkscrew, peek→orbit…), so
  the follow-through of one beat becomes the orient of the next.
- **Expressiveness controls**: `motion` config section (style,
  anticipation, anticipation_time, follow_through, elasticity,
  recovery_softness, per-maneuver overrides), four presets
  (minimal/natural/expressive/theatrical) via
  `Config.apply_motion_style`, and a tray → "Motion style" submenu.
- **Snapshot intent block** (`sim/world.py`): renderers, trails and
  diagnostics can read kind/phase/direction/anticipation live.
- **Trail reactivity** (`trails/reactive.py`): authoritative intent
  phase/orientation/follow-through modulate trail response — a windup
  reads differently than a landing.
- `tests/test_anticipation.py` — 16 tests: phase lifecycle, directional
  skew, per-kind profiles, expressiveness scaling, poke interruption
  (prepare aborts, flight protected), drift-free somatics, determinism,
  snapshot schema, bounded/finite physics across body scales.

### Fixed
- `Config.apply_personality` regression: the invalid-name guard and
  personality assignment are restored.
- Version/consistency: `test_version_stamps_current` now compares
  against `zwoop.__version__` instead of a hardcoded string.

## [1.4.1] — Reliable Stimulus & Contact (PROJECT PRELUDE, Stage A)

*The first PRELUDE milestone: nothing Zwoop feels can be lost to timing,
and "touch" means touching the visible skin — not a radius around the
center.*

### Added
- **Deterministic event bus** (`sim/events.py`): one-shot stimuli are
  stamped `StimEvent`s (id, kind, time, position, body-local contact,
  source, confidence, priority, TTL) on a bounded FIFO owned by the
  brain. Reflex-class events act the same step; decision-class events
  latch until the next planning tick — delivery no longer depends on
  which sim step a stimulus arrives on.
- **ContactSensor** (`sim/events.py`): silhouette-aware contact bands
  (TOUCH / NEAR / PROX) measured against the *rendered* skin (inflated
  particle radii), with enter/exit hysteresis and live body-scale
  awareness. The same bands drive pokes, near-touch priming, and the
  somatic touch field — behavioral and somatic contact now agree.
- **Rising-edge contact events**: a cursor arriving at the skin posts
  `near_touch` (mild arousal prime) even with no click.
- **Interaction Playground switch** (`interaction.enabled`,
  `Params.interact`, tray → Senses → "Playful interactions"): gates
  pokes, gesture responses and reach-outs. The skin still dimples on
  contact — a physical reflex, not a decision.
- `tests/test_events.py` — 14 regression tests incl. the phase-offset
  acceptance sweep (a poke delivered at every sim-step offset relative
  to the 120 ms decision tick).

### Fixed
- **Dropped pokes**: a click landing between decision ticks was consumed
  into a step-local flag and silently lost (~93% of off-tick clicks
  produced no response). Pokes now latch via the event bus.
- **Re-arming sudden latch**: a stored Percept's `cursor_sudden` stayed
  true across consecutive sim steps, re-arming the startle latch every
  step; the flag is now consumed once latched.
- **Reflex latency**: startle/evade/window-sweep evaluation moved from
  the 120 ms decision tick to a per-step `_reflex()` pass — recoil no
  longer queues behind routine planning. One startle roll per jerk
  event (dedup); evade keeps its original per-second rate via
  dt-scaled probability.
- **Toggle semantics**: `behavior.adaptive=off` no longer silently
  disables pokes, circle dances and stimulus detection (the playground
  is gated by `interaction.enabled` instead); context modulation
  degrades to neutral, responses stay available.

## [1.4.0] — Embodied Living Presence

*Zwoop's inner state and desktop awareness now reach its body, its skin,
its sense of touch, and the Studio preview — the somatic loop is closed.*

### Added
- **Somatic soft-body physics** (`sim/body.py`): `SomaticState` translates
  behavioral context + spatial contact into transient per-step forces —
  physiological breathing cadence (`breath_phase` integrates at a
  context-driven rate, never a fixed 1.9 rad/s), felt spring tension,
  buoyancy scaling, and perch settling. `_p_base`/`_spring_rest_base`
  remain canonical — scale round-trips stay drift-free and the somatic
  path consumes zero rng.
- **Perch contact**: during `REST`, a window/taskbar ledge beneath the
  body becomes a soft floor — settle weight presses the ring down,
  bottom spokes shorten, and the lowered ring splays into a squashed-
  droplet silhouette. No rigid collision; the creature can't trap.
- **Tactile cursor field**: a per-particle force dimples the skin away
  from a brushing cursor, or reaches toward it when curious at standoff
  — localized deformation, never a global jolt. `tactile_strain` EMA and
  `perched` are exposed via `snapshot()["somatic"]`.
- **Somatic creature shader** (`render/rasterizer.py`): breathing rate,
  plasma flow speed, and inner-core dilation now follow
  `snap["behavior"]` (energy/arousal/engagement); the rim shimmers
  toward the touched side. Empty context renders the exact V1.3 look.
- **Tactile click semantics** (`Sim.feed_click`): a left-button edge is
  a *poke* only inside the tactile contact radius — ambient desktop
  clicks are the user's own work and no longer startle the creature.
- **Gesture choreography** (`sim/brain.py`): close pokes produce
  comfort-dependent hops or recoils; a sustained cursor swirl
  (~0.8 turns) earns a co-orbital dance and raises arousal/engagement;
  `poke`/`circle`/`maneuver` habituation now gates all three responses
  (previously recorded but never read).
- **Active workspace choreography** (`sim/spatial.py`): the focused
  window weighs 1.5x in coverage cost and earns a perch preference;
  `taskbar_ledges()` derives per-monitor bar/dock strips from work
  areas (auto-hidden bars yield none); `detect_window_sweep()` notices
  a moved/resized window edge newly covering the body and nudges it
  into free space (waking a nap) with a 1.5 s cooldown.
- **Studio live preview parity** (`ui/trail_studio.py`):
  `generate_demo_snapshot()` now carries `size_scale`, a path-appropriate
  behavioral context, and a somatic block — Motion Composer links and
  the somatic shader visibly respond in the preview dock; the preview
  creature tracks working size/opacity/match-trails live.
- **Vectorized splat pre-passes** (`trails/geometry.py`): alpha culling,
  bounding boxes, and rotation trig for polylines and particle marks are
  computed in batched NumPy passes — the inner loops only touch marks
  that can actually draw.
- **Soak coverage** (`tools/soak.py`): scripted cursor now orbits the
  creature (circle gesture), clicks fire inside and outside the contact
  radius (pokes vs. ambient), a window drag sweeps the desktop, and the
  focused window rotates with the layout.

### Fixed
- Every desktop click no longer latches a false "sudden" event —
  `STARTLE` requires a real cursor jerk or a genuine poke.
- `habit("poke")`, `habit("circle")`, and `habit("maneuver")` are no
  longer dead signals — they modulate poke reactions, circle-play
  invitations, and spontaneous-performance pacing.
- The focused window and per-monitor work areas are no longer observed
  but unread — they drive coverage cost, perch preference, waypoint
  bias, and maneuver suppression inside the user's active window.
- Trail Studio preview: Appearance size/opacity sliders and all four
  Motion Composer context links now visibly affect the docked preview.
- An open Trail Studio window is registered as an own-window in the
  spatial observer — Zwoop no longer treats its own editor as an
  obstacle to avoid or a ledge to perch on.

### Compatibility
- `behavior.adaptive == False` keeps the V1.2 decision path and emits a
  neutral somatic state; `spatial.enabled == False` restores spatial-
  agnostic steering. `somatic=None` in `SoftBody.step()` is the exact
  V1.3 physics path; empty `snap["behavior"]`/`["somatic"]` renders the
  exact V1.3 shader. One creature; click-through overlays; geometry-only
  Win32 observation; stdlib + numpy + ctypes only.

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
