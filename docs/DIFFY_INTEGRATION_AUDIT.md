# Dïffy integration audit

> **Follow-up, 26 December 2026.** This audit records the earlier baseline.
> [Companion continuity](COMPANION_CONTINUITY.md) describes the P0 fixes,
> P1 features and repeatable checks now in the working tree.
> [Companion comparison](COMPANION_COMPARISON.md) covers the P2 demonstration
> and P3 voice and curiosity changes. [Dreams and making](COMPANION_DREAMS.md)
> covers the P4 and P5 changes to the journal, workbench and discovery on
> return. [Growth and lessons with Zi](COMPANION_MENTORSHIP.md) covers
> the P6 and P7 follow-up, including gestures, teaching styles, tool use
> and restart checks. [Streaming with Zi](COMPANION_STREAMING.md) covers
> the P8 public stage and P9 audience controls, votes and embers.
> [Playdates in the Den](COMPANION_PLAYDATES.md) covers the P10
> local visitors and P11 private two-owner sessions.
> [Returning friends](COMPANION_FRIENDS.md) covers P12 recognition
> and P13 local playdate memories, replay and erasure.
> [Playdate keepsakes](COMPANION_CHARMS.md) covers P14 creation and
> P15 private display, recall and removal after restart.
> [Playdate traditions](COMPANION_TRADITIONS.md) covers P16 friendship greetings
> and P17 private favorite games, replay and recall after restart.
> [Playdate requests](COMPANION_REQUESTS.md) covers P18 missing friends and
> P19 private invitations, snoozing and continuity across restarts.
> [Planning a playdate](COMPANION_PLANS.md) covers P20 coordinating a time
> and P21 private reminders, changes and meeting after restarting.
> The failures and line numbers below refer to the earlier build.

26 December 2026 · Windows · vitatrix at 0434b38 plus the local interface redesign

**The biggest unfinished experience is continuity.** Someone can choose Piv, see a change in behavior, and build a shared history. They can still meet a generic Dïffy when opening Chat. A postponed meeting can stop progressing. An adoption can appear complete before it is safely saved.

This review treats **Defster** as the owner's name for the existing dot. The source describes one companion with a persistent ID. Que, Piv and Glim are starter species. Zi is an apprentice. There is no evidence that Defster was specified as a fourth species. The review did not inspect or change a personal profile.

The scope includes the available prior Mind and Glasshouse requests, the cursor interactions, the local interface redesign, the VITATRIX phase records and the connected experience designs. One older ChatGPT conversation was unavailable. This is a list of verified gaps and explicitly labeled recommendations, not a claim that every brainstorm was approved.

## 1. Fix before recommending a release

### 1.1 Screen text can bypass the observation sharing decision

**Reproduced with invented data.** With a remote provider, initiative and foreground text reading enabled, the request included the synthetic window title and visible words while remote observation sharing was off. A synthetic journal note was correctly excluded. No live screen, model or network connection was used. This does not establish any past disclosure.

