# DÏFFY — The Living Desktop Creature

One creature. Infinite motion. **Now you can feel it — and it can
notice you back.**

Dïffy (formerly Zwoop) is a single autonomous soft-bodied organism that
lives on your Windows 10/11 desktop. It wanders, gets curious about your
cursor, shies away from sudden movement, rests when you idle, and throws
itself into spontaneous aerial maneuvers: darts, arcs, swoops,
figure-eights, dives, corkscrews, bounces, spirals, and weaves.

Everything below is opt-in, local, and deterministic where it counts —
the simulation runs a fixed-step seeded loop, and every sense that can
be switched off is switched off by default.

**Highlights of the living build:**

- **Somatic body** — breathing, spring tension and buoyancy follow how
  Dïffy actually *feels* (energy, comfort, arousal, engagement). At rest
  it settles onto window and taskbar ledges in a soft squashed-droplet
  pose instead of hovering round.
- **Motion intent** — every show runs a real orient → anticipate →
  flight → follow → recover lifecycle. The body leans, gathers, reaches,
  and settles with directional somatics; reflexes can interrupt a
  prepare but never committed flight.
- **Touch & gesture play** — brush the skin and particles dimple; swirl
  the cursor to invite an orbital dance; trade contour lines in the
  movement duet; place Dïffy gently on a ledge and it finds its feet.
  Pokes, circles, and shows all habituate naturally.
- **Workspace respect** — the focused window gets extra avoidance
  weight and preferred perch edges; a window dragged over Dïffy nudges
  it into open space; the creature never treats its own panels as an
  obstacle.
- **The glass** — session impressions pressed as small sigils of
  light, each kind with its own face (a sundial for a long stay, a
  bolt for fast switching, a crescent for a long quiet). Marks land
  where the noticing happened — at the focused window's edge for app
  patterns, beside the hand for quiet ones — ripple once as they are
  pressed, then idle as a faint field of runes that wakes as your
  cursor nears. They scatter rather than stack, fade with the
  session, and never persist.
- **A voice** — opt-in synthesized calls (no samples, no network) with
  per-kind cooldowns and a session budget. While a call is in the air,
  the skin itself shimmers at the cadence being sung.
- **Ears** — opt-in ambient hearing: laughter, whistles, claps, shushes
  and a tiny on-device word list reach the felt state and the event
  bus. No audio features or words are ever recorded.
- **A music ear** — opt-in listening-along on a line you pick (Stereo
  Mix, a virtual cable, a mic near the speakers): it finds the tempo,
  sways on the beat, leans into a groove, and dances when the big
  moment lands. It hears how the music feels, never which song it is.
- **Learning** — opt-in, local, inspectable. Lessons, permitted session
  patterns, and creature observations become records you can confirm,
  correct, reject, relate, suppress, or forget entirely — in **The
  Glasshouse**, the full records window behind the journal.
- **A mind** — optional local conversation through a pluggable provider
  chain; quiet mode, streaming-safe presentation, and privacy gates
  keep it polite.
- **Game commentary** — when a known game holds the foreground, Dïffy
  commentates: League of Legends gets the full live-feed broadcast;
  other titles (VALORANT, Counter-Strike 2, Dota 2, Overwatch 2, Apex,
  Fortnite, and more) get session check-ins.
- **The Nest** — one shared CosmoTech control surface for creature
  mode, motion style, trails, presence, voice/ears, awareness, games,
  and system settings. One Tk root, one UI pump, no competing mainloop.

---

## Run It

Requires Windows 10/11 and Python 3.10+ with `numpy` (and `Pillow` for
screenshot tools):

```bash
pip install numpy pillow
cd <this repo>
python -m diffy
```

Open **Trail Studio** immediately on launch:

```bash
python -m diffy --studio
# or launch with a specific trail preset:
python -m diffy --preset solar_flare
```

Or run windowless from anywhere via the launcher shim:

```bash
pythonw run_diffy.pyw
```

### System Tray Controls
- **Double-click** the Dïffy tray icon to open **Trail Studio**.
- **Right-click** the tray icon to open **The Nest** — the CosmoTech
  control center with quick actions, creature modes, personality,
  movement & play, trails, voice & ears, awareness & games, journal,
  and system settings. (If Tk can't run, a minimal native menu covers
  Pause / Hide / Trails / Studio / Glasshouse / Config / Exit.)

---

## Trail Studio Highlights

