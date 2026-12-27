"""The Den meeting. Selecting a portrait never commits an adoption."""
from __future__ import annotations

import logging
import tkinter as tk

from ..identity import APP_NAME
from . import cosmotech, nest_theme as T
from .meeting_layout import MeetingLayout
from .portraits import accent, portrait

log = logging.getLogger("diffy.ui.den_chooser")

SPECIES_TRAITS = {
    "que": "Que is quick to react and eager to move.",
    "piv": "Piv gives you space and follows little details.",
    "glim": "Glim pauses for effect before each sweeping gesture.",
}
SPECIES_INTROS = {
    "que": "Like a lively desk? " + SPECIES_TRAITS["que"],
    "piv": "Prefer quiet company? " + SPECIES_TRAITS["piv"],
    "glim": "Enjoy a show? " + SPECIES_TRAITS["glim"],
}


class DenChooser:
    """Non-modal UIHost client for the meeting's two-step decision."""

    def __init__(self, host, bridge, anchor=None):
        self.host = host
        self.bridge = bridge
        self.anchor = anchor
        self.window = None
        self._armed = None
        self._cards = {}
        self._invitation = None

    @property
    def is_open(self):
        return self.window is not None

    def hwnd(self) -> int:
        return cosmotech.frame_hwnd(self.window)

    def _tk_died(self):
        self.close_window()

    def _ui_tick(self, now: float):
        if not self._current():
            self.close_window()

    def _current(self):
        return (self._invitation is self.bridge.meeting_token()
                and self.bridge.den_meeting_pending())

    def show(self):
        if self.is_open:
            self.window.deiconify()
            self.window.lift()
            return
        self._invitation = self.bridge.meeting_token()
        root = self.host.acquire_root()
        title = f"{APP_NAME}  ·  The Den"
        self.window, body = cosmotech.toplevel(
            root, title=title, on_close=self._not_yet, on_escape=self._not_yet)
        try:
            pos = self.anchor() if callable(self.anchor) else None
            layout = MeetingLayout(self.window, 750, 510, pos)
            cosmotech.titlebar(self.window, body, title=title, on_close=self._not_yet)
            self._build(body, layout)
            layout.reveal()
            self.window.focus_set()
        except Exception:
            self.close_window()
            raise

    def _build(self, parent, layout):
        px = layout.px
        body = tk.Frame(parent, bg=T.C_BG)
        body.pack(padx=px(24), pady=px(22))
        header = tk.Frame(body, bg=T.C_BG)
        header.pack(fill="x")
        layout.label(header, "Choose your companion", 27, bold=True).pack(side="left")
        layout.button(header, "Compare in Nest", self._compare, 160).pack(side="right")
        name = self.bridge.creature_data().get("name") or APP_NAME
        layout.label(
            body, f"Adoption permanently sets {name}’s species. "
                  "It shapes how they move and play.",
            color=T.C_MUTED, wrap=676,
        ).pack(anchor="w", pady=(px(5), px(20)))

        row = tk.Frame(body, bg=T.C_BG)
        row.pack(fill="x")
        for index, spec in enumerate(self.bridge.den_forms()):
            card = self._card(row, layout, spec)
            card.grid(row=0, column=index, sticky="nsew",
                      padx=(px(12) if index else 0, 0))

        foot = tk.Frame(body, bg=T.C_BG)
        foot.pack(fill="x", pady=(px(22), 0))
        layout.button(foot, "Not yet", self._not_yet, 100).pack(side="left")
        hint = ("Pick a portrait, then confirm." if self._cards else
                "Companions unavailable. Try reopening the Den.")
        self._hint = layout.label(foot, hint, color=T.C_MUTED, wrap=365)
        self._hint.pack(side="left", padx=px(16))
        self._confirm = layout.button(foot, "Adopt", self._confirm_selection, 148,
                                      kind="primary", icon="check")

    def _card(self, parent, layout, spec):
        key, px = spec["id"], layout.px
        hue = accent(key)
        card = tk.Frame(parent, bg=T.C_BG, highlightthickness=px(2),
                        highlightbackground=T.C_BG, highlightcolor=hue,
                        takefocus=1, cursor="hand2")
        image = portrait(card, key, px(212), px(132), bg=T.C_BG)
        picture = tk.Label(card, image=image, bg=T.C_BG, bd=0)
        picture.image = image
        picture.pack(padx=px(2), pady=px(2))
        name = layout.label(card, spec["name"], 22, bold=True, color=hue)
        name.pack(fill="x", padx=px(7), pady=(px(9), px(5)))
        summary = SPECIES_INTROS.get(key, spec.get("blurb", ""))
        layout.label(card, summary, wrap=200).pack(
            anchor="w", padx=px(7), pady=(0, px(9)))
        self._cards[key] = card, name, spec

        def select(_event):
            # A double-click or held key on a portrait must never adopt.
            card.focus_set()
            if key != self._armed:
                self._arm_or_choose(key)
            return "break"

        for widget in (card, *card.winfo_children()):
            widget.bind("<Button-1>", select)
        card.bind("<space>", select)
        card.bind("<Return>", select)
        card.bind("<Enter>", lambda _e: card.configure(highlightbackground=hue))
        card.bind("<Leave>", lambda _e: card.configure(
            highlightbackground=hue if key == self._armed else T.C_BG))
        return card

    def _confirm_selection(self):
        self._arm_or_choose(self._armed)

    def _arm_or_choose(self, key, *_legacy_card_args):
        if key not in self._cards:
            return
        if self._armed == key:
            self._choose(key)
            return
        self._armed = key
        self._paint_selection()
        label = self._cards[key][2]["name"]
        self._hint.configure(text=f"Adopting {label} is permanent.", fg=T.C_TEXT)
        self._confirm.display(text=f"Adopt {label}")
        self._confirm.pack(side="right")

    def _paint_selection(self):
        for key, (card, name, spec) in self._cards.items():
            selected = self._armed == key
            card.configure(highlightbackground=accent(key) if selected else T.C_BG)
            name.configure(text=spec["name"] + ("   ✓" if selected else ""))

    def _choose(self, key):
        self._armed = None
        try:
            if self._current() and self.bridge.adopt_species(key):
                self.close_window()
                return
        except Exception:
            log.exception("adoption failed")
        self._paint_selection()
        self._hint.configure(text="Couldn’t confirm adoption. Select again to retry.",
                             fg=T.C_WARN)
        self._confirm.pack_forget()

    def _compare(self):
        if self._current() and self.bridge.open_companions():
            self._not_yet()

    def _not_yet(self):
        try:
            if self._current():
                self.bridge.skip_den_meeting()
        except Exception:
            log.exception("could not postpone the meeting")
        self.close_window()

    def close_window(self, interact: bool = True):
        self._armed = None
        self._invitation = None
        self._cards.clear()
        self._confirm = self._hint = None
        w, self.window = self.window, None
        if w is not None:
            try:
                w.destroy()
            except tk.TclError:
                pass
