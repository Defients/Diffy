# CONNECTED READINESS — the design spec, implementation-informed

> **Historical design and v1 evidence.** For current P8 and P9 setup,
> see [Streaming with Zi](COMPANION_STREAMING.md). The public window now
> renders its own stage. The Nest no longer displays a token. Viewer
> access expires with the session, and the stage handles anonymous
> lights and timed votes. The original protocol and plans below describe
> the earlier implementation. For P10 through P13, see
> [Playdates in the Den](COMPANION_PLAYDATES.md) and
> [Returning friends](COMPANION_FRIENDS.md).

*VITATRIX I, Phase 6. Written after the v1 implementation, so every
future design here is shaped by what the built system actually proved.
Nothing in this document describes networking that exists. Everything
in it describes networking the architecture can now grow into without
breaking its promises.*

---

## 1. What v1 ships (built, tested, qualified)

Three surfaces, all off by default, all zero-cost when off:

### 1.1 Presentation mode — `presentation.enabled`

A live privacy state for streaming and recording. While it holds:

- **Windows close and stay closed**: conversation, mind settings, the
  Glasshouse, curiosity inspector, home map inspector, debug console,
  the Nest itself, game tips, the den chooser, onboarding, the studio.
  The enforcement tick closes anything open every half-second no matter
  which path opened it; the open methods carry polite bars. Closing is
  the strong guarantee — no capture method on any Windows version can
  see a window that does not exist.
- **Composited content is suppressed at the source**: glass sigils
  (they mark which windows were watched — the subtlest leak in the
  product), aside toasts, proactive mind output, game commentary.
  Suppressed at the compositing seam because they render *inside* the
  creature's own frames — window-level exclusion could never fix them.
- **The escape is structural**: the tray answers right-click with
  "End presentation mode" as its head item while the mode holds. The
  user is never locked inside their own privacy.
- What performs on: the creature, the den, trails, stardust. Nothing
  body-derived is private; the performance is the point.

Proven by `tests/test_presentation.py`: the matrix is enumerated, not
believed — a new private window added without a matrix entry fails the
audit.

*Documented future refinement*: `WDA_EXCLUDEFROMCAPTURE` could keep
private windows locally visible while excluding them from capture —
better streamer ergonomics, but it is best-effort per capture API and
absent before Windows 10 2004, so it can never be the guarantee. It is
a comfort layer to add, not a substitute for closing.

### 1.2 The capture surface — `capture.*`

A plain opaque window mirroring the creature, because the desktop
overlay is a layered per-pixel-alpha window — correct for the desktop,
invisible to OBS window capture (proven: the matrix's control row is
EXPECTED-ABSENT). The capture surface:

- composites the creature's own premultiplied frame over chroma green
  (or deep charcoal) via one GDI `AlphaBlend` — no re-rendering,
  ~0.37 ms/frame measured
- fixed square sizes 320/480/640, corner presets plus free drag
  (the whole surface drags like a title bar)
- deliberately not topmost, deliberately not a toolwindow — the
  toolwindow style is what filters windows out of capture enumeration,
  a bug the qualification matrix caught live

**OBS qualification (real OBS 33.1.0-beta1, obs-websocket-driven,
evidence in `docs/obs_matrix/`):**

| row | verdict | evidence |
|---|---|---|
| window capture of capture surface | **PASS** | creature present, chroma purity 89% |
| window capture of layered overlay | EXPECTED-ABSENT | layered windows don't enumerate — the design premise itself |
| chroma-key filter applied | **PASS** | 92% transparent, green 0.0% — the streamer's actual workflow |
| virtual camera output | PARTIAL | compositional — capture+key feed it unchanged; not separately device-tested |
| FyXcams/third-party virtual cams | PARTIAL | same compositional argument; untested hardware matrix |
| display capture interplay | RECORDED | display capture sees everything regardless — presentation mode is the answer, not capture configuration |

Repeatable: `python tools/obs_capture_matrix.py --password WS_PW`.

### 1.3 The audience event interface — `events.*`

Loopback-only HTTP, token-authorized, schema-validated against a finite
effect enum, rate-limited, fail-closed. The whole reachable effect
space:

```
POST http://127.0.0.1:8471/event
X-Diffy-Token: <per-install token, Trust page shows it>
{"event": "cheer" | "treat" | "pat" | "wave" | "startle",
 "tag": "<opaque ≤32 chars, optional, validated then discarded in v1>"}
```

Each event is exactly one behavior-bridge gesture request at priority
1 — the same gate a model reply passes. The creature's own arbitration
(asleep, mid-carry, startled, busy) decides what actually happens.
Audience input is a stimulus, never a command.

