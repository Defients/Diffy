# Meet Que, Piv and Glim

P2 and P3 follow-up to the [integration audit](DIFFY_INTEGRATION_AUDIT.md).
The same resident keeps their name, age and memories throughout the
[adoption journey](COMPANION_CONTINUITY.md).

## Try a shared cue

Open **Companions** before adoption. The stages run together. Repeat a cue
to start it over, click any sky to invite everyone to a new position, or
use **Reset** to stop the demo and return to the portraits.

![Que dashes toward the spark while Piv peeks and Glim waits](shots/diffy_comparison.png)

- **Wave** shows the timing of three answering shimmies.
- **Go still** lets the pointer settle and shows how each approaches and withdraws.
- **Invite** compares a dart, a cautious approach and a swoop.
- **Explore** offers a moving mark, a new star and a repeated pattern. Each
  signal starts equally strong. A ring and a caption identify the favorite.

The delays of 0.35, 1.1 and 2 seconds are staging cues from the species
registry. They indicate when the reply starts, including anticipation.
The desktop has no fixed response deadline. Mood, context and your own
preferences affect it. With reduced motion enabled, the demo shows static
poses and captions. The same cues and listening controls still work.

## Listen

Voice starts off. **Enable voice** changes the saved call setting for both
the desktop and the Nest. **Voice on** turns it off again. **Hear** plays
one coo. **Hear all** plays the same seeded coo for Que, Piv and Glim in
that order, highlighting the current speaker. The shared cues also have
calls while Voice is on. Quiet hours, quiet mode, pause, hiding, session
lock, presentation mode and zero volume keep the comparison silent.
Changing pages, closing the Nest or resetting cancels pending playback.

The comparison uses the resident's synthesizer and volume with a separate
random stream. It leaves the resident's ordinary call budget and history
alone. On Windows the output holds the in-memory WAV until native playback
stops or a new call replaces it.

## Try the real desktop behavior

**Enable the Den to try** makes three **Try** buttons available. A trial
changes the existing companion's silhouette, palette, movement, voice and
interests. The trial persists across restarts. Switch starters or use
**End preview** to clear it. **Reset** on the demo leaves this choice alone.
A locked palette and custom particle count retain precedence.

**Meet in the Den** starts the invitation. **Compare in Nest** or **Not yet**
postpones it without committing the selection. To adopt, select a portrait
and then confirm. After adoption the page shows the resident's profile.
An earned form can change their voice and interests again. Switching back
to their first form restores the starter values.

## What stays private

Each demonstration has three separate fixed-step simulations, synthetic
cues and no reader for desktop content. Explore scores invented candidates
with the same scoring function used by the curiosity engine. It never
samples the desktop or teaches the resident a preference. During ordinary
desktop use the species and earned form weight only permitted candidates.
User weights, habituation, learning and exclusion rules still apply.
The curiosity inspector can show a signal class and multiplier.

## Reproduce on Windows

Use system Python. Run each journey separately on an interactive Windows
desktop with Tk and Pillow. Each uses temporary app data and skips startup
migration. The audition check plays three short calls at low app volume.

~~~powershell
python -m unittest discover -s tests
python -m unittest tests.test_audition tests.test_nest_redesign tests.test_meeting_ui
python tools/audition_journey.py
python tools/companion_journey.py
~~~

The audition check runs all four cues, including one pointer invitation
through the regular Tk pump, then checks silence, native playback, trial
changes, reduced motion and scaled and short layouts. It saves screenshots
and a copy of the three generated calls in `build/audition/`. The WAV uses
the exact buffers sent to Windows. It does not record the speakers.

The six-launch check verifies trial restoration, return from the chooser,
postponement, save failure, adoption, form changes and saved expression
settings alongside identity, chat and memories. The layouts use controlled
DPI and work-area inputs. The ordinary simulation and Den tests separately
check deterministic behavior, physical contact and autonomous creation.