- **World-Space Persistent Trails:** Rendered on a dedicated
  click-through dynamic bounded `WS_EX_LAYERED` surface positioned
  immediately behind Dïffy's body window — trails persist naturally
  across hundreds of pixels and multiple monitors without clipping at
  the creature's window boundary.
- **10 Geometry Families:** `ribbon`, `beam`, `particles`, `smoke`,
  `sparks`, `segmented`, `spiral`, `echo` (deformation-preserving
  afterimages), `branching` (electric/fractal forks), and `legacy`.
- **Up to 4 Independent Layers:** Reorder, solo, duplicate, copy/paste,
  and blend layers using premultiplied-alpha-safe `alpha`, `add`,
  `screen`, or `contrast` (dark-core) modes.
- **30 Bundled Presets across 7 Collections:**
  - *Cosmic:* `nebula_silk`, `astral_wake`, `stardust`, `event_horizon`,
    `constellation_weave`
  - *Elemental:* `solar_flare`, `frostwake`, `storm_arc`, `ember_drift`
  - *Ethereal:* `ghost_veil`, `aurora_threads`, `moon_mist`,
    `spirit_ribbon`, `voice_harmonic`, `dream_aurora`
  - *Energetic:* `plasma_jet`, `ion_pulse`, `laser_thread`, `hyperdrive`
  - *Playful:* `pixie_dust`, `bubble_pop`, `confetti_comet`,
    `candy_swirl`, `kinetic_bounce`
  - *Experimental:* `double_helix`, `fractal_echo`, `quantum_scatter`,
    `ink_in_water`
  - *Legacy:* `legacy_zwoop`
- **Adaptive wardrobe (opt-in):** the creature dresses its own wake to
  fit the moment — storm trails for a startle, mist for a rest, a swirl
  for play — with dwell/grace hysteresis so it never flickers, and the
  felt wave frequency glides between targets instead of jumping.
- **Behavior & Motion Reactivity:** Trails respond smoothly (with
  independent attack/release damping) to speed, acceleration, turning
  curvature, behavioral states, and aerial maneuvers — including the
  bounce/spring, the coil of a spiral, and the lateral sway of a weave.
- **Controlled Randomizer:** 5 modes (`variation`, `remix`, `wild`,
  `palette_only`, `motion_only`), 8 lock categories, and shareable
  deterministic recipe codes (`ZTS1:...`).
- **Motion tab:** style presets and per-maneuver anticipation overrides
  for the intent pipeline, with live preview parity.

---

## Documentation

- [`docs/TRAIL_STUDIO_ARCHITECTURE.md`](docs/TRAIL_STUDIO_ARCHITECTURE.md) — Baseline audit, compositor evaluation, blending math, and subsystem architecture
- [`docs/TRAIL_STUDIO_USER_GUIDE.md`](docs/TRAIL_STUDIO_USER_GUIDE.md) — Complete guide to Trail Studio tabs, gradient/layer editing, and randomizer recipes
- [`docs/TRAIL_STUDIO_PRESETS.md`](docs/TRAIL_STUDIO_PRESETS.md) — Full inventory of all bundled presets and their distinctive geometry
- [`docs/TRAIL_STUDIO_PERFORMANCE.md`](docs/TRAIL_STUDIO_PERFORMANCE.md) — Empirical benchmark matrix across 13 scenarios and quality modes
- [`docs/GLASSHOUSE.md`](docs/GLASSHOUSE.md) — The learning records window: journal, graph map, teaching, and controls
- [`docs/LEGACY_AUDIT.md`](docs/LEGACY_AUDIT.md) — Original Kovy/Kovrycha source archaeology
- [`CHANGELOG.md`](CHANGELOG.md) — Release history

---

## Tests & Benchmarks

```bash
python -m unittest discover -s tests       # ~480 tests: sim, brain,
                                           # trails, studio, glass,
                                           # voice, learning, games
python tools/bench.py 80                   # performance benchmark matrix
python tools/rastershot.py                 # headless frame dumps to docs/shots/
python tools/size_shot.py                  # size-ladder + trail-match evidence
python tools/glasshouse_preview.py         # headless Glasshouse layout check
```

See [`docs/V1_2_BASELINE.md`](docs/V1_2_BASELINE.md) and
[`docs/V1_3_RELEASE.md`](docs/V1_3_RELEASE.md) for earlier release
baselines, and [`CHANGELOG.md`](CHANGELOG.md) for the full history.
