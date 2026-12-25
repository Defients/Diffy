# VITATRIX I — Phase 2 Evidence: THE MILESTONE
## Memory-to-Creation Vertical Slice

Scope: P2.0–P2.5 per the ratified directive. This is the product-defining
gate (G2): *the defining experience is discovering that Dïffy has
independently done something interesting while its owner was occupied
elsewhere.* Everything in this phase exists to make that moment real,
persistent, and answerable.

---

## 1. The gate itself — `tests/test_milestone.py`

Six integration tests walk whole simulated universes through the
production code paths (no special hooks — the app stub is wired exactly
as `DiffyApp` wires itself, and the harness drives the production
`_tick_den` loop):

| test | what it proves |
|---|---|
| `test_the_whole_arc` | fresh creature → adopted → one traded line → owner leaves → the creature commutes home *on its own initiative*, gathers materials, snaps an invention into existence → the invention **carries the traded contour as its motif** → the memory records `invention` → positions persist across a close/reopen → the story engine answers *why* |
| `test_design_varies_with_the_shared_experience` | two universes identical except the moment shared (duet vs. discovery) → the standing inventions differ in what the design consumed |
| `test_species_make_differently_end_to_end` | Que and Glim, same universe → measurably different build (Piv in the arc test) — species character reaches the workbench, not just the silhouette |
| `test_no_shared_life_no_expedition` | **negative space**: adoption alone is not enough — a creature with no shared life never feels the urge. The milestone cannot be hollowed out by skipping the relationship |
| `test_owner_present_no_expedition` | the permission of presence: the same ready urge never fires while the owner is active — absence is the license |
| `test_permission_off_no_expedition` | the den-experiments switch is a real gate |

**All six pass** (54 s of compressed life per run — each test simulates
~150 s of creature time at 120 Hz double-steps).

### Bugs the gate caught (verification earning its keep)

1. **Bootstrap deadlock**: the expedition readiness gate demanded the
   weather toy exist — but the toy only exists after the den opens, and
   the den only opens *because of the expedition*. Fixed: the gate reads
   the persisted world's bench truth when the room has never opened.
2. **Meet-scene replay regression**: adoption retires `den.form`, so every
   post-adoption den open would have replayed the meeting. Fixed: the
   runtime's completion logic honors species-bearing identity.
3. **Play beats starving construction**: perform/recover brain states
   monopolized the resident so the build trigger could never win. Fixed:
   important business preempts — the play loop yields when a build is due.
4. **Cadence-flush position truth** (test honesty, not a bug): positions
   persist on the save cadence, so the restart assertion must close the
   session exactly as shutdown does. The test now closes before reopening —
   and *that* is what production guarantees.
5. **Privacy inheritance proving itself**: the discovery-only universe
   filed nothing because the test harness never wired the permission
   provider — the store refused exactly as designed. The test wires
   permissions exactly as the app does; the refusal behavior is itself
   evidence.

## 2. The compositional grammar — `den/craft.py` (amendment 4)

Blueprints are **composition rules, not scripts**: each declares a
materials recipe, which effect dimensions it exposes, how species hand
and shared history modulate them, and what motifs it can carry. Three
blueprints ship: `weather_machine` (the legacy toy, preserved bit-for-bit
through migration), `constellation_vessel` (carries a traded contour as
drifting light — the memory made visible), `chime_column` (a resonant
amber tower). 20 tests pin grammar invariants: bounded parameters,
species modulation reach, materials as physical truth (bench contents,
not inventory).

Deliberately absent: procedural randomness for its own sake, and a
catalog of scripted surprises. Variation enters through exactly four
doors, all inspectable: species hand, individual drift, shared treasury
(motifs), and accumulated history.

## 3. Objects v2 + migration — `den/objects.py`, `den/store.py` schema 2

- `Invention`: a standing object with blueprint, consumed materials,
  motif, parameters, creation provenance, glow (fed by close company),
  and a generalized effect runtime (`fx(now)` descriptor list the
  renderer consumes generically — no per-blueprint draw functions).
- Legacy weather-toy persists **bit-for-bit**: schema 1→2 migration
  verified byte-identical for a mid-build and a completed world; the
  `assemble_weather` shim keeps the legacy runtime path intact while
  internally constructing the v2 invention.
- `taps`/interaction counters derive from invention state — no
  duplicated truth.
- Bug found in verification: the fresh-den fallback in `runtime.open()`
  discarded migrated inventions when the bench was empty post-build.
  Fixed and pinned.

