# Bring Defster and Zi on stream

[Watch the 18-second stage preview](shots/Defster-Zi-stage.mp4) · [See the Nest controls](shots/Stage-setup.png)

## Rehearse in Dïffy

1. Open **Nest → Trust & privacy → Streaming**. Pick **With Zi**, **Night** and **480**. If Zi hasn't arrived, the stage opens solo. In the enabled Den, build an invention and use **Companions → Lessons with Zi → Invite Zi**. Reopen the stage after he moves in.
2. Turn on **Open public stage**. **Wave**, **Cheer**, **Ember** and **Vote orbit** let you rehearse without a bot. They open the local preview if needed. Watch for the smaller dot following the bigger one's lead.
3. Move the window with the corner buttons or drag it. Choose the size, cast and background before connecting a bot. Changing any of those three rebuilds the window and turns off viewer commands.
4. Leave **Viewer commands** off for a performance without audience input. Nothing in Dïffy starts a broadcast.

## Set up OBS

Use a scene with **Window Capture** and select the window titled **Diffy Capture**. Set window match priority to **Window title must match**. Disable cursor capture and audio capture. Remove any display source and check the rest of the scene, including global desktop audio, before going live. Use a short local recording to check the result.

**Night** includes the star field and floor. **Green** is for a Chroma Key filter. The more aggressive default green key can remove Glim's body. In the local Windows Graphics Capture test, green with **Similarity 150**, **Smoothness 55** and **Spill Reduction 35** kept Glim and Zi visible.

| OBS source checks at 480 × 480 | Saved frame |
| --- | --- |
| BitBlt with Night | [Piv and Zi](shots/Stage-OBS-night.png) |
| Windows Graphics Capture with Green and the default green key | [Piv, Zi and the ballot](shots/Stage-OBS-key.png) |
| Windows Graphics Capture with Green and the adjusted key | [Glim and Zi](shots/Stage-OBS-Glim.png) |

The black area in a keyed source screenshot is the empty background. Check the composite over your intended scene. The images above are OBS source screenshots from an isolated portable OBS Studio 33.1.0 profile on Windows. The short silent preview uses Dïffy's own public window buffer.

## Connect your local bot

Turn on **Viewer commands**. The status changes to **Bot listening** when the local listener opens. From the extracted Windows folder, try a wave.

~~~powershell
.\Diffy-Chat.exe !wave
~~~

For a Python installation or source checkout, use the bundled module.

~~~powershell
python -m diffy.events.relay !wave
~~~

The helper prints **accepted**, **paced**, **rejected** or **offline**.
In your local chat tool, map each exact trigger to a fixed action.
For a wave, select **Diffy-Chat.exe** and set its argument to `!wave`.
Repeat with the desired commands below. Never substitute a viewer's chat
line, name or other free text into a command or shell. A long-running
local bot can pipe one command per line to the helper without arguments.
Uppercase prompts work too.

| Chat trigger | On stage |
| --- | --- |
| !wave | The pair sway in a wave. |
| !cheer | Two happy hops. |
| !pat | A little dip in response. |
| !treat | They lean toward one another. |
| !startle | A short jump back. |
| !ember | Both reach toward a passing light. |
| !hop, !orbit, !bow | Open a ten-second vote or add a vote to the current round. |

Each accepted command adds an ember that fades over six seconds. The stage can hold 24. A new reaction may wait for the current move to finish or just add light. Votes appear under three prompts with a countdown. The leading choice lights up gold. The display shows up to eight lights per choice, and the tally continues beyond eight. The winner gets a full duet. Tied favorites go to Que's hop, Piv's orbit or Glim's bow when that choice is tied for first, then to the first tied prompt from the left.

The tally counts accepted messages. Dïffy receives no viewer identities. Set per-person limits in the chat tool if you want one vote per person. Keep moderation and account credentials there too. Dïffy does not sign in to a streaming service.

## Go live and stop

Enable **Presentation mode** last. It closes the Nest, chat and inspectors, hides the private Den and suppresses commentary, toasts, voice and memory marks. Verify the OBS preview, then start and stop broadcasting in OBS.

- Click or right-click Dïffy's tray icon and choose **Stop viewer commands** for an immediate break. The stage stays up. **Allow viewer commands** starts fresh with a different credential.
- **Close stage · keep privacy on** closes the public window and listener while keeping private surfaces barred. **End stage and presentation** closes both and restores access to Dïffy. End the broadcast before reopening private windows.
- Closing the window, hiding or pausing the companion, and quitting also stop viewer access. On restart the stage and listener are off. Presentation mode can remain on until you end it in the tray.

## Privacy and integration details

**P8** draws a separate performance inside an opaque Win32 window. A new simulation uses the active species, form, stock theme and the presence of Zi at opening. A custom theme falls back to the form palette. The actors use Den physics and movement styles. They have their own clock, coordinates and random seeds. Neither the desktop overlay nor the private Den supplies a frame. Personal names, chat, screen observations, learned lines, keepsakes, lesson counts, private positions and memories are outside this rendering path. The owner's life can still progress independently. This stage is silent. Presentation mode cannot protect a display capture or control unrelated audio sources.

**P9** accepts commands only on the local PC at POST `http://127.0.0.1:8471/event` by default. The helper reads the active port and temporary bearer token from `%APPDATA%\Diffy\stage-session.json`. That file is private. No credential is displayed or passed on the command line. It is removed on normal shutdown and replaced on the next enable. A crash can leave an expired file. The listener never reuses the old token. Keep the file local, never forward this port, and only run local tools you trust.

A custom bot can send JSON such as `{"event":"wave"}` with the session value in the `X-Diffy-Token` header. The names on the wire are lowercase with no exclamation point. Unknown or duplicate fields are rejected. The optional legacy tag is validated and discarded. There is no state query. The original five gestures and the ember use a four-event burst budget with a refill of one every two seconds, plus individual cooldowns. Ballots have a separate eight-event burst budget, four per second and a 200 ms cooldown per choice. Stale commands are dropped after two seconds. No audience action writes into the companion, Zi, their private memories or settings.

## Repeat the checks

From the project root in PowerShell with the system Python, run

~~~powershell
python -m unittest discover -s tests
python -m unittest discover -s tests -p test_stream_stage.py
python -m unittest discover -s tests -p test_audience*.py
python -m unittest discover -s tests -p test_presentation.py
python tools/stream_journey.py --record
~~~

The Windows journey uses a temporary profile, Tk, a tray icon, Win32 capture windows, loopback HTTP and a second Python process. It requires Pillow for the Nest screenshot and FFmpeg for the optional recording. It checks the buttons, sizes, bot helper, busy port, private screen suppression, unchanged private records, vote result, teardown, restart and permission changes. It writes to `build/stream/`. OBS qualification is a separate check. No account, live viewers or broadcast are required.


### Windows check on 26 December 2026

All 1,268 discovered tests ran in separate groups using the system Python. 1,267 passed. The preset symlink test skipped because symlinks were unavailable. A final run of 73 focused tests passed after making the listener status update immediately. The two-process Windows journey passed with a temporary Piv named Defster and a resident Zi. It exercised a busy port, recovery, an orbit win, a window close, credential rotation and a restart with the saved private chat and lesson intact. No real chat account or live broadcast was tested.
