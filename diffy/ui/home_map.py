"""Home Map — an inspectable mirror of the creature's place memory.

CosmoTech toplevel on the shared UIHost root (pattern:
curiosity_inspector.py). Refreshed ~2 Hz from ``bridge.home_data()``
— ``HomeMap.describe()`` — so the UI never touches the map and the
privacy contract travels with the data: kind names, monitor index,
cell numbers, fond, visits, ages. Never a coordinate, never a
window title — there is nothing more than that to show.
"""
from __future__ import annotations

import logging
import time
import tkinter as tk
from tkinter import ttk, messagebox

from ..platform_win import nest_window as nw
from . import cosmotech
from . import nest_theme as T

log = logging.getLogger("diffy.ui.home_map")

_KIND_LABELS = {"p": "perch", "h": "haunt", "w": "window"}


def _ago(s: float) -> str:
    if s < 5:
        return "just now"
    if s < 90:
        return f"{s:.0f} s ago"
    if s < 5400:
        return f"{s / 60:.0f} min ago"
    if s < 129600:
        return f"{s / 3600:.1f} h ago"
    return f"{s / 86400:.1f} d ago"


def _where(place: dict) -> str:
    mon = str(place.get("monitor") or "")
    if mon == "g":
        return "the desk"
    try:
        return f"Display {int(mon[1:])}"
    except (TypeError, ValueError):
        return "the desk"


