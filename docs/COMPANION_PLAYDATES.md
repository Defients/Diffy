# Playdates in the Den

[Watch Defster and Zi play with Que](shots/Defster-Zi-playdate.mp4) · [Choose a visitor](shots/Playdate-friends.png) · [See the controls](shots/Playdate-together.png)

## Try a first visit

Adopt a companion and enable **The Den**. If you want Zi to join, he can move in through **Companions → Lessons with Zi** once you have a standing invention. Let any meeting, lesson, build, keepsake pressing or transformation finish first.

Open **Nest → The Den → Playdates**. Choose **Que**, **Piv** or **Glim** under **Invite a dot on this PC**. This starts a local visit with no network connection. The private Den can be open or closed. The room returns to that state when you leave.

Try **Pass the star**. Your dot sends the light to Zi, Zi passes it to the visitor and the visitor sends it home. Without Zi the dots pass directly to each other. Try **Wave**, **Double hop**, **Little orbit** and **Play bow**. The leader moves first and the others echo. Leave the controls alone and the dots take turns on their own.

The star pass also makes a [keepsake](COMPANION_CHARMS.md) from the
preceding gesture. Choose **Remember friends** before the visit to keep
it after you leave. Both network owners must opt in.

## Play with one friend

Use the same build on two Windows PCs on a trusted private network. Each owner can choose **Include Zi** if Zi lives in their Den. One little Zi joins when either or both owners include him. Neither owner's lessons travel.

1. The host chooses **Invite a friend** and the private address the other PC can reach. **This PC only** works only between processes on the same computer.
2. Choose **Copy private invite**. Send it to one trusted friend in private. The code contains the host's address and a secret key. Clipboard history, clipboard sync and your messaging app may retain it. Keep the code off stream.
3. Your friend chooses **Join a friend**, pastes the code into the masked field and selects **Review invite**. Review shows the destination without connecting. Verify the address with the host before selecting **Request visit**.
4. The host can reopen **Playdate controls** from the tray. Confirm with your friend that they just requested a visit. Someone else with a copy of the invitation could also request entry. Choose [**Let them in**](shots/Playdate-approval.png) or **Decline**. If in doubt, decline and make a fresh invitation.
5. The host is on the left and the guest on the right. Each owner can request one move at a time. A turn lasts about 4.6 seconds. Both see the same sequence, with timing differences possible across PCs.

Closing the Nest leaves the visit running. Click the tray icon to reopen controls, pass the star or **End playdate**. Either person can leave. The invitation window lasts two minutes and admits one connection. Network visits last up to 30 minutes. A disconnect, desktop lock, pause, hide, presentation mode or app exit ends the visit. Restarting always starts offline.

If a request fails, check the selected private address, that both PCs can reach each other and that the invitation is still open. Guest Wi-Fi isolation or a firewall can block a connection. There is no public matchmaking, relay or router setup. Do not forward a port. Offline visitors remain available.

## Remember a friend

By default each visit stands alone. If both owners choose **Remember friends** before meeting, Dïffy can recognize the other dot on a new invitation. [Returning friends](COMPANION_FRIENDS.md) explains the reunion, local story and erasure controls. A host with recognition on issues a newer invitation format. For an older guest, turn recognition off before creating an invitation.

## What can cross the connection

| When | What the other PC can learn |
| --- | --- |
| Connection | The network address, connection timing and possession of the invitation. Before approval the app exchanges only a fixed waiting signal inside the encrypted connection. |
| After both agree | The public species or evolved form, whether the owner included Zi, the leader and one of five moves. |
| Optional recognition | The new invitation format signals a request for recognition. After approval both apps can agree to check for a previous pairing. Each learns whether this friend is familiar. |
| Always private to this feature | Personal names, IDs, desktop and window contents, audio, cursor and positions, chat, observations, memories, dreams, drawings, lessons, inventions, personal keepsakes and saved shelf choices. |
| Shared charm | Both PCs draw the current piece from the same public moves and forms. The connection carries no files or images. |

**P10** uses [a temporary room](../diffy/den/playroom.py) with separate bodies, a fixed 60 Hz physics step and its own seeds. Each PC builds every frame locally. No private actor, room image, monitor geometry or saved object supplies the performance. The private simulation pauses during play. Visits never add lessons, experience or journal entries. The optional friend book is separate.

**P11** uses [one direct connection](../diffy/den/pairing.py) on the chosen loopback or private IPv4 address. A fresh 32-byte secret authenticates a TLS 1.3 session with [Python's TLS pre-shared key support](https://docs.python.org/3.15/library/ssl.html#ssl.SSLContext.set_psk_client_callback). If support is missing, pairing stops. The listener closes on the first authenticated connection. Form and turn messages are single bytes from fixed lists. Both ends check values and bound their queues. The host selects turns and each PC simulates the results independently. Neither owner can send arbitrary text or control the other desktop through a move.

Dïffy holds proactive screen-aware prompts during invitations and play. The public stage and viewer commands are unavailable during a visit. These controls govern Dïffy's own features. A separate desktop recorder, messaging app or participant can still record what they can see.

## Repeat the checks

From the project root on Windows with the system Python, run

~~~powershell
python -m unittest discover -s tests -p test_playdates.py
python -m unittest discover -s tests -p test_nest_redesign.py
python tools/playdate_journey.py --record
python -m unittest discover -s tests
~~~

The [journey](../tools/playdate_journey.py) uses two real app processes with separate disposable profiles. It passes a test invitation through a private pipe in place of a clipboard or chat service. Pairing and turns use real TLS on loopback. The two owners visit with Zi, play, disconnect and restart. The harness checks the private stores and reopens a private Den under the production loop. The optional recording requires FFmpeg and reads only the locally generated playroom buffer. Test images and video go to `build/playdates`.

The [regression tests](../tests/test_playdates.py) cover denied, expired, invalid and reused invitations, unsupported encryption, a connection interrupted during setup, overlapping taps, lost permission and failed rendering. They compare simulations across frame rates and private profiles, check Zi's catch order and verify that offline visits open no socket.

## Original P10 and P11 Windows verification

With Python 3.15.0, all 18 playdate tests and seven Nest tests passed together. The full discovery run across ten independent groups had 1,286 passes, zero failures and one skip. Windows did not allow creating a symbolic link for an unrelated preset test.

The two-process run passed with and without Zi, all three local visitors, approval from the reopened Nest, a shared wave, a pass led by the host and an orbit led by the guest. Both apps restarted offline. The saved test profiles contained neither the invitation nor the other owner's test message. The private simulation paused and resumed in the main app loop. The silent 13-second clip shows the generated room at 560 × 420.

This run used one PC. Reachability, firewall prompts, latency and disconnects between separate physical PCs still need an independent check.
