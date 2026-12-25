# VITATRIX I — Phase 3 Evidence: Keepsakes
## Shared moments, crystallized

Scope: Phase 3 per the ratified directive — shared-experience
crystallization, discovery surfaces, memory painting v1. The contract:
*a scripted shared experience yields a keepsake within bounded time
without user prompting; keepsakes persist/reload/migrate; they never
duplicate or spam; the owner can decline/discard; total object counts
bounded.*

---

## 1. What a keepsake is — and is not

Ontology held honest throughout: inventions are **conceived and built**
from materials; keepsakes **precipitate from experience**. They consume
nothing, are never planned, and never compete with construction — the
pressing yields to any pending or running build, always.

- One moment yields at most one keepsake, ever — the experience entry
  id is the uniqueness key, making duplication *structurally
  impossible* rather than merely unlikely (`den/keepsake.py`).
- Eligibility is a pure function of the entry: duets qualify only when
  a line was actually traded (the contour is the texture); discoveries
  only as firsts; homecomings unconditionally (the upstream latch
  already makes them rare); game sessions past the length of a shared
  evening. Everything else is not keepsake material.
- Bounds: 20 h cooldown between pressings (first-of-life exempt),
  hard cap of 12, frequency further limited by the moments themselves.

## 2. The pressing — `den/pressing.py`

Not construction: approach, stillness, the arrival, a lingering regard.
~9 seconds versus the build's ~40. Refusal-tolerant guidance exactly
like the BuildDirector; stillness accumulates with genuine nearness and
decays with absence — interrupted recollection resumes rather than
resetting. The arrival flushes persistence immediately, same atomic
discipline as the build snap.

### Bug the acceptance suite caught

The first implementation read `brain.body.center` — but the Brain has
no body. Proximity silently evaluated False forever; the pressing would
have looped approach/still eternally without ever completing. The
headless acceptance scenario caught it in one run. Fixed by passing
the body center from the runtime, which owns both — and the stillness
logic was rewritten as an accumulator in the same pass.

## 3. Memory painting v1 — `den/painting.py`

The texture is derived, never invented: same moment, same painting,
forever. Two geometry sources in priority order:

1. **The traded contour itself** — compressed into the object's small
   frame, drawn as a thread of light-links so the line reads as a
   line. The keepsake of a duet literally bears the duet.
2. **Sigil-form arrangements** for the other kinds — rings for
   homecomings, scatter constellations for discoveries, sundial arcs
   for game sessions — deterministic per entry, kin to the glass
   impressions vocabulary but physical and persistent.

Hue is the moment's own family color with a bounded per-entry nudge —
fifty homecomings are recognizably one family, never twice the same
rings (pinned in test).

## 4. Discovery surfaces

- **The show-off**: an unshown keepsake earns one brief regard while
  the creature is home — the creature's own attention language
  (`attend`), never concurrent with builds or pressings. Crucially
  **presence-gated**: a new provider tells the room whether the owner
  is near (idle < 60 s); a discovery surface with no audience is just
  a cost. The `shown` flag persists — shown once is shown forever.
- **The Nest**: "What the moments became" lists each keepsake with an
  honest origin phrase — *a keepsake of the lines you traded back and
  forth — 3 days old*. Rendered capture: `docs/vitatrix_nest_den.png`.
- **Let go**: each keepsake carries a small affordance. Discarding
  removes the object and records the entry id in `keepsake_released`
  (bounded, normalized through the store) so the moment never
  re-crystallizes — *letting go of the object is not forgetting the
  moment*: the memory itself stays in the book.

## 5. Visual qualification (amendment 6)

`docs/vitatrix_keepsakes_sheet.png` — the forms at den scale; zoom
inspection during iteration. First iterations **failed the gate**
(nearly invisible specks); three passes later the objects read as
golden-rimmed memory globes — a unified precious family visually
distinct from the machined inventions, with the painting legible when
attention leans in and a glow dynamic range that breathes with
company (proximity-fed, smoldering when the room is empty). True-scale
room composition verified against the inventions: findable, precious,
not competing with machines.

The arrival itself: `docs/vitatrix_pressing_arrival.png` — the
object crystallizing over the stillness beat, dim to fully present.

## 6. The acceptance — `tests/test_keepsake_flow.py`

| test | verdict |
|---|---|
| a traded line becomes an object — full arc through production paths, texture is the contour, milestone filed, exactly one event | green |
| persists across restart — position, origin, texture identical after close/reopen | green |
| the moment is never offered twice — isolated from the cooldown by backdating; holds across reload | green |
| a lineless duet never crystallizes — the negative space of meaning | green |
| placement respects the room — lattice inside bounds, no overlaps, save roundtrip | green |
| all six Phase 2 milestone tests | still green — pressing coexists with builds |

Plus `test_keepsake.py` (16) and `test_painting.py` (8) pinning
eligibility purity, selection bounds, object honesty, derivation
determinism and bounded variation.

## 7. Privacy posture

Nothing new is observed, anywhere. Crystallization reads only the
experience book; a moment that was never permitted in simply does not
exist. Game sessions enter only behind `games.enabled` +
`app.activity`; discoveries behind `curiosity.enabled` — inheritance
already enforced inside the store at filing time (amendment 3, Phase
0). The keepsake milestone filing is own-life, always permitted.

## 8. Performance

- Provider evaluation cadence-gated at 0.25 Hz, microsecond cost, den-tick only
- Keepsake glow loop measured: worst case (12 keepsakes, cap reached,
  body standing among them) **2.92 µs/frame** for the entire toy step
- Render measured: full den frame with 3 composited keepsakes
  239 µs — inside a 16 ms frame budget, and the den only renders
  while its window is open; the desktop pet hot loop is untouched

## 9. Deliberately absent

- **Keepsake kinds beyond the four qualifying kinds** — pet/placement
  are too frequent to be momentous; echo/dreams await their own
  texture vocabulary.
- **Owner-discovery ceremony** beyond the show-off regard — a
  first-notice beat when the owner returns remains a product decision.
- **Glass-impression linkage** — memory painting v1 uses the sigil
  vocabulary but impressions themselves stay session-scoped, exactly
  as before.

## 10. Migration note (amendment 5)

No schema bump: keepsakes are a purely additive key under `toy`, and
`keepsake_released` a bounded additive top-level key — both absent in
old saves, both defaulted by normalize. A no-op stamp migration would
have been churn; the structural requirement test is whether old data
loads truthfully into new code, and it does — an old den simply has
no keepsakes yet.
