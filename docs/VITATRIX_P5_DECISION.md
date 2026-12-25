# VITATRIX — Phase 5 Entry Decision Record
## Reference apprentice selection: Zi / Lu / Bo

Status: **decided — Zi**, at Phase 5 entry, per the directive's open
decision: *"reference apprentice selection (Zi/Lu/Bo — decision record
required at Phase 5 entry)"*. Selection criteria are the directive's
own: *architectural fit and entertainment potential*.

The names arrive without descriptions — they appear nowhere in the
codebase or the directive beyond the list itself. The identities below
are designed here, honestly, as the candidates they were always meant
to be. They remain valid future apprentices; the substrate built in
this phase is identity-agnostic.

---

## The candidates

### Zi — the eager one
Quick, excitable, first to arrive, vibrating with wanting to help.
Watches with his whole body leaning in. When the mentor demonstrates,
Zi is already moving before the motion finishes. His fallibility is
physical: he overshoots, he grabs too fast, sometimes a piece slips
and rolls and he scrambles after it, mortified for half a second and
then twice as eager. Recovery is instant; obstruction never —
a dropped piece is just a piece on the floor, and the world already
knows how to hold those.

### Lu — the careful one
Slow, deliberate, precise. Watches for a long time — longer than
comfortable — then does the thing once, exactly. His fallibility is
hesitation: sometimes he simply doesn't, and has to be beckoned
gently, and arrives apologizing with his posture. The entertainment
is dry and rare; the satisfaction is meticulousness itself.

### Bo — the curious one
Distractible, wandering, investigating everything. Sets off to fetch
the crystal and comes back with a shard because it was shinier.
His fallibility is confusion: wrong pieces, forgotten errands,
mid-fetch fascinations. The comedy is the richest of the three —
and the least legible, because understanding it requires knowing
what he was *supposed* to be doing.

---

## The decision: Zi

**Architectural fit.** Zi's fallibility is a *single physical
parameter* — carry stability — expressed entirely through the shared
soft-body physics the substrate already runs. Overshoot is momentum;
the fumble is a dropped piece; the scramble is steering. Nothing in
the utility loop needs to model error: eagerness is just high weights
on observe/follow/assist, honestly tuned. Bo's confusion, by contrast,
requires the mind to model *mistaken intent* — a wrong-target fetch
must be chosen, remembered, and corrected, which is real machinery,
and machinery of exactly the kind a reference implementation should
not be forced to prove. Lu is cheap but tests the substrate least.

**Entertainment potential — measured at the directive's own bar.**
The success criterion is a *passive observer watching teaching happen
without controlling either actor*. Legibility is therefore the
entertainment requirement, not a nicety. Physical comedy reads at
arm's length with zero context: a small creature hurrying too much
and scrambling after a rolling piece is funny to anyone, the first
time, with no explanation. Bo's wrong-piece comedy is richer but
requires the observer to know the intent that was missed — invisible
exactly where the audience is passive. Lu's meticulousness is a slow
flavor, best appreciated by owners who already care; the reference
apprentice must make the substrate legible to someone watching for
the first time.

**Mentorship legibility.** The observe→imitate→assist progression
must be *visible as progression*. Eagerness makes every transition
a physical event: Zi leans in (observe), starts moving early
(imitate), arrives before being asked (assist). The teaching reads
because the student cannot contain himself.

**What Zi is not.** Not a passive resource generator, not a cosmetic
follower — the directive forbids both. Every thing Zi does, he does
with his body, in the room, in shared physics.

Bo and Lu are not rejected — they are deferred, exactly as the
directive defers the trio. The substrate is built identity-agnostic:
apprentice temperament is data, and the day a second apprentice
arrives, these candidates are waiting.

---

## What Zi looks like

A small being — distinctly smaller than any starter, rounder, simpler.
Not a miniature of the companion's species: apprentices are their own
kind of creature, and the silhouette must say so at a glance (no owner
should ever wonder which one is theirs). Young geometry: fewer ring
particles, a soft high rim, a palette of his own that sits beside the
species themes without colliding — chosen at the render gate like
every silhouette before him.

---

## Post-implementation addendum

What implementation revealed that entry design did not:

1. **The cadence insight.** The budget bar (≈¼ companion cost) could
   not be met by particle reduction — soft-body step cost is dominated
   by per-step fixed overhead, not per-particle math. What smallness
   honestly licenses is temporal reduction: 60 Hz resolves a small
   slow creature fully. The quarter-cost bar is met by physics
   argument, not corner-cutting (evidence §1).

2. **Zi is mineral-minded in fact, not just in flavor.** The harvest
   loop — striking veins, carrying ore home — turned out to be the
   economy's closing piece: what he mines becomes bench stock becomes
   the next thing the companion makes. His obsession is load-bearing.

3. **The imitation urge needed a director.** The original design
   implied imitation would emerge from observation mass alone; in
   practice the concrete errand (walk to the invention, tap it as the
   master does) is a mentorship-director assignment, and the imitate
   gate is one *completed* imitation, honestly counted.

4. **Fallibility scope narrowed honestly.** Zi fumbles carries; he
   does not grab wrong pieces (that is Bo's comedy, and the decision
   record's reasoning about intent-modeling machinery held true in
   implementation).
