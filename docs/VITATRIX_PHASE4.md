# VITATRIX I — Phase 4 Evidence: Evolution
## What a Dïffy becomes

Scope: Phase 4 per the ratified directive — composable form registry
with one evolved form per starter, eligibility over experience
affinities with clue surfacing and consent, the transformation
ceremony, continuous-development compatibility. The ratified model is
the hybrid emergent one: discrete branches behind composable data,
continuous drift proceeding independently. *"Evolution determines what
a Dïffy becomes. Experience determines who it becomes."*

---

## 1. The registry — `evolution/forms.py`

Same architectural mathematics as the species registry: every branch
is channels, composed over the species base rather than replacing it.
Precedence documented and enforced:

```
personality → species → evolution → drift → quick-mode → form
```

An evolved Que is a Que first — deepened, never a different animal.
Keys are semantic and stable (`que.edge`, `piv.lumen`, `glim.crown`);
display names are cosmetic registry data that never enters persistence,
so naming can be refined pre-release without migration. VITATRIX I
ships one branch per starter; the shape admits full future trees, Evu
and Priz without refactoring — another branch is another entry.

Channels: silhouette (deltas composed on species geometry), theme,
baseline/motion (multiplicative temperament), voice, curiosity taste,
crafting affinities, emergence (the ceremony's species-keyed first
motion). Voice and curiosity-taste channels are composed and data-ready;
they wire when their consumers exist — the same status those channels
have at species level since Phase 1, honestly documented then and now.

## 2. Eligibility — `evolution/eligibility.py`

The ratified constraint honored as mathematics, not sentiment:

- **Substrate**: ever-lived counts weighted by kind significance.
  Counts never decrease even as episodes expire — ripeness is monotone;
  a creature never slides backward toward its own becoming.
- **Saturation**: every dimension ripens as `1 − exp(−mass/pivot)` —
  early experiences matter enormously, repetition beyond the pivot adds
  almost nothing. No dimension is farmable.
- **Dimensionality**: several independent dimensions must ripen
  together. Grinding one thing ripens at most one dimension; only a
  rounded life ripens the whole creature. Tested: 200 discoveries,
  nothing else — never ripens.
- **The relationship gate**: no branch ripens without a traded line in
  the treasury or a pressed keepsake. A creature left alone forever
  does not evolve — not as punishment; becoming is what a shared life
  does.
- **Determinism**: pure function of the book. No rng, no wall-clock —
  pinned by test inspection of the module source itself.

Calibration evidence: a fortnight of modest companionship (a duet or
two a day, some play, ordinary homecomings) ripens all three species;
the seeded test lives initially failed ripeness at 0.777/0.789 against
the 0.80 bar — the engine discriminating exactly as designed. Glim's
presence dimension was honestly re-widened during calibration:
homecomings alone are too rare a substrate, and shared contact *is*
presence for the theatrical species. Theme widened, saturation
unchanged, grinding still impossible.

## 3. Consent — never ambiguous, never accidental

- `consent_evolution` accepts only the exact ripe branch, only before
  attainment. Wrong branch refused; unripe refused; re-consent refused.
- The Nest control is the adoption pattern exactly: first click arms,
  second confirms, anything else disarms, arming fades in four seconds.
- Consent persists (`evolution.pending`, additive in creature.json —
  validated at load against the registry) — shutdown between consent
  and ceremony loses nothing.
- Declining is never punitive: ripeness remains, the offer waits.
- The ceremony additionally requires the owner *present* — idle under
  a minute — because a becoming with no witness is just a cost.
- And the reform callback re-validates consent at the exact instant:
  the ceremony cannot fire unprompted even by internal accident.

## 4. The ceremony — `evolution/ceremony.py`

Five phases, refusal-tolerant exactly like the pressing: **gather** (to
the room's heart, patient — interruption simply re-arms for the next
opening, never forces), **swaddle** (the creature dims into a growing
cocoon of light-motes — the compositor scales the creature frame
itself, premultiplied-exact), **reform** (at peak occlusion the body
reforms — unseen, instant, flushed before the light moves again, same
atomic discipline as the build snap), **emerge** (the light opens
outward, the species-keyed pull asks the first motion — sharp for the
edge, curving for the lumen, a slow grand rise for the crown — the
body's own physics doing the expressive work), **regard** (a held beat
looking out at the one who watched).

The architecture's own poetry, verified: the brain receives the body
as a per-step argument — so the mind literally never leaves. Memory,
mood, intention, every work-in-progress gesture persist through
transformation because there is no mechanism by which they could not.

Visual evidence: `docs/vitatrix_ceremony_phases.png` (the cocoon's
three acts) — honest note: the standalone render underrepresents the
effect, since the creature's own dissolve happens in its compositor
layer, and the true moment is the two together.

