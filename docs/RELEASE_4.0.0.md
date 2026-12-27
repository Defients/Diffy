# Dïffy 4.0.0 for Windows

27 December 2026 · Windows x64 · Portable build

## Open Dïffy

Exit an older copy from the tray. Extract `Diffy-v4.0.0-Windows-x64.zip`
into a folder you intend to keep, then open **Diffy.exe**. A source
checkout with a completed build also has `dist/Diffy.exe`. The
[quick start](WINDOWS_QUICKSTART.txt) covers the first meeting, privacy
settings, stream setup, upgrades and removal.

- [Try Que, Piv and Glim](COMPANION_COMPARISON.md) and [keep one identity](COMPANION_CONTINUITY.md)
  across the Nest, Chat and the Den.
- [Turn a dream into an invention](COMPANION_DREAMS.md) and
  [help Zi learn](COMPANION_MENTORSHIP.md).
- [Share the public stage](COMPANION_STREAMING.md) with viewer controls.
  The Windows helper accepts fixed actions such as `Diffy-Chat.exe !wave`.
  OBS should capture only **Diffy Capture**. Check other sources and audio
  before sharing.
- [Host a playdate](COMPANION_PLAYDATES.md), [recognize a friend](COMPANION_FRIENDS.md),
  [make a keepsake](COMPANION_CHARMS.md) and [develop traditions](COMPANION_TRADITIONS.md).
  [Requests](COMPANION_REQUESTS.md) and [planned visits](COMPANION_PLANS.md)
  stay private. Each new network visit needs fresh approval.

## Keeping an existing companion

The app continues to use `%APPDATA%\Diffy`. Exit first and back up that
entire folder privately before changing versions. The 4.0.0 version stamp
applies to app settings. Individual stores keep their own schemas. Neither
a personal name nor a particular species is imposed on a new profile.

The desktop launchers now guard the profile directory against simultaneous
writers in one Windows session. Close older versions before opening 4.0.0.
Login startup uses the installed executable path. If you change folders,
toggle **System → Launch on login** off and back on in the intended copy.
An explicitly supplied config path keeps its own log and skips migration of
the default login entry.

To roll back, exit 4.0.0, preserve your latest data and restore your own
pre-upgrade profile backup before launching the prior version. A binary
backup alone does not revert saved data. The release check used a local backup
of 3.1.0 in `dist/previous-3.1.0`. The normal release ZIP contains no
previous builds, profile files, chat history, testing screenshots or logs.

## Rebuild and verify

Build on Windows x64 with Tk and a Python runtime supporting TLS-PSK.
This build used Python 3.15.0, NumPy 2.5.4, PyInstaller 6.22.3,
sounddevice 0.5.6 and Vosk 0.3.45. Pillow 13.0.0 was used for window checks.
Optional conversation and speech recognition models are separate.

~~~powershell
python -m unittest discover -s tests
python tools/bench.py 20
python -m PyInstaller --noconfirm --workpath build/windows-v400 --distpath dist/v4.0.0 tools/windows_release.spec
python tools/package_windows.py
python tools/windows_smoke.py --previous dist/previous-3.1.0/Diffy.exe
.\dist\v4.0.0\Diffy-Console.exe --version
Get-FileHash .\dist\Diffy-v4.0.0-Windows-x64.zip -Algorithm SHA256
~~~

Omit `--previous` and its argument if the earlier binary is unavailable.
In that case the smoke check uses a synthetic 3.1.0 profile. The packaging
check validates Windows product and file versions, target architecture,
included modules, key native libraries and the exact ZIP contents. The
console build stays outside the portable ZIP. Compare the ZIP digest to
`dist/Diffy-v4.0.0-Windows-x64.sha256`.

These additional Windows checks use temporary profiles on an interactive
desktop. The audition plays three quiet calls. Network journeys use two
local processes and the playdate tests advance a controlled clock.

~~~powershell
python tools/companion_journey.py
python tools/audition_journey.py
python tools/dream_journey.py
python tools/mentor_journey.py
python tools/stream_journey.py
python tools/playdate_journey.py
python tools/friend_journey.py
python tools/friend_journey.py --keepsakes
python tools/friend_journey.py --traditions
python tools/friend_journey.py --requests
python tools/friend_journey.py --plans
~~~

## Local release checks

The release was exercised on Windows 11 x64 with disposable data.

- **Automated suite** · 1,355 tests in ten groups, 1,354 passed and one
  skipped. There were no failures or errors. Windows did not allow the
  symbolic link needed for the skipped preset test. After an earlier run
  hit memory pressure, the final run limited concurrency to three groups
  and ran the apprenticeship cost checks first.
- **Portable build** · Extracted into a fresh folder, opened the welcome
  window, ran a synthetic named Piv profile in the previous 3.1.0 executable,
  then opened and reopened it in 4.0.0. The identity, preferences and Den
  survived. The Nest opened from the tray. A second launch was blocked.
  The app exited cleanly and removing the extracted files left the profile.
- **Viewer helper** · Tested the packaged helper offline and against a local
  stage listener. It rejected additional text and accepted a fixed wave.
  The stage check exercised a busy port, fresh credentials, rate limiting,
  private surface suppression, public image isolation and restart offline.
- **Companion** · All eleven Windows journeys above passed. They covered
  adoption, comparison and quiet mode, dreams, creation, growth, Zi's lessons,
  streaming, playdates, recognition, keepsakes, traditions, requests and
  scheduling. Both sides cleared the reminder on the correct reunion and
  stopped recognizing the friend after erasure.
- **Visual checks** · Inspected the welcome and returning Nest windows,
  the comparison at regular, enlarged and short sizes, Zi's chat recall,
  stage controls, a public frame, the keepsake shelf and the playdate clock.
- **Packaging** · Verified the ZIP contents byte for byte, including its
  copy of the desktop app. The separately installed Python wheel matched
  all 180 Python modules. Both module launchers reported 4.0.0. The
  20-frame benchmark completed as a smoke check.

The executables are unsigned. Testing used no external broadcast. The checks did not cover a separate physical PC, Windows 10,
an actual login cycle, physical microphone quality or a live OBS stream.
The login tests checked command generation without changing the Run key.
