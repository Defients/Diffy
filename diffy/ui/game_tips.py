"""Click-through HUD tips for live game commentary.

The creature-anchored aside has buttons and follows Diffy wherever it
roams — fine for proactive chat, wrong for a live match. This is a slim
broadcast ticker pinned just under the game's score strip on the
match's monitor: glanceable, translucent, and click-through — mouse
input falls straight through to the game. It self-expires, so nothing
ever asks for a click mid-fight; must-see beats simply stay up longer.
"""
from __future__ import annotations

import time
import tkinter as tk

from . import nest_theme as T
from .cosmotech import toplevel, frame_hwnd
from ..platform_win import nest_window as nw
from ..platform_win.mind_attention import make_clickthrough

# Seconds on screen: normal beats glance-and-go, must-see beats linger.
LIFE_S = 6.5
LIFE_MAJOR_S = 9.5
FADE_S = 0.7
FADE_IN_S = 0.15
# Below the score strip / timer — the classic coach-ticker slot.
TOP_OFFSET_PX = 64
WRAP_PX = 624      # ~145% of 430 — matches the bumped 13pt type below
FONT_PT = 13       # ~145% of the original 9pt spec


class GameTips:
    """UIHost client — one line visible at a time; the latest wins."""

    def __init__(self, host, cfg, anchor):
        self.host, self.cfg, self.anchor = host, cfg, anchor
        self.win = None
        self._label = None
        self._edge = None
        self._until = 0.0
        self._born = 0.0
        self._pos = None              # mark anchor for whisper lines

    # ------------------------------------------------------------ client
    @property
    def is_open(self):
        return self.win is not None

    def hwnd(self):
        return frame_hwnd(self.win)

    def _tk_died(self):
        self.win = None

    # -------------------------------------------------------------- show
    def show(self, text, priority: int = 0, *, pos=None, life=None):
        """Show one line. `pos` anchors the window beside a screen point
        (a remembered mark's whisper); `life` overrides the dwell."""
        now = time.perf_counter()
        if self.win is None:
            self._build()
        if self.win is None:
            return
        self._pos = pos
        self._label.configure(text=text)
        self._edge.configure(bg=T.C_ACCENT_HI if priority >= 2 else T.C_CYAN)
        self._place()
        if life is not None:
            self._until = now + max(1.0, float(life))
        else:
            self._until = now + (LIFE_MAJOR_S if priority >= 2 else LIFE_S)
        self._born = now

    def _build(self):
        try:
            w = toplevel(self.host.acquire_root(), bg=T.C_PANEL,
                         shell=False)
        except tk.TclError:
            return
        self.win = w
        w.configure(padx=0, pady=0)
        self._edge = tk.Frame(w, bg=T.C_CYAN, width=4)
        self._edge.pack(side="left", fill="y")
        tk.Label(w, text="◉", bg=T.C_PANEL, fg=T.C_ACCENT_HI,
                 font=(T.FONT_SEMI, FONT_PT), padx=10).pack(side="left")
        self._label = tk.Label(w, text="", bg=T.C_PANEL, fg=T.C_TEXT,
                               wraplength=WRAP_PX, justify="left",
                               font=(T.FONT_MAIN, FONT_PT), pady=10)
        self._label.pack(side="left")
        self._place()
        w.update_idletasks()
        w.deiconify()
        try:
            # Order matters: claim the click-through exstyle BEFORE any
            # alpha write. Tk's own -alpha path rewrites GWL_EXSTYLE and
            # would strip TRANSPARENT/NOACTIVATE; all translucency here
            # goes through SetLayeredWindowAttributes instead.
            make_clickthrough(self.hwnd())
            from ..platform_win.defs import user32, SW_SHOWNOACTIVATE
            user32.ShowWindow(self.hwnd(), SW_SHOWNOACTIVATE)
            self._set_alpha(0.0)
        except Exception:
            pass

    def _place(self):
        """Top-center of the monitor hosting the foreground window —
        during a match that is the game itself. A mark-anchored whisper
        instead floats just above the point it speaks for, clamped onto
        the same monitor's work area."""
        w = self.win
        if w is None:
            return
        w.update_idletasks()
        width, height = w.winfo_reqwidth(), w.winfo_reqheight()
        if self._pos is not None:
            try:
                px, py = float(self._pos[0]), float(self._pos[1])
            except (TypeError, ValueError, IndexError):
                px = None
            if px is not None:
                _mon, work = nw.monitor_work_area(px, py)
                scale = nw.dpi_for_point(px, py) / 96
                x = int(px - width / 2)
                y = int(py - height - 44 * scale)
                x = int(max(work[0], min(x, work[2] - width)))
                y = int(max(work[1], min(y, work[3] - height)))
                w.geometry(f"{width}x{height}{x:+d}{y:+d}")
                return
            self._pos = None
        x = y = None
        fg = 0
        try:
            fg = nw.foreground_root_hwnd()
        except Exception:
            fg = 0
        rect = nw.window_rect(fg) if fg else None
        if rect:
            center = ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
        else:
            try:
                center, _radius = self.anchor()
            except Exception:
                center = None
            if center is None:
                return
        _mon, work = nw.monitor_work_area(*center)
        scale = nw.dpi_for_point(*center) / 96
        x = work[0] + (work[2] - work[0] - width) // 2
        y = work[1] + int(TOP_OFFSET_PX * scale)
        x = int(max(work[0], min(x, work[2] - width)))
        y = int(max(work[1], min(y, work[3] - height)))
        w.geometry(f"{width}x{height}{x:+d}{y:+d}")

    # -------------------------------------------------------------- tick
    def _reduced(self) -> bool:
        try:
            return str(self.cfg.get("nest.reduce_motion", "off")) == "on"
        except Exception:
            return False

    def _ui_tick(self, now):
        if self.win is None:
            return
        if now >= self._until:
            self.close_window()
            return
        if self._reduced():
            self._set_alpha(0.92)
            return
        # Gentle in/out — a ticker that pops is more distracting than
        # one that breathes.
        if now - self._born < FADE_IN_S:
            self._set_alpha(0.92 * (now - self._born) / FADE_IN_S)
        elif self._until - now < FADE_S:
            self._set_alpha(0.92 * max(0.0, (self._until - now) / FADE_S))
        else:
            self._set_alpha(0.92)

    def _set_alpha(self, value):
        """Per-window opacity via the layered attribute — never through
        Tk's -alpha, which rewrites GWL_EXSTYLE and would drop the
        click-through bits this window depends on."""
        h = self.hwnd()
        if not h:
            return
        try:
            from ctypes import wintypes
            from ..platform_win.defs import user32
            user32.SetLayeredWindowAttributes.argtypes = [
                wintypes.HWND, wintypes.DWORD, wintypes.BYTE,
                wintypes.DWORD]
            alpha = int(255 * max(0.0, min(1.0, value)))
            user32.SetLayeredWindowAttributes(h, 0, alpha, 0x2)
        except Exception:
            pass

    def close_window(self, *args, **kwargs):
        if self.win is not None:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None
