# VITATRIX I — Phase 5 Evidence: Apprentice Genesis
## The little one who moves in

Scope: Phase 5 per the ratified directive — one reference apprentice
selected from the Zi/Lu/Bo design identities with a documented decision
record; a reusable multi-actor substrate (den-native minor actors,
lightweight bounded minds, shared physics, per-actor budgets, hard cap);
object ownership, carry/transfer, and tool acquisition/use; mentorship
progression observe → imitate → assist → one collaborative construction;
persistent identity, development, relationship history; entertaining
fallibility that never obstructs. Acceptance: the owner-observable
mentorship scenario replays deterministically headless, budget proof,
resilience when the apprentice is absent or departs.

The decision record is `docs/VITATRIX_P5_DECISION.md`: **Zi**, the
small mineral-minded one, chosen because his obsession (crystals) gives
the mentorship loop its concrete subject matter, his eagerness gives
the fallibility its physics, and his scale makes the visual hierarchy
unanswerable — nobody ever wonders which creature is theirs.

---

## 1. The substrate — `den/actors/`

The directive forbade a second companion; the architecture makes the
forbiddance structural rather than conventional. `Sim` is inseparable
from a full `Brain`; the apprentice therefore never instantiates one.
`actor.py` composes a `SoftBody` (9 particles, ~0.46 scale) directly
with `mind.py` — a utility-arbitration loop of perhaps twenty states'
worth of honest wanting: idle, follow, observe, rest, fetch, carry,
harvest. What he cannot do is most of what a mind is: no perception
pipeline, no regard object of his own depth, no memory, no language,
no moods that outlast the hour. What he *can* do is want things in
order, commit to errands with hysteresis, look at what interests him,
and sometimes drop what he carries.

The reduced mind is nonetheless inspectable as data — `mind.why`
carries the arbitration scores each step, so the Nest and tests can
ask what he thinks he is doing.

**The hard cap is structural.** The runtime holds exactly one
apprentice slot; multi-apprentice dens would need a collection that
does not exist. The multi-actor sim total is therefore bounded by
construction, not discipline. And the visual hierarchy is measured,
not hoped: ring radius 17.4 px against the companion's 52.0 — a ratio
of 0.33. Nobody ever wonders which creature is theirs.

### The cadence decision

Cost measurement found the honest truth about soft bodies: step cost
is dominated by per-step fixed overhead, not per-particle math —
Zi's 9-particle body cost 293 µs/step against the companion's
13-particle 469 µs. Particle reduction alone could never reach the
directive's quarter-companion bar. What smallness honestly licenses is
*temporal* reduction: his motions are slow and large-relative-to-body,
so 60 Hz resolves them fully where the companion needs 120 Hz. The
cadence halving is a physical argument, not a corner cut, and the soak
proves the stability cost is zero (§6).

Measured on the final configuration:

```
apprentice per-step (60 Hz cadence):   ~470 µs, mind share ~46 µs
companion per-step (120 Hz cadence):   ~979 µs
per-second ratio: (470×60)/(979×120) ≈ 24%
frame-side tick cost incl. view assembly: 634 µs — inside the
    sub-millisecond budget
absent-apprentice tick cost: ~1 µs (one truthy check — enforced)
```

The acceptance suite enforces ratio < 0.30 as regression insurance.

## 2. Objects: ownership, carry, tools, outcrops

`den/objects.py` schema 3 (migration additive — proven bit-for-bit in
`test_apprentice.py`, and additionally verified against a copy of the
real user den.json: the schema-2 world with its chime column and its
pressed keepsake migrates with every row bit-identical, real file
never touched): pieces gain `carried` state; `Tool` and `Outcrop` are
new persistent world citizens. Carried pieces stand down from
physics — what small hands hold, the room does not slide.

