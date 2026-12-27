"""Compact, keyboard-operable controls for the tray and Nest."""

from __future__ import annotations

from functools import lru_cache
import tkinter as tk
from tkinter import font

import numpy as np

from . import nest_theme as T
from .portraits import photo


# Windows ships these symbols in Segoe MDL2 Assets and in its successor.
_ICONS = {
    "home": "\ue80f", "companions": "\ue716", "den": "\ue8f1",
    "body": "\ue790", "persona": "\ue899", "perception": "\ue890",
    "journal": "\ue8a5", "trust": "\ue72e", "system": "\ue713",
    "chat": "\ue8bd", "config": "\ue8b7", "studio": "\ue70f",
    "exit": "\ue7e8", "close": "\ue711", "pin": "\ue718", "unpin": "\ue77a",
    "pause": "\ue769", "resume": "\ue768", "hide": "\ued1a", "show": "\ue890",
    "trails": "\ue734", "surprise": "\ue8b1", "undo": "\ue7a7",
    "roam": "\ue707", "play": "\ue7fc", "focus": "\ue81d", "rest": "\ue708",
    "next": "\ue72a", "check": "\ue73e",
}


@lru_cache(maxsize=128)
def _plate(w, h, r, bg, fill, edge):
    """Antialiased, flat corners rendered at the monitor's actual DPI."""
    x = np.arange(w, dtype=np.float32) + .5
    y = np.arange(h, dtype=np.float32)[:, None] + .5
    d = np.hypot(np.maximum(0, abs(x-w/2)-w/2+r),
                 np.maximum(0, abs(y-h/2)-h/2+r))
    plate = np.array(T.hex_to_rgb255(bg), np.float32)
    for radius, color in ((r, edge), (r-1, fill)):
        plate = plate + np.clip(radius+.5-d, 0, 1)[..., None] * (
            np.asarray(T.hex_to_rgb255(color), np.float32) - plate)
    return plate.astype(np.uint8)


class Action(tk.Canvas):
    """An icon and a label on one hit target, with a visible focus ring."""

    def __init__(self, parent, text, command, *, icon=None, scale=1.,
                 width=100, height=36, kind="normal", align="center",
                 size=13, bg=None):
        bg = bg or parent.cget("bg")
        super().__init__(parent, bg=bg, width=round(width*scale),
                         height=round(height*scale), bd=0, highlightthickness=0,
                         takefocus=True, cursor="hand2")
        self.command = command
        self.text, self.icon, self.kind, self.align = text, icon, kind, align
        self._scale = scale
        self._active = self._hover = self._focused = False
        self._font = (T.FONT_SEMI, -round(size*scale))
        root = self._root()
        if not hasattr(root, "_nest_symbol_font"):
            root._nest_symbol_font = ("Segoe Fluent Icons"
                                      if "Segoe Fluent Icons" in font.families(root)
                                      else "Segoe MDL2 Assets")
        self._symbols = (root._nest_symbol_font, -round(16*scale))
        self.bind("<Configure>", self._paint)
        self.bind("<Enter>", lambda e: self._state("_hover", True))
        self.bind("<Leave>", lambda e: self._state("_hover", False))
        self.bind("<FocusIn>", lambda e: self._state("_focused", True))
        self.bind("<FocusOut>", lambda e: self._state("_focused", False))
        for seq in ("<Return>", "<space>", "<Button-1>"):
            self.bind(seq, self.invoke)

    def destroy(self):
        # Callbacks often capture this button. Drop Tk images on the UI
        # thread instead of letting a worker collect the cycle later.
        self.command = self._plate = None
        super().destroy()

    def invoke(self, _event=None):
        self.command()
        return "break"

    def _state(self, key, val):
        setattr(self, key, val)
        self._paint()

    def display(self, *, text=None, icon=None, active=None):
        new = (self.text if text is None else text,
               self.icon if icon is None else icon,
               self._active if active is None else active)
        if new != (self.text, self.icon, self._active):
            self.text, self.icon, self._active = new
            self._paint()

    def _paint(self, _event=None):
        w, h = self.winfo_width(), self.winfo_height()
        if w < 2 or h < 2:
            return
        bg = self.cget("bg")
        fg = T.C_TEXT
        fill = T.C_CARD_HI if self._hover else T.C_CARD
        if self.kind == "normal" and bg == T.C_CARD:
            fill = T.C_RAISED if self._hover else T.C_CARD_HI
        if self.kind in ("quiet", "nav", "exit"):
            fill, fg = (T.C_CARD_HI, T.C_TEXT) if self._hover else (bg, T.C_MUTED)
        if self.kind == "primary":
            fill, fg = ("#DAD2FF" if self._hover else T.C_ACCENT_HI), T.C_BG
        if self._active:
            fill, fg = T.C_CARD_SEL, T.C_ACCENT_HI
            if self.kind == "exit":
                fill, fg = T.C_DANGER, T.C_BG
        edge = T.C_CYAN if self._focused else (
            "#8A7ECC" if self._active and self.kind == "normal" else fill)
        self.delete("all")
        if fill != bg or self._focused:
            self._plate = photo(self, _plate(w, h, round(9*self._scale), bg, fill, edge))
            self.create_image(0, 0, image=self._plate, anchor="nw")
        else:
            self._plate = None
        icon = _ICONS.get(self.icon)
        gap = round(10*self._scale) if icon and self.text else 0
        tw = self.tk.call("font", "measure", self._font, self.text)
        iw = round(18*self._scale) if icon else 0
        x = round(13*self._scale) if self.align == "left" else (w-tw-iw-gap)//2
        if icon:
            self.create_text(x+iw/2, h/2, text=icon, font=self._symbols, fill=fg)
        if self.text:
            self.create_text(x+iw+gap, h/2, text=self.text, anchor="w",
                             font=self._font, fill=fg)