Hard rules, structural in `diffy/events/`:

- `BIND_HOST` is a module constant, `127.0.0.1` — no path binds else
- auth before body-read; bodies capped at 1 KB; strict JSON; exact
  key sets; finite enum coercion; anything odd is a 4xx with a status
  word and nothing else
- token bucket (0.5/s sustained, burst 4) + per-event cooldowns +
  bounded outbox (64) — a 240-request raid becomes one happy hop
  per cooldown window, proven by the harness
- no read routes, no state, no files, no memory writes, no config —
  the server module is audited pure by test
- off means no socket, no thread, no token — zero cost
- token rotation: toggle the interface off, remove `events.token` from
  config.json, toggle on — a fresh token generates. Rotation is the
  answer to the inevitable day a streamer flashes it on stream.

`tools/audience_sim.py` replays scripted stream shapes headlessly
(quiet evening, clip train, raid, garbage) and prints the verdicts the
acceptance asserts. `tests/test_audience.py` is the executable gate.

---

## 2. The trust boundaries (why v1 is shaped exactly like this)

The threat model's assets unchanged: screen contents, behavioral
profile, the creature's memories, the machine's integrity. The new
adversary v1 admits: **a local process posting events**. Bounded by:

1. finite effects — worst case is a gesture the creature would do anyway
2. rate limits — worst sustained case is a creature that seems often
   amused
3. token — casual local snooping can't drive it
4. priority 1 — the creature's own life always outranks the audience

The boundary v1 *refuses* to cross, deliberately: **no content**. No
text, no names, no images, no links. The moment content enters, the
creature's body becomes a display for the internet's input — the
moderation problem arrives in full. v1's finite enum is not a
limitation to outgrow carelessly; it is the load-bearing wall.

---

## 3. Future design — informed by what the build proved

### 3.1 Playdates (creature ↔ creature)

> **Implemented in P10 and P11.** The current [playdate protocol](COMPANION_PLAYDATES.md)
> sends forms and a fixed set of turns. Positions stay local. Both owners
> consent, private rooms pause and visits leave no journal record.
> P12 and P13 add an optional mutual recognition exchange and an
> owner-only [friend book](COMPANION_FRIENDS.md) outside the journal.
> The following proposal is retained for the design history.

The fantasy: two Dïffy installs on two machines, the creatures visit.
The den is the natural venue — it already hosts multi-actor physics
(the apprentice substrate, Phase 5).

What v1 proved that shapes this:

- **The multi-actor budget is real**: a second soft-body at 24% of
  companion cost exists and is measured. A visiting creature is
  affordable physics — the hard cap is structural (one apprentice slot)
  and would extend to one guest slot by the same argument.
- **The apprentice actor/mind decomposition is the reuse path**:
  `den/actors/` — a reduced embodied mind composited from SoftBody +
  utility loop. A guest is an apprentice-class body driven by a
  *remote event stream* instead of a local mind.
- **Finite-event validation is the security model**: a guest creature
  is a stream of position/gesture intents over a channel validated
  exactly like audience events — finite kinds, rate-limited, no content.
  The remote peer never drives physics directly; it *suggests*, the
  host's sim owns truth. This is the network-fork of the same
  ownership invariant: SoftBody owns physics, always.

Design sketch (unbuilt):

- Pairing: explicit owner-to-owner consent, per-pairing token, the
  Trust page language honest about what a guest can do (be seen, move,
  gesture — nothing else)
- Protocol: the event interface widened into a *session* — bidirectional
  finite intents, still content-free. Positions are den-local fractions,
  never desktop coordinates — the persistence precedent applied to the
  wire.
- The visitor never persists: a guest leaves no memory writes, no
  experience entries — the same boundary as audience events, extended.
  What the *owner's* creature remembers of the playdate is its own
  business (a `playdate` experience kind, written locally, abstract).

Honest open problems: NAT traversal is real networking (relays or
manual port-forward — both honest options with very different trust
shapes); presence of a second creature strains the one-authoritative-
creature reading for users; clock sync for shared physics is a genuine
distributed-systems problem the den's fixed-step determinism makes
*easier* but not trivial.

### 3.2 Viewer Embers

The fantasy: the audience isn't abstract — each viewer is a tiny ember
mote drifting at the den's edge, warming when they cheer. Mass
presence, rendered cheaply.

What v1 proved that shapes this:

- **Stardust is the render vocabulary**: bounded particle pools,
  theme-aware motes, zero allocation per frame. Embers are a stardust
  profile — hundreds of viewers as one draw pass.