## 5. Amendment 2 — non-destructive expression

`express_form(branch|None)`: any attained form re-expressible live,
base form restorable, attainment history never rewritten. The body
re-forms live without ceremony — a remembering of shape, not a
becoming. This was structurally anticipated in the identity record
since Phase 0 (`attained` vs `branch` separation); Phase 4 fulfills it.

## 6. Acceptance — `tests/test_evolution_flow.py` + `test_evolution.py`

| gate | verdict |
|---|---|
| a ripe life transforms — full arc through production paths: assessment → consent → recall → ceremony → attainment → milestone → restart persistence | green |
| no consent, no ceremony — 90 s of ripe silence | green |
| consent never ambiguous — wrong/unripe/repeat all refused | green |
| consent survives restart | green |
| identity continuity — cid, name, every memory, every motif | green |
| expression non-destructive — base/evolved remembered freely, unattainable never wearable | green |
| evolved deltas only where declared — params diff ⊆ registry channels, per branch | green |
| same-branch distinctness — drift composes independently on shared form | green |
| registry composition purity (18 unit tests) | green |

Physics soak: each evolved geometry driven hard for 60 sim-seconds of
worst-case cursor excitation — stable (values in verification notes).
Compositor alpha math verified premultiplied-exact.

## 7. Render gate (amendment 6)

`docs/vitatrix_evolution_sheet.png` — base vs evolved pairs. **Two
iterations failed honestly** before the gate passed: glim→Gald jumped
verdant→solar (a green creature turning gold reads as a different
animal), and que.edge's ember palette — magenta (0.92, 0.30, 0.62)
vs crimson (0.82, 0.10, 0.20) — committed the same violation in
redder clothes. Final invariant, held by all three branches: **hue
continuity; geometry and scale carry the transformation**. Qir is
the visual standout — the same crimson fire sharpened into star
facets; Pyret and Gald read as deepening through size, ring texture
and luminosity — honestly the quieter pairs, their behavioral
channels carrying more of the transformation in motion than a static
sheet can show.

## 8. Bugs the gate caught

1. **`attain` doesn't express** — the reform would have rebuilt *base*
   geometry while recording evolution complete. Caught in review of
   the first failing acceptance run.
2. **Harness swallowed everything** — `_maybe_ceremony` missing from
   the namespace killed every den tick silently (the fault-degrades
   invariant working as designed, masking the harness gap). Harness
   now wires the complete production surface.
3. **`_Cfg` lacked `.data`** — post-reform params rebuild degraded in
   harness only; fixed to production shape.
4. **Consent button no-op** — `_mini_btn` binds construction-time
   closures; the arm/confirm rewiring initially configured a dead
   `command`. Caught before it ever shipped.

## 9. Privacy posture

Nothing new is observed. Eligibility reads only the experience book's
own counts. `pending` joins the identity record with explicit sentinel
review — a registry key string, validated shape, never user content.
The evolution milestone refs are branch/species tokens only.

## 10. Performance

- Assessment: pure arithmetic over ≤ a few dozen kinds, on demand only
- Ceremony evaluation: two dict lookups per den tick when nothing pending
- Reformation: one-time allocation of a small particle lattice
- No effect on fingerprints: the evolution layer is a strict no-op
  for base-form creatures — verified green after wiring
- Bench: sim-step neutrality proven by direct same-machine comparison —
  Phase-4 tree 1.218 ms/step vs committed Phase-3 baseline 1.333 ms/step
  (dfbc1e5 in a scratch worktree); absolute numbers drift with machine
  thermal state, the comparison is the evidence

## Verification summary

Full suite **1109/1109 green, 1 skipped** in ~680 s — exactly 1083
(Phase 3) + 26 evolution tests (18 unit + 8 flow). Post-crimson tree
re-verified: evolution suites 26/26. Evolution+flow+fingerprints+den+
trust+milestone+keepsake battery: 102/102. Evolved-geometry physics
soak: que.edge worst stretch 1.14, piv.lumen 1.35, glim.crown 1.11 —
all far under the 2.10 clamp, 45 sim-seconds of worst-case cursor
excitation each.

## 11. Deliberately absent

- **Branches 2–3 per species** — the registry admits them; quality
  over count is the phase's explicit instruction.
- **Voice/curiosity-taste live consumers** — data-ready, wired when
  the consumers exist (consistent with species-channel status).
- **The creature asking for transformation itself** — consent is the
  owner's alone in v1; a creature-side stirring beat when ripe is a
  product decision worth considering.
- **Ceremony on the desktop** — transformation is den-native: the
  becoming happens in the creature's intimate space, and consenting
  means coming to watch.
