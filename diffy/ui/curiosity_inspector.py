"""Curiosity Inspector — a read-only mirror of the DCE's head.

CosmoTech toplevel on the shared UIHost root (pattern: glasshouse.py).
Refreshed ~2 Hz from ``bridge.curiosity_inspector()`` — one merged dict
of engine.inspector() + stardust/sampler/OCR stats — so the UI never
touches engines and the privacy contract travels with the data: kinds,
categories, ratios, geometry, confidence. No screen text, no raw
numbers, no thumbnails. Predictions are labelled as guesses.
"""
from __future__ import annotations

import logging
import time
import tkinter as tk
from tkinter import ttk, messagebox

from ..platform_win import nest_window as nw
from . import cosmotech
from . import nest_theme as T

log = logging.getLogger("diffy.ui.curiosity_inspector")

_COMPONENTS = ("novelty", "magnitude", "context", "predicted", "cursor")
_COMPONENT_LABELS = {"novelty": "Novelty", "magnitude": "Big numbers",
                     "context": "Context", "predicted": "Next-glance",
                     "cursor": "Cursor"}


def _ago(dt: float) -> str:
    if dt < 5:
        return "just now"
    if dt < 90:
        return f"{dt:.0f} s ago"
    if dt < 5400:
        return f"{dt / 60:.0f} min ago"
    return f"{dt / 3600:.1f} h ago"


def _confidence_label(c: float) -> str:
    if c >= 0.66:
        return "High"
    if c >= 0.33:
        return "Medium"
    return "Low"


def _imp_line(imp: dict, now: float) -> str:
    """One honest sentence per impression — kinds and ratios only."""
    cat = str(imp.get("category") or "something")
    kind = str(imp.get("kind") or "")
    if kind == "jump":
        ratio = imp.get("ratio") or 0.0
        what = (f"about {ratio:g}× its recent value"
                if ratio else "changed sharply")
    elif kind == "record":
        what = "reached a new high"
    elif kind == "progress":
        what = "moved toward completion"
    elif kind == "complete":
        what = "finished filling up"
    elif kind == "countdown":
        what = "counted down"
    elif kind == "prediction":
        what = "a guess played out"
    else:
        what = kind or "was noticed"
    bits = [f"{_ago(now - float(imp.get('t') or now))} · {cat}: {what}"]
    tag = " · ".join(x for x in
                     (imp.get("emotion"), imp.get("mode"),
                      imp.get("outcome")) if x)
    if tag:
        bits.append(tag)
    return "  —  ".join(bits)