## 4. The creative mind — `creature/create.py` (16 tests) + `creature/motivation.py` (16 tests)

- `plan_creation`: species crafting channels (bold/subtle effect dims),
  treasury motifs, and creation history produce the plan. Seeded but
  steered — the seed modulo bug that let the rng override species was
  caught in test and fixed.
- `making_readiness` / `expedition_ready`: the creature's own reasons,
  readable as data — `{"urge": ..., "reasons": [...]}` so the Nest can
  eventually show *why*. Requires meaningful moments (milestones +
  firsts — **adoption alone is not enough**), materials on the bench,
  owner idle beyond `MIN_OWNER_IDLE_S`, expedition pacing interval.
- The expedition itself: commute home → open the room → build → the
  `made:` event files `invention` into experience memory with the
  blueprint, motif provenance, and materials — the autobiographical
  record of what it did.

## 5. Stories — `creature/story.py` (12 tests) + Nest surfacing

Template prose, no LLM: each invention can answer *what*, *why now*,
and *where the idea came from* — from the creation record plus the
experience memory's motifs. The Nest Den page gained "What she has made"
and the expeditions toggle; the Trust Ledger gained the mirrored
"Make things while you're away" switch under a new **What it may do on
its own** section — same bridge path as the Den page, one truth.

## 6. Visual qualification (amendment 6)

`docs/vitatrix_inventions_sheet.png` — the three inventions at real den
scale: cloud machine, glowing orrery-vessel with the drifting contour of
light-points, amber bell column. First pass failed the arm's-length gate
(vessel and chime too dim); iterated until three unmistakable silhouettes
read. Compositional variation (parametric warmth/size) visible across
instances.

`docs/vitatrix_build_sheet.png` — the making as filmstrip: scattered
materials → gathered formation → the snap burst → the waking
constellation. Construction reads as a creature making something, not a
UI progress bar.

## 7. Performance

- `_maybe_expedition` evaluation: **0.19 µs/tick** (runs at 0.2 Hz max)
- Effect stepping + descriptors for three simultaneous inventions:
  single-digit µs/frame; the den only ticks while open
- No new per-frame cost on the desktop pet loop beyond the den tick path
- No LLM inference anywhere in the loop — the entire milestone is
  deterministic simulation, seeded but steered

## 8. Test totals

| module | tests |
|---|---|
| test_craft (grammar) | 20 |
| test_inventions (objects v2) | 17 |
| test_creation (creative mind) | 16 |
| test_motivation (expeditions) | 16 |
| test_story | 12 |
| test_milestone (the gate) | 6 |
| **new this phase** | **87** |
| **full suite** | **1054 passed, 1 skipped, 0 failed — 230 s** |

### Bench (pin-era baseline vs Phase 2)

| measurement | baseline | Phase 2 | verdict |
|---|---|---|---|
| core sim step | 0.724 ms | 0.490 ms | no sim-step code changed; machine variance, not regressed |
| STARDUST trail/burst/residue | 0.86/3.36/3.18 ms | 0.39/1.69/1.60 ms | same paths, quieter machine |
| den-scoped new costs | — | 0.19 µs expedition eval; single-digit µs fx stepping, den-tick-only | bounded, off the desktop hot loop |

Plus updated den/continuity suites (legacy assertions re-expressed in
v2 semantics while preserving every guarantee they encoded).

## 9. What is deliberately NOT here yet

- **Restock/expedition-for-materials**: the bench is finite; materials
  arrive through play today. A creature-led gathering loop is a natural
  next phase but not required for the milestone.
- **Treasury breadth**: one contour motif type is carried; the
  constellation replays it. More motif kinds arrive with more shared
  experience types.
- **Owner discovery ceremony**: the moment of *finding* what was made is
  currently the Nest page + the room itself; a dedicated first-notice
  beat is a product decision for Phase 3+.
- Apprentices, evolution branches, connected experiences: later phases,
  untouched here.

## 10. Release-gate self-assessment (G2)

The directive names this phase as *potentially independently shippable*.
Honest status: the slice is **technically complete and qualified** —
persistent autonomous creation, memory-shaped design, species-visible
variation, permission discipline, privacy inheritance enforced inside
the store, visual gates passed, negative space proven. What it lacks for
a true release is polish breadth (one motif type, three blueprints, no
discovery ceremony) — a coherent foundational experience exists; the
owner's call whether it is *exceptional* yet.
