"""CosmoTech UI palette — shared presentation constants.

Single source of truth for the deep-violet Diffy interface language used
by both Trail Studio and The Nest. Kept dependency-free (no tkinter /
numpy imports) so it can be read from anywhere — including tests and
headless tooling.
"""

# CosmoTech UI Palette (established by Trail Studio V2)
C_BG = "#0D0A14"        # app background — near-black violet
C_PANEL = "#151022"     # raised panel surface
C_CARD = "#1E1733"      # card / control surface
C_CARD_HI = "#261C42"   # hover surface
C_CARD_SEL = "#2E2250"  # selected card surface
C_RAISED = "#2B2148"    # toggles, raised chips
C_BORDER = "#3A2D5E"    # hairline borders
C_ACCENT = "#8A3FFC"    # primary violet accent
C_ACCENT_HI = "#C77DFF" # luminous lavender accent
C_CYAN = "#48CAE4"      # responsive / live highlight
C_TEXT = "#F3EEFF"      # primary text
C_MUTED = "#9E92B8"     # secondary text
C_WARN = "#FFB703"      # warning
C_OK = "#06D6A0"        # success
C_DANGER = "#E5484D"    # destructive actions (exit, clear)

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