class CuriosityInspector:
    """Toplevel showing what curiosity is doing and why."""

    REFRESH_S = 0.5

    def __init__(self, host, bridge):
        self.host = host
        self.bridge = bridge
        self.window = None
        self.is_open = False
        self._next = 0.0
        self._body = None
        self._scale = 1.0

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
                log.exception("inspector refresh failed")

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
            root, title="Dïffy · Curiosity",
            borderless=True, topmost=False, toolwindow=False,
            on_close=self.close_window, on_escape=self.close_window)
        w = self.window
        cosmotech.titlebar(w, body, title="CURIOSITY INSPECTOR",
                           on_close=self.close_window,
                           on_minimize=w.iconify)
        cosmotech.size_grip(w, body, min_w=430, min_h=440)
        try:
            cx, cy = w.winfo_pointerx(), w.winfo_pointery()
            _mon, work = nw.monitor_work_area(cx, cy)
            ww, wh = 500, 660
            x, y = nw.clamp_inside(work, cx - ww // 2, cy - wh // 2,
                                   ww, wh)
            w.geometry(f"{ww}x{wh}{x:+d}{y:+d}")
        except Exception:
            w.geometry("500x660")
        w.minsize(430, 440)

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
                      wraplength=self._u(440 - indent))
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

    def _bar(self, parent, frac, lo_col=None, width=170):
        """One horizontal bar; frac 0..1 (or -1..1 centered)."""
        h = self._u(9)
        c = tk.Canvas(parent, width=self._u(width), height=h,
                      bg=T.C_CARD, highlightthickness=1,
                      highlightbackground=T.C_BORDER, bd=0)
        f = max(-1.0, min(1.0, float(frac)))
        w = c.winfo_reqwidth()
        if f >= 0:
            x0 = w // 2 if lo_col else 1
            x1 = x0 + int((w - 2) * (f if not lo_col else f / 2))
            c.create_rectangle(x0, 1, max(x0 + 1, x1), h - 1,
                               fill=T.C_CYAN, width=0)
        else:
            mid = w // 2
            x0 = mid + int((w - 2) * f / 2)
            c.create_rectangle(x0, 1, mid, h - 1,
                               fill=T.C_WARN, width=0)
        return c

    def _feedback_row(self, parent, cid):
        row = tk.Frame(parent, bg=T.C_BG)
        row.pack(side="right")
        self._btn(row, "More", lambda c=cid: self.bridge.curiosity_feedback(
            "more", c)).pack(side="left", padx=(0, self._u(4)))
        self._btn(row, "Less", lambda c=cid: self.bridge.curiosity_feedback(
            "less", c)).pack(side="left", padx=(0, self._u(4)))
        self._btn(row, "Ignore", lambda c=cid: self.bridge.curiosity_feedback(
            "ignore_region", c), fg=T.C_WARN).pack(side="left")

    # --------------------------------------------------------- refresh
    def refresh(self):
        if not self.is_open or self._body is None:
            return
        data = {}
        try:
            data = self.bridge.curiosity_inspector() or {}
        except Exception:
            log.exception("inspector snapshot failed")
        for ch in self._body.winfo_children():
            ch.destroy()
        now = float(data.get("now") or time.perf_counter())

        # ---- Right now ------------------------------------------------
        self._section("Right now")
        if not data.get("enabled"):
            self._line("Curiosity is off.", fg=T.C_MUTED)
        state = str(data.get("state") or "—")
        mode = str(data.get("mode") or "—")
        emotion = str(data.get("emotion") or "—")
        self._line(f"{state} · {mode} · feeling {emotion}")
        target = data.get("target") or {}
        if target:
            conf = float(target.get("confidence") or 0.0)
            score = float(target.get("score") or 0.0)
            self._line(
                f"Looking at {target.get('category', '?')} — "
                f"score {score:.2f}, confidence "
                f"{_confidence_label(conf)}", weight="semi")
            if target.get("preference", 1.) != 1.:
                self._muted(f"Companion preference   {target['signal']} × {target['preference']:.2f}")
            if str(target.get("category")) == "prediction":
                self._muted("It's a guess — it may be wrong.")
            comps = target.get("components") or {}
            weights = target.get("weights") or {}
            products = {k: float(comps.get(k, 0.0))
                        * float(weights.get(k, 0.0))
                        for k in _COMPONENTS}
            peak = max(products.values()) if products else 0.0
            for k in sorted(products, key=lambda x: -products[x]):
                row = tk.Frame(self._body, bg=T.C_BG)
                row.pack(fill="x", padx=self._u(14),
                         pady=(0, self._u(2)))
                tk.Label(row, text=_COMPONENT_LABELS[k], bg=T.C_BG,
                         fg=T.C_TEXT, font=self._f(7.5), width=11,
                         anchor="w").pack(side="left")
                self._bar(row, products[k] / peak if peak else 0.0
                          ).pack(side="left", padx=(0, self._u(6)))
                tk.Label(row, text=f"{products[k]:.3f}", bg=T.C_BG,
                         fg=T.C_MUTED, font=self._f(7)).pack(side="left")
            if not target.get("eligible", True):
                self._muted(
                    f"Held back: {target.get('reason') or 'not eligible'}")
            fr = tk.Frame(self._body, bg=T.C_BG)
            fr.pack(fill="x", padx=self._u(14), pady=(self._u(4), 0))
            self._feedback_row(fr, target.get("cid") or "")
        else:
            self._muted("Nothing has its attention right now.")
        gates = data.get("gates") or {}
        if gates:
            bits = [f"screen watch {'on' if gates.get('watch') else 'off'}"]
            if gates.get("excluded_apps"):
                bits.append(f"{gates['excluded_apps']} app(s) excluded")
            if gates.get("excluded_regions"):
                bits.append(
                    f"{gates['excluded_regions']} region(s) excluded")
            self._muted(" · ".join(bits))

        # ---- Recent discoveries ---------------------------------------
        self._section("Recent discoveries")
        impressions = list(data.get("impressions") or [])
        if not impressions:
            self._muted("Nothing investigated yet.")
        for imp in reversed(impressions[-12:]):
            row = tk.Frame(self._body, bg=T.C_BG)
            row.pack(fill="x", padx=self._u(14), pady=(0, self._u(3)))
            tk.Label(row, text=_imp_line(imp, now), bg=T.C_BG,
                     fg=T.C_TEXT, font=self._f(7.5), anchor="w",
                     justify="left", wraplength=self._u(300),
                     ).pack(side="left", fill="x", expand=True)
            self._feedback_row(row, imp.get("cid") or "")

        # ---- What it likes --------------------------------------------
        self._section("What it likes")
        rows = list(data.get("affinities") or [])
        if not rows:
            self._muted("No learned interests yet.")
        for aff in rows[:10]:
            row = tk.Frame(self._body, bg=T.C_BG)
            row.pack(fill="x", padx=self._u(14), pady=(0, self._u(3)))
            tk.Label(row, text=str(aff.get("label") or "?"), bg=T.C_BG,
                     fg=T.C_TEXT, font=self._f(7.5), width=16,
                     anchor="w").pack(side="left")
            self._bar(row, aff.get("value") or 0.0, lo_col=True,
                      width=110).pack(side="left", padx=(0, self._u(6)))
            tk.Label(row,
                     text=f"{int(aff.get('evidence') or 0)} seen",
                     bg=T.C_BG, fg=T.C_MUTED,
                     font=self._f(7)).pack(side="left")
            self._btn(row, "Forget",
                      lambda k=aff.get("key"): self.bridge
                      .curiosity_feedback("forget", k),
                      fg=T.C_WARN).pack(side="right")
        act = tk.Frame(self._body, bg=T.C_BG)
        act.pack(fill="x", padx=self._u(14), pady=(self._u(6), 0))
        self._btn(act, "Reset learned curiosity", self._reset_learning,
                  fg=T.C_WARN).pack(side="left")
        self._muted("Saved in curiosity.json" if data.get("persist")
                    else "Session only — turn on Remember to keep")

        # ---- Getting used to ------------------------------------------
        self._section("Getting used to")
        hab = list(data.get("habituated") or [])
        if not hab:
            self._muted("Nothing familiar enough to fade yet.")
        for h in hab[:8]:
            row = tk.Frame(self._body, bg=T.C_BG)
            row.pack(fill="x", padx=self._u(14), pady=(0, self._u(2)))
            tk.Label(row, text=str(h.get("cid") or "?"), bg=T.C_BG,
                     fg=T.C_MUTED, font=self._f(7.5), width=24,
                     anchor="w").pack(side="left")
            self._bar(row, 1.0 - float(h.get("factor") or 1.0),
                      width=90).pack(side="left",
                                     padx=(0, self._u(6)))
            tk.Label(row,
                     text=f"{float(h.get('factor') or 1.0):.0%} fresh",
                     bg=T.C_BG, fg=T.C_MUTED,
                     font=self._f(7)).pack(side="left")

        # ---- Next-glance guesses --------------------------------------
        pred = data.get("predictor") or {}
        self._section("Next-glance guesses")
        self._line(f"{int(pred.get('hits') or 0)} right · "
                   f"{int(pred.get('misses') or 0)} missed — "
                   f"guesses only, never a promise.")

        # ---- Perception ------------------------------------------------
        self._section("Perception")
        perc = data.get("perception") or {}
        smp = data.get("sampler") or {}
        ocr = data.get("ocr") or {}
        watch = bool(perc.get("watch"))
        self._line(f"Screen watch {'on' if watch else 'off'}")
        if watch:
            self._muted(
                f"{float(smp.get('fps') or 0):.1f} frames/s · "
                f"{float(smp.get('capture_ms_avg') or 0):.0f} ms "
                f"capture · {float(smp.get('duty') or 0) * 100:.1f}% "
                f"of one core · {smp.get('status') or '—'}")
        self._muted(
            f"OCR: {ocr.get('status') or 'off'} · "
            f"{int(ocr.get('reads_min') or 0)} reads/min"
            + (f" · {float(ocr.get('latency_ms') or 0):.0f} ms"
               if ocr.get('latency_ms') else ""))
        self._muted(
            f"{int(data.get('candidates') or 0)} live candidates · "
            f"{int(data.get('number_slots') or 0)} number slots")

        # ---- Stardust ---------------------------------------------------
        self._section("Stardust")
        sd = data.get("stardust") or {}
        if sd:
            self._line(
                f"{int(sd.get('live') or 0)}/{int(sd.get('cap') or 0)} "
                f"particles · {int(sd.get('residue') or 0)} residue · "
                f"{int(sd.get('constellations') or 0)} constellations · "
                f"render {float(sd.get('render_ms_avg') or 0):.1f} ms")
        else:
            self._muted("Stardust unavailable.")
        self._muted(data.get("status") or "")

    def _reset_learning(self):
        try:
            ok = messagebox.askyesno(
                "Reset learned curiosity",
                "Forget every learned interest and clear what it got "
                "used to? The journal keeps its entries.",
                parent=self.window)
        except tk.TclError:
            ok = False
        if ok:
            self.bridge.curiosity_feedback("reset")
            self.refresh()
