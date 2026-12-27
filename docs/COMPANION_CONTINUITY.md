# One companion across the Nest, Den and Chat

26 December 2026 · Windows · P0 and P1 follow-up to the [integration audit](DIFFY_INTEGRATION_AUDIT.md)

## Naming and choosing

Open **Companions** in the Nest. A name is optional. **Save name** and Enter
both save it. Each name has room for 24 characters. The dot keeps its
original ID, birth time, history and learned behavior. Defster is an example
name. An existing installation keeps its own name and species.

The three starter portraits let you compare Que, Piv and Glim. Trying a
temperament in the Den is reversible. **Meet in the Den** starts a meeting.
**Not yet** returns the resident home, leaving another meeting available.
Selecting a portrait arms a separate adoption button. Confirming it writes
the decision, retires the preview, records the milestone and applies the
new body. Replay after adoption has no second choice.

If an identity write fails, the last saved decision stays in effect. Check
the data folder and available storage, then retry. A failed withdrawal
suspends transformation for that running session. Retry the withdrawal
before exiting because the previous approval can still be on disk. A
failed transformation leaves the previous form in place. Withdraw and give
fresh approval once the save problem is fixed.

The Den switch also closes the room and stops trips. Turning it back on
preserves the workbench, inventions and keepsakes. A closed room can be
inspected without opening it. A later making needs four more meaningful
moments. A saved creation time also guards the 90-minute automatic trip
cooldown after a restart.

## What can be remembered

| Record | What it provides | Control |
|---|---|---|
| Creature identity | Name, original ID and age, chosen species, pending consent and earned forms | Companions and Trust & privacy |
| Experience book | Shared moments, firsts, traded shapes and the evidence behind changes in behavior | Experience recording, persistence, reset drift and forgetting |
| Den | Objects, helper credit, the resident apprentice and links to qualifying moments | Den enabled, show room, expeditions and letting go of individual keepsakes |
| Mind | Conversation, approved statements and developed conversation traits | Local saving is optional. Review and edit memories in Mind |
| Glasshouse and journal | Lessons and observations within their own permissions | Independent source, learning and journal settings |

Chat reads the permitted profile when a question arrives. It does not
persist a second biography. The profile can include a form, species,
temperament, quick mode, behavioral changes, milestones and a few recorded
creations. The Den retains physical objects independently from the book.
The first invention is named only when the record supports it. A missing
record gets an explicit unknown answer.

Try “Who are you?”, “How long have we been together?”, “What do you
remember about us?”, “What did you make first?”, “Who helped you?” and
“Do you remember our first duet?”. These use local records, even with
model inference off. “What do you remember about me?” reads up to four
approved chat memories. A correction keeps the transcript readable and
starts fresh model context. Forgetting an approved memory also clears
chat and recap, as described in the confirmation.

A local model can use the current companion profile in conversation and
opt-in initiative. Its free-form replies may still make mistakes. Foreground
text is local-only and requires separate permission. Remote HTTPS chat is
opt-in. Typed messages and preceding remote turns can leave the computer.
The app excludes the private profile, local transcript, local recap, approved
memories, character note, lessons, hearing notes and raw screen text from
remote prompts. Sharing journal observations is a separate permission.
Use a trusted local endpoint. The app cannot control onward handling by
another program acting as a proxy.

Presentation mode closes private surfaces. The tray and public window
titles retain the app name. Saving a name does not enable AI, screen
access or chat storage.

## Windows verification

The temporary Defster profile is shown in [Companions after growth](shots/defster_grown.png),
[the closed Den](shots/defster_den.png) and [Chat after restart](shots/defster_conversation.png).
The captures show invented test data.

- The full run completed 1,204 tests with one skip. The Windows environment
  could not create the symlink needed for a preset test.
- The final focused runs passed 69 identity, memory, conversation and growth
  tests and 57 interface and appearance tests. These overlap with the full
  suite and include 15 new regression cases added after that run began.
- All six launches passed using the temporary profile. A failed write is
  deliberately injected in the second launch, so the log includes a warning.
- A separate local Ollama check with installed Qwen 3.5 2B weights and a
  synthetic reloaded profile returned the requested name, species, form,
  first invention and helper. No live remote request was made. The 4B model
  exceeded the 90-second cold-start request limit in this check.

## Reproduce the checks

Use system Python on Windows in the checkout. The interactive test needs
a desktop with Tk and Pillow. Run it separately from other focus-sensitive
UI tests. It uses a temporary data folder and skips startup-entry migration.

~~~powershell
python -m unittest discover -s tests
python -m unittest -v tests.test_companion_continuity tests.test_companion_mind
python tools/companion_journey.py
~~~

The journey starts six separate app processes. It exercises a named preview,
postponement, an injected write failure and retry, replay, a renamed profile,
a closed Den, local memory approval, privacy mode, disabling and reopening
the room, a real keepsake pressing, approval and withdrawal, a witnessed
transformation and switching between earned forms. It checks saved choices
after relaunch. Screenshots go to `build/companion/`.

The test supplies a sample contour, an invention with Zi credited, growth
events and a present-owner signal. The regular milestone, apprenticeship and
keepsake suites exercise autonomous making, physical help and the object
lifecycle. The Mind regression tests capture requests offline using invented
observations and model responses. No real screen or remote provider is
required. These checks qualify the source checkout. They do not install or
publish the application.

