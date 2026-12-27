# How Defster’s dreams reach the Den

P4 and P5 follow-up to the [integration audit](DIFFY_INTEGRATION_AUDIT.md).
Defster is the private name used in this example. Your companion keeps its
own name, species, form and history.

## Try it

1. In the Nest, check **Trust & privacy → Memory**. Turn on **Experience
   memory** and **Keep across restarts** to retain shared moments. Choose a
   companion in the Den if you haven’t adopted one yet.
2. Open **Journal → Open Discovery Journal & Glasshouse → Controls**.
   Enable learning and **Allow optional local dream weaving**. To reopen the
   source lessons after a restart, enable **Keep future lessons and opted-in
   interactions on this computer** before teaching. You can leave screen,
   app and interaction observation off.
3. In **Teach me**, teach two distinct lessons. For example, try “My
   favorite flower is moonwort” and “I like to draw windmills.” Return to
   **Teach me** and select **Weave an imagined dream from two memories**.
   Select the imagined row to see the two fragments. **Related →** takes
   you to a source. Weaving the same pair again adds no new event.
4. Open the Den to spend time together, or enable **Make things while
   you’re away** and leave Dïffy running. The first invention takes one
   meaningful moment. Later inventions take four new moments each, room
   on the bench and an available design. Independent trips require at least
   15 minutes of idle time and are spaced at least 90 minutes apart. The
   cooldown survives a restart, even if the trip ended before assembly.
5. If something was made while you were away, **See in Den** opens the
   matching section of the Nest. **Dismiss** leaves it there to find later.
   The invitation waits through quiet hours, focus, presentation and busy
   periods. A successful display settles that invitation even if it times
   out. The Den remains available to browse.
6. In **The Den → Inventions**, inspect the maker, any actual helper,
   materials and inspiration. **Explore dreams in Glasshouse** shows
   available dreams from the period leading up to that design. The view
   can be empty if the fragments were session-only, corrected or forgotten.
   **Clear filters** restores the full journal.

[See the invitation](shots/defster_dream_invitation.png) ·
[View the invention and keepsake](shots/defster_dream_story.png) ·
[Inspect the two sources](shots/defster_dream_sources.png) ·
[Ask Defster about the design](shots/defster_dream_chat.png)

## What lives where

| Place | What it remembers |
| --- | --- |
| Glasshouse | The lessons you deliberately teach, permitted observations and imagined associations. New dream records refer to two sources inside Glasshouse. Only the journal resolves those words for the dream. |
| Experience book | A successful weave can add one anonymous `dream_woven` event, even with animations off. Opening the journal or restarting cannot add it again. |
| Den | Physical objects, design details, counts by kind, real contributor credits, trip timing and which objects await discovery. No lesson text, chat text or Glasshouse record IDs enter the Den. |
| Chat | “What did I teach you?” reads current eligible lessons. “What do you remember about me?” reads separately approved chat memories. “What did you dream about?”, “Why did you make it?” and “Do you remember our duet?” use the permitted companion record. These questions work offline. |

A new dream favors a constellation vessel when the bench has four pieces
and the design fits the existing collection. A traded line takes priority
as the motif. Without one the dream can suggest a lattice. A qualifying
duet can also become a separate keepsake. The Den draws the saved object
for its portrait. Zi gets credit when the build records help.

Correcting or rejecting a source retires the dream that used its old
wording. Changing permissions withdraws those details from new replies.
Older chat can remain visible after correction. The Glasshouse **Forget**
confirmation also clears the chat transcript and recap. Approved memories
have separate controls. The fact that a dream happened can outlive its
words. Erasing the experience book disconnects the Den objects from the
old book and leaves the finished artwork in place.

## Reproduce the checks on Windows

Run with system Python from the repository root in an interactive desktop.

```powershell
python -m unittest tests.test_dream_connections tests.test_glasshouse tests.test_companion_continuity tests.test_companion_mind
python tools/dream_journey.py
python tools/companion_journey.py
python -m unittest discover -s tests
```

The [dream journey](../tools/dream_journey.py) uses temporary profiles,
six separate processes and the native Tk interfaces. It confirms Piv as
Defster, teaches two lessons, weaves with reduced motion, saves an
independent chat memory, restarts, builds a vessel and presses a keepsake.
Two copies of the saved return exercise the visit and dismissal choices.
Subsequent launches check correction, revocation, deletion and the
independent chat memory. The test supplies the correction text and
confirmation response to the real Glasshouse buttons. Window captures go to `build/dreams/`.

The test supplies a traded contour and a fourth material, controls the
idle and desktop availability signals and accelerates the fixed-step
simulation with the Den overlay detached during construction. It uses the
real planner, assembly, pressing, SQLite worker and local save files.
It does not measure wall-clock absence, test a remote model or qualify an
installer.
