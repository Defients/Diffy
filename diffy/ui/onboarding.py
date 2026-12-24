"""First-run choices. Closing this window grants nothing."""
from __future__ import annotations

import tkinter as tk

from ..identity import APP_NAME, TAGLINE
from . import nest_theme as T
from .cosmotech import (button, toggle, toplevel, frame_hwnd,
                        titlebar, appwindow)


class Onboarding:
    def __init__(self, app):
        self.app = app
        self.host = app.ui_host
        self.win = None
        self.flags = {}

    @property
    def is_open(self):
        return self.win is not None

    def hwnd(self):
        return frame_hwnd(self.win)

    def _ui_tick(self, now):
        return None

    def _tk_died(self):
        self.win = None

    def close_window(self):
        if self.win is not None:
            self.win.destroy()
            self.win = None

    def open_window(self):
        if self.win is not None:
            return
        root = self.host.acquire_root()
        self.flags = {
            key: tk.BooleanVar(root, value=False)
            for key in ("app_activity", "idle_state", "journal", "speech")
        }
        w, inner = toplevel(
            root, title=APP_NAME, borderless=True, toolwindow=False,
            on_close=self._later, on_escape=self._later)
        self.win = w
        w.resizable(False, False)
        titlebar(w, inner, title=APP_NAME,
                 on_close=self._later, on_minimize=w.iconify)
        tk.Label(inner, text=APP_NAME, bg=T.C_BG, fg=T.C_TEXT,
                 font=(T.FONT_SEMI, 18)).pack(anchor="w", padx=22, pady=(14, 0))
        tk.Label(inner, text=TAGLINE, bg=T.C_BG, fg=T.C_ACCENT_HI,
                 font=(T.FONT_MAIN, 10)).pack(anchor="w", padx=22)
        tk.Label(
            inner, justify="left", wraplength=420, bg=T.C_BG, fg=T.C_MUTED,
            font=(T.FONT_MAIN, 9),
            text=("Dïffy keeps wandering even with every extra turned off.\n"
                  "Conversation needs a local model you install yourself.\n"
                  "Awareness stays off until you tick a permission. "
                  "Nothing here reads window titles, the screen, the clipboard, or the keyboard."),
        ).pack(anchor="w", padx=22, pady=12)
        self._button(inner, "Creature only", lambda: self._finish("creature"))
        self._button(inner, "Creature and local conversation", lambda: self._finish("conversation"))
        box = tk.Frame(inner, bg=T.C_CARD, padx=12, pady=8)
        box.pack(fill="x", padx=22, pady=(8, 4))
        tk.Label(box, text="Optional awareness", bg=T.C_CARD, fg=T.C_TEXT,
                 font=(T.FONT_SEMI, 10)).pack(anchor="w")
        for key, label in (
            ("app_activity", "Notice which application is in front"),
            ("idle_state", "Notice when input has gone idle"),
            ("journal", "Keep a local journal of those differences"),
            ("speech", "Allow an occasional remark"),
        ):
            row, _sw = toggle(
                box, label, False, bg=T.C_CARD, wrap=380,
                command=lambda on, k=key: self.flags[k].set(on))
            row.pack(anchor="w", pady=2)
        self._button(inner, "Use the selected awareness", lambda: self._finish("awareness"))
        self._button(inner, "Not now", self._later)
        w.update_idletasks()
        w.geometry("460x540+80+80")
        w.deiconify()
        appwindow(w)

    def _button(self, parent, text, command):
        b = button(parent, text, command)
        b.configure(font=(T.FONT_SEMI, 9), pady=6, padx=8)
        b.pack(fill="x", padx=22, pady=3)
        return b

    def _finish(self, choice):
        perms = {key: bool(var.get()) for key, var in self.flags.items()} if choice == "awareness" else None
        self.app.apply_onboarding(choice, perms)
        self.close_window()

    def _later(self):
        self.app.apply_onboarding("creature")
        self.close_window()
