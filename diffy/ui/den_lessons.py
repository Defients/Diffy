"""Read-only lesson portraits and buttons for the Nest's Den page."""
from __future__ import annotations

import tkinter as tk

from ..den.lessons import GESTURES, STYLES, gesture_point
from ..evolution.forms import branch_spec
from . import nest_theme as T


class Lessons:
    def __init__(self, parent, nest):
        self.nest = nest
        self.frame = tk.Frame(parent, bg=T.C_BG)
        self.frame.pack(fill="x", padx=nest._u(14))
        self.status = self._text(self.frame, "", T.C_ACCENT_HI)
        self.status.pack(fill="x", pady=(0, nest._u(5)))
        self.rows = tk.Frame(self.frame, bg=T.C_BG)
        self.rows.pack(fill="x")
        self._layout = None
        self.buttons = {}

    def _text(self, parent, text, color, size=9.5, width=442, bold=False):
        return tk.Label(parent, bg=parent.cget("bg"), fg=color, bd=0,
                        font=self.nest._f(size, "semi" if bold else "normal"),
                        text=text, anchor="w", justify="left", wraplength=self.nest._u(width))

    def _ask(self, key, solo):
        if self.nest.bridge.den_lesson(key, solo):
            self.sync(self.nest.bridge.den_state())
        else:
            self.status.configure(text="Wait for a quiet moment at home. Check for a pending transformation in Growth.")

    def _button(self, parent, title, key, solo=False, width=88, kind="normal"):
        b = self.nest._action(parent, title, lambda: self._ask(key, solo),
                              width=width, height=32, size=12, kind=kind)
        self.buttons[key, solo] = b
        return b

    def sync(self, state):
        ap = state.get("apprentice")
        can_invite = state.get("can_invite")
        name = self.nest.bridge.creature_data().get("name") or "Dïffy"
        if not ap:
            if can_invite:
                status = f"Zi can find this room now that {name} has made something. Invite him in or let him arrive on his own."
            elif state.get("enabled"):
                status = f"Once {name} makes an invention, a little apprentice can come to learn."
            else:
                status = "Enable the Den to visit the workshop."
        else:
            status = ap["stage_phrase"]
            activity = ap.get("activity")
            if ap.get("holding"):
                status = "Zi has his pickaxe. Watch him work the crystal."
            if activity:
                key, phase = activity
                move = GESTURES[key].lower()
                status = {
                    "waiting": f"The {move} is next, once the room settles.",
                    "gather": f"Zi is getting in position for the {move}.",
                    "show": f"{name} is showing Zi the {move}. Watch the violet trail.",
                    "copy": f"Zi is trying the {move}. Follow the little mint trail.",
                    "practice_now": f"Zi is doing the {move} from memory.",
                    "learned": f"Zi followed {name} through the {move}. He can do it on his own now.",
                    "practice": f"Zi remembered the {move} all by himself.",
                    "miss": "They didn’t finish that move. Give them another try when the room settles.",
                }[phase]
            elif not ap["here"]:
                status = "Choose a move to open the Den and watch them together."
            else:
                status = "Choose a lesson or watch them find their own rhythm."
        self.status.configure(text=status)

        layout = (can_invite, ap and ap["lessons"], ap and ap["stage"], ap and ap["harvests"],
                  ap and ap["assists"], name, ap and ap["watched"], ap and ap["working"])
        if layout == self._layout:
            return
        self._layout = layout
        self.buttons.clear()
        for child in self.rows.winfo_children():
            child.destroy()
        if not ap:
            if can_invite:
                self._button(self.rows, "Invite Zi", "invite", width=104, kind="primary").pack(anchor="w")
            return

        u = self.nest._u
        lessons = ap["lessons"]
        details = [ap["stage_phrase"]]
        if ap["harvests"]:
            details.append(f"Veins mined  {ap['harvests']}")
        if ap["assists"]:
            details.append(f"Pieces delivered  {ap['assists']}")
        self._text(self.rows, "    ·    ".join(details), T.C_MUTED, 9).pack(fill="x", pady=(0, u(7)))
        for key, title in GESTURES.items():
            row = tk.Frame(self.rows, bg=T.C_CARD, padx=u(10), pady=u(9))
            row.pack(fill="x", pady=(0, u(4)))
            known = lessons.get(key)
            icon = tk.Canvas(row, width=u(58), height=u(44), bg=T.C_CARD,
                             bd=0, highlightthickness=0)
            icon.pack(side="left", padx=(0, u(9)))
            flourish = STYLES[known["style"]][3] if known else 0
            for i in range(27):
                x, y = gesture_point(key, i / 26, flourish)
                x, y = (28+x*18)*self.nest._scale, (22+y*16)*self.nest._scale
                r = (2.9 if i == 26 else 1.1)*self.nest._scale
                icon.create_oval(x-r, y-r, x+r, y+r, fill=T.C_OK if known else T.C_ACCENT_HI,
                                 outline="")
            if not ap["working"]:
                if known:
                    self._button(row, "Practice", key, True, kind="primary").pack(side="right")
                self._button(row, "Show again" if known else "Teach Zi", key,
                             width=88, kind="quiet" if known else "normal").pack(side="right", padx=u(4))
            body = tk.Frame(row, bg=T.C_CARD)
            body.pack(side="left", fill="x", expand=True)
            self._text(body, title, T.C_TEXT, 10, 172, True).pack(fill="x")
            if known:
                spec = branch_spec(known["style"])
                form = spec["name"] if spec else known["style"].title()
                count = known["practice"]
                note = f"{form} style   ·   " + (f"Solo × {count}" if count else "Learned")
            else:
                note = "Waiting to learn"
            self._text(body, note, T.C_OK if known else T.C_MUTED, 9, 175).pack(fill="x")
        watched = {"making": "shaping pieces", "pressing": "pressing keepsakes", "line-work": "trading lines",
                   "showing": "pointing things out", "gesture": "moving in patterns"}
        kinds = [watched[k] for k in ap["watched"] if k in watched]
        if kinds:
            actions = ", ".join(kinds[:-1]) + " and " + kinds[-1] if len(kinds) > 1 else kinds[0]
            self._text(self.rows, f"Zi has watched {name} {actions}.", T.C_MUTED, 9).pack(
                fill="x", pady=(u(4), 0))

