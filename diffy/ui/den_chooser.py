"""The adoption ceremony — the meeting's choice moment, in words.

Three small cards — Que, Piv, Glim — each with its name, its hue and
one honest line about who it is. Choosing is identity, not costume:
the creature becomes that species, permanently, and the panel says so
before anyone clicks anything. A choice takes two deliberate clicks —
the first arms, the second means it — because no accidental tap should
ever write a life. "Not yet" dismisses without choosing: the actors
bow out and the meeting plays again the next time the Den opens.

One Tk Toplevel on the shared UIHost — the click-through den surface
itself never takes input, so the choice lives here.
"""

from __future__ import annotations

import logging

from . import cosmotech, nest_theme as T

log = logging.getLogger("diffy.ui.den_chooser")


class DenChooser:
    """UIHost client — same contract as the inspectors."""

    def __init__(self, host, bridge, anchor=None):
        self.host = host
        self.bridge = bridge
        self.anchor = anchor          # () -> (x, y) den origin | None
        self.window = None
        self.is_open = False
        self._scale = 1.0
        self._armed = None

    # ----------------------------------------------------- ui contract
    def hwnd(self) -> int:
        return cosmotech.frame_hwnd(self.window) if self.is_open else 0

    def _tk_died(self):
        self.is_open = False
        self.window = None

    def _ui_tick(self, now: float):
        pass                        # static panel — nothing to refresh

    # ------------------------------------------------------- lifecycle
    def show(self):
        if self.is_open:
            try:
                self.window.deiconify()
                self.window.lift()
            except Exception:
                pass
            return
        import tkinter as tk
        root = self.host.acquire_root()
        try:
            self._scale = 1.0
            self.window, body = cosmotech.toplevel(
                root, title="Dïffy · The Meeting",
                borderless=True, topmost=True, toolwindow=True,
                on_close=self._not_yet, on_escape=self._not_yet)
        except Exception:
            log.exception("chooser toplevel failed")
            self.window = None
            return
        w = self.window
        cosmotech.titlebar(w, body, title="THE MEETING",
                           on_close=self._not_yet)

        wrap = tk.Frame(body, bg=T.C_BG)
        wrap.pack(fill="both", expand=True, padx=10, pady=(4, 10))

        intro = tk.Label(
            wrap,
            text="One of them means to stay — for good. Whoever you "
                 "choose, your Dïffy becomes: its shape, its temper, "
                 "its voice. The choice is made once, and it keeps.",
            bg=T.C_BG, fg=T.C_MUTED, wraplength=350, justify="left",
            font=(T.FONT_MAIN, -11))
        intro.pack(anchor="w", pady=(2, 8))

        forms = self.bridge.den_forms()
        row = tk.Frame(wrap, bg=T.C_BG)
        row.pack(fill="x")
        for spec in forms:
            self._card(row, spec).pack(side="left", padx=4, expand=True)

        foot = tk.Frame(wrap, bg=T.C_BG)
        foot.pack(fill="x", pady=(10, 0))
        notyet = tk.Label(foot, text="not yet — let them drift",
                          bg=T.C_BG, fg=T.C_MUTED, cursor="hand2",
                          font=(T.FONT_MAIN, -10, "underline"))
        notyet.pack(side="right")
        notyet.bind("<Button-1>", lambda _e: self._not_yet())
        hint = tk.Label(foot, text="chosen once, kept always — "
                                   "there is no wrong answer",
                        bg=T.C_BG, fg=T.C_MUTED, font=(T.FONT_MAIN, -9))
        hint.pack(side="left")

        # near the Den when it exists, else near the cursor
        try:
            from ..platform_win import nest_window as nw
            w.update_idletasks()
            ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
            pos = self.anchor() if callable(self.anchor) else None
            if pos is not None:
                cx, cy = int(pos[0]), int(pos[1]) - wh - 14
                if cy < 0:
                    cy = int(pos[1]) + 430
            else:
                cx, cy = w.winfo_pointerx() - ww // 2, \
                    w.winfo_pointery() - wh - 20
            _mon, work = nw.monitor_work_area(w.winfo_pointerx(),
                                              w.winfo_pointery())
            x, y = nw.clamp_inside(work, cx, cy, ww, wh)
            w.geometry(f"{ww}x{wh}{x:+d}{y:+d}")
        except Exception:
            pass
        self.is_open = True
        w.deiconify()
        cosmotech.appwindow(w)

    def _card(self, parent, spec):
        import tkinter as tk
        card = tk.Frame(parent, bg=T.C_CARD, padx=10, pady=10,
                        highlightthickness=1,
                        highlightbackground=T.C_BORDER)
        orb = tk.Canvas(card, width=46, height=46, bg=T.C_CARD,
                        highlightthickness=0, bd=0)
        orb.pack(pady=(0, 6))
        cx = 23
        for r, col in ((20, T.C_BG), (16, spec["hex"]), (8, "#FFFFFF")):
            orb.create_oval(cx - r, cx - r, cx + r, cx + r,
                            fill=col if r != 8 else "",
                            outline=spec["hex"] if r == 8 else "",
                            width=2 if r == 8 else 0)
        name = tk.Label(card, text=spec["name"], bg=T.C_CARD,
                        fg=T.C_TEXT, font=(T.FONT_SEMI, -13))
        name.pack()
        blurb = tk.Label(card, text=spec["blurb"], bg=T.C_CARD,
                         fg=T.C_MUTED, font=(T.FONT_MAIN, -9),
                         wraplength=118, justify="center")
        blurb.pack(pady=(2, 8))
        pick = tk.Label(card, text="choose", bg=T.C_RAISED, fg=T.C_TEXT,
                        padx=12, pady=3, cursor="hand2",
                        font=(T.FONT_SEMI, -10))
        pick.pack()
        key = spec["id"]

        def _choose(_e=None, k=key, b=pick, c=card, s=spec):
            self._arm_or_choose(k, b, c, s)
        for wgt in (card, orb, name, blurb, pick):
            wgt.bind("<Button-1>", _choose)
        return card

    def _arm_or_choose(self, key, btn, card, spec):
        """Two deliberate clicks: the first arms the card in the
        species' own hue — 'will stay — once more to mean it' — the
        second adopts. Anything else disarms quietly."""
        if self._armed == key:
            self._armed = None
            self._choose(key)
            return
        self._armed = key
        btn.configure(text="once more — it keeps",
                      bg=spec["hex"], fg="#101018")
        def _disarm():
            self._armed = None
            try:
                btn.configure(text="choose", bg=T.C_RAISED, fg=T.C_TEXT)
            except Exception:
                pass
        # arming fades on its own — a held breath, not a trap
        try:
            self.window.after(6000, lambda: (
                self._armed == key and _disarm()))
        except Exception:
            pass

    # ---------------------------------------------------------- choice
    def _choose(self, key):
        """The second click of the ceremony — the one that means it.
        This is the only caller of the adoption path anywhere."""
        try:
            self.bridge.adopt_species(key)
        except Exception:
            log.exception("adoption failed")
        self.close_window()

    def _not_yet(self):
        """Dismiss without choosing — the meeting simply replays the
        next time the Den opens. The actors bow out now."""
        try:
            if self.bridge.app is not None and \
                    self.bridge.app.den is not None:
                self.bridge.app.den.skip_meet()
        except Exception:
            pass
        self.close_window()

    def close_window(self, interact: bool = True):
        if not self.is_open:
            return
        self.is_open = False
        self._armed = None
        try:
            self.window.destroy()
        except Exception:
            pass
        self.window = None
