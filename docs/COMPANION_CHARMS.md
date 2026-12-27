# Make a playdate keepsake

[Watch Defster and Zi make two charms](shots/Defster-Zi-keepsakes.mp4) · [See the private shelf](shots/Playdate-shelf.png)

![Wish star, Moonflower, Little planet and Heart drop](shots/Playdate-designs.png)

## P14 · Make it together

Open **Nest → The Den → Playdates**. Choose **Include Zi** if Zi lives with you. To keep your creation after leaving, enable **Remember friends** before starting. For a network visit both owners must choose this. The [friend book guide](COMPANION_FRIENDS.md) covers pairing and permission settings.

Choose a local visitor or invite a friend. Wait for the move you want to start, then choose **Pass the star**. The gold line above the buttons tells you which design the current gesture will make. Each owner can queue one move. If another move plays first, that changes the design.

| Gesture before the pass | What the dots make |
| --- | --- |
| Wave, including the opening greeting | Wish star |
| Double hop | Moonflower |
| Little orbit | Little planet |
| Play bow | Heart drop |

The dots send strands of light into the gold setting as they catch the star. Their public forms supply the colors. When Zi participates he adds the little turquoise pearl. The charm settles at the edge of the room. A repeated pass uses the most recent gesture. The dots can also do this on their own.

A completed pass saves immediately when allowed. Ending the visit mid-pass leaves no new piece. Repeating the same design in a visit keeps one copy. A new visit can create another. Each friend has six slots, independent of the six recent visit summaries. A full shelf preserves all its pieces. Let one go and make a new one on a later visit.

## P15 · Bring it home

1. End the playdate. Open **The Den → Playdate keepsakes** or **Playdates → Our friends**. Choose **See story** next to the friend.
2. Use **Previous** and **Next** to browse. The shelf shows the visit number and the gesture that shaped each keepsake. Only your own Zi gets credit in your memories.
3. Choose **Hang in Den** and turn on **Show the room**. One pendant hangs in the private Den at a time. Changing it returns the previous one to its shelf. The choice survives a restart.
4. **Take down** keeps the piece. **Let go** removes one piece after confirmation. The visit stays in the book. Forgetting the friend also removes their keepsakes and any hanging copy here. The other owner controls their own shelf.
5. Try asking Chat “What keepsakes did we make?”, “What keepsakes did Zi make?” or “What did we make with Comet?” using the nickname from your book. These local answers stay out of the saved transcript and model requests.

## Privacy and continuity

The [room](../diffy/den/playroom.py) makes a [design](../diffy/den/charms.py) from the current visit’s public gesture, left and right forms and presence of Zi. Each PC renders the same design independently. This adds no network messages. No desktop image, shelf contents, friendship history, personal painting, keepsake file or private name is sent.

The [protected friend book](../diffy/den/friends.py) stores the recipe, local participation, visit number and display choice with the friend. Old records open with empty shelves. Past star passes never invent a keepsake. The Den’s personal memory paintings and experience journal remain separate.

Temporary visits show the animation and keep no copy. Disabling recognition, experience or saving hides the shelf and the hanging piece. Presentation mode hides the private Den. The streaming stage and future playrooms never draw your saved collection.

## Repeat the checks on Windows

Run these commands in the project root with the system Python. Recording requires FFmpeg.

~~~powershell
python -m unittest discover -s tests -p test_playdate_charms.py
python tools/playdate_journey.py
python tools/friend_journey.py --keepsakes --record
python -m unittest discover -s tests
~~~

The [native test](../tools/friend_journey.py) uses two disposable profiles, real Windows app windows and a loopback connection. It checks matching designs, restarts both apps twice, swaps the host, verifies local Chat recall and the hanging piece, removes one piece and forgets one friendship. A separate test pipe carries the invitation and compares the results. The recording uses generated Den frames. Nothing is broadcast. The [regression checks](../tests/test_playdate_charms.py) cover interrupted passes, old records, bounded storage, failed writes, private replies and matching shared frames with and without a saved pendant.

The Windows discovery run completed in ten groups with 1,315 passes, one skip for unavailable symbolic links and no failures. The final 56 focused checks included two additional privacy tests. Two physical PCs and their firewall or network conditions were not tested.
