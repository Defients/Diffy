# Returning friends in the Den

[Watch the reunion](shots/Defster-Zi-reunion.mp4) · [The first visit](COMPANION_PLAYDATES.md) · [Browse the friend book](shots/Friend-book.png)

## Meet, remember and meet again

1. Open **Nest → The Den → Playdates** and turn on [**Remember friends**](shots/Friend-choice.png). It starts off. The Den, experience and saving must be on. Leave **Include Zi** checked if he has moved in and you want him to join.
2. Pick a local visitor, or invite one friend on your private network. For network recognition, both owners must turn on **Remember friends** before pairing. Hosts using this option issue a new invitation format. Turn it off to host an older build.
3. Let a move finish. Try **Pass the star** and watch the star come back. A request, an unfinished greeting or a declined invitation leaves no record. Leaving during a later move preserves what was already completed.
4. Choose **End playdate**. Under **Our friends**, select **See story** for the visit count, Zi's participation and the [most recent playdates](shots/Friend-story.png). Each PC gives a network friend a local nickname. Your friend may know your dot by a different nickname.
5. Quit and reopen Dïffy. Pick the same local visitor or use a fresh invitation with the same friend. Either owner can host. After approval, [the dots lean in under a heart of lights](shots/Friend-return.png). A returning Zi bounds up to greet a friend he knows. After two visits playing the same game, look for a [special greeting](COMPANION_TRADITIONS.md).
6. Press **Play our favorite** to play their regular game again. If Zi has a different favorite and has joined this visit, each game has its own button. Before a tradition forms, **Play it again** offers a star pass if you played it last time, or the last distinct move of that visit. Each button sends the same ordinary move request as tapping the activity yourself.

A local Que, Piv or Glim is a recurring offline visitor. A network friend has a separate identity for this pairing. Two friends with the same form stay distinct. Changing a dot's personal name, evolving, switching host roles or receiving a new network address does not change a saved pairing.

## Make something together

Each completed star pass can make a [playdate keepsake](COMPANION_CHARMS.md).
You can hang one in your private Den or let it go while keeping the visit.
Forgetting a friend also removes all their keepsakes from this PC.

## Ask privately

Try “Who did we play with?”, “What was our last playdate?”, “Who are Zi’s friends?” or “What did Zi play?” Use a nickname from your book in “Do you remember Bee?” or “Does Zi remember Bee?” The answer uses only the local book. When Zi has a playdate on record, “What does Zi remember?” can include both his lessons and a playdate.

Supported playdate questions get a temporary answer inside Chat. Dïffy keeps this turn out of the saved transcript, recap and model requests. It disappears on the next message or when you close Chat. Ordinary conversation and messages you send yourself still follow your Chat settings.

## Ask for another visit

The book also keeps a coarse local deadline for each [playdate request](COMPANION_REQUESTS.md).
Home keeps the friend anonymous. Open the Den for the request or ask “Who do you miss?”
A request never sends a notification to the other person.

## Pause or erase

- Turn off **Remember friends** to stop recognizing, reading and saving friends. Previous records stay protected on disk. You can switch it on again or use **Erase saved friends** while it is off. Switching off the Den or experience saving also pauses recognition.
- **Our friends → See story → Forget** removes that friend's local record and pairing. **Forget all friends and playdates** removes the whole file. Resetting the Den or forgetting the whole experience book also removes saved friends.
- Forgetting on one PC breaks recognition on both sides at their next meeting. It cannot erase the other owner's local copy. If both opt in again they can start a new friendship. No old visit history is transferred.
- The book holds up to 12 network friends plus three offline visitors. It keeps lifetime visit counts, counts with your Zi, the most recent public form and six recent visits per friend. Each visit lists distinct completed moves in first-play order. A full book preserves the existing friends and leaves new arrivals temporary on that PC.

## What the apps exchange

**P12** extends the [playdate connection](../diffy/den/pairing.py). The original temporary invitation is still supported. A recognition-enabled invitation signals the host's preference. The guest can choose a temporary visit. No existing friend bypasses the one-use invitation, the guest's request or the host's approval.

When both owners agree, the encrypted connection carries fresh random contributions and a fixed-size set of per-visit proofs. The apps check for a shared, random pairing key. They use [Python HMAC](https://docs.python.org/3.15/library/hmac.html) and [secure random bytes](https://docs.python.org/3.15/library/secrets.html#secrets.token_bytes). Padding and shuffling keep the transmitted list size and order independent of the book. The two apps learn whether they have a pairing in common. Neither sends stored keys, owner names, nicknames, contact lists, stable profile IDs, timestamps or previous activities. A connection still exposes its network address and timing to the other PC. Keep invitations private.

**P13** keeps a [separate local friend book](../diffy/den/friends.py). Both sides record only completed activities from the current visit. Only the owner who included their Zi credits him with the experience. The other player's Zi can appear in the room without creating a local Zi memory. The P14 and P15 playdate shelf uses this same protected book. It stays separate from lesson progress, dreams, the journal and personal memory paintings.

The file `friends.json` beside the configuration contains a protected payload bound to the local companion. It uses [Windows user data protection](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata). Moving the file to a different profile or Windows installation can make it unreadable. The app preserves an unreadable file until you explicitly erase it. Keep your account and backups private. This feature cannot protect against another program running as you, third-party screen recording or someone watching your display.

## Reproduce on Windows

Use the system Python from the project root. The optional recording requires FFmpeg.

~~~powershell
python -m unittest discover -s tests -p test_friends.py
python -m unittest discover -s tests -p test_playdates.py
python -m unittest discover -s tests -p test_nest_redesign.py
python tools/playdate_journey.py
python tools/friend_journey.py --record
python -m unittest discover -s tests
~~~

The [reunion journey](../tools/friend_journey.py) uses two disposable profiles and restarts both applications twice. It moves a temporary invitation through a test pipe and uses actual TLS on loopback for the playdate. No personal profile, clipboard or messaging account is needed. Screenshots capture only the generated Nest windows. The silent video comes from the rendered room. Outputs go to `build/friends`. This local check does not qualify connectivity or firewall behavior across two physical machines.

## Verification on Windows

Python 3.15 ran all 18 [friend tests](../tests/test_friends.py) and 18 [original playdate tests](../tests/test_playdates.py). The Nest check used a full 12-friend list, a 1152 × 720 work area and 150% scaling. It opened the final story, verified its scroll position and cancelled a removal.

The full run covered 1,306 tests in ten groups. The only skip was a preset symbolic-link test. The timing-sensitive apprenticeship cost check exceeded 30% on two runs (34.34% and 30.07%). It passed three standalone repetitions and the complete nine-test apprenticeship group passed on an isolated rerun. Across those runs, 1,305 distinct tests passed. The timing limit and test remain unchanged. This variation limits confidence in the timing margin.

The recorded journey passed on both sides through two restarts. In this recording the local nickname was Bee. The guest from the first visit hosted the second. Both recognized the return, replayed the star pass and preserved their own histories. One owner then forgot the friend. Neither app recognized the next visit. The local Glim was still familiar.