The observation permission check is applied before the worker adds screen context. [Controller](../diffy/mind/controller.py#L74) · [Screen attachment](../diffy/mind/controller.py#L132) · [Settings](../diffy/ui/mind_settings.py#L169)

**Acceptance.** Keep raw foreground text local. Verify the final outbound payload with both local and remote test providers. Turning a source off must also prevent queued work from using it. Explicitly approved conversation memory and screen context require separate treatment.

### 1.2 Failed adoption writes can leave two versions of the same life

**Reproduced.** With an injected identity write failure, adopting Piv returned success, removed the Glim preview and recorded an adoption milestone. Reloading the identity yielded no species. The save method catches the error, so the caller proceeds. A later successful shutdown can mask this.

[Identity persistence](../diffy/creature/identity.py#L132) · [Adoption](../diffy/app.py#L2356)

**Acceptance.** A failed write keeps the previous identity and preview intact, creates no false milestone and offers a retry. After retry and immediate restart, the same ID has one chosen species and one adoption milestone. Also exercise evolution and form changes that reuse the same save method.

### 1.3 Evolution approval and withdrawal can disagree with disk

**Reproduced.** On a previously saved, clean Que identity, approval reported success while a reload showed no pending choice. After saving the approval, withdrawing it reported success while a reload still showed the old pending choice. These paths call a dirty-only flush without marking the record dirty. A malformed Que save containing a pending Piv branch was also accepted and requested a ceremony.

[Consent](../diffy/app.py#L2033) · [Load validation](../diffy/creature/identity.py#L184) · [Ceremony](../diffy/app.py#L1965)

**Acceptance.** Restart immediately after either action, before normal shutdown. The latest decision must survive. Reject incompatible pending, active and attained branches on load and recheck before transformation. An invalid record must never silently authorize a ceremony.

### 1.4 Disabling the Den can leave autonomous trips active

**Reproduced.** With an existing Den runtime and trips permitted, the setting read off while the runtime remained enabled. With an adopted creature, eligible shared activity and 960 simulated idle seconds, the runtime began recall and an expedition.

[Settings](../diffy/app.py#L2291) · [Trip decision](../diffy/app.py#L2118) · [Runtime](../diffy/den/runtime.py#L674)

**Acceptance.** Switch off the Den from open, closed and returning states. Stay idle beyond the trip threshold. The room must stay closed through a restart and retain its contents for an explicit reopening.

### 1.5 Two meeting exits can leave the Den waiting indefinitely

**Reproduced.** After **Not yet**, the cast departed but the room stayed in the meeting state with no director or choice pending. In an adopted companion's replay, the cast was waiting for a choice after 31 simulated seconds. The app correctly prevented a second adoption but never completed the scene.

[Meeting runtime](../diffy/den/runtime.py#L641) · [Scene](../diffy/den/scene.py#L124) · [Chooser guard](../diffy/app.py#L2266)

**Acceptance.** Postponing, closing the chooser and replaying after adoption each reach a usable state. A later invitation still works for an undecided companion. A replay preserves the adopted ID, species and history. No stale prompt can make a choice.

## 2. Make Defster feel like one individual

| Gap | What works today | What would complete it |
|---|---|---|
| Personal name | [Identity](../diffy/creature/identity.py#L90) can store and change a name. The Nest can display it. | Expose optional naming and renaming before and after adoption, keeping the same ID and history. Use the chosen name on private surfaces. Keep personal details out of public tray and stream output by default. |
| Conversation | [Mind](../diffy/mind/context.py#L8) has conversation traits, approved memories, history and selected learning notes. Its [identity](../diffy/mind/personality.py#L14) is fixed to Dïffy. | Let permitted private chat and initiative use a short, accurate account of the dot's name, species, current form and relevant shared events. Give an honest unknown answer when a record is missing. Keep a complete offline companion experience. |
| Choosing by feel | Starter movement parameters matched between preview and adoption for all three starters across the four quick modes in isolated default-settings checks. | Show each candidate reacting to the same wave, pause and invitation. Label this as a demonstration. Let the person try the real behavior and leave with no permanent choice. This short comparison is a design recommendation. |
| Voice and interests | [Voice and curiosity preferences](../diffy/evolution/forms.py#L175) are defined. Movement, overall curiosity and crafting already differ. The [chooser](../diffy/ui/den_chooser.py#L78) promises differences in sound. | Wire each species and form into the actual call synthesis and the choice of which permitted stimuli to investigate. Test with identical inputs. Respect silence, explicit user settings and disabled sources. |
| Body and palette | Temperament and color change live. [Initial geometry](../diffy/app.py#L327) follows species on startup. Evolution already has [live body reformation](../diffy/app.py#L1861). | Apply the correct shape immediately after adoption. Preserve location and motion. Verify the displayed, saved and selected colors agree after disabling the Den and relaunching. In a Piv fixture, Orchid reverted visually to Arctic while settings still showed Orchid. |
| Profile | [Companions](../diffy/ui/control_nest.py#L1167) shows starter art, age, a trait and links. | Show the actual expressed form and a small selection of real milestones. For example, connect a first duet to its keepsake and a finished invention to its actual maker and helper. Reuse existing records instead of generating a fictional biography. |

## 3. Connect learning, dreams and creating

- **Dreams.** [Glasshouse creates a dream](../diffy/learning/core.py#L308) and [the app can show a constellation](../diffy/app.py#L4452). The [experience registry](../diffy/experience/model.py#L54), creation motivation and evolution scoring recognize a dream event, but there is no production writer for it. Record a permitted, anonymous event once when a dream is woven, even when motion is reduced. Never promote dream content to factual recall.
- **Making across restarts.** [The expedition decision](../diffy/app.py#L2147) reads a saved bench but uses the last invention's inspiration only when the live toy exists. A stocked saved bench could trigger with zero new moments. An empty one could fail to start after four new moments because [restocking](../diffy/den/runtime.py#L607) waits for opening. Test both cases before and after restart. Preserve the reason for making, the cooldown and owner control.
- **Related histories.** Glasshouse learning, approved Chat memories, the experience book and Den objects serve different purposes. Preserve those permissions. Let the person follow an eligible connection and see why it exists. Confirm that correction, deletion or revocation stops the corresponding detail from resurfacing in new replies.
- **Discovering a creation.** Creation stories and a brief keepsake show-off exist. A quiet invitation to see a new object on return is a design opportunity. It should happen once, respect availability, identify actual contributors and tolerate dismissal.

## 4. Breadth that was deliberately deferred

These are choices about the future product, separate from the failures above.

| Area | Current boundary | Deferred or unverified |
|---|---|---|
| Growth | Que → Qir, Piv → Pyrel, Glim → Gald. Attained forms can be expressed again. | Additional branches, later stages and an optional creature-led hint that it is ready. [Evolution notes](VITATRIX_PHASE4.md#L192) |
| Making | [Three invention families](../diffy/den/craft.py#L90) with variations and [four qualifying keepsake origins](../diffy/den/keepsake.py#L41). | More kinds of creative material, additional keepsake origins and a broader invention catalog. |
| Apprentices | Zi can observe, imitate an invention visit, gather resources and help with builds. | Actual pickaxe use, copying a gesture, distinctive teaching styles, Bo and Lu, and any departure story. [Apprentice notes](VITATRIX_PHASE5.md#L211) |
| Connected play | Local audience gestures, presentation mode and companion capture exist. | Playdates, viewer embers, voting, platform integrations, audience-specific performance and separate Den capture. [Connected design](CONNECTED_READINESS.md#L137) |
| Windows delivery | The redesign had an isolated wheel test and native UI checks. | Real multi-monitor scale transitions, physical tray and Explorer restart checks, virtual-camera readback and FyXcams hardware coverage, signed installer and upgrade/removal qualification. [Capture qualifications](CONNECTED_READINESS.md#L284) |

## 5. End-to-end acceptance for the next build

1. Start with an existing unnamed dot and a few synthetic shared moments. Give it a private name. Verify the ID and existing memories stay intact.
2. Compare all three companions, preview Glim, restart, postpone, then choose Piv. Simulate a failed save before a successful retry. Verify exactly one lasting identity.
3. Confirm movement, body, chosen colors, permitted voice and curiosity agree immediately and after relaunch. Switch modes and recheck the user's overrides.
4. Trade a line, let a qualifying object form, then return. Inspect the real source of the object. Ask about it in permitted local chat. Verify that an unknown event elicits no invented memory.
5. Correct or forget a teaching, revoke a permission, enter presentation mode and disable the Den. Test a pending initiative and long idle period. Verify privacy and the off switches.
6. Approve growth, withdraw, then immediately reload. Confirm nothing starts. Give fresh approval, witness the transformation, and verify the same individual and history survive. Replay the meeting without opening a second adoption.

## Evidence limits

The prior redesign run reported 1,199 tests with one skip, followed by 63 focused tests on the final UI. This review used separate source tracing and isolated failure probes. The probes exercised production methods with temporary profiles, synthetic input, selected test doubles and simulated time. They did not connect to a model, sample the desktop or test physical devices. The checks above describe proposed fixes and completion criteria. No application behavior was changed in this audit.

