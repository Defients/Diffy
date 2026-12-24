"""Debug Console — a fully featured, live telemetry surface for the
creature.

CosmoTech toplevel on the shared UIHost root (pattern:
curiosity_inspector.py). Refreshed ~4 Hz from ``bridge.debug_data()`` —
one merged, sanitized dict — so the UI never touches engines and the
privacy contract travels with the data: states, ratios, geometry,
counts. No screen text, no window titles, no raw payloads.

Unlike the inspectors this window is dense and fast, so it builds its
widget skeleton once in ``open()`` and updates texts/bars in place —
no per-tick rebuild flicker. The Actions section rides real creature
paths (event bus, percept flags, state transitions) through
``bridge.debug_action``.
"""
from __future__ import annotations

import json
import logging
from collections import deque

import numpy as np
import tkinter as tk
from tkinter import ttk

from ..platform_win import nest_window as nw
from ..render.rasterizer import Rasterizer
from . import cosmotech
from . import nest_theme as T
from .trail_studio import _rgb_to_photoimage

log = logging.getLogger("diffy.ui.debug_console")

_HEAR_KINDS = ("clap", "call", "whistle", "laugh", "hum", "shh",
               "music", "beat")
_STARDUST_KINDS = ("wonder", "discovery", "investigation", "excitement",
                   "anticipation", "satisfaction", "confusion", "rest",
                   "residue", "constellation")
_MARK_LEGEND = (("waypoint", "waypoint", T.C_CYAN),
                ("regard", "gaze", T.C_WARN),
                ("curiosity", "curiosity", T.C_ACCENT_HI),
                ("ledge", "ledge", T.C_OK),
                ("contact", "touch", T.C_DANGER))
_ROOM_ROWS = (
    ("desk_hold", "desk hold"), ("social_hold", "social hold"),
    ("voice_answer", "voice answer"), ("voice_ambient", "voice ambient"),
    ("ears", "ears held"), ("whisper", "whisper held"),
    ("gamecast", "gamecast held"), ("proactive", "desktop busy"),
    ("locked", "session locked"), ("covered", "covered"))


def _pt(xy):
    if xy is None:
        return "—"
    try:
        return f"{float(xy[0]):.0f}, {float(xy[1]):.0f}"
    except Exception:
        return "—"


def _hex(rgb):
    return "#{:02X}{:02X}{:02X}".format(
        int(rgb[0]), int(rgb[1]), int(rgb[2]))


