# Growing together in the Den

P6 and P7 follow-up to the [Dïffy integration audit](DIFFY_INTEGRATION_AUDIT.md).
[Watch the four scenes](shots/Defster-and-Zi.mp4) from an isolated Windows
run. Defster is the private name of the Piv in that run. Zi is his apprentice.

## See the change

**Companions → Growing together** reflects your companion’s own development.
The hint comes from the area that has had the least opportunity to grow.
Growth still needs a varied life and a shared line or keepsake. Each new
gesture taught to Zi can contribute once, toward resolution for Que,
exchange for Piv or flourish for Glim. Repeating the same lesson adds no
extra credit.

When [a new form is ready](shots/defster_ready.png), follow **See memories
and growth in Trust**. Confirm twice. **Watch in Den** opens an enabled room.
With the room disabled, it takes you to the Den controls. The change waits
for your return and an available workbench. You can withdraw approval
before the change. If you leave before the transformation takes effect,
your approval remains pending. Your companion keeps its identity, earned
forms, memories and relationships when it changes shape.

| Starter | Earned form | First move it likes to show |
| --- | --- | --- |
| Que | Qir | A quick double hop |
| Piv | Pyrel | A little orbit |
| Glim | Gald | A lingering play bow |

Any starter can teach all three gestures. Forms change the timing, size
and shape of a demonstration. As your companion remembers more successful
lessons, it leaves a little more time for Zi to follow the movement.

## Spend time with Zi

An invention makes the room interesting to Zi. He can arrive during the
same visit that produced it. His remaining wait carries over between short
visits. For an earlier introduction choose **Invite Zi** under
**Companions → Lessons with Zi**.

On [the lesson panel](shots/defster_lessons.png), choose **Teach Zi**.
The violet marks trace the teacher’s actual path. Zi watches from his own
side, then his smaller mint trail appears. A blocked demonstration or a
partial attempt earns no completed gesture. Closing the room releases
their lesson. Open it again to try another time.

**Practice** asks Zi to move from memory. **Show again** gives him a
fresh example in the teacher’s current style. Zi can still perform an
older Piv orbit after Defster becomes Pyrel, until a new demonstration of
that move succeeds. At quiet moments together they can also start a lesson
or practice on their own. Automatic lessons respect reduced motion and
desktop availability. You can request a demonstration directly.

Zi still learns by observing projects in the Den. Copying one, two and
three different gestures gives him another route to trying tools, helping
with a piece, and helping with two. He must approach and pick up his own
pickaxe before chipping a vein. Ore still has to travel back to the bench.
His tool stays in the room between visits. A mid-swing restart leaves it
free to pick up again.

## Two memories

* **Defster** remembers the first time he successfully taught each
  gesture in the experience book, with the name of the move and the form
  he used. Check **Trust & privacy → Memory → Experience memory** and
  **Keep across restarts** to retain this history. [See the grown profile](shots/defster_mentor.png).
* **Zi** keeps his own skills, observed activities, last successfully
  copied style per move and practice counts in the Den. Older rooms load
  without invented lessons. No lesson paths, desktop coordinates, chat
  messages or journal text are saved as part of these skills.
* Try the [offline Chat questions](shots/defster_zi_chat.png) “How have
  you grown?”, “What did you teach Zi?” and “What does Zi remember?”
  Disabling the Den or experience memory hides lesson details in new
  replies. Forgetting the book leaves Zi’s own skills in the Den. Resetting
  the Den removes Zi, his lessons and the room’s contents. Your companion
  keeps previously earned forms and its separate experience book.

## Verification

Use system Python on Windows from the repository root.

```powershell
python -m unittest tests.test_mentor tests.test_apprentice tests.test_apprenticeship tests.test_evolution tests.test_evolution_flow
python tools/mentor_journey.py --clips
python tools/companion_journey.py
python -m unittest discover -s tests
```

The [four-launch journey](../tools/mentor_journey.py) uses temporary
profiles, native Tk controls, production physics and real local stores.
It supplies a nearly ready life and controlled presence signals. The first
successful lesson tips Defster’s readiness. The test relaunches with
approval pending, witnesses the change, teaches a second gesture, then
relaunches for solo practice and a third gesture. The last launch checks
both histories, the two different styles, Chat and the privacy switches.
[Regression tests](../tests/test_mentor.py) also cover interruption, corrupt
data, tool ownership, independent practice and the arrival timer.

The optional `--clips` flag uses FFmpeg to encode the actual Den and
companion render buffers in `build/mentor/`. Omit it to run without
FFmpeg. The 38-second silent reel omits waits and program relaunches.
These checks accelerate the simulation and skip desktop presentation of
the Den during acceleration. They do not measure long-term natural timing,
live monitor hotplug or installer behavior.