**The snap-honesty fix.** `ToyWorld.assemble()` historically consumed
every loose piece atomically — correct in a one-creature world, wrong
once hands exist. Now the snap consumes only pieces physically present
at the bench (`participants=` filter, computed by the builder from the
assembly point): a piece Zi is carrying across the room survives the
transformation still in his hands; a piece he carried *into* the
formation truly joins the making and is counted as delivered — the
runtime reconciles his empty hands before provenance is judged, so
honesty flows in both directions. `assisted_by` is written only for
pieces a small body truly carried. The negative space is tested: no
apprentice, no provenance — ever.

**The economy loop closes fully**: outcrop struck (integrity depletes
honestly) → ore piece spawns where it fell → he carries it to the
bench → bench stock for future makings. Spent veins occasionally open
anew on den openings — seeded, cap two, most openings nothing happens:
stone is patient, and a new vein is an event in a long life, never a
faucet.

## 3. Mentorship — `den/mentorship.py`

The progression is the directive's own, and each gate is load-bearing:

```
observe:  teachable moments (line-work, making, play, stillness)
          accumulate mass while he watches — gaze interest high,
          fidgeting proportional to restlessness
imitate:  mass ≥ 20 unlocks the urge: in quiet moments he walks to
          the invention and taps it — the same interaction he watched
          the master perform, attempted by small hands (45–110 s
          cadence, never while busy)
assist:   one completed imitation + mass ≥ 45 opens the build to him:
          1–2 nearest pieces claimed at gather, carried by his body
collaborate: pieces he truly delivered shape the invention and the
          creation record carries `assisted_by: zi` forever
```

The mentorship director watches both creatures; neither is ever
controlled by the owner or scripted by the other. The teachable-moment
interface is shared vocabulary, not shared state.

**Experience integration**: `apprentice_arrived` (milestone) and
`build_assisted` (episode — first is a milestone by the store's own
firstness rule) enter the companion's autobiography. The life remembers
that the little one came, and what they made together.

