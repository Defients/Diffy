"""CosmoTech UI palette — shared presentation constants.

Single source of truth for the night sky palette used
by both Trail Studio and The Nest. Kept dependency-free (no tkinter /
numpy imports) so it can be read from anywhere — including tests and
headless tooling.
"""

C_BG = "#101320"
C_PANEL = "#171B2C"
C_CARD = "#20263B"
C_CARD_HI = "#2A324C"
C_CARD_SEL = "#35325B"
C_RAISED = "#404965"
C_BORDER = "#30374F"
C_ACCENT = "#6851CF"
C_ACCENT_HI = "#C6B8FF"
C_CYAN = "#83DFEA"
C_TEXT = "#F4F5FF"
C_MUTED = "#ADB7D0"
C_WARN = "#FFD28C"
C_OK = "#78E4C2"
C_DANGER = "#FF929F"

FONT_MAIN = "Segoe UI"
FONT_SEMI = "Segoe UI Semibold"
FONT_MONO = "Consolas"

# Semantic glyph set — Segoe UI Symbol coverage on Win10/11 is reliable
# for these; text labels always accompany them so nothing is ambiguous.
GLYPHS = {
    "diffy": "\u25C9",      # ◉
    "pin": "\U0001F4CC",    # 📌
    "unpin": "\U0001F4CC",
    "close": "\u2715",      # ✕
    "back": "\u2039",       # ‹
    "fwd": "\u203A",        # ›
    "check": "\u2713",      # ✓
    "dot": "\u25CF",        # ●
    "mind": "\u25C8",       # ◈ mind & motion
    "den": "⌂",        # the den — home
    "body": "\u2B21",       # ⬡ body & appearance
    "trails": "\u2726",     # ✦ trails & effects
    "system": "\u2699",     # ⚙ desktop & system
    "surprise": "\u2726",   # ✦
    "studio": "\u25A4",     # ▤
    "pause": "\u23F8",      # ⏸
    "play": "\u25B6",       # ▶
    "eye": "\u25C9",        # ◉
    "rest": "\u25D4",       # ◔
    "roam": "\u221E",       # ∞
    "play_mode": "\u25B6",  # ▶
    "focus": "\u25CE",      # ◎
    "sleep": "\u263E",      # ☾
}


def hex_to_rgb255(h: str) -> tuple[int, int, int]:
    """'#RRGGBB' -> (r, g, b) 0..255."""
    s = str(h).strip().lstrip("#")
    if len(s) != 6:
        return (255, 255, 255)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (255, 255, 255)


def mix_hex(a: str, b: str, t: float) -> str:
    """Linear blend of two '#RRGGBB' colors; t=0 -> a, t=1 -> b."""
    t = max(0.0, min(1.0, float(t)))
    ar, ag, ab = hex_to_rgb255(a)
    br, bg, bb = hex_to_rgb255(b)
    return "#{:02X}{:02X}{:02X}".format(
        int(round(ar + (br - ar) * t)),
        int(round(ag + (bg - ag) * t)),
        int(round(ab + (bb - ab) * t)))


def readable_fg(bg_hex: str) -> str:
    """Black or white text for a swatch background."""
    r, g, b = hex_to_rgb255(bg_hex)
    return "#000000" if (0.299 * r + 0.587 * g + 0.114 * b) > 140 else "#FFFFFF"
