# A little request for another playdate

[Home](shots/Request-home.png) · [The private request](shots/Request-den.png) · [Remembering friends](COMPANION_FRIENDS.md)

## P18 · Missing a friend

In **Nest → The Den → Playdates**, enable **Remember friends**. This is off by default. **Ask for another playdate** is on within that choice. Turn it off to keep your friend book without requests. The Den, experience and saving must be enabled. Both owners must opt into remembering a network visit.

Finish a move with a local visitor or an approved network friend. About two days later, even if Diffy has been closed, Home can show a little request. Home leaves the friend unnamed. Open it to see the friend's local nickname and what the dots would like to play. Zi joins the question only if he lives here and has actually played with that friend. A guest bringing their own Zi never gives your Zi a memory.

When Zi joins, the request draws on games he took part in. It uses a [favorite](COMPANION_TRADITIONS.md) when possible, otherwise a recent game or a simple invitation to play. Diffy cannot tell if the other person is online or misses you.

Try asking Chat “Who do you miss?”, “Who does Zi want to play with again?” or “Do you miss Glim?” These supported questions get temporary answers outside saved chat history, recaps and model requests. Other conversation follows your Chat settings.

## P19 · You decide

- **Play with Glim** starts a local visit. The button names the offline visitor. The usual Include Zi choice applies.
- **Plan invite** opens the private invitation options. Pick an address to create a fresh code, send it privately to the right person and approve the visit yourself. A request cannot find a friend online. Their identity is checked only after approval.
- **Pick a time** opens the [playdate planner](COMPANION_PLANS.md). Saving replaces that request with a private reminder.
- **Tomorrow** pauses requests for roughly 24 hours, including other friends already waiting.
- **Skip this time** stops requests for that friend until another remembered visit. Other waiting requests pause for a day.
- **Forget** in the friend's story removes that friendship, its request and its keepsakes from this PC. The other owner controls their own copy.

Only the oldest due request appears at a time. Opening it, backing out or leaving before a move finishes leaves it pending. A saved move with that friend starts a fresh wait. The book stores one coarse hour per friend inside the existing Windows-protected file. A zero means no pending request. Older records without a deadline wait until the next saved visit. Timing uses the PC clock and can shift if the clock changes.

## Privacy

The request stays inside the Nest and supported private Chat replies. No tray alert, desktop bubble, automatic invitation, journal entry or public stage graphic is created. Requests are suppressed during a playdate, presentation, streaming, pause, hiding, a request for space or a locked or unknown desktop session. The private book is separate from the public moves, lesson progress, personal paintings and dreams. Sharing your whole screen or opening private windows in front of others can still show them.

## Repeat the checks on Windows

~~~powershell
python -m unittest discover -s tests -p test_playdate_requests.py
python -m unittest discover -s tests -p test_nest_redesign.py
python tools/friend_journey.py --requests
python -m unittest discover -s tests
~~~

The [journey](../tools/friend_journey.py) uses two disposable profiles, two Windows processes and an encrypted connection on one computer. It advances only the [friend book](../diffy/den/friends.py) clock. It exercises Home, Chat, an interrupted offline return, skipping, snoozing, opening and cancelling an invitation, a reunion with a favorite game, three restarts and forgetting. It checks the original private data and saved Chat histories on both sides. [Regression checks](../tests/test_playdate_requests.py) cover time boundaries, wrong attribution, older records, permission changes, failed writes and private replies. Real elapsed days and connectivity between separate computers were not tested.

The Windows run with Python 3.15 completed 1,339 tests across ten groups. 1,338 passed and one unrelated symbolic-link check was skipped. All 77 focused checks passed, including the 150% Nest layout. Both runs of the restart journey passed. The screenshots show the second run.