**Nest surfacing**: the Den page gains "The little one" — his name,
his stage in owner language ("watching everything" / "trying little
imitations" / "lending small hands"), what he studies, veins worked,
builds helped, and — honestly — small things dropped, picked straight
back up.

## 4. Fallibility as physics

The fumble is a Poisson hazard: per-step probability rate·dt, where
rate scales with speed and inversely with carry skill — so sustained
speed means sustained exposure, a careful slow carry is genuinely safe,
and practice genuinely helps. When he drops: the piece rolls with small
honest momentum, he is mortified for half a beat, and the dropped piece
becomes the errand again immediately. The comedy is physics; the rate
is temperament; the mercy is skill.

**Never obstructs** is architectural, not behavioral: the PATIENCE
window (0.62 of gather) releases any undelivered claim back to the
mentor's scripted glide — the build cannot be late because of him.
And he never collides with the companion: the soft bodies do not
couple, so obstruction is impossible by construction. (Honest
limitation: they can visually overlap in passing — the meet actors
set this precedent; physical comedy of bumping awaits a future phase.)

## 5. The acceptance suite — `tests/test_apprenticeship.py`

Eight tests, all green, including the directive's own gates:

- **the little one learns by watching** — sixty seconds of companion
  life is material to study, and some of it lands
- **replay is deterministic** — identical seeds produce identical
  development records (learning, not weather)
- **collaborative construction is honest** — the full arc in one run:
  `apprentice_joins_the_build` → `apprentice_carried_one` →
  `apprentice_delivered` → `made:chime_column` with
  `assisted_by: zi` in the creation record
- **no assistance without the little one** — the negative space
- **development persists across sessions** — harvests, observation
  mass, fumbles all survive close/reopen
- **absent apprentice costs nothing** — ~1 µs/tick enforced
- **corrupt record degrades to absence** — the room opens, the
  companion is fine; a vandalized record is not a departure (the
  record itself is never erased by absence — accidental amnesia is
  impossible by construction)
- **budget** — per-second ratio enforced under 0.30

Plus `test_apprentice.py` (16 unit tests): arbitration honesty,
hysteresis, rng independence (no shared streams — determinism is
structural), snapshot render contract, schema migration bit-for-bit,
record normalization, privacy shape (fractions and enums only).

## 6. Physics soak

Worst-case excitation at production cadence (60 Hz), three seeds,
three minutes each: rapt observation of a fast-moving companion,
teachable focus whipsawing, harvest strikes. All finite, all in-bounds,
max speeds bounded (364 px/s peak under 450 px/s excitation — hurrying
eagerly after the master, never explosive).

## 7. What the tests caught (the honest bugs)

- **SCHEMA was never bumped** — the 2→3 migration existed but was
  unreachable; the migration test caught a constant nobody remembered.
- **`maybe_imitate` was never called** — the imitate stage was dead
  code; integration review, not tests, caught it. Now wired.
- **The fumble probability was near-certain** — rolling per-step
  against accumulating risk. Corrected to honest Poisson semantics.
- **Harvest never fired** — loyalty protected mere idleness; the
  absence of commitment is not a commitment.
- **The first-watch event could never fire** — latch/accumulation
  ordering. Fixed.
- **Rest pacing was inverted** — duration re-rolled every step.
- **The snap ate pieces out of small hands** — §2.
- **`assist_note` hardcoded "zi"** — registry abstraction restored.
- **Spent veins resurrected on reopen** — the seeding ran on
  reconstruction, not just first arrival; caught in pre-commit review,
  pinned by regression test.
- **A stuck-piece hazard that wasn't** — audit found carriage is
  session-scoped by design (serialization drops it); pinned anyway,
  because the design saved us silently and silence is exactly what
  regression tests are for.

## 8. Honest limitations

- One apprentice species exists (Zi); Lu and Bo are design-space only.
  The substrate is reusable — the registry is the point.
- He never truly departs — absence resilience is tested, but a
  deliberate departure arc (and what it would mean) is undesigned.
- No collision coupling with the companion — visual overlap possible.
- Imitation is concrete but narrow (invention taps); he does not yet
  copy line-work or play bows.
- The harvest strike rhythm is eager-rapid (~1.5 strikes/s in range) —
  characterizationally correct for Zi, experientially untuned against
  real watching. Vein yield is small by design, so the economy stays
  honest regardless.
- Tool use is real but abstract at one seam: the pickaxe is owned,
  persistent, arrives with him, and gates nothing — harvest strikes do
  not yet require it in hand, so it rests at the bench while he works
  the vein. The object system honestly supports tools (ownership,
  carry state, persistence); the physicality of *wielding* is the
  documented next refinement, not a hidden fake — nothing in the room
  claims the pickaxe is what strikes.
- Species/evolution form no bearing on mentorship yet — an evolved
  companion teaches identically. Whether Qir should teach differently
  than Que is a real design question, deferred with the question
  documented.
- Multi-monitor den moves: the apprentice re-roots with the rect —
  correct by construction, but visually untested on real hotplug.

## 9. Verification

- **full suite: 1134/1134 green** (exit 0, skipped=1 as historical) —
  exactly 1109 + 25 new at run time. Two further regression tests
  (spent-vein resurrection, session-scoped carriage) were added during
  the run along with their one-line runtime fix; the final tree totals
  **1136** (1109 + 27), and every test touching the changed files was
  re-run green against it: test_apprentice 18/18, test_apprenticeship
  9/9, test_den 50/50, test_inventions 17/17.
- milestone gate 6/6 green with the apprentice present in the world —
  the strongest form of the slice: the product as it now is
- keepsake/evolution flows 13/13 green; fingerprints 6/6 — the
  companion's rng streams bit-identical, his world untouched
  (structural: zero diff in diffy/sim, diffy/render, diffy/creature)
- bench neutrality: cadence work touched nothing in the companion path;
  the apprentice cost is additive and bounded as measured in §1
- coordinate honesty verified end-to-end: persisted den-local fractions
  restore exactly across close/reopen; privacy sentinel updated with
  the reviewed apprentice-record shape; real-user schema-2 den migrates
  bit-for-bit (copy-tested, real file untouched)
