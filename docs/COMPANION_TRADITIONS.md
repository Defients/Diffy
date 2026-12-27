# A special hello for each friend

[Watch Defster and Zi greet a returning friend](shots/Defster-Zi-traditions.mp4) · [See the friend story](shots/Tradition-story.png) · [See the replay button](shots/Tradition-return.png)

![Twin springs, Moon dance, Ribbon bows and Shooting stars in four simulated reunions](shots/Tradition-greetings.png)

## P16 · Find a tradition

1. Open **Nest → The Den → Playdates**. Turn on **Remember friends** and include Zi if he lives in the Den. For a network visit both people must opt in. You can also choose a recurring offline visitor.
2. Choose **Little orbit** and wait for the orbit to finish. End the playdate. Repeat with the same friend on another visit.
3. Reopen Diffy. On the next visit look for a ring of blue and gold light. The friends lean into a mirrored orbit. If Zi joined both games, he answers with his own smaller orbit a moment later.
4. Choose **Play our favorite** to request a full turn. You can also choose any other move, or leave them to play. The greeting never queues a game or makes a keepsake by itself.

| Game completed on two or more recent visits | Greeting | What to watch for |
| --- | --- | --- |
| Double hop | Twin springs | Two little jumps under a pair of glowing arches |
| Little orbit | Moon dance | A mirrored circle under a tilted ring of lights |
| Play bow | Ribbon bows | Both friends dip as a spark traces a figure eight |
| Pass the star | Shooting stars | Each dot springs up in turn under a five-pointed star |

## P17 · Remember what they like

Open **Playdates → Our friends → See story** for their greeting, favorite game, how many recent visits included it and what else they play together. Zi gets his own favorite based only on visits your Zi joined. When the two favorites differ, **My pick** and **Zi** let you choose which to replay during a visit with Zi.

Try “What are our playdate favorites?”, “What’s our tradition with Moss?” or “What does Zi like to do with Moss?” Replace Moss with a nickname from your book. These supported questions get temporary answers on this PC. They stay outside the saved Chat transcript, recaps and model requests. Other conversation follows your usual Chat settings.

### How favorites change

- Diffy uses the six most recent saved visits with that friend. A finished game counts once per visit, including games the dots start on their own. Ten hops in a row still count as one visit. Waves never count because every visit opens with one.
- The most frequent game becomes the greeting once it appears on two visits. Ties favor the newest visit, then the last distinct game first introduced on that visit. Other repeated games appear alongside it in the book.
- A visit updates the book as moves finish. A new greeting takes effect on the next visit. If older visits fall outside the six, a favorite can change or fade. Zi's lifetime visit count and the [keepsake shelf](COMPANION_CHARMS.md) remain independent.
- The [favorite calculation](../diffy/den/traditions.py) works on existing records after restart. There is no extra file, permanent score, or copy of your chat or journal.

### Privacy and control

The [room](../diffy/den/playroom.py) draws a local opening flourish from the selected move keys. Both computers still exchange the usual public turns. A replay button requests just the chosen public move. The app sends no tradition name, activity ranking, saved visit, screen image, private Zi lesson or friend nickname. The two owners can see different greetings. A visiting Zi never adds a visit to your own Zi's history.

Temporary visits have no remembered greeting. Turning off recognition or experience saving hides existing records. Presentation mode bars playdates. **Forget** removes the local friendship, including its games and keepsakes. The other owner controls their record. See the [friend book guide](COMPANION_FRIENDS.md) for pairing, network visibility and erasure.

## Repeat the checks on Windows

Use the system Python from the repository root. The optional recording requires FFmpeg.

~~~powershell
python -m unittest discover -s tests -p test_traditions.py
python -m unittest discover -s tests -p test_nest_redesign.py
python tools/friend_journey.py --traditions --record
python tools/friend_journey.py --keepsakes
python tools/playdate_journey.py
python -m unittest discover -s tests
~~~

The [recorded journey](../tools/friend_journey.py) uses two disposable Diffy profiles on one Windows PC, two real application processes and a loopback connection. It swaps hosts, restarts both apps three times, checks a first visit, a repeat and a favorite replay, then checks recognition after one owner forgets the friendship. The recording uses the generated Den frames. The four-way comparison above uses staged game choices in the same renderer. Network access across separate physical computers and their firewalls is untested.

The [regression tests](../tests/test_traditions.py) cover older books, repeated moves, interrupted and failed saves, changing favorites, Zi participation, privacy controls, temporary visits, private chat and forgetting. The [Nest tests](../tests/test_nest_redesign.py) exercise a distinct Zi replay at 150% scaling.

## Windows results

The full Python 3.15 suite ran in ten groups. It passed 1,329 checks and skipped one unrelated symbolic-link check. All 68 focused tests passed after adjusting the spacing for small Dens. The recorded trip through three restarts passed with the local nickname Moss. The earlier temporary and keepsake journeys also passed. One keepsake run encountered a detached Nest button while other UI tests were active. The test now reacquires the visible playdate controls after each refresh and checks they are live before pressing them.