- **The tag field is the thin edge**: events already carry an opaque
  ≤32-char tag used for rate fairness, never persisted. Embers need
  ephemeral identity — presence while live, gone when gone. The
  honest design: ember state is session-scoped *in memory only* —
  exactly like `carried` in the den object model (Phase 5's precedent:
  session-scoped state is never serialized).
- **Aggregation is mandatory**: ten thousand viewers can't be ten
  thousand events. The bot/relay aggregates client-side (the vote
  precedent below); embers receive *crowd shape*, not individual spam.
  Rate limits in v1 already enforce the shape this needs.

Design sketch (unbuilt): `audience: {present: n, warmth: w, pulse:
events/min}` — aggregate state POSTed by the streaming bot at low
frequency, rendered as ember density/glow. The creature may *notice*
the crowd (a regard toward the ember edge, a happy hop when warmth
spikes) — through the same finite arbitration. Viewers never get
individual persistent identities inside the app: presence is weather,
not relationship.

### 3.3 Voting

What v1 decided and why: **the interface never aggregates**. A vote
is chat-shaped input (thousands of messages, one outcome) — the
streaming bot tallies, the interface receives the result as ordinary
events. v1 proof: the garbage script shows malformed input dies at the
schema wall; there is no vote state inside the app to manipulate,
because there is no vote state inside the app at all.

If voting ever enters the app: the honest shape is *the creature
chooses*, not the audience commands — a vote influences what already
belongs to the creature's own motivation system (which material to
gather, which invention next). The motivation engine is deterministic
and evidence-driven; audience preference would enter as one weighted
signal among experience affinities, never an override. That design
preserves the deepest product truth: the creature has a life, and the
audience is a guest in it.

### 3.4 Moderation

v1's answer is structural: there is nothing to moderate, because no
content enters. The moment future surfaces admit content (viewer
names on embers, message-shaped events), the requirement arrives
complete:

- finite-effect validation stays the first wall — content never becomes
  *behavior* beyond the enum
- rendering names/text requires a moderation pass *before* display —
  client-side blocklists minimum, and the honest default is opt-in
  per-streamer because moderation is a values choice, not a constant
- rate limits are also moderation: the raid-shaped abuse case is
  already bounded
- the fail-closed principle extends: when in doubt, nothing renders

### 3.5 Platform integrations (Twitch/YouTube/etc.)

v1 deliberately knows nothing about platforms. The integration seam is
the *user's own tooling*: streamer bots (their token, their loopback)
translate platform events (chat cheers, redemptions, raids) into the
finite event vocabulary. This keeps the app platform-free, keeps
credentials out of the app entirely (the app never holds a Twitch
token — the trust model's "no remote accounts" invariant intact), and
makes every platform integration someone else's mature problem.

Documented reference shape for a bot author:

```
chat "!cheer" / channel-point redemption  ->  POST /event {"event":"cheer","tag":hash(viewer)[:8]}
raid (aggregated)                          ->  POST /event {"event":"cheer"}  (paced naturally by limits)
hype-train treat moment                    ->  POST /event {"event":"treat"}
```

The pacing is not a bug for bot authors: it *is* the product. A
creature that spazzes on every message is not a creature.

---

## 4. What v1 deliberately did not build

- **No networking beyond loopback** — there is no remote anything.
- **No content ingress** — the load-bearing wall of §2.
- **No state egress** — even loopback can't read the creature. If a
  streaming overlay wants creature state (mood, activity), the honest
  vNext is a separate, explicit, schema-validated read surface with its
  own consent row — and the privacy scan discipline extended to it.
- **No capture-exclusion refinement** — WDA_EXCLUDEFROMCAPTURE as a
  comfort layer over the closing guarantee (§1.1).
- **No multi-window capture variants** — the den as a second capture
  surface is a plausible vNext (the den frame is already a numpy
  composite); v1 proves the creature because the creature is the star.

## 5. Qualification status, honestly

PASS: window capture of the capture surface; chroma-key workflow;
presentation-mode suppression matrix (enumerated/provable); event
interface security posture (finite/bounded/fail-closed, live-tested);
offline-unaffected invariant (zero-cost tests).
PARTIAL: virtual-camera output paths (compositional argument, untested
as devices); FyXcams hardware matrix; multi-monitor capture placement
(corner presets are primary-monitor only; free drag covers the rest);
presentation-mode ergonomics on Windows builds before 2004 (closing
guarantee holds everywhere — that is why it is the guarantee).
