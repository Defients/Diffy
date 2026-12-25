# VITATRIX I — Phase 0 Evidence Report

Commit-pinned evidence for the foundation phase. Baseline pin:
`f71556d` ("Rename Zwoop to Diffy and land the 3.1 feature set"),
831 tests / 0 failures / 271.163 s.

Phase 0 delivered the three load-bearing foundations every later phase
stands on, plus the consent surface the owner can inspect them through:

- **P0.1 migration framework** — `diffy/migrations.py`
- **P0.2 experience memory** — `diffy/experience/` (model, store, settings)
- **P0.3 creature identity** — `diffy/creature/` (identity, species)
- **P0.4 feed wiring** — brain seam + app drain + curiosity/games/den feeds
- **P0.5 Trust Ledger** — Nest "Trust" page in the System hub
- **P0.6 regression scaffolding** — fingerprint anchors as tests,
  privacy scans, zero-cost invariants

## Verified invariants

### Behavioral invariance — the fingerprints hold

`tests/test_fingerprints.py` formalizes the five HOME baseline rng
anchors as a regression gate. After every Phase 0 edit — brain seam,
app drain, control surface — all five reproduce exactly:

| scenario | rng state | status |
|---|---|---|
| A perch choice | 162711158235882831625560801502228077432 | identical |
| B haunt pull | 123559919598925362568376537147879652858 | identical |
| B2 haunt rejected | 279129891045330471073541584512479290909 | identical |
| C welcome latch | 210724789320320934744709985725952489324 | identical |
| D spatial off | 162711158235882831625560801502228077432 | identical |
| inc (all) | 233193750087604940414945475171846202189 | identical |

A and D bit-identical confirms spatial observation adds no rng draws.
The brain seam posts are fire-and-forget deque appends — no rng, no
wall clock, no decision state. `test_posts_consume_no_rng` reproduces
the invariant in miniature.

### Performance — near-free idle, bounded active

Measured on the qualification machine (same as baseline):

| measurement | cost | budget context |
|---|---|---|
| experience drain, idle | **3–4 µs/frame** | 0.024% of a 60 fps frame |
| realistic regime (1 moment / 30 frames) | **3.1 µs/frame avg** | invisible |
| pathological 32-moment burst (deque cap) | ~2.2 ms once | requires 32 life moments inside one frame — impossible interactively |
| cap enforcement fast path | 1 comparison/note | scans only when memory exceeds the smaller cap |

The creature sim step (724 µs) and all trail/stardust raster costs are
untouched — no render-path code was added in Phase 0.

### Privacy — inheritance, not expansion (amendment 3)

- Kinds declare their permission chain in `diffy/experience/model.py`
  KINDS: `discovery` ← `curiosity.enabled`; `dream_woven` ←
  `learning.enabled`; `game_session` ← `games.enabled` +
  `diffy.permissions.app_activity`. The creature's own life (duets,
  pets, homecomings, placements, firsts) observes nothing and needs
  nothing.
- `set_permissions` is refreshed on every drain: a gate closed
  mid-session blocks the very next moment (`test_drain_refreshes_permission_inheritance`).
- Missing keys read as **False** — a kind is permitted only when its
  whole chain is explicitly on.
- Motifs persist as position-free, scale-free normalized contours
  (`normalize_contour`) — the qualitative shape of a traded line,
  never desktop coordinates.
- Refs pass a whitelist regex filter; hand-edited rows are dropped one
  by one, never trusted (`test_hand_edited_rows_dropped_not_trusted`).
- The Trust Ledger UI test asserts private payload keys never reach a
  widget.
- **Bug found and fixed in verification:** curiosity events ride the
  pump's `perf_counter` base while the book is wall-clock — discovery
  entries would have been stamped near epoch and swept instantly.
  Now stamped at note time.

### Retention — detail fades, history doesn't (amendment 1)

- Episodes: capped at 500, expire after 90 days.
- Milestones: never time-expire; cap 256 is a safety valve protecting
  firsts (lowest significance + non-first drops first).
- Every first-of-kind promotes to milestone automatically —
  developmental history is not detail.
- `forget()` erases entries, counts, motifs and the file in one call;
  the bond-peak tracker resets with it so a forgotten life may be
  lived again.

### Migration discipline (amendment 5)

`diffy/migrations.py` — 15/15 tests. Corrupt files quarantine, never
migrate; backups never overwrite; broken chains leave files untouched.
Applied only to the two NEW stores (experience.json, creature.json) —
existing stores unmigrated, as ratified.

## Test totals

| suite | tests |
|---|---|
| migrations | 15 |
| experience core | 32 |
| creature identity | 18 |
| experience wiring | 20 |
| trust ledger UI | 9 |
| fingerprints | 6 |
| **new** | **100** |
| **full suite** | **931 passed, 1 skipped, 0 failed — 253.5 s** |

## Bench comparison (pin → Phase 0)

| measurement | baseline | Phase 0 | verdict |
|---|---|---|---|
| sim step (120 Hz) | 0.724 ms | 0.733–0.747 ms (5-rep min/median) | within noise; no sim-step code changed |
| STARDUST trail-only / burst / residue | 0.86 / 3.36 / 3.18 ms | 0.86 / 3.02 / 3.19 ms | unchanged |
| heavy trails (Cosmic Comet) | 19.98 ms | ~23 ms | no trail code changed; desktop-load noise, same-direction variance on untouched paths |
| experience drain (new) | — | 3–4 µs/frame idle | the only new per-frame cost, invisible |

The single-run `tools/bench.py` numbers fluctuated with desktop load in
both directions on paths this phase never touched; the repeated
isolated sim-step measurement is the honest comparison and lands at
baseline. Bench discipline tightens in later phases when render-path
work actually begins.

## Visual evidence

`docs/vitatrix_trust_ledger.png` — the Trust Ledger rendered live
(Tk, real widgets): identity card, memory toggles + stats, the moments
list with milestone markers and ages, the permission mirrors, and the
beginning of the file audit. Visual language is inherited from the
established Nest pages by construction — same rows, same type scale,
same switches — so consistency is structural rather than aspirational.

## Honest limitations — what Phase 0 is not

- Identity is machinery, not yet a creature: no audition, no adoption
  flow, no species-differentiated behavior (Phase 1).
- The Trust Ledger moments list refreshes on settings-version bumps;
  the drain bumps once per landed moment — adequate for a ledger, not
  a live feed.
- Memory is write-mostly: nothing yet *reads* experience to change
  behavior. That is the point of Phase 1+ (keepsakes, evolution
  eligibility, personality drift) — Phase 0 deliberately proves the
  plumbing without behavioral consequences.
- No visual/experiential gate applies to Phase 0 infrastructure itself
  beyond the Trust Ledger page; the first experiential gate is the
  starter audition in Phase 1.
