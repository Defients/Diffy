# Dïffy companion guide

**Meet your desktop companion.** Try Que, Piv and Glim side by side,
grow together in the Den, teach Zi and plan a return visit with friends.
The [Windows quick start](WINDOWS_QUICKSTART.txt) covers first launch,
upgrades and sharing a stage. See the [4.0.0 release notes](RELEASE_4.0.0.md)
for build and verification details.

Dïffy (formerly Zwoop) is a single autonomous soft-bodied organism that
lives on your Windows 10/11 desktop. It wanders, gets curious about your
cursor, shies away from sudden movement, rests when you idle, and throws
itself into spontaneous aerial maneuvers: darts, arcs, swoops,
figure-eights, dives, corkscrews, bounces, spirals, and weaves.

On your first visit, choose **Meet the three** to compare Que, Piv and
Glim, or **Just wander** to start with Dïffy. You can revisit the
companions from the Nest. Chat, hearing and screen sampling are optional.

![The Nest with a live portrait, status and quick controls](shots/diffy_nest.png)

**Highlights**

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

**Windows x64** · Exit any previous copy, extract
`Diffy-v4.0.0-Windows-x64.zip` and start **Diffy.exe**. The portable app
includes Python. It keeps your existing profile under `%APPDATA%\Diffy`.
Click the tray icon to open the Nest.

**From source** · Use Windows 10/11 and Python 3.10+ with NumPy. Network
playdates need a Python build with TLS-PSK support (3.13+). Pillow is for
the screenshot tools.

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

### Find your companion

Open **Companions** in the Nest to [compare all three](shots/diffy_comparison.png).
Try **Wave**, **Go still** and **Invite**, or click a spot in any sky to
invite all three to that spot. **Explore** gives each the same three clues.
These repeatable demonstrations use their own simulations. They leave your
desktop companion, history, Den and screen permissions alone.

| Starter | Response to an invitation | Voice | Favorite among the three equal clues |
| --- | --- | --- | --- |
| Que | Darts through the spark after a short beat | Warm and quick | Motion |
| Piv | Leans in and lingers nearby | Higher and bright | A new star |
| Glim | Waits, then takes a sweeping arc | Lower and slower | A pattern |

On the desktop, intensity, learned preferences and what's actually available
can change what catches their eye. The [comparison guide](COMPANION_COMPARISON.md)
covers sound, privacy and how to reproduce the checks.

- **Save name** gives the existing dot a private name such as Defster.
  You can rename them before or after adoption. Their history and age stay with them.
- **Enable voice** turns on calls for the desktop and the demo. Use **Hear**
  for one starter or **Hear all** for the same coo in order. Click **Voice on**
  to mute again. Quiet and privacy settings still apply.
- **Enable the Den to try** a companion’s colors and habits on your desktop.
  Pick another or choose **End preview** at any time. A preview survives
  a restart.
- **Meet in the Den** to make a lasting choice. Select a portrait and
  [confirm the named adoption](shots/diffy_meeting.png) separately.
  **Compare in Nest** leaves the meeting undecided and returns to the demo.
  After adoption, **Companions**
  shows your companion’s profile, current form and shared moments.
- **Trust & privacy** lets you approve or withdraw a change of form. An
  approved transformation waits for you to be present in a quiet Den.
  You can switch between earned forms without losing your history.

### Talk to the same companion

Open **Chat** from the Nest footer or your configured shortcut. Try
“Who are you?”, “What do you remember about us?” or “What did you make
first?” These questions work offline. **Our memories** fills in a question
for you to review before sending. A preview never changes who answers.

Shared experiences and approved chat memories have separate controls.
For chat that survives a restart, first enable **Save conversations, memories
and developed personality locally** in Mind. Then type “Remember that …” and
choose **Save memory**. You can ask “What do you remember about me?” to
check approved memories. Turning on saving leaves earlier session-only
messages behind.

Read [how companion continuity works](COMPANION_CONTINUITY.md) for
privacy boundaries, failure recovery and the Windows restart test.

### From a dream to the workbench

In **Nest → Journal**, open **Discovery Journal & Glasshouse**. In
**Controls**, enable learning and optional local dream weaving. Turn on
local lesson storage before teaching if you want the fragments to survive
a restart. In **Teach me**, give two different lessons, then choose
**Weave an imagined dream from two memories**.

With **Experience memory** on, a dream can inspire an adopted companion’s
next design. Open **The Den** to see the [invention and its story](shots/defster_dream_story.png).
Use **Explore dreams in Glasshouse** to inspect the available fragments
from that period. Try asking Chat “What did you dream about?” and
“Why did you make it?”

See [how dreams, memories and making fit together](COMPANION_DREAMS.md)
for the restart switches, privacy choices and Windows walkthrough.

### Growing up and teaching Zi

Open **Companions → Growing together** for a hint from your companion.
When a form is ready, follow **See memories and growth in Trust** to
review it. Confirm twice, then **Watch in Den**. You can withdraw before
the change or wear a previous shape later.

Once an invention stands in the Den, choose **Companions → Lessons with
Zi → Invite Zi** or let him arrive in his own time. **Teach Zi** starts a
demonstration. After Zi succeeds, **Practice** lets him try it from memory.
Ask Chat “How have you grown?”, “What did you teach Zi?” or “What does
Zi remember?” to hear about the shared history.

