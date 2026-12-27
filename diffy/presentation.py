"""Presentation mode — privacy scrubbing for streaming and recording.

When active, the creature goes on performing exactly as before — that
is the point of presenting — while everything that could leak the
owner's private life is suppressed. Two distinct mechanisms, because
the leaks are of two distinct kinds:

  * windows — chat, journals, inspectors, the Nest itself — are closed
    when the mode engages and barred while it holds. Closing is the
    strong guarantee: what does not exist cannot be captured, by any
    capture method, on any Windows version. (Excluding windows from
    capture while keeping them locally visible — WDA_EXCLUDEFROMCAPTURE
    — is a documented future refinement; it is best-effort per capture
    API and unavailable before Windows 10 2004, so it cannot be the
    privacy guarantee.)

  * composited content — glass sigils, aside toasts, game commentary,
    proactive mind text — is suppressed at the source. This is the
    class capture-exclusion could never fix: the sigils bloom inside
    the creature's own frames, and the creature is what the stream is
    for.

The private Den can contain memory paintings and personal contours.
Its window is suppressed too. The public stage draws fresh actors and
never composites the private Den or the desktop overlay into its frames.
This does not hide unrelated apps or protect an OBS Display Capture.

The mode grants no new permissions. Ending presentation disconnects
the bot and closes the public stage before private windows are allowed
to reopen through their usual paths.

The matrix below is the single source of truth, pure data so tests can
enumerate it: the acceptance test walks this table and proves every
surface is actually wired to a suppression seam.
"""

from __future__ import annotations

# window surfaces — the Tk/Win32 windows closed-and-barred while the
# mode holds. Keys are the UIHost client attribute names on DiffyApp;
# the test enumerates them against the live app so a new window added
# without a matrix entry fails the audit.
PRIVATE_WINDOWS = {
    "chat":                "conversation transcript and asides",
    "mind_settings":       "intelligence settings and saved memories",
    "glasshouse":          "the learning journal",
    "curiosity_inspector": "what curiosity noticed",
    "home_inspector":      "the map of familiar places",
    "debug_console":       "live telemetry",
    "nest":                "journal, trust ledger, den and memory pages",
    "game_tips":           "on-screen commentary text",
    "den_chooser":         "the species ceremony panel",
    "onboarding":          "the consent wizard",
    "studio":              "the trail studio",
}

# composited content sources — suppressed at the call site. Each name
# maps to exactly one suppression seam in app code, audited by test.
PRIVATE_CONTENT = {
    "blooms":     "glass sigils — they mark which windows were watched",
    "asides":     "model-initiated text toasts",
    "proactive":  "unprompted mind output",
    "gamecast":   "game commentary lines",
    "den":        "private Den objects, lessons and keepsakes",
    "voice":      "local vocal reactions and game commentary",
}

MODE_CONFIG_KEY = "presentation.enabled"


def active(cfg) -> bool:
    """The one question everything asks. Reads the config object;
    anything odd fails CLOSED — a half-written config must never leak."""
    try:
        return bool(cfg.get(MODE_CONFIG_KEY, False))
    except Exception:
        return True
