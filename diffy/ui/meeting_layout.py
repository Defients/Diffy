"""Shared sizing and controls for the welcome and adoption dialogs."""
from __future__ import annotations

import tkinter as tk

from ..platform_win import nest_window as nw
from . import cosmotech, nest_theme as T
from .nest_controls import Action


class MeetingLayout:
    """Scale for the intended monitor, leaving room for the taskbar."""

    def __init__(self, win, width: int, height: int, anchor=None):
        self.win = win
        self.anchor = anchor
        point = anchor or win.winfo_pointerxy()
        _, self.work = nw.monitor_work_area(*point)
        l, t, r, b = self.work
        self.scale = min(nw.dpi_for_point(*point) / 96,
                         (r - l - 24) / width, (b - t - 24) / height)

    def px(self, value: int) -> int:
        return max(1, round(self.scale * value))

    def label(self, parent, text, size=14, *, bold=False, color=T.C_TEXT,
              wrap=None):
        return tk.Label(
            parent, text=text, bg=parent["bg"], fg=color,
            font=(T.FONT_SEMI if bold else T.FONT_MAIN, -self.px(size)),
            bd=0, padx=0, pady=0, anchor="w", justify="left",
            wraplength=self.px(wrap) if wrap else 0)

    def button(self, parent, text, command, width, *, kind="normal", icon=None,
               height=42, align="center"):
        return Action(parent, text, command, width=width, height=height,
                      kind=kind, icon=icon, align=align, size=14, scale=self.scale)

    def reveal(self):
        """Center a welcome, or put the meeting next to its Den."""
        w = self.win
        w.update_idletasks()
        width, height = w.winfo_reqwidth(), w.winfo_reqheight()
        l, t, r, b = self.work
        x, y = (l + r - width) // 2, (t + b - height) // 2
        if self.anchor is not None:
            dx, dy = self.anchor
            gap = self.px(14)
            if dx - l >= width + gap:
                x, y = dx - gap - width, dy
            elif dy - t >= height + gap:
                x, y = dx, dy - height - gap
            else:
                x, y = l if dx > (l + r) // 2 else r - width, t
        x, y = nw.clamp_inside(self.work, x, y, width, height)
        # Tk interprets "-N" relative to the opposite edge. "+-N" is
        # absolute and works on monitors to the left of the primary.
        w.geometry(f"{width}x{height}+{x}+{y}")
        w.deiconify()
        cosmotech.appwindow(w)
