"""First-run welcome. Exploring the cast or dismissing grants nothing."""
from __future__ import annotations

import logging
import tkinter as tk

from ..identity import APP_NAME
from . import cosmotech, nest_theme as T
from .meeting_layout import MeetingLayout
from .portraits import portrait

log = logging.getLogger("diffy.ui.onboarding")

_AWARENESS = (
    ("app_activity", "Notice which app is in front"),
    ("idle_state", "Notice how long input has been idle"),
    ("journal", "Save these observations in a local journal"),
    ("speech", "Allow an occasional remark"),
)


class Onboarding:
    def __init__(self, app):
        self.bridge = app.bridge
        self.host = app.ui_host
        self.win = None
        self.flags = {}

    @property
    def is_open(self):
        return self.win is not None

    def hwnd(self):
        return cosmotech.frame_hwnd(self.win)

    def _ui_tick(self, now):
        pass

    def _tk_died(self):
        self.close_window()

    def close_window(self):
        w, self.win = self.win, None
        self.flags.clear()
        self._panel = self._layout = self._status = None
        if w is not None:
            try:
                w.destroy()
            except tk.TclError:
                pass

    def open_window(self):
        if self.is_open:
            return
        root = self.host.acquire_root()
        self.win, body = cosmotech.toplevel(
            root, title=APP_NAME, toolwindow=False,
            on_close=self._later, on_escape=self._later)
        try:
            self._layout = layout = MeetingLayout(self.win, 736, 508)
            px = layout.px
            cosmotech.titlebar(self.win, body, title=APP_NAME,
                               on_close=self._later, on_minimize=self.win.iconify)
            image = portrait(body, None, px(284), px(398), bg=T.C_BG)
            sky = tk.Label(body, image=image, bg=T.C_BG, bd=0)
            sky.image = image
            sky.pack(side="left", padx=px(24), pady=px(24))
            self._panel = tk.Frame(body, bg=T.C_BG, width=px(364), height=px(398))
            self._panel.pack(side="left", padx=(0, px(28)))
            self._panel.pack_propagate(False)
            self._show("welcome")
            layout.reveal()
        except Exception:
            self.close_window()
            raise

    def _show(self, page):
        for widget in self._panel.winfo_children():
            widget.destroy()
        self.flags.clear()
        layout, parent = self._layout, self._panel
        self._status = layout.label(parent, "", 13, color=T.C_WARN, wrap=358)
        self._status.pack(side="bottom", fill="x")
        if page == "welcome":
            self._welcome(parent, layout)
        else:
            self._options(parent, layout, page)
        self.win.focus_set()

    def _welcome(self, parent, layout):
        px = layout.px
        layout.label(parent, f"Hello, {APP_NAME}.", 32, bold=True).pack(
            anchor="w", pady=(px(8), px(8)))
        layout.label(
            parent, "Get to know Que, Piv and Glim. You can choose "
                    "a companion in the Den whenever you’re ready.",
            15, color=T.C_MUTED, wrap=352,
        ).pack(anchor="w")
        actions = tk.Frame(parent, bg=T.C_BG)
        actions.pack(fill="x", pady=(px(20), px(24)))
        layout.button(actions, "Meet the three", self._meet, 168,
                      kind="primary", icon="companions").pack(side="left")
        layout.button(actions, "Just wander", self._later, 124).pack(
            side="left", padx=(px(10), 0))
        tk.Frame(parent, bg=T.C_BORDER, height=1).pack(fill="x")
        layout.label(parent, "Optional extras", 14, bold=True,
                     color=T.C_ACCENT_HI).pack(anchor="w", pady=(px(15), px(7)))
        for page, title, icon in (("conversation", "Local conversation", "chat"),
                                  ("awareness", "Awareness & journal", "journal")):
            layout.button(parent, title + "    ›", lambda p=page: self._show(p), 216,
                          icon=icon, height=35, kind="quiet", align="left").pack(anchor="w")
        layout.label(
            parent, f"Click {APP_NAME} in the system tray to open the Nest "
                    "and change settings anytime.",
            13, color=T.C_MUTED, wrap=340,
        ).pack(anchor="w", pady=(px(14), 0))

    def _options(self, parent, layout, page):
        px = layout.px
        chat = page == "conversation"
        back = layout.button(parent, "‹  Back", lambda: self._show("welcome"),
                             72, height=34)
        back.pack(anchor="w", pady=(0, px(12)))
        layout.label(parent, "Local conversation" if chat else "Awareness & journal",
                     26, bold=True).pack(anchor="w")
        if chat:
            description = (
                f"Chat with {APP_NAME} using a model on this computer. "
                "The default setup uses Ollama. Once you’ve installed it, "
                "choose a model in the Nest.\n\n"
                "Enabling chat doesn’t grant awareness or permission "
                "to save memories.")
        else:
            description = (
                "These options don’t read window titles, screen text, "
                "the clipboard or what you type.")
        layout.label(parent, description, 14, color=T.C_MUTED, wrap=352).pack(
            anchor="w", pady=(px(8), px(14)))
        if not chat:
            for key, text in _AWARENESS:
                row, switch = cosmotech.toggle(
                    parent, text, False, command=lambda _on: None,
                    scale=layout.scale, bg=T.C_BG, wrap=310)
                row.winfo_children()[-1].configure(font=(T.FONT_MAIN, -px(14)))
                row.pack(anchor="w", pady=px(5))
                self.flags[key] = switch
        action = "Enable local conversation" if chat else "Apply selected options"
        layout.button(parent, action, lambda: self._finish(page), 216,
                      kind="primary").pack(side="bottom", anchor="e", pady=(0, px(7)))

    def _meet(self):
        try:
            if self.bridge.open_companions():
                self._finish("creature")
                return
        except Exception:
            log.exception("could not open the companion comparison")
        self._status.configure(text="Couldn’t open the Nest. Try the tray icon later.")

    def _finish(self, choice):
        permissions = None
        if choice == "awareness":
            permissions = {key: switch.get() for key, switch in self.flags.items()}
        try:
            self.bridge.apply_onboarding(choice, permissions)
        except Exception:
            log.exception("welcome settings unavailable")
            self._status.configure(text="Couldn’t save settings. Try again in the Nest.")
            return
        self.close_window()

    def _later(self):
        self._finish("creature")
        # A failed save must never trap someone in the welcome screen.
        if self.is_open:
            self.close_window()
