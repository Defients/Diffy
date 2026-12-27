# Plan a playdate

[Pick a time](shots/Plan-picker.png) · [Home reminder](shots/Plan-home.png) · [Time to play](shots/Plan-due.png)

## P20 · Agree on a time

1. Turn on **Remember friends** and finish a [first visit](COMPANION_FRIENDS.md). Both owners must opt into recognition for a network friendship.
2. Open **Nest → The Den → Playdates → Our friends → See story → Pick a time**. You can also choose a time from a [playdate request](COMPANION_REQUESTS.md).
3. Choose a shortcut or type a local date and time using YYYY-MM-DD HH:MM and a 24-hour clock. Check the local and UTC preview. Choose whether to include Zi, then **Save time**.
4. For a network friend, use **Copy time**. Send that text privately yourself. It contains only a UTC minute, for example `2027-01-12 20:00 UTC`. The other owner opens your dot's story on their computer, pastes the time into **Pick a time**, checks their local preview and saves if they agree. Each chooses independently whether to bring Zi.

You can keep one time per friend. Two friends cannot be booked for the same minute. Use **Reschedule** to change a time or **Cancel plan** to remove the reminder. These choices are local. Tell the other person about changes directly. Saving a plan grants no access, sends no invitation and gives no information about another person's availability.

## P21 · Meet again

Home shows an anonymous reminder. It changes when the playdate is 15 minutes away and when it is time to play. The Den navigation also marks a due meeting. Open **Playdates** for the name, local time, Zi choice and a suggestion from games the dots remember playing. After an hour a missed plan stays available for rescheduling or cancellation.

- For an offline friend, press **Play with** to start.
- For a network friend, one of you chooses **Create invite** and the other uses **Join with invite**. Follow the usual [one-time invitation and approval](COMPANION_PLAYDATES.md). The shared date cannot connect two computers.
- The reminder clears once a remembered visit that began at or after the planned time finishes a move with that friend. An early visit, a different friend with the same appearance, an unaccepted invitation or leaving before the greeting finishes keeps the plan.

Ask “When is our next playdate?”, “When is Zi’s next playdate?” or “Show me our planned playdates” in Chat. Supported questions and replies stay out of transcripts, recaps and model requests. Ordinary conversations follow the usual Chat settings.

## Privacy and timing

The Windows-protected friend book stores the chosen minute and whether to include Zi. Existing friends start without a plan. There is no new service or background connection. The time is absolute, displayed using the PC's current local clock. If a local time is skipped or repeated during a clock change, choose an unambiguous time or paste UTC. Clipboard history can retain explicitly copied times.

The reminder lives in the Nest and private Chat. No system notification or desktop bubble appears. Reopen the Nest after a restart to catch up. Pausing, hiding, presentation, streaming, a locked or unknown session, a request for space or an active visit suppresses reminders. Turning off **Remember friends** or experience saving hides the plans. Turning off spontaneous playdate requests still allows plans you deliberately saved. Forgetting a friend removes their local plan.

## Reproduce on Windows

~~~powershell
python -m unittest discover -s tests -p test_playdate_plans.py
python -m unittest discover -s tests -p test_nest_redesign.py
python tools/friend_journey.py --plans
python -m unittest discover -s tests
~~~

The [Windows journey](../tools/friend_journey.py) uses disposable profiles, two actual app processes and an encrypted loopback connection. It advances only the planner clock and uses a test pipe instead of the system clipboard. It checks agreement on a UTC time, restart, private Chat, reminders, approval, a host swap, completion, another restart and forgetting. The [calendar tests](../tests/test_playdate_plans.py) cover malformed input, collisions, persistence, wrong friends, changed plans, failed writes and privacy. The [Nest checks](../tests/test_nest_redesign.py) exercise the controls at 150% scaling.

## Windows results

The [4.0.0 release checks](RELEASE_4.0.0.md) supersede the earlier test
counts below and include the Windows viewer-command rejection fix.

Both restart journeys passed. The final run included a scheduled offline visit with Glim and Zi, followed by the network visit shown here with Sunny. The shared UTC minute was displayed as 15:00 on the test PC. All 85 focused checks passed. The broader discovery run covered 1,347 tests in ten groups. It had 1,345 passes, a symbolic-link skip and a Windows connection abort (10053) in the unrelated viewer-command rejection test. All 22 audience tests passed when rerun separately. No test limits or expectations were relaxed. Separate physical PCs, different Windows time zones and waiting through a real clock change were not tested.
