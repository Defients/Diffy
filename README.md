<p align="center">
  <img src="docs/shots/diffy-sky.svg" width="100%" alt="Dïffy 4.0.0 for Windows · A little life on your desktop">
</p>

<div align="center">

**[↓ Download Dïffy for Windows x64](https://github.com/Defients/Diffy/releases/download/v4.0.0/Diffy-v4.0.0-Windows-x64.zip)**　 · 　[Quick start](docs/WINDOWS_QUICKSTART.txt)　 · 　[What's new](https://github.com/Defients/Diffy/releases/tag/v4.0.0)　 · 　[Companion guide](docs/COMPANION_GUIDE.md)

Windows 10 & 11　 · 　Portable　 · 　No Python installation needed

</div>

## Who will you bring home?

Wave once. Que darts toward you, Piv peeks out, and Glim takes the long way around. **Dïffy** is a desktop companion that wanders between windows, settles on a ledge when you slow down and builds a little home of its own in the Den.

<p align="center">
  <img src="docs/shots/diffy_comparison.png" width="720" alt="Que, Piv and Glim responding side by side in the Nest">
</p>

| ❤️ Que | 💙 Piv | 💚 Glim |
| :--- | :--- | :--- |
| A quick dart, a warm call. Try moving the spark. | A gentle peek, a high call. Bring out a new star. | A wide arc, a low call. Repeat a pattern. |

### Your first minute

1. **[Download the Windows ZIP](https://github.com/Defients/Diffy/releases/download/v4.0.0/Diffy-v4.0.0-Windows-x64.zip)**, extract it to a folder you want to keep and open **Diffy.exe**. This build is unsigned.
2. Choose **Meet the three**. Try **Wave**, **Go still**, **Invite** and **Explore**. Enable voice and select **Hear all** to compare the same call.
3. Try a companion on your desktop. Confirm your choice in **The Den** when you're ready, or choose **Just wander** and come back later.

> **Already have a companion?** Exit your previous copy first. Back up `%APPDATA%\Diffy` privately before upgrading. Dïffy 4.0.0 opens your existing profile.

## A home that changes with you

| The Nest | The Den |
| :--- | :--- |
| ![The Nest with companion portrait and quick controls](docs/shots/diffy_nest.png) | ![A playdate keepsake displayed in the Den](docs/shots/Playdate-shelf.png) |
| Click the tray icon to check in, change modes or start a chat. Double-click for [Trail Studio](docs/TRAIL_STUDIO_USER_GUIDE.md). | Follow a [dream to the workbench](docs/COMPANION_DREAMS.md). After your first invention, invite [Zi](docs/COMPANION_MENTORSHIP.md) to watch, practise and help. |

### Pass the star

Open **The Den → Playdates** and invite a dot on this PC. Try **Little orbit**, then **Pass the star**. If Zi joins in, watch where the star goes next.

<p align="center">
  <img src="docs/shots/Playdate-designs.png" width="680" alt="Four glowing keepsakes the dots can make together">
</p>

Turn on **Remember friends** before a visit to keep a [shared keepsake](docs/COMPANION_CHARMS.md). Play a favorite game together on different visits and it can become [their greeting](docs/COMPANION_TRADITIONS.md). When your companion [misses a friend](docs/COMPANION_REQUESTS.md), you can [pick a time](docs/COMPANION_PLANS.md) to meet again.

[Watch a playdate](docs/shots/Defster-Zi-playdate.mp4)　 · 　[Watch Zi learn](docs/shots/Defster-and-Zi.mp4)　 · 　[Watch the Moon dance](docs/shots/Defster-Zi-traditions.mp4)

## What stays private

- **At home** · Review permissions in **Trust & privacy**. Screen sampling, hearing and chat are optional. The [Glasshouse](docs/GLASSHOUSE.md) lets you inspect what your companion has learned.
- **With friends** · [Network playdates](docs/COMPANION_PLAYDATES.md) use a temporary invitation and owner approval. Each PC draws its own room. [Recognition](docs/COMPANION_FRIENDS.md) requires both owners to opt in. A reminder never starts a connection.
- **On stream** · Use OBS Window Capture for **Diffy Capture** only. Disable cursor and desktop audio capture and remove display sources. The separate public stage leaves out names and private memories. [Set up the stage and viewer commands](docs/COMPANION_STREAMING.md).

<details>
<summary><strong>Run from source and test on Windows</strong></summary>

Use Python 3.10+ with Tk. Private network playdates need a runtime with TLS-PSK support, available on compatible Python 3.13+ builds. From the project root, run the following in PowerShell.

```powershell
python -m pip install -r requirements.txt
python -m diffy
```

```powershell
python -m unittest discover -s tests
python tools/bench.py 20
```

[Windows build instructions and verification](docs/RELEASE_4.0.0.md) · [Trail engine](docs/TRAIL_STUDIO_ARCHITECTURE.md) · [Changelog](CHANGELOG.md)

</details>