[Watch Defster and Zi](shots/Defster-and-Zi.mp4) ·
[Growth, lessons and restart checks](COMPANION_MENTORSHIP.md)

### Have a playdate in the Den

In **Nest → The Den → Playdates**, pick **Que**, **Piv** or **Glim** for
an offline visit. If Zi lives with you, leave **Include Zi** checked and
try **Pass the star**. Watch Zi catch it between the two bigger dots.

For a friend on your private network, choose **Invite a friend**. Give
one trusted friend the temporary code in private. They review it under
**Join a friend** and request a visit. Confirm who’s waiting before you
select **Let them in**. You can leave from the Den or the tray.

Each PC draws a fresh room from the dots’ forms and moves. Your name,
desktop, chat, memories and Zi’s lessons stay private.

Visits are temporary by default. Choose **Remember friends** before a
playdate to save a private story after a completed move. Both owners
must opt in for a network friend. On a fresh invitation, familiar dots
greet each other under a heart of lights. Try **Play it again**, browse
**Our friends** or ask Chat “Who did we play with?” and “What did Zi play?”

Choose **Little orbit**, then **Pass the star** to make a tiny ringed
planet. Find it in **The Den → Playdate keepsakes → See story** and
choose **Hang in Den** to bring it home. Each PC can keep or let go of
its own copy. Temporary visits can make charms for the duration of play.

Finish **Little orbit** with the same friend on two different visits.
Next time, look for their **Moon dance** hello. The dots can find four
[playdate traditions](COMPANION_TRADITIONS.md), even across restarts.
Zi learns from visits he joined. Find each favorite under **Our friends →
See story** or ask Chat “What are our playdate favorites?”

A couple of days after a remembered visit, Defster may ask for another
playdate from Home. Open the request in the Den to see who he misses.
Zi can join in too. Choose **Tomorrow**, **Skip this time**, or plan a visit.
Only you can share an invitation. [Playdate requests and privacy](COMPANION_REQUESTS.md)

To [plan a playdate](COMPANION_PLANS.md), open **Our friends → See story →
Pick a time** or choose a time from a request. Save a local time and choose
whether to include Zi. **Copy time** shares only a UTC date and time for a
network friend to paste and save. When the Nest reminds you, use a fresh invite.

[Watch the Moon dance](shots/Defster-Zi-traditions.mp4) ·
[Watch them make keepsakes](shots/Defster-Zi-keepsakes.mp4) ·
[All four designs](COMPANION_CHARMS.md) ·
[Watch the reunion](shots/Defster-Zi-reunion.mp4) ·
[Our friends](COMPANION_FRIENDS.md) ·
[Watch the playdate](shots/Defster-Zi-playdate.mp4) ·
[Invitations, privacy and checks](COMPANION_PLAYDATES.md)

### Share the stage with Zi

In **Nest → Trust & privacy → Streaming**, open the public stage and
try **Wave**. In OBS, select **Window Capture → Diffy Capture**, require
the exact title and turn cursor and audio capture off. Leave Display
Capture out of the scene. **Viewer commands** lets a bot on this PC
send anonymous reactions and open ten-second dance votes.
**Presentation mode** hides private surfaces. Stop commands or end
the session from the tray.

The portable package includes **Diffy-Chat.exe** for a local streaming bot.
Use `Diffy-Chat.exe --help` to list its fixed actions.

[Watch the stage](shots/Defster-Zi-stage.mp4) ·
[OBS, chat commands and privacy](COMPANION_STREAMING.md)

### System Tray Controls

- **Click or right-click** the Dïffy tray icon to open **The Nest**.
  Hover for the current mode or status. Pause bars mean paused and a
  crescent means hidden.
- **Double-click** for [Trail Studio](TRAIL_STUDIO_USER_GUIDE.md).
- On **Home**, switch between Roam, Play, Focus and Rest or pause, hide
  and change trails. **Undo shuffle** restores the previous look.
- **Pin** keeps the Nest open when you click elsewhere. **Alt+Left**
  returns home and **Escape** closes the Nest.
- Open **Chat** from the Nest footer or your configured keyboard shortcut.
  Review visibility and permissions in **Trust & privacy**.
- While presenting, click the tray icon for **End presentation mode**.
  A native tray menu also provides essential controls if Tk is unavailable.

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

- [`docs/TRAIL_STUDIO_ARCHITECTURE.md`](TRAIL_STUDIO_ARCHITECTURE.md) — Baseline audit, compositor evaluation, blending math, and subsystem architecture
- [`docs/TRAIL_STUDIO_USER_GUIDE.md`](TRAIL_STUDIO_USER_GUIDE.md) — Complete guide to Trail Studio tabs, gradient/layer editing, and randomizer recipes
- [`docs/TRAIL_STUDIO_PRESETS.md`](TRAIL_STUDIO_PRESETS.md) — Full inventory of all bundled presets and their distinctive geometry
- [`docs/TRAIL_STUDIO_PERFORMANCE.md`](TRAIL_STUDIO_PERFORMANCE.md) — Empirical benchmark matrix across 13 scenarios and quality modes
- [`docs/GLASSHOUSE.md`](GLASSHOUSE.md) — The learning records window: journal, graph map, teaching, and controls
- [`docs/LEGACY_AUDIT.md`](LEGACY_AUDIT.md) — Original Kovy/Kovrycha source archaeology
- [`CHANGELOG.md`](../CHANGELOG.md) — Release history

---
