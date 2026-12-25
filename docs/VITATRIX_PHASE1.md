# VITATRIX I — Phase 1 Evidence Report

Identity & Audition. Builds on Phase 0 (`docs/VITATRIX_PHASE0.md`),
branch `vitatrix`.

## What shipped

### 1. The adoption ceremony — the meet scene elevated to identity

- The Den chooser is now the **only** path by which a species is ever
  chosen: `adopt_species()` — one-way by identity design, persisted
  immediately (`creature.save()` at the moment, not at some later
  flush), recorded as the creature's first milestone (`adopted`,
  refs `{species}`), and flushed to the experience memory at once.
- **Two-step confirm**: the first click arms a card in the species'
  own hue ("once more — it keeps"), the second adopts. Arming fades
  after six seconds. Switching between species while deciding is free.
  No accidental single click can write a life. (`test_ceremony.py`)
- **Costume ≠ identity**: `set_den_form` remains the pre-adoption
  temperament-preview path and *never* adopts. Post-adoption the
  costume rack is an honest no-op — "the creature is who it is."
  Adoption retires the costume (`den.form` cleared — subsumed, not
  contradicted).
- **Species supersedes form everywhere**: in `_build_params` the form
  overlay applies only when no species lives; the species palette
  supersedes the form palette in `_apply_form_visuals`; the chooser
  never reopens post-adoption even when the meet replays for joy.
- Copy honesty end to end: "The choice is made once, and it keeps" in
  the ceremony; the Nest den page reads "try a temperament on … the
  real choosing happens in the meeting" pre-adoption and "identity is
  not a costume" post-adoption.
- Visual evidence: `docs/vitatrix_ceremony.png` — rendered live.

### 2. Species as compositional temperament — the precedence resolution

Phase 0's absolute-seed semantics made species invisible wherever the
personality owns a knob — and the personality owns them all. Resolved
to **multiplicative composition around neutral 1.0**, the semantics
the registry's motion channel already assumed:

```
personality / user knobs → species temperament → quick-mode → den form
```

Owner sovereignty is preserved in the sense that matters: relative
ordering and extremes survive exactly (a zeroed knob stays zeroed),
while species temperament stays visible in every channel — "a playful
Piv and a playful Glim remain visibly different animals."
(`test_creature.py`, `test_adoption.py::TestSpeciesSupersedesForm`)

The cast is reconciled: `apply_form_overlay` is now an adapter onto the
species registry — form Que and species Que are the same animal because
they are the same numbers. The duplicated temperament table is gone.

### 3. Species silhouettes — tuned at the render gate

First render: technically wired, visually indistinct — the soft-body
raster smooths ring counts into identical blobs. The amendment-6 gate
did its job. Experimentation found the interaction that reads:
**faceting emerges when shell thickness composes with ring count.**

Final tuned values, verified at `docs/vitatrix_species_sheet.png`:

| species | n_outer | ring_ratio | size_bias | reads as |
|---|---|---|---|---|
| Que | 8 | 1.35 | 1.05 | angular, faceted, decisive |
| Piv | 15 | 1.06 | 0.85 | small, crisp, quick |
| Glim | 13 | 1.22 | 1.14 | grand, smooth, theatrical |

Physics soak: 60 s aggressive stimulation per species geometry — all
finite, in-bounds, sane velocities. Owner sovereignty: a hand-set
`creature.particle_count` overrides species geometry; species size and
shell compose multiplicatively with the owner's size knob.

### 4. The continuous individuality layer — drift

The experience memory becomes *read* for the first time:

- `DRIFT` channel table in `diffy/experience/model.py` — data-driven,
  bounded, compositional. Channels: expressiveness (duets/echoes),
  curiosity (discoveries), shyness (pets/homecomings drain it),
  maneuver cooldown (play shortens it), activity (shared games warm it).
- `tanh(count/pivot)` saturation: early experiences shape most,
  leans cap at ±10–25% per channel, nothing runs away, and every
  direction is **growth, never punishment**.
- First real use of the migration framework: experience store schema
  1 → 2 adds the drift baseline (empty — the truth of every old file).
- `reset_drift()` re-zeros development **without erasing a single
  memory** — the life lived becomes the new neutral; the configured
  personality shows exactly (`test_reset_restores_neutral_exactly`
  proves bit-neutral multipliers). `forget()` clears the baseline too.
- Params rebuild on every landed moment (rare by design) — development
  is live, not a restart ritual.
- Trust Ledger: "Who it is becoming" section renders per-channel leans
  in plain words with evidence counts, plus "Restart its development"
  with an honest confirm.

### 5. The divergence probes — acceptance, measured headlessly

`tests/test_divergence.py`: identical seeds, identical scripted cursor
stimuli — every behavioral difference attributable to configuration
alone.

- **Matrix measurable**: species occupy time measurably differently in
  every pairing (state occupancy, maneuver, transition metrics).
- **Directional honesty**: single-seed reads are noise-dominated
  (chaotic sensitivity); species effects are asserted as seed-pooled
  mean occupancy. Piv lives in curiosity-driven states significantly
  more than Que or Glim across seeds 5/11/23 — exactly the engineered
  character.
- **Individuality**: two fresh Pivs replayed with different scripted
  lives (play-heavy vs discovery-heavy) diverge parametrically through
  the real pipeline AND behaviorally in probes; play-replayed initiates
  at least as many maneuvers as fresh across seeds.
- **Reset exactness**: bit-neutral multipliers after reset.

## Honest limitations — what Phase 1 is not

- **Silhouette applies at construction.** Adoption reshapes temperament,
  palette and behavior live, but ring geometry refines at next launch.
  A live body reformation (thematically the transformation beat) is
  Phase 4 ceremony work; documented, not hidden.
- **Voice texture, curiosity-engine taste weights, crafting affinities**
  are registry-seeded but not yet consumed by their subsystems — the
  divergence matrix is already strong without them; they wire in
  Phases 2–4 when their consumers exist (creation grammar, richer voice).
- **The audition venue is the Den** per the directive. Unadopted
  existing users discover it through the Trust ledger line and the den
  page; a desktop-level invitation moment is a product decision for the
  owner, not an engineering default.
- **Species permanence** is machinery-enforced (adopt is one-way);
  re-audition replays for joy but never re-chooses. Escape hatch is
  total data-folder reset, same as every other store. Flagged as an
  open product decision if the owner wants a kinder recourse.
- Probe cost: the divergence suite is ~65 s of the suite total — the
  price of behavioral evidence; intentional.

## Fingerprint and regression status

- All five rng anchors bit-identical (unadopted path is a strict no-op:
  species None → no overlay, default geometry, neutral drift).
- Adoption paths covered by `test_adoption.py` (14), ceremony by
  `test_ceremony.py` (4), drift by `test_drift.py` (11), divergence by
  `test_divergence.py` (5) — 34 new tests plus 20 creature-registry
  tests updated to the compositional semantics.
- **Full-suite result: 967 tests passed, 1 skipped, 0 failed — 155 s**
  (831 pre-VITATRIX + 136 added across Phases 0–1).