class DebugConsole:
    """The creature's live stats + debug actions, in one window."""

    REFRESH_S = 0.25
    SLOW_S = 1.0

    def __init__(self, host, bridge):
        self.host = host
        self.bridge = bridge
        self.window = None
        self.is_open = False
        self._next = 0.0
        self._slow_next = 0.0
        self._body = None
        self._scale = 1.0
        self._w = {}                       # text/bar widget refs
        self._fps_hist = deque(maxlen=240)
        self._pv_rast = None
        self._pv_photo = None
        self._log_rows = []
        self._sub_rows = {}
        self._room_w = {}
        self._last_data = {}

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
            slow = now >= self._slow_next
            self._next = now + self.REFRESH_S
            if slow:
                self._slow_next = now + self.SLOW_S
            try:
                self.refresh(slow=slow)
            except tk.TclError:
                self._tk_died()
            except Exception:
                log.exception("debug console refresh failed")

    def _u(self, px: float) -> int:
        return int(round(px * self._scale))

    def _f(self, pt: float, weight: str = "normal"):
        fam = (T.FONT_SEMI if weight == "semi" else
               T.FONT_MONO if weight == "mono" else T.FONT_MAIN)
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
            root, title="Dïffy · Debug Console",
            borderless=True, topmost=False, toolwindow=False,
            on_close=self.close_window, on_escape=self.close_window)
        w = self.window
        cosmotech.titlebar(w, body, title="DEBUG CONSOLE",
                           on_close=self.close_window,
                           on_minimize=w.iconify, glyph="◈")
        cosmotech.size_grip(w, body, min_w=520, min_h=460)
        try:
            cx, cy = w.winfo_pointerx(), w.winfo_pointery()
            _mon, work = nw.monitor_work_area(cx, cy)
            ww, wh = 640, 760
            x, y = nw.clamp_inside(work, cx - ww // 2, cy - wh // 2,
                                   ww, wh)
            w.geometry(f"{ww}x{wh}{x:+d}{y:+d}")
        except Exception:
            w.geometry("640x760")
        w.minsize(520, 460)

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
        self._pv = max(48, self._u(96))
        try:
            self._pv_rast = Rasterizer(self._pv, res_scale=2, effects=2,
                                       trail=False)
        except Exception:
            self._pv_rast = None
        self._w = {}
        self._log_rows = []
        self._sub_rows = {}
        self._room_w = {}
        self._build(inner)
        self.is_open = True
        w.deiconify()
        cosmotech.appwindow(w)
        self._next = 0.0
        self._slow_next = 0.0
        self.refresh(slow=True)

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
    def _section(self, parent, text):
        fr = tk.Frame(parent, bg=T.C_BG)
        fr.pack(fill="x", padx=self._u(14), pady=(self._u(12), self._u(5)))
        tk.Frame(fr, bg=T.C_ACCENT, width=3,
                 height=self._u(13)).pack(side="left",
                                          padx=(0, self._u(7)))
        tk.Label(fr, text=text.upper(), bg=T.C_BG, fg=T.C_ACCENT_HI,
                 font=self._f(8.5, "semi")).pack(side="left")

    def _kv(self, parent, r, c, key, label, wlabel=11):
        """key→value pair inside a grid parent; value ref stored."""
        cell = tk.Frame(parent, bg=T.C_BG)
        cell.grid(row=r, column=c, sticky="w",
                  padx=(0, self._u(18)), pady=self._u(1))
        tk.Label(cell, text=label, bg=T.C_BG, fg=T.C_MUTED,
                 font=self._f(7.5), width=wlabel,
                 anchor="w").pack(side="left")
        v = tk.Label(cell, text="—", bg=T.C_BG, fg=T.C_TEXT,
                     font=self._f(7.5, "mono"), anchor="w")
        v.pack(side="left")
        self._w[key] = v

    def _bar_row(self, parent, key, label, width=150):
        row = tk.Frame(parent, bg=T.C_BG)
        row.pack(fill="x", padx=self._u(14), pady=self._u(1))
        tk.Label(row, text=label, bg=T.C_BG, fg=T.C_MUTED,
                 font=self._f(7.5), width=12,
                 anchor="w").pack(side="left")
        h = self._u(9)
        c = tk.Canvas(row, width=self._u(width), height=h, bg=T.C_CARD,
                      highlightthickness=1,
                      highlightbackground=T.C_BORDER, bd=0)
        c.pack(side="left", padx=(0, self._u(6)))
        rect = c.create_rectangle(1, 1, 2, h - 1, fill=T.C_CYAN, width=0)
        v = tk.Label(row, text="", bg=T.C_BG, fg=T.C_MUTED,
                     font=self._f(7, "mono"), width=6, anchor="w")
        v.pack(side="left")
        self._w[key] = (c, rect, v, width)

    def _set_bar(self, key, frac, text=None, color=None):
        ent = self._w.get(key)
        if ent is None:
            return
        c, rect, v, wpx = ent
        f = max(0.0, min(1.0, float(frac or 0.0)))
        w = self._u(wpx) - 2
        c.coords(rect, 1, 1, 1 + max(1, int(w * f)),
                 int(self._u(9)) - 1)
        if color is not None:
            c.itemconfigure(rect, fill=color)
        v.configure(text=f"{f:.2f}" if text is None else text)

    def _chip(self, parent, key, text):
        lb = tk.Label(parent, text=text, bg=T.C_CARD, fg=T.C_MUTED,
                      font=self._f(7, "semi"), padx=self._u(6),
                      pady=self._u(1))
        lb.pack(side="left", padx=(0, self._u(4)))
        self._w[key] = lb

    def _set_chip(self, key, on, on_fg=None):
        lb = self._w.get(key)
        if lb is not None:
            lb.configure(fg=(on_fg or T.C_CYAN) if on else T.C_MUTED,
                         bg=T.C_CARD_SEL if on else T.C_CARD)

    def _set(self, key, text, fg=None):
        lb = self._w.get(key)
        if lb is not None:
            lb.configure(text=str(text))
            if fg is not None:
                lb.configure(fg=fg)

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

    def _combo(self, parent, values, var_attr, width=11):
        var = tk.StringVar(value=values[0])
        cb = ttk.Combobox(parent, values=list(values),
                          textvariable=var, state="readonly",
                          width=width, font=self._f(7.5))
        setattr(self, var_attr, var)
        return cb

    # --------------------------------------------------------- skeleton
    def _build(self, parent):
        u, f = self._u, self._f

        # ---- hero card -------------------------------------------------
        card = tk.Frame(parent, bg=T.C_CARD, highlightthickness=1,
                        highlightbackground=T.C_BORDER)
        card.pack(fill="x", padx=u(14), pady=(u(10), 0))
        inner = tk.Frame(card, bg=T.C_CARD)
        inner.pack(fill="x", padx=u(10), pady=u(10))
        pv = tk.Canvas(inner, width=self._pv, height=self._pv,
                       bg=T.C_CARD, highlightthickness=0, bd=0)
        pv.pack(side="left", padx=(0, u(10)))
        self._w["portrait"] = pv
        right = tk.Frame(inner, bg=T.C_CARD)
        right.pack(side="left", fill="x", expand=True)
        self._w["state"] = tk.Label(right, text="—", bg=T.C_CARD,
                                    fg=T.C_TEXT, font=f(13, "semi"),
                                    anchor="w")
        self._w["state"].pack(fill="x")
        self._w["intent"] = tk.Label(right, text="", bg=T.C_CARD,
                                     fg=T.C_CYAN, font=f(8, "mono"),
                                     anchor="w")
        self._w["intent"].pack(fill="x")
        self._w["persona"] = tk.Label(right, text="", bg=T.C_CARD,
                                      fg=T.C_MUTED, font=f(7.5),
                                      anchor="w")
        self._w["persona"].pack(fill="x", pady=(u(2), 0))
        chips = tk.Frame(right, bg=T.C_CARD)
        chips.pack(fill="x", pady=(u(5), 0))
        self._chip(chips, "chip_paused", "PAUSED")
        self._chip(chips, "chip_hidden", "HIDDEN")
        self._chip(chips, "chip_marks", "MARKS")
        self._chip(chips, "chip_reticles", "RETICLES")

        # ---- loop ------------------------------------------------------
        self._section(parent, "Loop")
        spark = tk.Canvas(parent, height=u(52), bg=T.C_CARD,
                          highlightthickness=1,
                          highlightbackground=T.C_BORDER, bd=0)
        spark.pack(fill="x", padx=u(14))
        self._w["spark"] = spark
        self._w["perf"] = tk.Label(parent, text="—", bg=T.C_BG,
                                   fg=T.C_MUTED, font=f(7, "mono"),
                                   anchor="w")
        self._w["perf"].pack(fill="x", padx=u(14), pady=(u(3), 0))
        sub_fr = tk.Frame(parent, bg=T.C_BG)
        sub_fr.pack(fill="x", padx=u(14), pady=(u(2), 0))
        for name in ("sim", "trail", "raster", "present", "mind_ui"):
            row = tk.Frame(sub_fr, bg=T.C_BG)
            row.pack(side="left", padx=(0, u(10)))
            tk.Label(row, text=name, bg=T.C_BG, fg=T.C_MUTED,
                     font=f(6.5)).pack(side="left")
            v = tk.Label(row, text="—", bg=T.C_BG, fg=T.C_TEXT,
                         font=f(6.5, "mono"))
            v.pack(side="left", padx=(u(3), 0))
            self._w[f"sub_{name}"] = v

        # ---- body ------------------------------------------------------
        self._section(parent, "Body")
        g = tk.Frame(parent, bg=T.C_BG)
        g.pack(fill="x", padx=u(14))
        for r, lbl in enumerate(
                ("center", "speed", "deform", "kinetic", "tactile",
                 "edge_hit")):
            self._kv(g, r % 3, r // 3, f"b_{lbl}", lbl)
        g2 = tk.Frame(parent, bg=T.C_BG)
        g2.pack(fill="x", padx=u(14), pady=(u(2), 0))
        for r, lbl in enumerate(
                ("size", "radius", "particles", "breath", "perched",
                 "viewport")):
            self._kv(g2, r % 3, r // 3, f"b_{lbl}", lbl)

        # ---- brain -----------------------------------------------------
        self._section(parent, "Brain")
        bg_ = tk.Frame(parent, bg=T.C_BG)
        bg_.pack(fill="x", padx=u(14))
        for r, lbl in enumerate(
                ("state", "maneuver", "waypoint", "attention", "debt",
                 "decide")):
            self._kv(bg_, r % 3, r // 3, f"n_{lbl}", lbl, wlabel=9)
        flags = tk.Frame(parent, bg=T.C_BG)
        flags.pack(fill="x", padx=u(14), pady=(u(4), 0))
        for key, txt in (("busy", "BUSY"), ("exchange", "EXCHANGE"),
                         ("waiting", "WAITING"), ("space", "SPACE"),
                         ("duet", "DUET"), ("interest", "INTEREST"),
                         ("ev", "EVENTS"), ("ut", "UTTER"),
                         ("learn", "LEARN")):
            self._chip(flags, f"nf_{key}", txt)
        self._w["n_hist"] = tk.Label(parent, text="", bg=T.C_BG,
                                     fg=T.C_MUTED, font=f(7, "mono"),
                                     anchor="w")
        self._w["n_hist"].pack(fill="x", padx=u(14), pady=(u(3), 0))
        for _i in range(14):
            lb = tk.Label(parent, text="", bg=T.C_BG, fg=T.C_MUTED,
                          font=f(7, "mono"), anchor="w")
            lb.pack(fill="x", padx=u(20))
            self._log_rows.append(lb)

        # ---- felt ------------------------------------------------------
        self._section(parent, "Felt")
        for key, lbl in (("energy", "energy"), ("comfort", "comfort"),
                         ("arousal", "arousal"),
                         ("engagement", "engagement"),
                         ("home", "home warmth")):
            self._bar_row(parent, f"f_{key}", lbl)
        self._w["felt_habit"] = tk.Label(parent, text="", bg=T.C_BG,
                                         fg=T.C_MUTED, font=f(7),
                                         anchor="w")
        self._w["felt_habit"].pack(fill="x", padx=u(14), pady=(u(2), 0))

        # ---- perception ------------------------------------------------
        self._section(parent, "Perception")
        pg = tk.Frame(parent, bg=T.C_BG)
        pg.pack(fill="x", padx=u(14))
        for r, lbl in enumerate(
                ("cursor", "cspeed", "dist", "idle", "contact", "lmb")):
            self._kv(pg, r % 3, r // 3, f"p_{lbl}", lbl)

        # ---- regard ----------------------------------------------------
        self._section(parent, "Regard")
        self._w["r_mode"] = tk.Label(parent, text="—", bg=T.C_BG,
                                     fg=T.C_TEXT, font=f(8, "mono"),
                                     anchor="w")
        self._w["r_mode"].pack(fill="x", padx=u(14))
        for key, lbl in (("open", "openness"), ("interest", "interest"),
                         ("hold", "hold")):
            self._bar_row(parent, f"r_{key}", lbl, width=110)
        self._w["r_focus"] = tk.Label(parent, text="", bg=T.C_BG,
                                      fg=T.C_MUTED, font=f(7, "mono"),
                                      anchor="w")
        self._w["r_focus"].pack(fill="x", padx=u(14), pady=(u(2), 0))

        # ---- spatial ---------------------------------------------------
        self._section(parent, "Spatial")
        sg = tk.Frame(parent, bg=T.C_BG)
        sg.pack(fill="x", padx=u(14))
        for r, lbl in enumerate(
                ("enabled", "stale", "windows", "covered", "ledge",
                 "place")):
            self._kv(sg, r % 3, r // 3, f"s_{lbl}", lbl)
        self._w["s_obs"] = tk.Label(parent, text="", bg=T.C_BG,
                                    fg=T.C_MUTED, font=f(7),
                                    anchor="w")
        self._w["s_obs"].pack(fill="x", padx=u(14), pady=(u(2), 0))

        # ---- expression room -------------------------------------------
        self._section(parent, "Expression Room")
        rm = tk.Frame(parent, bg=T.C_BG)
        rm.pack(fill="x", padx=u(14))
        for i, (rid, lbl) in enumerate(_ROOM_ROWS):
            cell = tk.Frame(rm, bg=T.C_BG)
            cell.grid(row=i % 5, column=i // 5, sticky="w",
                      padx=(0, u(22)), pady=u(1))
            dot = tk.Label(cell, text="●", bg=T.C_BG, fg=T.C_MUTED,
                           font=f(7))
            dot.pack(side="left")
            tk.Label(cell, text=lbl, bg=T.C_BG, fg=T.C_TEXT,
                     font=f(7.5)).pack(side="left", padx=(u(4), 0))
            v = tk.Label(cell, text="", bg=T.C_BG, fg=T.C_MUTED,
                         font=f(7, "mono"), anchor="w")
            v.pack(side="left", padx=(u(4), 0))
            self._room_w[rid] = (dot, v)

        # ---- marks -----------------------------------------------------
        self._section(parent, "Marks")
        leg = tk.Frame(parent, bg=T.C_BG)
        leg.pack(fill="x", padx=u(14))
        for kind, label, col in _MARK_LEGEND:
            tk.Label(leg, text="●", bg=T.C_BG, fg=col,
                     font=f(8)).pack(side="left")
            tk.Label(leg, text=label, bg=T.C_BG, fg=T.C_MUTED,
                     font=f(7.5)).pack(side="left",
                                       padx=(u(2), u(8)))
        self._w["m_list"] = tk.Label(parent, text="", bg=T.C_BG,
                                     fg=T.C_MUTED, font=f(7, "mono"),
                                     anchor="w")
        self._w["m_list"].pack(fill="x", padx=u(14), pady=(u(2), 0))

        # ---- subsystems ------------------------------------------------
        self._section(parent, "Subsystems")
        self._sub_frame = tk.Frame(parent, bg=T.C_BG)
        self._sub_frame.pack(fill="x", padx=u(14))

        # ---- config ----------------------------------------------------
        self._section(parent, "Config")
        self._w["cfg"] = tk.Label(parent, text="—", bg=T.C_BG,
                                  fg=T.C_MUTED, font=f(7, "mono"),
                                  anchor="w")
        self._w["cfg"].pack(fill="x", padx=u(14))

        # ---- actions ---------------------------------------------------
        self._section(parent, "Actions")

        def _group(label):
            fr = tk.Frame(parent, bg=T.C_BG)
            fr.pack(fill="x", padx=u(14), pady=(u(3), 0))
            tk.Label(fr, text=label, bg=T.C_BG, fg=T.C_MUTED,
                     font=f(7, "semi"), width=10,
                     anchor="w").pack(side="left")
            return fr

        g = _group("stimulus")
        self._btn(g, "Poke", lambda: self._act("poke")).pack(side="left")
        self._btn(g, "Startle",
                  lambda: self._act("startle")).pack(
            side="left", padx=u(4))
        self._btn(g, "Attend cursor",
                  lambda: self._act("attend")).pack(
            side="left", padx=(0, u(4)))
        self._combo(g, _HEAR_KINDS, "_hear_var").pack(side="left")
        self._btn(g, "Hear", lambda: self._act(
            "hear", self._hear_var.get())).pack(
            side="left", padx=u(4))

        g = _group("state")
        self._btn(g, "Rest", lambda: self._act("rest")).pack(side="left")
        self._btn(g, "Wake", lambda: self._act("wake")).pack(
            side="left", padx=u(4))
        self._btn(g, "Refill energy", lambda: self._act(
            "refill_energy")).pack(side="left", padx=(0, u(4)))
        self._btn(g, "Reset habit", lambda: self._act(
            "reset_habituation")).pack(side="left", padx=(0, u(4)))
        try:
            from ..sim.steering import REGISTRY
            man_names = tuple(REGISTRY)
        except Exception:
            man_names = ("swoop", "arc", "dart", "orbit", "peek",
                         "figure8", "wave", "bounce")
        self._combo(g, man_names, "_man_var", width=10).pack(side="left")
        self._btn(g, "Trigger", lambda: self._act(
            "maneuver", self._man_var.get())).pack(
            side="left", padx=u(4))

        g = _group("expression")
        self._btn(g, "Speak (coo)",
                  lambda: self._act("speak")).pack(side="left")
        self._combo(g, _STARDUST_KINDS, "_sd_var",
                    width=13).pack(side="left", padx=u(4))
        self._btn(g, "Fire", lambda: self._act(
            "stardust", self._sd_var.get())).pack(side="left")
        self._btn(g, "Clear glass", lambda: self._act(
            "clear_glass")).pack(side="left", padx=u(4))
        self._btn(g, "Clear trails", lambda: self._act(
            "clear_trails")).pack(side="left")

        g = _group("utility")
        self._btn(g, "Sprite marks",
                  lambda: self._act("marks")).pack(side="left")
        self._btn(g, "Reticles",
                  lambda: self._act("reticles")).pack(
            side="left", padx=u(4))
        self._btn(g, "Copy snapshot",
                  self._copy_snapshot).pack(side="left", padx=(0, u(4)))
        self._btn(g, "Dump to log",
                  self._dump_log).pack(side="left")

        self._w["act"] = tk.Label(parent, text="", bg=T.C_BG,
                                  fg=T.C_CYAN, font=f(7.5), anchor="w")
        self._w["act"].pack(fill="x", padx=u(14), pady=(u(4), 0))
        tk.Label(parent,
                 text="Actions act on the live creature — debug only.",
                 bg=T.C_BG, fg=T.C_MUTED, font=f(6.5),
                 anchor="w").pack(fill="x", padx=u(14),
                                  pady=(0, u(12)))

    # --------------------------------------------------------- actions
    def _act(self, name, arg=None):
        res = {}
        try:
            res = self.bridge.debug_action(name, arg) or {}
        except Exception:
            res = {"ok": False, "msg": "bridge failed"}
        ok = bool(res.get("ok"))
        self._set("act", f"{'✓' if ok else '✕'} {res.get('msg', '')}",
                  fg=T.C_OK if ok else T.C_DANGER)

    def _copy_snapshot(self):
        try:
            text = json.dumps(self._last_data, indent=1, default=str)
            self.window.clipboard_clear()
            self.window.clipboard_append(text)
            self._set("act", "✓ snapshot copied", fg=T.C_OK)
        except Exception as e:
            self._set("act", f"✕ copy failed: {e}", fg=T.C_DANGER)

    def _dump_log(self):
        try:
            log.info("debug snapshot: %s",
                     json.dumps(self._last_data, default=str))
            self._set("act", "✓ dumped to log", fg=T.C_OK)
        except Exception as e:
            self._set("act", f"✕ dump failed: {e}", fg=T.C_DANGER)

    # --------------------------------------------------------- refresh
    def refresh(self, slow: bool = True):
        if not self.is_open or self._body is None:
            return
        data = {}
        try:
            data = self.bridge.debug_data() or {}
        except Exception:
            log.exception("debug data failed")
        self._last_data = data
        snap = data.get("snap") or {}
        bx = data.get("brain_x") or {}
        felt = snap.get("behavior") or {}
        perc = data.get("perception") or {}
        regard = snap.get("regard") or {}
        spatial = snap.get("spatial") or {}
        room = data.get("room") or {}
        perf = data.get("perf") or {}

        # ---- hero ----
        st = snap.get("state") or ("—" if data.get("sim_t") is None
                                   else "?")
        self._w["state"].configure(text=str(st))
        it = snap.get("intent") or {}
        mv = snap.get("maneuver")
        bit = (f"{mv.name if mv is not None and hasattr(mv, 'name') else mv}"
               if mv else "—")
        if it:
            bit = (f"{it.get('kind', '?')}:{it.get('phase', '?')} "
                   f"src:{it.get('source', '?')} "
                   f"a:{float(it.get('anticipation', 0.0)):.2f}")
        self._w["intent"].configure(
            text=f"maneuver {bit}  t_state {bx.get('t_state', 0.0):.1f}s")
        cfg = data.get("cfg") or {}
        self._w["persona"].configure(
            text=f"{cfg.get('personality', '?')} · "
                 f"{cfg.get('quick_mode', '?')} · "
                 f"{cfg.get('motion_style', '?')}")
        self._set_chip("chip_paused", bool(data.get("paused")),
                       T.C_WARN)
        self._set_chip("chip_hidden", bool(data.get("hidden")),
                       T.C_WARN)
        self._set_chip("chip_marks", bool(data.get("marks")))
        self._set_chip("chip_reticles", bool(data.get("marks_on")))
        self._tick_portrait(snap, cfg)

        # ---- loop ----
        fps = float(perf.get("real_fps") or 0.0)
        if fps > 0:
            self._fps_hist.append(fps)
        self._draw_spark(float(perf.get("fps_target") or 60.0))
        self._w["perf"].configure(text=(
            f"iv {float(perf.get('interval_ms') or 0):.1f}ms "
            f"p95 {float(perf.get('interval_p95_ms') or 0):.1f} · "
            f"busy {float(perf.get('busy_ms') or 0):.1f}ms "
            f"p95 {float(perf.get('busy_p95_ms') or 0):.1f} · "
            f"idle {float(perf.get('idle_fraction') or 0):.0%} · "
            f"ovr {int(perf.get('overruns') or 0)} · "
            f"catchup {int(perf.get('catchup_drops') or 0)}"))
        subs = perf.get("subsystems_ms") or {}
        for name in ("sim", "trail", "raster", "present", "mind_ui"):
            self._set(f"sub_{name}",
                      f"{float(subs.get(name, 0.0)):.1f}ms")

        # ---- body ----
        c = snap.get("center")
        self._set("b_center", _pt(c))
        self._set("b_speed", f"{float(snap.get('speed') or 0):.0f}px/s")
        self._set("b_deform", f"{float(snap.get('deform') or 0):.2f}")
        self._set("b_kinetic", f"{float(snap.get('energy') or 0):.2f}")
        som = snap.get("somatic") or {}
        self._set("b_tactile", f"{float(som.get('tactile') or 0):.2f}")
        self._set("b_edge_hit", str(bool(snap.get("edge_hit"))))
        self._set("b_size",
                  f"{float(snap.get('size_scale') or 1):.2f}→"
                  f"{float(snap.get('size_target') or 1):.2f}")
        self._set("b_radius", f"{float(snap.get('body_radius') or 0):.0f}")
        pos = snap.get("pos")
        self._set("b_particles",
                  "—" if pos is None else str(len(pos)))
        self._set("b_breath",
                  f"{float(som.get('breath_rate') or 0):.2f}/s")
        self._set("b_perched", str(bool(som.get('perched'))))
        self._set("b_viewport",
                  str(perf.get("viewport", "—")))

        # ---- brain ----
        self._set("n_state", f"{st} {bx.get('t_state', 0.0):.1f}s")
        self._set("n_maneuver",
                  str(mv.name if mv is not None and
                      hasattr(mv, "name") else (mv or "—")))
        self._set("n_waypoint", _pt(snap.get("waypoint")))
        self._set("n_attention",
                  f"{float(bx.get('attention_left') or 0):.1f}s")
        self._set("n_debt", f"{float(bx.get('energy_debt') or 0):.2f}")
        self._set("n_decide",
                  f"{float(bx.get('t_since_maneuver') or 0):.1f}s ago")
        for key, val in (("busy", bx.get("busy")),
                         ("exchange", bx.get("exchange")),
                         ("waiting", bx.get("waiting")),
                         ("interest",
                          bx.get("interest") is not None)):
            self._set_chip(f"nf_{key}", bool(val))
        space = snap.get("space") or {}
        self._set_chip("nf_space", bool(space.get("active")))
        duet = snap.get("duet") or {}
        self._set_chip("nf_duet",
                       str(duet.get("phase", "idle")) != "idle")
        self._set_chip("nf_ev", int(bx.get("events_pending") or 0) > 0)
        self._set_chip("nf_ut", int(bx.get("utterances") or 0) > 0)
        self._set_chip("nf_learn",
                       int(bx.get("learning_events") or 0) > 0)
        self._set("n_hist",
                  "history " + " › ".join(str(h) for h in
                                          bx.get("history", [])[-8:]))
        for i, lb in enumerate(self._log_rows):
            ent = bx.get("log", [])
            lb.configure(text=(f"{ent[i][0]:>8.1f}  {ent[i][1]}"
                               if i < len(ent) else ""))

        # ---- felt ----
        if felt:
            for key, fkey in (("energy", "energy"), ("comfort", "comfort"),
                              ("arousal", "arousal"),
                              ("engagement", "engagement"),
                              ("home", "home_warmth")):
                self._set_bar(f"f_{key}", felt.get(fkey, 0.0))
            habit = " ".join(
                f"{k[6:]}:{float(v):.2f}" for k, v in felt.items()
                if k.startswith("habit_"))
            self._set("felt_habit", "habit " + habit)
        else:
            for key in ("energy", "comfort", "arousal", "engagement",
                        "home"):
                self._set_bar(f"f_{key}", 0.0, "off")
            self._set("felt_habit", "adaptive layer off")

        # ---- perception ----
        self._set("p_cursor", _pt(perc.get("cursor")))
        self._set("p_cspeed", f"{float(perc.get('cspeed') or 0):.0f}")
        self._set("p_dist", f"{float(perc.get('dist') or 0):.0f}px")
        self._set("p_idle", f"{float(perc.get('idle') or 0):.0f}s")
        self._set("p_contact", str(perc.get("contact", "none")))
        self._set("p_lmb", "down" if perc.get("lmb") else "up"
                  + (" !" if perc.get("sudden") else ""))

        # ---- regard ----
        if regard:
            self._set("r_mode",
                      f"{regard.get('mode', '—')}  "
                      f"dir {_pt(regard.get('dir'))}")
            self._set_bar("r_open", regard.get("openness", 0.0))
            self._set_bar("r_interest", regard.get("interest", 0.0))
            self._set_bar("r_hold", regard.get("hold", 0.0))
            self._set("r_focus",
                      f"focus {_pt(regard.get('focus'))} · "
                      f"haunts {int(regard.get('haunts') or 0)}")
        else:
            self._set("r_mode", "adaptive presence off")
            for k in ("open", "interest", "hold"):
                self._set_bar(f"r_{k}", 0.0, "off")
            self._set("r_focus", "")

        # ---- spatial ----
        self._set("s_enabled", str(bool(spatial.get("enabled"))))
        self._set("s_stale", str(bool(spatial.get("stale"))))
        self._set("s_windows", str(spatial.get("windows", 0)))
        self._set("s_covered", str(bool(spatial.get("covered"))))
        self._set("s_ledge", str(spatial.get("ledge_mode", "—")))
        self._set("s_place", str(bool(spatial.get("place_ready"))))
        obs = data.get("observer") or {}
        age = obs.get("latest_age")
        self._set("s_obs",
                  f"observer {'on' if obs.get('enabled') else 'off'} · "
                  f"every {float(obs.get('interval') or 0):.1f}s · "
                  + ("never polled" if age is None
                     else f"last {float(age):.0f}s ago"))

        # ---- room ----
        for rid, _lbl in _ROOM_ROWS:
            dot, v = self._room_w[rid]
            val = room.get(rid)
            if rid == "desk_hold":
                held = val not in (None, "", "open")
                v.configure(text=str(val or "open"))
            elif isinstance(val, bool):
                held = val
                v.configure(text="held" if val else "open")
            else:
                held = bool(val)
                v.configure(text=str(val))
            dot.configure(fg=T.C_WARN if held else T.C_OK)

        # ---- marks ----
        pts = data.get("reticles") or []
        if data.get("marks_on"):
            self._set("m_list",
                      "  ".join(f"{p['kind']}@{p['x']:.0f},{p['y']:.0f}"
                                for p in pts) or "no focus on screen")
        else:
            self._set("m_list", "reticles off")

        # ---- slow: subsystems + config ----
        if slow:
            self._refresh_subsystems(data.get("subsystems") or [])
            self._set("cfg",
                      f"ilevel {cfg.get('ilevel', '?')} · "
                      f"theme {cfg.get('theme', '?')} · "
                      f"fps {cfg.get('fps', '?')} · "
                      f"mon {cfg.get('monitor', '?')}")

    _SUB_DOT = {"live": T.C_OK, "on": T.C_OK, "idle": T.C_CYAN,
                "held": T.C_WARN, "off": T.C_MUTED,
                "error": T.C_DANGER, "commentating": T.C_CYAN}

    def _refresh_subsystems(self, rows):
        for i, r in enumerate(rows):
            ent = self._sub_rows.get(r.get("id"))
            if ent is None:
                fr = tk.Frame(self._sub_frame, bg=T.C_BG)
                fr.pack(fill="x", pady=self._u(1))
                dot = tk.Label(fr, text="●", bg=T.C_BG, fg=T.C_MUTED,
                               font=self._f(7))
                dot.pack(side="left")
                tk.Label(fr, text=str(r.get("label", "?")), bg=T.C_BG,
                         fg=T.C_TEXT, font=self._f(7.5), width=14,
                         anchor="w").pack(side="left", padx=(self._u(4), 0))
                st = tk.Label(fr, text="", bg=T.C_BG, fg=T.C_MUTED,
                              font=self._f(7.5), width=13, anchor="w")
                st.pack(side="left")
                dt = tk.Label(fr, text="", bg=T.C_BG, fg=T.C_MUTED,
                              font=self._f(7), anchor="w")
                dt.pack(side="left", padx=(self._u(6), 0))
                ent = (dot, st, dt)
                self._sub_rows[r.get("id")] = ent
            dot, st, dt = ent
            status = str(r.get("status", "off"))
            dot.configure(fg=self._SUB_DOT.get(status, T.C_MUTED))
            st.configure(text=status if r.get("present") else "absent")
            dt.configure(text=str(r.get("detail", "")))

    # ------------------------------------------------------ spark/portrait
    def _draw_spark(self, target):
        c = self._w.get("spark")
        if c is None:
            return
        w = max(c.winfo_width(), 100)
        h = int(c.cget("height"))
        c.delete("all")
        vals = list(self._fps_hist)
        if not vals:
            return
        hi = max(target * 1.4, max(vals) * 1.05, 1.0)
        ty = h - 4 - (target / hi) * (h - 10)
        c.create_line(0, ty, w, ty, fill=T.C_MUTED, dash=(3, 4))
        pts = []
        for i, v in enumerate(vals[-int(w / 3):]):
            x = w - (len(vals[-int(w / 3):]) - i) * 3
            y = h - 4 - (v / hi) * (h - 10)
            pts += [x, y]
        if len(pts) >= 4:
            c.create_line(*pts, fill=T.C_CYAN, width=1.5)

    def _tick_portrait(self, snap, cfg):
        pv = self._w.get("portrait")
        if self._pv_rast is None or pv is None or not snap:
            return
        try:
            snap = dict(snap)
            pv = self._pv
            br = max(float(snap.get("body_radius", 20.0)), 8.0)
            k = (pv * 0.36) / (br * 1.74)
            c = np.asarray(snap["center"], dtype=np.float32)
            snap["pos"] = (np.asarray(snap["pos"]) - c) * k + pv / 2.0
            snap["vel"] = np.asarray(snap["vel"]) * k
            snap["center"] = np.array([pv / 2.0, pv / 2.0],
                                      dtype=np.float32)
            snap["radius"] = np.asarray(snap["radius"]) * k
            self._pv_rast.set_theme(str(cfg.get("theme", "cosmos")))
            frame = np.zeros((pv, pv, 4), dtype=np.uint8)
            self._pv_rast.render(frame, snap, (0.0, 0.0),
                                 dt=0.14, debug=False)
            rgb = frame[..., [2, 1, 0]].astype(np.float32) / 255.0
            a = frame[..., 3:4].astype(np.float32) / 255.0
            bg = np.array(T.hex_to_rgb255(T.C_CARD),
                          dtype=np.float32) / 255.0
            rgb = rgb + bg[None, None, :] * (1.0 - a)
            self._pv_photo = _rgb_to_photoimage(
                (np.clip(rgb, 0, 1) * 255).astype(np.uint8))
            pv.delete("all")
            pv.create_image(0, 0, anchor="nw", image=self._pv_photo)
        except Exception:
            pass