class HomeMapInspector:
    """Toplevel showing what home remembers, honestly."""

    REFRESH_S = 0.5

    def __init__(self, host, bridge):
        self.host = host
        self.bridge = bridge
        self.window = None
        self.is_open = False
        self._next = 0.0
        self._body = None
        self._canvas = None
        self._scale = 1.0
        self._paused = False

    # ----------------------------------------------------- ui contract
    def hwnd(self) -> int:
        return cosmotech.frame_hwnd(self.window) if self.is_open else 0

    def _tk_died(self):
        self.is_open = False
        self.window = None

    def _ui_tick(self, now: float):
        if not self.is_open:
            return
        if now >= self._next:
            self._next = now + self.REFRESH_S
            try:
                self.refresh()
            except tk.TclError:
                self._tk_died()
            except Exception:
                log.exception("home map refresh failed")

    def _u(self, px: float) -> int:
        return int(round(px * self._scale))

    def _f(self, pt: float, weight: str = "normal"):
        fam = T.FONT_SEMI if weight == "semi" else T.FONT_MAIN
        px = max(7, int(round(pt * self._scale * 96.0 / 72.0)))
        return (fam, -px)

    # ------------------------------------------------------- lifecycle
    def open(self):
        if self.is_open:
            self.window.deiconify()
            self.window.lift()
            return
        root = self.host.acquire_root()
        try:
            self._scale = nw.dpi_for_point(
                root.winfo_pointerx(), root.winfo_pointery()) / 96.0
        except Exception:
            self._scale = 1.0
        self.window, body = cosmotech.toplevel(
            root, title="Dïffy · Home",
            borderless=True, topmost=False, toolwindow=False,
            on_close=self.close_window, on_escape=self.close_window)
        w = self.window
        cosmotech.titlebar(w, body, title="HOME MAP",
                           on_close=self.close_window,
                           on_minimize=w.iconify)
        cosmotech.size_grip(w, body, min_w=430, min_h=400)
        try:
            cx, cy = w.winfo_pointerx(), w.winfo_pointery()
            _mon, work = nw.monitor_work_area(cx, cy)
            ww, wh = 480, 600
            x, y = nw.clamp_inside(work, cx - ww // 2, cy - wh // 2,
                                   ww, wh)
            w.geometry(f"{ww}x{wh}{x:+d}{y:+d}")
        except Exception:
            w.geometry("480x600")
        w.minsize(430, 400)

        canvas = tk.Canvas(body, bg=T.C_BG, highlightthickness=0, bd=0)
        vsb = ttk.Scrollbar(body, orient="vertical",
                            command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        canvas.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        inner = tk.Frame(canvas, bg=T.C_BG)
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: canvas.configure(
            scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(
            win_id, width=e.width))

        def _wheel(e):
            canvas.yview_scroll(int(-e.delta / 120), "units")
            return "break"
        canvas.bind("<MouseWheel>", _wheel)
        inner.bind("<MouseWheel>", _wheel)
        self._canvas = canvas
        self._body = inner
        self.is_open = True
        w.deiconify()
        cosmotech.appwindow(w)
        self._next = 0.0
        self.refresh()

    def close_window(self, interact: bool = True):
        if not self.is_open:
            return
        self.is_open = False
        try:
            self.window.destroy()
        except Exception:
            pass
        self.window = None

    # --------------------------------------------------------- widgets
    def _section(self, text):
        fr = tk.Frame(self._body, bg=T.C_BG)
        fr.pack(fill="x", padx=self._u(14), pady=(self._u(12), self._u(5)))
        tk.Frame(fr, bg=T.C_ACCENT, width=3,
                 height=self._u(13)).pack(side="left",
                                          padx=(0, self._u(7)))
        tk.Label(fr, text=text.upper(), bg=T.C_BG, fg=T.C_ACCENT_HI,
                 font=self._f(8.5, "semi")).pack(side="left")

    def _line(self, text, fg=None, indent=0, weight="normal"):
        lb = tk.Label(self._body, text=text, bg=T.C_BG,
                      fg=fg or T.C_TEXT, font=self._f(8, weight),
                      anchor="w", justify="left",
                      wraplength=self._u(430 - indent))
        lb.pack(fill="x", padx=self._u(14 + indent))
        return lb

    def _muted(self, text):
        return self._line(text, fg=T.C_MUTED)

    def _btn(self, parent, text, cmd, fg=None):
        b = tk.Label(parent, text=text, bg=T.C_CARD,
                     fg=fg or T.C_TEXT, font=self._f(7.5),
                     padx=self._u(7), pady=self._u(3), cursor="hand2",
                     takefocus=1, highlightthickness=1,
                     highlightbackground=T.C_BORDER,
                     highlightcolor=T.C_ACCENT)
        b.bind("<Button-1>", lambda _e: cmd())
        b.bind("<Return>", lambda _e: cmd())
        b.bind("<space>", lambda _e: cmd())
        cosmotech.hover(b, T.C_CARD, T.C_CARD_HI)
        return b

    def _bar(self, parent, frac, width=170):
        h = self._u(9)
        c = tk.Canvas(parent, width=self._u(width), height=h,
                      bg=T.C_CARD, highlightthickness=1,
                      highlightbackground=T.C_BORDER, bd=0)
        f = max(0.0, min(1.0, float(frac)))
        if f > 0:
            c.create_rectangle(1, 1, max(2, int((self._u(width) - 2) * f)),
                               h - 1, fill=T.C_CYAN, width=0)
        return c

    # --------------------------------------------------------- refresh
    def refresh(self):
        if not self.is_open or self._body is None:
            return
        data = {}
        try:
            data = self.bridge.home_data() or {}
        except Exception:
            log.exception("home data failed")
        for ch in self._body.winfo_children():
            ch.destroy()
        self._paused = bool(data.get("paused"))

        # ---- Right now ---------------------------------------------
        self._section("Right now")
        if not data.get("enabled"):
            self._line("Home memory is off — nothing is kept.",
                       fg=T.C_MUTED)
        elif data.get("paused"):
            self._line("Paused — nothing new is being noted.",
                       fg=T.C_WARN)
        else:
            self._line("Watching quietly.", weight="semi")
        bond = float(data.get("bond") or 0.0)
        row = tk.Frame(self._body, bg=T.C_BG)
        row.pack(fill="x", padx=self._u(14), pady=(self._u(4), 0))
        tk.Label(row, text="Bond", bg=T.C_BG, fg=T.C_TEXT,
                 font=self._f(8), width=10,
                 anchor="w").pack(side="left")
        self._bar(row, bond).pack(side="left", padx=(0, self._u(8)))
        tk.Label(row, text=f"{bond:.0%}", bg=T.C_BG, fg=T.C_CYAN,
                 font=self._f(8, "semi")).pack(side="left")
        warmth = float(data.get("warmth") or 0.0)
        if warmth > 0:
            self._muted(
                f"That bond warms its comfort by about {warmth:.0%}.")
        if not data.get("fondness", True):
            self._muted("Fondness is off — places still count visits "
                        "but the bond stays still.")

        # ---- Familiar places ----------------------------------------
        self._section("Familiar places")
        places = list(data.get("places") or [])
        if not places:
            self._muted("No familiar spots yet — it learns the desk "
                        "by resting and settling somewhere again.")
        for p in places[:24]:
            row = tk.Frame(self._body, bg=T.C_BG)
            row.pack(fill="x", padx=self._u(14), pady=(0, self._u(3)))
            kind = _KIND_LABELS.get(str(p.get("kind")), "spot")
            live = "" if p.get("live") else "  · gone for now"
            tk.Label(row,
                     text=f"{kind} on {_where(p)}{live}",
                     bg=T.C_BG, fg=T.C_TEXT, font=self._f(7.5),
                     width=26, anchor="w").pack(side="left")
            self._bar(row, float(p.get("fond") or 0.0),
                      width=90).pack(side="left", padx=(0, self._u(6)))
            tk.Label(row,
                     text=(f"{int(p.get('visits') or 0)}× · "
                           f"{_ago(float(p.get('last_age') or 0.0))}"),
                     bg=T.C_BG, fg=T.C_MUTED,
                     font=self._f(7), anchor="w").pack(side="left")

        # ---- Days ---------------------------------------------------
        days = list(data.get("days") or [])
        if days:
            self._section("Days")
            for d in days[:7]:
                bits = [str(d.get("day") or "?"),
                        f"{float(d.get('active_s') or 0) / 3600:.1f} h "
                        "together"]
                if d.get("rests"):
                    bits.append(f"{int(d['rests'])} rests")
                if d.get("pets"):
                    bits.append(f"{int(d['pets'])} pets")
                if d.get("duets"):
                    bits.append(f"{int(d['duets'])} duets")
                self._line(" · ".join(bits))

        # ---- Controls ------------------------------------------------
        self._section("Controls")
        act = tk.Frame(self._body, bg=T.C_BG)
        act.pack(fill="x", padx=self._u(14), pady=(self._u(2), 0))
        self._btn(act, "Resume" if self._paused else "Pause",
                  self._toggle_pause).pack(side="left",
                                           padx=(0, self._u(6)))
        self._btn(act, "Forget everything", self._forget,
                  fg=T.C_WARN).pack(side="left")
        self._muted("Saved in home.json" if data.get("persist")
                    else "Session only — nothing reaches the disk.")
        self._muted("Familiar windows are opt-in — "
                    + ("on." if data.get("windows_opt_in") else "off."))

    def _toggle_pause(self):
        try:
            self._paused = bool(self.bridge.pause_home(not self._paused))
        except Exception:
            pass
        self._next = 0.0
        try:
            self.refresh()
        except Exception:
            pass

    def _forget(self):
        try:
            ok = messagebox.askyesno(
                "Forget home",
                "Erase every familiar place, the day log, and the "
                "bond? It starts fresh — nothing can be restored.",
                parent=self.window)
        except tk.TclError:
            ok = False
        if ok:
            try:
                self.bridge.forget_home()
            except Exception:
                pass
            self._next = 0.0
            try:
                self.refresh()
            except Exception:
                pass
