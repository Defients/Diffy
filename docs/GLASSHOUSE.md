# Project Glasshouse

## Repository audit and implementation map

The application starts in `diffy/__main__.py` / `run_diffy.pyw`. `DiffyApp`
owns Win32 overlays, the tray, the fixed-step `Sim` (120 Hz by default),
render pacing (60 fps), and one `UIHost` Tk event pump. `Sim` owns one
`SoftBody`, `Brain`, `SpatialModel`, and session-only `Glass`. The brain's
bounded event bus already recognizes deliberate creature interactions.
Perception must not consume the simulation RNG.

`difference/engine.py` polls executable basenames and idle duration only
under existing permissions. It compares bounded session samples against
`awareness.json`, writes a bounded `journal.json`, and maintains presentation
quirks in `character.json`. Those quirks count observations, not user approval.
They must not be misrepresented as learned preferences.

`impressions.py` holds ephemeral marks, flown contours, and imagined dream
motifs. These are creative session artifacts, not durable factual beliefs.
`mind/controller.py` owns `DiffyMemoryStore` (`mind.sqlite3` when opted in),
chat/approved memories/personality, and a bounded HTTP inference worker.
The mind is optional. `mind/behavior_bridge.py` validates a finite gesture
enum, applies finite acceleration, cooldowns and cancellation. Existing
app focus/fullscreen/quiet/shared-turn checks gate expression. No new OS
observation or model-controlled system action is needed.

The new `learning` package extends this SQLite schema and consumes only
existing deterministic events. A bounded worker owns learning persistence;
the frame loop submits small typed observations and reads bounded snapshots.
The existing Difference Engine supplies actual differences, never model prose.
The brain supplies interaction kinds without coordinates, titles, text or input
history. `ui/glasshouse.py` uses the shared Tk root for a searchable journal,
details/evidence/actions, a bounded deterministic node map, teaching, curiosity,
controls and reports. The app routes allowed learning gestures through the
existing bridge. Existing Glass marks remain session-only.

## Baseline (before implementation)

2026-11-07: the existing `.venv` cannot launch (missing `H:\pythonew\python.exe`).
System Python 3.15.0 with NumPy 2.5.4 and Tk is available. Plain unittest
discovery ran 68 tests, with 17 import errors because historical tests import
the removed `zwoop` namespace. This is an existing rename compatibility issue.
The working tree already contains extensive uncommitted rename changes;
these are preserved. Further executed verification is recorded below.
