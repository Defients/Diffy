"""The Nest — Dïffy’s home, companion guide and controls.

A bespoke tray flyout: one undecorated Tk surface on the shared UIHost
root. Adjusting anything — sliders, toggles, presets — never dismisses
it. Click-away, Escape, and the close button do; a Pin turns click-away
off. Every mutation goes through SettingsBridge -> DiffyApp's public
setters, the exact same paths the tray used to dispatch, so config,
Studio, and the Nest can never disagree.

Dismissal policy (the "genuine external interaction" rule): the panel
closes when the user actually presses a mouse button on another
top-level window, or — after we once held the foreground — when focus
leaves us and stays away. It never closes merely because Windows
refused our initial foreground claim, and never while a Tk grab
(combobox popdown, color chooser, message box) is held by any of our
windows. Child widgets, scrollbars, dropdowns, and owned dialogs never
count as "outside".
"""

from __future__ import annotations

import logging
import sys
import time
import tkinter as tk
from tkinter import ttk, messagebox

import numpy as np

from .. import __version__
from ..identity import APP_NAME
from ..config import (PERSONALITIES, MOTION_STYLES, QUICK_MODES,
                      QUICK_MODE_NAMES)
from ..render.rasterizer import Rasterizer
from ..trails.schema import QUALITY_LEVELS
from ..platform_win import nest_window as nw
from . import nest_theme as T
from .cosmotech import (Switch, Seg, Tile, LiveScale, install, toggle,
                        hover as _hover, toplevel, frame_hwnd, bind_drag)
from .settings_bridge import (INTERACTION_LEVELS, FPS_TARGETS,
                              theme_swatch_hexes)
from . import portraits
from .nest_controls import Action

log = logging.getLogger("diffy.ui.nest")

# Logical dimensions. The rail stays in place as the page scrolls.
RAIL_W = 180
PAGE_W = 526
PANEL_W = RAIL_W + PAGE_W + 2
PANEL_H = 638
_JOURNAL_LABELS = {
    "initiative": "Spoke up",
    "rapid_switching": "Fast switching",
    "alternation": "Back and forth",
    "long_dwell": "A long stay",
    "return_visit": "Something returned",
    "familiar_absent": "A familiar absence",
    "idle_after_burst": "Still after the rush",
    "extended_idle": "A long quiet",
    "quirk": "A quirk",
    "gamecast": "In the arena",
    "curiosity_magnitude": "A number caught its eye",
    "curiosity_novelty": "Something new",
    "curiosity_progress": "A bar filled up",
    "curiosity_prediction": "A good guess",
    "curiosity_pattern": "A pattern",
}
HOME_VIEW = "home"
NAV_GROUPS = (
    ("creature", "Look & motion", T.GLYPHS["body"], "Body, trails and movement",
     (("body", "Body"), ("trails", "Trails"), ("stardust", "Stardust"),
      ("move", "Movement"), ("playground", "Playground"))),
    ("senses", "Senses", T.GLYPHS["eye"], "Perception and curiosity",
     (("perception", "Perception"), ("awareness", "Noticing"),
      ("curiosity", "Curiosity"))),
    ("mind", "Mind & voice", T.GLYPHS["mind"], "Personality and conversation",
     (("persona", "Personality"), ("voice", "Voice & presence"),
      ("intelligence", "Conversation & memory"))),
)
SUB_NAV = {sub: (subs[0][0], title, subs)
           for _gid, title, _g, _d, subs in NAV_GROUPS
           for sub, _label in subs}
RAIL = (
    (("home", "Home"), ("companions", "Companions"), ("den", "The Den")),
    tuple((subs[0][0], title) for _, title, _, _, subs in NAV_GROUPS),
    (("journal", "Journal"), ("trust", "Trust & privacy"), ("system", "System")),
)
VIEW_ALIASES = {"mind": "move", "companion": "body",
                "personality": "persona", "memory": "intelligence"}

PERS_DESC = {
    "chill":    "Low-key drifter. Rarely shows off.",
    "playful":  "Curious companion. Loves attention.",
    "hyper":    "High energy. Big moves, often.",
    "shy":      "Keeps distance. Skittish, gentle.",
}
MOTION_DESC = {
    "minimal":    "Barely a hint of intent.",
    "natural":    "Moves like you'd expect.",
    "expressive": "Readable windups and landings.",
    "theatrical": "Big, dramatic prepares.",
    "custom":     "Hand-tuned in Trail Studio.",
}
SIZE_PRESET_CHIPS = (("Tiny", 0.5), ("Small", 0.75), ("Normal", 1.0),
                     ("Large", 1.5), ("Giant", 2.0))
FX_LABELS = {0: "Flat", 1: "Glow", 2: "Full"}
QUALITY_DESC = {"eco": "Lightest cost", "balanced": "Everyday",
                "high": "Rich", "ultra": "Max fidelity",
                "auto": "Adapts to load"}
CURIOSITY_PRESET_DESC = {
    "companion": "Notices a healthy amount and mostly shares "
                 "your attention.",
    "explorer":  "Wanders off on its own ideas — a big appetite "
                 "for novelty.",
    "focused":   "Only the obvious; keeps pace with what you "
                 "are doing.",
    "observer":  "Looks, but never flies over to check.",
    "custom":    "Hand-tuned — any character change lands here.",
}
CURIOSITY_WEIGHT_LABELS = {
    "novelty": "Novelty", "magnitude": "Big numbers",
    "context": "Context", "predicted": "Next-glance guess",
    "cursor": "Cursor",
}
CURIOSITY_SENS_LABELS = {
    "numbers": "Numbers", "novelty": "Novelty",
    "prediction": "Prediction",
}
STARDUST_PLAYGROUND = (
    "wonder", "discovery", "investigation", "excitement",
    "anticipation", "satisfaction", "confusion", "rest",
    "residue", "constellation",
)


class ControlNest:
    """The Nest window — lifecycle, navigation, and all views."""

    FG_POLL_S = 0.10        # click-away detection cadence
    GRACE_S = 0.45          # open grace before click-away arms
    FG_LOST_S = 0.40        # sustained-blur dwell before dismissing
    FG_CLAIM_S = 2.0        # how long we retry the initial focus claim
    STATUS_S = 0.50         # state/bars refresh cadence
    PREVIEW_S = 0.14        # creature preview cadence
    SYNC_S = 0.25           # settings-version poll cadence

    def __init__(self, bridge, host):
        self.bridge = bridge
        self.host = host
        self.win = None
        self._is_open = False
        self._view = HOME_VIEW
        self._pinned = bool(bridge.get("nest.pinned", False))
        self._open_t = 0.0
        self._jobs = set()
        self._last_fg_t = 0.0
        self._last_status_t = 0.0
        self._last_pv_t = 0.0
        self._last_sync_t = 0.0
        self._seen_ver = -1
        self._anchor = (960, 540)
        self._exit_armed_until = 0.0
        self._scale = 1.0
        self._reduced_motion = None
        self._anim = None
        self._had_fg = False
        self._fg_lost_t = 0.0
        self._btn_prev = 0
        self._shell = None
        self._canvas = None
        self._scrollbar = None
        # dynamic widget refs (rebuilt per view)
        self._w = {}
        self._pv_rast = None
        self._pv_photo = None
        self._last_snap = None
        self._playground = None
        self._audition = None

    # ------------------------------------------------------------ units
    def _u(self, px: float) -> int:
        """Logical px -> physical px for the current monitor DPI."""
        return int(round(px * self._scale))

    def _f(self, pt: float, weight: str = "normal"):
        fam = T.FONT_SEMI if weight == "semi" else T.FONT_MAIN
        # negative size = pixels; scale pt->px by monitor dpi
        px = self._u(max(12, pt * 96.0 / 72.0))
        return (fam, -px)

    # -------------------------------------------------------- lifecycle
    @property
    def is_open(self) -> bool:
        return bool(self._is_open and self.win is not None)

    def hwnd(self) -> int:
        return frame_hwnd(self.win)

    def _tk_died(self):
        self.close_window(interact=False)

    def _later(self, delay, callback):
        """Track pending Tk commands so closing never leaves a stale timer."""
        def run():
            self._jobs.discard(job)
            if self.is_open:
                callback()
        job = self.win.after(delay, run)
        self._jobs.add(job)

    def open_window(self, anchor=None):
        """Open or raise The Nest near the tray interaction point."""
        if self.is_open:
            try:
                grab = self.win.grab_current()
            except KeyError:
                grab = True          # Tcl-side grab owner — treat as held
            except tk.TclError:
                self._tk_died()
                return
            try:
                self.win.deiconify()
                if not grab:
                    # lift/focus while a popdown or dialog holds the grab
                    # would bury it in z-order or fire FocusOut on it.
                    self.win.lift()
                    self.win.focus_force()
                    nw.set_foreground(self.hwnd())
                self._open_t = time.perf_counter()  # re-grace click-away
            except tk.TclError:
                self._tk_died()
            return

        try:
            root = self.host.acquire_root()
        except Exception:
            log.error("Nest: cannot acquire Tk root", exc_info=True)
            raise

        self._anchor = anchor or (960, 540)
        _, work = nw.monitor_work_area(*self._anchor)
        self._scale = min(nw.dpi_for_point(*self._anchor) / 96.0,
                          (work[2]-work[0]-16)/PANEL_W,
                          (work[3]-work[1]-16)/450)
        self.win, self._shell = toplevel(
            root, title=f"{APP_NAME} · The Nest", topmost=not self._pinned,
            on_close=lambda: self.close_window(interact=False),
            on_escape=self.close_window)
        w = self.win
        install(w)

        self._had_fg = False
        self._fg_lost_t = 0.0
        self._btn_prev = nw.mouse_buttons_down()
        self._reduced_motion = None      # re-read the pref each open
        try:
            self._position(w, work)
            self._build_window_chrome(self._shell)
            self._show(HOME_VIEW)
        except Exception:
            try:
                w.destroy()
            except Exception:
                pass
            self.win = None
            self._shell = None
            raise
        w.deiconify()
        self._is_open = True
        self._open_t = time.perf_counter()
        # Focus is deferred one beat so the window is actually mapped
        # before we ask for it (SetForegroundWindow fails on unmapped).
        try:
            self._later(60, self._claim_foreground)
        except tk.TclError:
            pass
        self._start_fade()
        log.info("Nest opened @%s scale=%.2f", self._anchor, self._scale)

    def _claim_foreground(self):
        if not self.is_open:
            return
        try:
            grab = self.win.grab_current()
        except KeyError:
            # Tcl-side grab owner (combobox popdown, modal dialog) —
            # focus_force would fire FocusOut on it and kill it.
            return
        except tk.TclError:
            return
        if grab:
            return
        try:
            self.win.lift()          # same reason — don't bury a popdown
            self.win.focus_force()
        except Exception:
            pass
        h = self.hwnd()
        if not h:
            return
        try:
            if nw.set_foreground(h):
                return
            # Windows routinely refuses SetForegroundWindow for a
            # background process. The tray click was delivered to *our*
            # hidden tray window, so chaining through it hands us the
            # right to take the foreground — the canonical tray-menu
            # recipe, same trick TrackPopupMenu relies on.
            app = getattr(self.bridge, "app", None)
            tray = getattr(app, "tray", None)
            th = int(getattr(tray, "hwnd", 0) or 0)
            if th:
                nw.set_foreground(th)
            nw.set_foreground(h)
        except Exception:
            pass

    def _start_fade(self):
        if self._reduce_motion():
            try:
                self.win.attributes("-alpha", 1.0)
            except Exception:
                pass
            return
        self._anim = {"t0": time.perf_counter(), "dur": 0.14}
        try:
            self.win.attributes("-alpha", 0.86)
        except Exception:
            self._anim = None

    def _reduce_motion(self) -> bool:
        if self._reduced_motion is not None:
            return self._reduced_motion
        pref = self.bridge.get("nest.reduce_motion", "auto")
        if pref == "on":
            self._reduced_motion = True
        elif pref == "off":
            self._reduced_motion = False
        else:
            self._reduced_motion = nw.reduced_motion()
        return self._reduced_motion

    def _position(self, w, work):
        margin = self._u(8)
        pw = self._u(PANEL_W)
        ph = min(self._u(PANEL_H), work[3]-work[1]-2*margin)
        self._short = ph < self._u(550)
        x, y = nw.place_for_cursor(self._anchor, pw, ph, margin=margin)
        # Signs after '+' are absolute virtual desktop coordinates in Tk.
        w.geometry(f"{pw}x{ph}+{x}+{y}")

    def close_window(self, interact: bool = True):
        if not self._is_open and self.win is None:
            return
        self._is_open = False
        self._stop_audition()
        self._playground = None
        self._w = {}
        self._chrome = {}
        self._nav = {}
        self._jumps = {}
        self._pv_photo = None
        self._shell = None
        self._fg_lost_t = 0.0
        self._btn_prev = 0
        self._anim = None
        self._canvas = self._scrollbar = None
        self._pages = self._tabs = None
        self._pv_rast = None
        self._exit_armed_until = 0.0
        if self.win is not None:
            for job in self._jobs:
                try:
                    self.win.after_cancel(job)
                except tk.TclError:
                    pass
            self._jobs.clear()
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None
        log.info("Nest closed")

    # ------------------------------------------------------------ tick
    def _ui_tick(self, now: float):
        if not self.is_open:
            return
        # fade-in
        if self._anim is not None:
            k = (now - self._anim["t0"]) / self._anim["dur"]
            if k >= 1.0:
                self._anim = None
                try:
                    self.win.attributes("-alpha", 1.0)
                except Exception:
                    pass
            else:
                try:
                    self.win.attributes("-alpha", 0.86 + 0.14 * k)
                except Exception:
                    self._anim = None
        self._poll_click_away(now)
        if not self.is_open:
            return
        if now - self._last_sync_t >= self.SYNC_S:
            self._last_sync_t = now
            self._sync_if_stale()
        if now - self._last_status_t >= self.STATUS_S:
            self._last_status_t = now
            self._tick_status()
        if self._view == HOME_VIEW and \
                now - self._last_pv_t >= self.PREVIEW_S:
            self._last_pv_t = now
            self._tick_preview()
        if self._view == "den" and self.is_open and "playdates" in self._w:
            self._w["playdates"].tick(now)
        if self._playground is not None and self.is_open:
            self._playground.tick(now)
        if self._audition is not None:
            self._audition.tick(now)
        if self._exit_armed_until and now > self._exit_armed_until:
            self._exit_armed_until = 0.0
            self._paint_exit_armed(False)

    def _poll_click_away(self, now: float):
        if now - self._last_fg_t < self.FG_POLL_S:
            return
        self._last_fg_t = now
        # Mouse-button edge detection runs even inside the grace period
        # so a held press can't fire later as a stale "new" edge.
        btn = nw.mouse_buttons_down()
        edge = btn & ~self._btn_prev
        self._btn_prev = btn
        if self._pinned or (now - self._open_t) < self.GRACE_S:
            return
        try:
            grab = self.win.grab_current()
        except KeyError:
            # The Tcl grab owner (a combobox popdown, for example) was
            # never registered on the Python side, so nametowidget can't
            # resolve it — a grab is still held, so do not click away.
            return
        except tk.TclError:
            self._tk_died()
            return
        if grab:
            return          # an owned dialog/popdown holds the grab
        # Primary rule: a real button press landing on another top-level
        # window — the honest click-away, immune to focus quirks.
        if edge and not self._press_inside():
            self.close_window()
            return
        # Secondary rule: sustained foreground loss (Alt-Tab, another
        # window raised programmatically). Only meaningful once we've
        # actually held the foreground — a refused claim never counts.
        fg = nw.foreground_root_hwnd()
        if fg == 0:
            return          # ambiguous — never dismiss on uncertainty
        if fg == self.hwnd():
            self._had_fg = True
            self._fg_lost_t = 0.0
            return          # we are the foreground root
        if fg in self._family_hwnds():
            # A companion surface (Mind Settings, Trail Studio, Chat…)
            # holds the foreground — the family stays together; this is
            # not an "away" even though our own root lost focus.
            self._fg_lost_t = 0.0
            return
        if self._had_fg:
            if not self._fg_lost_t:
                self._fg_lost_t = now   # a brief blur is not a dismissal
                return
            if now - self._fg_lost_t >= self.FG_LOST_S:
                self.close_window()
            return
        if (now - self._open_t) < self.FG_CLAIM_S:
            # Focus claim may still be in flight (Windows can refuse
            # SetForegroundWindow briefly) — retry, never slam shut.
            self._claim_foreground()

    def _family_hwnds(self) -> frozenset:
        """Top-level HWNDs of every UIHost companion surface plus every
        Tk window this interpreter owns (combobox popdowns, dialogs,
        choosers — Tcl-side widgets never appear in owned_hwnds).
        Clicks and focus inside the family never count as "away"."""
        out = set()
        host = getattr(self, "host", None)
        owned = getattr(host, "owned_hwnds", None)
        if owned is not None:
            try:
                out.update(int(h) for h in owned())
            except Exception:
                pass
        win = self.win
        if win is not None:
            try:
                # Tk 9 dropped `winfo toplevels` — walk the widget tree
                # and collect every window that maps to its own HWND.
                call = win.tk.call
                stack = ["."]
                while stack:
                    parent = stack.pop()
                    try:
                        kids = call("winfo", "children", parent)
                    except tk.TclError:
                        continue
                    if not isinstance(kids, tuple):
                        kids = win.tk.splitlist(kids) if kids else ()
                    for name in kids:
                        try:
                            if call("winfo", "class", name) in (
                                    "Toplevel", "ComboboxPopdown"):
                                cid = int(call("winfo", "id", name), 0)
                                out.add(int(nw.user32.GetAncestor(
                                    cid, nw.GA_ROOT) or cid))
                            stack.append(name)
                        except tk.TclError:
                            continue
            except Exception:
                pass
        return frozenset(out)

    def _press_inside(self) -> bool:
        """Is the cursor over our own top-level right now?

        WindowFromPoint answers "which window would actually take this
        click"; the GetWindowRect fallback only fires when the point
        query can't see anything (conservative — stays open)."""
        pt = nw.cursor_pos()
        if pt is None:
            return True
        me = self.hwnd()
        root = nw.window_from_point_root(pt)
        if me and root == me:
            return True
        if root in self._family_hwnds():
            return True         # a companion surface, not a foreign app
        if root:
            return False        # the press belongs to another window
        rect = nw.window_rect(me)
        return bool(rect) and nw.point_in_rect(pt, rect)

    # -------------------------------------------------- dynamic refresh
    def _snap(self) -> dict:
        try:
            return self.bridge.snapshot()
        except Exception as e:
            log.warning("nest snapshot failed: %s", e)
            return self._last_snap or {}

    def _sync_if_stale(self):
        ver = self.bridge.version()
        if ver == self._seen_ver:
            return
        self._seen_ver = ver
        self._reduced_motion = None
        snap = self._snap()
        self._last_snap = snap
        self._sync_home(snap)
        sync = getattr(self, f"_sync_{self._view}", None)
        if sync is not None and self._view != HOME_VIEW:
            sync(snap)

    def _refresh_all(self):
        self._seen_ver = -1
        self._sync_if_stale()

    # -------------------------------------------------- window chrome
    def _action(self, parent, text, command, **kwargs):
        return Action(parent, text, command, scale=self._scale, **kwargs)

    def _build_window_chrome(self, parent):
        u = self._u
        self._chrome = {}
        rail = tk.Frame(parent, bg=T.C_PANEL, width=u(RAIL_W))
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)
        brand = tk.Frame(rail, bg=T.C_PANEL)
        brand.pack(fill="x", padx=u(18), pady=u(10 if self._short else 18))
        mark = tk.Label(brand, text="✦", font=self._f(18), bg=T.C_PANEL,
                        fg=T.C_ACCENT_HI, bd=0, padx=0)
        mark.pack(side="left")
        logo = tk.Label(brand, text=APP_NAME, bg=T.C_PANEL, fg=T.C_TEXT,
                        font=self._f(16, "semi"))
        logo.pack(side="left", padx=u(6))
        self._nav = {}
        for i, section in enumerate(RAIL):
            if i:
                tk.Frame(rail, bg=T.C_BORDER, height=1).pack(
                    fill="x", padx=u(22), pady=u(6 if self._short else 14))
            for key, name in section:
                b = self._action(rail, name, lambda v=key: self._show(v),
                                 icon=key, kind="nav", align="left", size=14,
                                 height=32 if self._short else 40)
                b.pack(fill="x", padx=u(10), pady=u(1))
                self._nav[key] = b
        version = tk.Label(rail, text=f"v{__version__}", bg=T.C_PANEL,
                           fg=T.C_MUTED, font=self._f(8.5))
        version.pack(side="bottom", anchor="w", padx=u(20), pady=u(12))
        self._chrome["version"] = version

        page = tk.Frame(parent, bg=T.C_BG)
        page.pack(side="left", fill="both", expand=True)
        hdr = tk.Frame(page, bg=T.C_BG)
        hdr.pack(fill="x", padx=(u(20), u(12)), pady=(u(15), u(13)))
        title = tk.Label(hdr, text="The Nest", bg=T.C_BG, fg=T.C_TEXT,
                         font=self._f(15.5, "semi"), anchor="w")
        title.pack(side="left", expand=True, fill="x")
        self._chrome["title"] = title
        bind_drag(self.win, (hdr, title, brand, logo, mark))
        close = self._action(hdr, "", self.close_window, width=35, height=32,
                             icon="close", kind="quiet")
        close.pack(side="right")
        self._chrome["btn_close"] = close
        pin = self._action(hdr, "Pin", self._on_pin, width=82, height=32,
                           icon="pin", kind="quiet")
        pin.pack(side="right", padx=u(3))
        self._chrome["btn_pin"] = pin
        self._paint_pin()
        self._pages = tk.Frame(page, bg=T.C_BG)
        self._build_footer(page)
        self._pages.pack(fill="both", expand=True)
        # Bind at the toplevel so newly added rows scroll too. Native
        # selectors and popdowns must keep their own wheel/arrow handling.
        self.win.bind("<MouseWheel>", self._passthrough_wheel)
        self.win.bind("<FocusIn>", self._reveal_focus, add="+")
        for seq, n in (("<Prior>", -1), ("<Next>", 1)):
            self.win.bind(seq, lambda e, step=n: self._canvas.yview_scroll(step, "pages"))
        self.win.bind("<Alt-Left>", lambda e: self._show(HOME_VIEW))

    def _reveal_focus(self, event):
        canvas = self._canvas
        w = event.widget
        if canvas is None or not str(w).startswith(str(canvas) + "."):
            return
        top = w.winfo_rooty() - canvas.winfo_rooty()
        bottom = top + w.winfo_height() - canvas.winfo_height()
        if top < 0 or bottom > 0:
            bounds = canvas.bbox("all")
            if bounds and bounds[3]:
                y = canvas.canvasy(0) + (top - 6 if top < 0 else bottom + 6)
                canvas.yview_moveto(y / bounds[3])

    def _on_pin(self):
        self._pinned = not self._pinned
        self.bridge.set_pinned(self._pinned)
        # A pinned panel becomes an ordinary companion window — keeping
        # -topmost while the user works elsewhere would be intrusive.
        try:
            self.win.attributes("-topmost", not self._pinned)
        except Exception:
            pass
        self._paint_pin()

    def _paint_pin(self):
        self._chrome["btn_pin"].display(
            text="Pinned" if self._pinned else "Pin", active=self._pinned,
            icon="unpin" if self._pinned else "pin")

    def show_companions(self):
        if self.is_open:
            self._show("companions")

    def _show(self, view: str):
        """Replace just the page. Navigation, footer and placement persist."""
        self._stop_audition()
        self._playground = None
        view = VIEW_ALIASES.get(view, view)
        landing = SUB_NAV[view][0] if view in SUB_NAV else view
        if landing not in self._nav:
            view = landing = HOME_VIEW
        self._view = view
        for child in self._pages.winfo_children():
            child.destroy()
        self._w = dict(self._chrome)
        self._jumps = {}
        self._pv_photo = None
        self._exit_armed_until = 0
        self._paint_exit_armed(False)
        for key, btn in self._nav.items():
            btn.display(active=key == landing)
        self._w["title"].configure(text="The Nest")
        self._tabs = tk.Frame(self._pages, bg=T.C_BG)
        self._tabs.pack(fill="x")
        body = self._scrollable(self._pages)
        if view == HOME_VIEW:
            self._build_home(body)
        else:
            getattr(self, f"_view_{view}")(body)
        tk.Frame(body, bg=T.C_BG, height=self._u(14)).pack(fill="x")
        self._refresh_all()
        self.win.update_idletasks()

    def _scrollable(self, w) -> tk.Frame:
        """Canvas+inner frame with mouse-wheel support; returns content.

        The scrollbar *overlays* the canvas' right edge (place, not
        pack) so showing/hiding it never reflows content width — no
        rewrap jitter, no oscillation, no clipped-and-shifting rows.
        """
        wrap = tk.Frame(w, bg=T.C_BG)
        wrap.pack(fill="both", expand=True, padx=self._u(6))
        canv = tk.Canvas(wrap, bg=T.C_BG, highlightthickness=0, bd=0)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=canv.yview,
                            style="Nest.Vertical.TScrollbar")
        canv.configure(yscrollcommand=vsb.set)
        canv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(canv, bg=T.C_BG)
        win_id = canv.create_window((0, 0), window=inner, anchor="nw")

        def _cfg(_e=None):
            canv.configure(scrollregion=canv.bbox("all"))
            canv.itemconfigure(win_id, width=canv.winfo_width())
        canv.bind("<Configure>", _cfg)
        self._canvas = canv
        self._scrollbar = vsb

        # show scrollbar only when content overflows
        def _upd_vsb(_e=None):
            bbox = canv.bbox("all")
            need = bbox and (bbox[3] - bbox[1]) > canv.winfo_height() + 2
            if need and not vsb.winfo_ismapped():
                vsb.place(relx=1.0, rely=0.0, relheight=1.0, anchor="ne")
                vsb.lift()
            elif not need and vsb.winfo_ismapped():
                vsb.place_forget()

        def _on_inner_cfg(e):
            _cfg()
            _upd_vsb()
        inner.bind("<Configure>", _on_inner_cfg)
        canv.bind("<Map>", _upd_vsb)
        canv.bind("<Configure>", _upd_vsb, add="+")
        return inner

    def _section(self, parent, text):
        fr = tk.Frame(parent, bg=T.C_BG)
        fr.pack(fill="x", padx=self._u(14), pady=(self._u(12), self._u(6)))
        tk.Label(fr, text=text, bg=T.C_BG, fg=T.C_TEXT, anchor="w",
                 wraplength=self._u(PAGE_W - 54), justify="left",
                 font=self._f(10.5, "semi")).pack(side="left")
        return fr

    def _muted(self, parent, text, pady=(0, 0)):
        lb = tk.Label(parent, text=text, bg=T.C_BG, fg=T.C_MUTED,
                      font=self._f(9.5), anchor="w", justify="left",
                      wraplength=self._u(PAGE_W - 52))
        lb.pack(fill="x", padx=self._u(14), pady=pady)
        return lb

    # ------------------------------------------------------------ HOME
    def _build_home(self, body):
        u = self._u
        hero = tk.Canvas(body, bg=T.C_BG, bd=0, highlightthickness=0,
                         width=u(PAGE_W-42), height=u(184))
        hero.pack(pady=(u(2), 0))
        self._w["pv_canvas"] = hero
        self._w["scene"] = hero.create_image(0, 0, anchor="nw")
        self._w["live"] = hero.create_image(0, 0, anchor="center")
        for key, y, size, color in (("state", 26, 9.5, T.C_OK),
                                    ("name", 64, 23, T.C_TEXT),
                                    ("substate", 97, 10, "#D4D4F1")):
            self._w[key] = hero.create_text(
                u(22), u(y), text="", anchor="w", fill=color,
                font=self._f(size, "semi" if key != "substate" else "normal"))
        meet = self._action(hero, "Meet the three", self.show_companions,
                            width=164, height=35, kind="primary",
                            icon="companions", bg="#191A38")
        hero.create_window(u(22), u(145), window=meet, anchor="w")
        self._w["meet"] = meet

        # No names, stories or favorite games on Home. Open the private Den
        # for the actual question and the owner's choices.
        self._w["request"] = self._action(
            body, "", lambda: self.show_den_story("Playdates"), height=36,
            icon="companions", size=13, kind="primary")

        vitals = self._w["vitals"] = tk.Frame(body, bg=T.C_BG)
        vitals.pack(fill="x", padx=u(14), pady=(u(12), u(6)))
        vitals.columnconfigure((0, 1, 2), weight=1, uniform="vitals")
        self._w["bars"] = {}
        for i, (key, color) in enumerate((("energy", "#F9BC91"),
                                          ("comfort", T.C_OK),
                                          ("engagement", T.C_ACCENT_HI))):
            cell = tk.Frame(vitals, bg=T.C_BG)
            cell.grid(row=0, column=i, sticky="ew",
                      padx=(u(9) if i else 0, u(9) if i < 2 else 0))
            line = tk.Frame(cell, bg=T.C_BG)
            line.pack(fill="x", pady=(0, u(4)))
            tk.Label(line, text=key.title(), font=self._f(9.5),
                     bg=T.C_BG, fg=T.C_MUTED).pack(side="left")
            pct = tk.Label(line, font=self._f(9, "semi"), bg=T.C_BG, fg=color)
            pct.pack(side="right")
            track = tk.Frame(cell, bg=T.C_CARD_HI, height=u(4))
            track.pack(fill="x")
            fill = tk.Frame(track, bg=color)
            fill.place(relheight=1., relwidth=0.)
            self._w["bars"][key] = (fill, pct)

        self._section(body, "Mode")
        grid = self._action_grid(body)
        self._w["modes"] = {}
        for i, name in enumerate(QUICK_MODE_NAMES):
            mode = self._action(grid, QUICK_MODES[name]["label"],
                                lambda n=name: self._pick_mode(n), icon=name,
                                height=44, size=14)
            mode.grid(row=0, column=i, sticky="ew", padx=(u(7) if i else 0, 0))
            self._w["modes"][name] = mode
        self._w["mode_desc"] = self._muted(body, "", pady=(u(5), 0))

        section = self._section(body, "Quick actions")
        self._w["btn_revert"] = self._action(
            section, "Undo shuffle", self._do_revert, width=126, height=26,
            kind="quiet", icon="undo")
        grid = self._action_grid(body)
        self._w["qa"] = {}
        for i, (key, text, cmd) in enumerate((
                ("pause", "Pause", lambda: self.bridge.toggle_pause()),
                ("hide", "Hide", lambda: self.bridge.toggle_hidden()),
                ("trails", "Trails", lambda: self.bridge.toggle_trails()),
                ("surprise", "Shuffle", self._do_surprise))):
            b = self._action(grid, text, cmd, icon=key, height=38)
            b.grid(row=0, column=i, sticky="ew", padx=(u(7) if i else 0, 0))
            self._w["qa"][key] = b
        self._w["companion"] = self._muted(body, "", pady=(u(13), 0))
        self._w["journal_preview"] = self._link_row(
            body, "", lambda: self._show("journal"))

    def _action_grid(self, parent):
        grid = tk.Frame(parent, bg=T.C_BG)
        grid.pack(fill="x", padx=self._u(14))
        grid.columnconfigure((0, 1, 2, 3), weight=1, uniform="controls")
        return grid

    def _pick_mode(self, name):
        self.bridge.set_quick_mode(name)
        self._refresh_all()

    def _passthrough_wheel(self, e):
        if isinstance(e.widget, (ttk.Combobox, tk.Text, tk.Listbox)):
            return
        if self._canvas is not None and e.delta:
            steps = max(1, round(abs(e.delta)/120))
            self._canvas.yview_scroll(-steps if e.delta > 0 else steps, "units")
        return "break"

    def _do_surprise(self):
        try:
            self.bridge.surprise()
        except Exception as e:
            log.warning("surprise failed: %s", e)
        self._refresh_all()

    def _do_revert(self):
        self.bridge.revert_surprise()
        self._refresh_all()

    def _build_footer(self, w):
        u = self._u
        ftr = tk.Frame(w, bg=T.C_BG)
        ftr.pack(fill="x", side="bottom", padx=u(18), pady=u(12))
        tk.Frame(w, bg=T.C_BORDER, height=1).pack(fill="x", side="bottom")
        for key, name, command, width, kind in (
                ("chat", "Chat", self._open_conversation, 96, "primary"),
                ("studio", "Trail Studio", lambda: self.bridge.open_trail_studio(), 130, "quiet"),
                ("config", "Config", lambda: self.bridge.open_config_folder(), 96, "quiet"),
                ("exit", "Exit Dïffy", self._on_exit, 132, "exit")):
            b = self._action(ftr, name, command, width=width, kind=kind, icon=key)
            b.pack(side="right" if key == "exit" else "left", padx=u(2))
            self._chrome["btn_"+key] = b

    def _open_conversation(self):
        self.close_window(interact=False)
        self.bridge.open_conversation()

    def _on_exit(self):
        """Two-step exit — an accidental tap must never kill the pet."""
        now = time.perf_counter()
        if now < self._exit_armed_until:
            self._exit_armed_until = 0.0
            self.bridge.request_exit()
            return
        self._exit_armed_until = now + 3.0
        self._paint_exit_armed(True)

    def _paint_exit_armed(self, armed):
        b = self._w.get("btn_exit")
        if b is not None:
            b.display(text="Confirm exit" if armed else "Exit Dïffy", active=armed)

    def _sync_home(self, s):
        w = self._w
        fps = s.get("fps_measured")
        w["version"].configure(text=f"v{__version__}" + (f"   ·   {fps:.0f} fps" if fps else ""))
        plans = self.bridge.playdate_plans() if hasattr(self.bridge, "playdate_plans") else ()
        if "den" in self._nav:
            due = plans and plans[0].status == "Time to play"
            self._nav["den"].display(text="The Den   ·   Now" if due else "The Den")
        if "pv_canvas" not in w:
            return
        prompt = w["request"]
        wish = self.bridge.playdate_wish() if hasattr(self.bridge, "playdate_wish") else None
        if plans or wish:
            if plans and (not wish or plans[0].status != "Planned"):
                label = {"Time to play": "It’s time for our playdate!",
                         "Starting soon": "Our playdate starts soon",
                         "Passed": "We missed a playdate   ·   Pick another time?",
                         "Planned": "We have a playdate planned"}[plans[0].status]
                prompt.display(text=label + "   ·   Open the Den")
            else:
                line = "Zi and I miss a friend" if wish.zi else "I miss a friend"
                prompt.display(text=line + "   ·   Could we plan a playdate?")
            if not prompt.winfo_manager():
                prompt.pack(before=w["vitals"], fill="x", padx=self._u(14), pady=(self._u(6), 0))
        elif prompt.winfo_manager():
            prompt.pack_forget()
        hero = w["pv_canvas"]
        creature = s.get("creature") or {}
        key = creature.get("species")
        preview = self.bridge.get("den.form") if self.bridge.get("den.enabled", False) else None
        affinity = key or preview
        look = portraits.appearance(s.get("theme"), s.get("n_outer")) if key else None
        if ("sky" not in w or affinity != w.get("affinity") or key != w.get("species")
                or look != w.get("look")):
            w["look"] = look
            w["affinity"] = affinity
            w["species"] = key
            args = (affinity, self._u(PAGE_W-42), self._u(184), T.C_BG)
            w["sky"] = portraits.photo(hero, portraits.scene(*args, wide=True, look=look))
            hero.itemconfigure(w["scene"], image=w["sky"])
            w.pop("backdrop", None)
            hero.itemconfigure(w["live"], image="")
            w["meet"].display(text="My companion" if key else "Meet the three")
        state = ("Paused" if s.get("paused") else "Hidden" if s.get("hidden")
                 else s.get("state_label") or "Here with you")
        name = creature.get("name") or APP_NAME
        persona = str(s.get("personality", "playful")).capitalize()
        detail = (creature.get("form_name") or key.title()) if key else (f"{preview.title()} preview" if preview
                                          else str(s.get("theme", "cosmos")).capitalize())
        for field, text, width in (("state", "●  " + state, 256),
                                   ("name", name, 252),
                                   ("substate", f"{persona}    ·    {detail}", 260)):
            hero.itemconfigure(w[field], text=text)
            if hero.bbox(w[field])[2] > self._u(width+22):
                # Keep the text off the creature even with a long custom name.
                import tkinter.font as tkfont
                f = tkfont.Font(root=hero, font=hero.itemcget(w[field], "font"))
                while text and f.measure(text+"…") > self._u(width):
                    text = text[:-1]
                hero.itemconfigure(w[field], text=text+"…")
        ctx = s.get("ctx") or {}
        for k, (fill, pct) in w["bars"].items():
            value = max(0., min(1., float(ctx.get(k, 0.))))
            if value:
                fill.place(relheight=1., relwidth=value)
            else:
                fill.place_forget()
            pct.configure(text=f"{value:.0%}" if k in ctx else "—")
        qa = w["qa"]
        paused, hidden = s.get("paused"), s.get("hidden")
        qa["pause"].display(text="Resume" if paused else "Pause",
                            icon="resume" if paused else "pause", active=bool(paused))
        qa["hide"].display(text="Show" if hidden else "Hide",
                           icon="show" if hidden else "hide", active=bool(hidden))
        trails = bool(s.get("trails_enabled"))
        qa["trails"].display(text="Trails on" if trails else "Trails off", active=trails)
        if getattr(self.bridge, "can_revert_surprise", False):
            w["btn_revert"].pack(side="right")
        else:
            w["btn_revert"].pack_forget()
        mode = s.get("quick_mode", "roam")
        for name, t in w["modes"].items():
            t.display(active=name == mode)
        w["mode_desc"].configure(text=QUICK_MODES.get(mode, QUICK_MODES["roam"])["desc"])
        status = (s.get("companion_status") or "").replace(". · ", "  ·  ")
        w["companion"].configure(text=status)
        preview = s.get("journal_preview")
        if preview and s.get("journal_count"):
            w["journal_preview"].configure(text=preview + "  ›")
            w["journal_preview"].pack(fill="x", padx=self._u(14))
        else:
            w["journal_preview"].pack_forget()

    def _tick_status(self):
        s = self._snap()
        self._last_snap = s
        self._sync_home(s)
        if self._view == "companions" and self._w.get("identity"):
            self._sync_companion_story(s)
        if self._view == "den":
            den = self.bridge.den_state()
            if den != self._w.get("den_last"):
                self._sync_den(s, den)
        line = self._w.get("duet_line")
        if line is not None:
            # Gesture phases change without a settings-version bump.
            line.configure(text=s.get("duet_status") or "")
        if self._view == "journal":
            line = self._w.get("initiative_line")
            if line is not None:
                line.configure(text=s.get("initiative_status") or "")
            prev = self._w.get("journal_count")
            if prev is not None and s.get("journal_count") != prev:
                self._show("journal")
        if self._view in ("journal", "intelligence"):
            line = self._w.get("learning_line")
            if line is not None:
                line.configure(text=self._learning_status(s))

    def _learning_status(self, s):
        """One-line learning state for the journal/intelligence pages."""
        if not s.get("learning_enabled"):
            return ("Learning is off — the Glasshouse still opens for "
                    "inspection.")
        n = int(s.get("learning_records") or 0)
        q = " · a question is waiting" if s.get("learning_question") else ""
        return f"Learning on · {n} records kept{q}"

    def _tick_preview(self):
        """Composite only the live creature's square onto the cached sky."""
        w = self._w
        hero = w.get("pv_canvas")
        read = getattr(self.bridge, "live_portrait", None)
        if hero is None or read is None or self._reduce_motion():
            return
        try:
            portrait = read()
            if portrait is None:
                return
            snapshot, theme, opacity = portrait
            snap = dict(snapshot)
            pv = self._u(66)*2
            if "backdrop" not in w:
                width, height = self._u(PAGE_W-42), self._u(184)
                x, y = int(width*.742), int(height*.438)
                sky = portraits.scene(w["affinity"], width, height, T.C_BG,
                                      wide=True, body=False)
                w["backdrop"] = sky[y-pv//2:y+pv//2, x-pv//2:x+pv//2].astype(np.float32)
                # Ease out the long tail of the rasterizer's glow before
                # the edge of the live patch. Keep the orbit in front.
                uv = (np.arange(pv, dtype=np.float32)-pv/2)/height
                u, v = uv, uv[:, None]
                w["fade"] = np.clip((.34-np.hypot(u,v))*12, 0, 1)[..., None]
                ring = np.hypot(u-.29*v, (v+.29*u)*3.85)
                thread = np.clip(1.05-abs(ring-.38)*height*.52, 0, 1)
                w["orbit"] = (thread*.6*(v+.29*u>0))[..., None]
                # The backing plate also replaces the static portrait
                # outside the square, so no part of a second orb remains.
                w["sky"] = portraits.photo(hero, sky)
                hero.itemconfigure(w["scene"], image=w["sky"])
                hero.coords(w["live"], x, y)
                self._pv_rast = Rasterizer(pv, res_scale=2, effects=2, trail=False)
            br = max(float(snap.get("body_radius", 20.0)), 8.)
            k = pv*.094/br
            c = np.asarray(snap["center"], dtype=np.float32)
            snap["pos"] = (np.asarray(snap["pos"]) - c)*k + pv/2
            snap["vel"] = np.asarray(snap["vel"])*k
            snap["center"] = np.array([pv/2, pv/2], dtype=np.float32)
            snap["radius"] = np.asarray(snap["radius"])*k
            self._pv_rast.set_theme(theme)
            self._pv_rast.opacity = opacity
            frame = np.zeros((pv, pv, 4), dtype=np.uint8)
            self._pv_rast.render(frame, snap, (0., 0.), dt=self.PREVIEW_S, debug=False)
            delta = frame[..., 2::-1] - w["backdrop"] * (frame[..., 3:4]/np.float32(255))
            rgb = w["backdrop"] + w["fade"] * delta
            rgb += (255-rgb)*w["orbit"]
            self._pv_photo = portraits.photo(hero, np.clip(rgb, 0, 255).astype(np.uint8))
            hero.itemconfigure(w["live"], image=self._pv_photo)
        except Exception:
            log.debug("Live Nest portrait unavailable", exc_info=True)

    # ------------------------------------------------------------ pages
    def _view_header(self, parent, title, sub=""):
        self._w["title"].configure(text=title)
        if sub:
            self._muted(parent, sub, pady=(0, self._u(10)))

    def _toggle_row(self, parent, title, desc, key, cmd):
        row = tk.Frame(parent, bg=T.C_CARD, bd=0)
        row.pack(fill="x", padx=self._u(14), pady=(0, self._u(4)))
        txts = tk.Frame(row, bg=T.C_CARD)
        txts.pack(side="left", fill="x", expand=True,
                  padx=self._u(10), pady=self._u(6))
        tl = tk.Label(txts, text=title, bg=T.C_CARD, fg=T.C_TEXT,
                      font=self._f(10, "semi"), anchor="w",
                      wraplength=self._u(PAGE_W-145), justify="left")
        tl.pack(fill="x")
        dl = None
        if desc:
            dl = tk.Label(txts, text=desc, bg=T.C_CARD, fg=T.C_MUTED,
                          font=self._f(9.5), anchor="w",
                          wraplength=self._u(PAGE_W-145),
                          justify="left")
            dl.pack(fill="x")
        sw = Switch(row, on=False, command=lambda _o, c=cmd: c(),
                    scale=self._scale, bg=T.C_CARD)
        sw.pack(side="right", padx=self._u(10))
        self._w[f"tog_{key}"] = sw
        self._w[f"labels_{key}"] = (tl, dl)
        for wgt in (row, txts, tl, dl):
            if wgt is None:
                continue
            wgt.configure(cursor="hand2")
            wgt.bind("<Button-1>", sw._click)
        return sw

    def _slider_row(self, parent, title, lo, hi, on_preview, on_commit,
                    fmt="{:.0%}", key=None, left=None, right=None):
        """One labelled LiveScale + live value readout — preview while
        dragging, commit (persist) on release. key stores the scale in _w for sync."""
        row = tk.Frame(parent, bg=T.C_BG)
        row.pack(fill="x", padx=self._u(14), pady=(0, self._u(4)))
        hdr = tk.Frame(row, bg=T.C_BG)
        hdr.pack(fill="x")
        if left:
            tk.Label(hdr, text=left, bg=T.C_BG, fg=T.C_MUTED,
                     font=self._f(7), anchor="w").pack(side="left")
            tk.Label(hdr, text=right or "", bg=T.C_BG, fg=T.C_MUTED,
                     font=self._f(7), anchor="e").pack(side="right")
        else:
            tk.Label(hdr, text=title, bg=T.C_BG, fg=T.C_TEXT,
                     font=self._f(8), anchor="w").pack(side="left")
        body = tk.Frame(row, bg=T.C_BG)
        body.pack(fill="x")
        sl = LiveScale(body, lo, hi, lo, on_preview=on_preview,
                       on_commit=on_commit, length=self._u(220), scale=self._scale)
        sl.pack(side="left", fill="x", expand=True)
        vl = tk.Label(body, text="", bg=T.C_BG, fg=T.C_CYAN,
                      font=self._f(8, "semi"), width=6, anchor="w")
        vl.pack(side="left", padx=(self._u(8), 0))
        sl.bind_readout(vl, fmt)
        if key:
            self._w[f"scale_{key}"] = sl
        return sl, vl

    def _sub_nav(self, parent, active):
        """Sibling sub-pages of the current hub — always one click away."""
        _landing, _title, subs = SUB_NAV[active]
        seg = Seg(self._tabs, [(s, label) for s, label in subs], active,
                  self._show, scale=self._scale, font=self._f(9.5))
        seg.pack(fill="x", padx=self._u(21), pady=(0, self._u(14)))
        return seg

    def _link_row(self, parent, text, cmd):
        b = tk.Label(parent, text=f"{text}  {T.GLYPHS['fwd']}",
                     bg=T.C_BG, fg=T.C_CYAN, font=self._f(8.5, "semi"),
                     anchor="w", cursor="hand2", takefocus=1,
                     wraplength=self._u(PAGE_W-60), justify="left",
                     padx=self._u(4), pady=self._u(4),
                     highlightthickness=1, highlightbackground=T.C_BG,
                     highlightcolor=T.C_ACCENT)
        b.pack(fill="x", padx=self._u(14), pady=(self._u(6), 0))
        b.bind("<Button-1>", lambda _e: cmd())
        b.bind("<Return>", lambda _e: cmd())
        _hover(b, T.C_BG, T.C_CARD_HI)
        return b

    # ------------------------------------------- creature · movement
    def _view_move(self, parent):
        self._sub_nav(parent, "move")
        self._view_header(parent, "Movement & play")
        self._section(parent, "Motion style")
        self._w["motion"] = {}
        mgrid = tk.Frame(parent, bg=T.C_BG)
        mgrid.pack(fill="x", padx=self._u(14))
        mgrid.columnconfigure((0, 1), weight=1, uniform="motion")
        for i, name in enumerate(MOTION_STYLES):
            t = Tile(mgrid, "", name.capitalize(), MOTION_DESC.get(name, ""),
                     lambda n=name: self.bridge.set_motion_style(n),
                     scale=self._scale,
                     font_title=self._f(8, "semi"),
                     font_desc=self._f(6.5))
            t.grid(row=i // 2, column=i % 2, sticky="nsew",
                   padx=(0 if i % 2 == 0 else self._u(6), self._u(6)),
                   pady=(0, self._u(6)))
            self._w["motion"][name] = t
        self._section(parent, "A turn for each of you")
        self._link_row(parent, "Watch and try the cursor language", lambda: self._show("playground"))
        self._muted(parent, "Set interaction intensity to Playful or Interactive in Senses.")
        for title, detail in (
                ("Trade a line", "Draw a smooth loop around Dïffy, then pause. "
                 "Leave a little room for them to echo it. Pull away instead to invite a new line."),
                ("Answer an invitation", "When Dïffy traces a line and waits, "
                 "draw it back. A familiar line may change a little each time."),
                ("Ask for space", "Push outward twice slowly, returning between pushes. "
                 "Dïffy keeps a distance for 30 seconds. Beckon to invite them back."),
                ("Find a perch", "Pick Dïffy up and gently set them above a window’s title bar. "
                 "Release quickly to throw instead."),
                ("Revisit a memory", "Circle a glowing mark and pause to light it up again. "
                 "Dïffy may point one out or offer a turn.")):
            self._section(parent, title)
            self._muted(parent, detail)
        self._w["duet_line"] = self._muted(parent, "", pady=(self._u(4), 0))
        self._link_row(parent, "Advanced motion tuning in Trail Studio",
                       lambda: self.bridge.open_trail_studio())

    def _sync_move(self, s):
        line = self._w.get("duet_line")
        if line is not None:
            line.configure(text=s.get("duet_status") or "")
        for n, t in self._w.get("motion", {}).items():
            t.set(n == s.get("motion_style"))

    # ------------------------------------------- companion and Den
    def _name_editor(self, parent, name):
        from ..creature.identity import MAX_NAME
        u = self._u
        row = tk.Frame(parent, bg=T.C_BG)
        row.pack(fill="x", padx=u(14), pady=(u(4), u(8)))
        tk.Label(row, text="Name", font=self._f(10, "semi"), bg=T.C_BG,
                 fg=T.C_TEXT).pack(side="left")
        entry = tk.Entry(row, font=self._f(11), width=1, bg=T.C_CARD,
                         fg=T.C_TEXT, insertbackground=T.C_TEXT,
                         highlightbackground=T.C_BORDER, highlightcolor=T.C_ACCENT,
                         highlightthickness=1, relief="flat")
        entry.insert(0, name)
        entry.pack(side="left", fill="x", expand=True, padx=u(10), ipady=u(5))
        note = tk.Label(parent, bg=T.C_BG, fg=T.C_MUTED, font=self._f(9),
                        anchor="w", justify="left", wraplength=u(PAGE_W-54))

        def save(_event=None):
            value = " ".join(entry.get().split())
            if not value or len(value) > MAX_NAME:
                message = f"Choose a name between 1 and {MAX_NAME} characters."
            elif not self.bridge.rename_companion(value):
                message = "Couldn’t save that name. Check the name and storage, then retry."
            else:
                entry.delete(0, "end")
                entry.insert(0, value)
                self._refresh_all()
                message = "Saved. Your companion’s history stays with them."
            note.configure(text=message)
            note.pack(after=row, fill="x", padx=u(14), pady=(0, u(6)))
            return "break"

        entry.bind("<Return>", save)
        entry.bind("<KeyPress>", lambda _: note.pack_forget(), add="+")
        button = self._action(row, "Save name", save, width=112)
        button.pack(side="right")
        self._w.update(name_input=entry, save_name=button, name_note=note)

    def _stop_audition(self):
        if self._audition is not None:
            self._audition.stop()
            self._audition = None

    def _view_companions(self, parent):
        from .audition import Audition
        u = self._u
        snapshot = self._snap()
        creature = snapshot.get("creature") or {}
        species = creature.get("species")
        name = creature.get("name") or APP_NAME
        self._w["identity"] = species
        if species:
            self._view_header(parent, "Your companion")
            art = self._w["portrait"] = tk.Label(parent, bg=T.C_BG, bd=0)
            art.pack()
            self._name_editor(parent, name)
            self._w["companion_info"] = self._muted(parent, "")
            self._section(parent, "What I remember")
            self._w["recollection"] = self._muted(parent, "", pady=(0, u(6)))
            self._section(parent, "Growing together")
            growth = tk.Frame(parent, bg=T.C_CARD, padx=u(14), pady=u(10))
            growth.pack(fill="x", padx=u(14), pady=(0, u(6)))
            for key, fg, font in (("growth_title", T.C_ACCENT_HI, self._f(10, "semi")),
                                   ("growth_note", T.C_TEXT, self._f(9.5))):
                label = self._w[key] = tk.Label(growth, bg=T.C_CARD, fg=fg, font=font,
                                                anchor="w", justify="left", wraplength=u(416))
                label.pack(fill="x")
            self._sync_companion_story(snapshot)
            self._link_row(parent, "See memories and growth in Trust", self._show_growth)
            self._link_row(parent, "Lessons with Zi", lambda: self.show_den_story("Lessons"))
            self._link_row(parent, "Playdates with other dots", lambda: self.show_den_story("Playdates"))
            self._link_row(parent, "Visit the Den", lambda: self._show("den"))
            self._link_row(parent, "Tune their personality", lambda: self._show("persona"))
            return

        self._view_header(parent, "Meet the three")
        enabled = self.bridge.den_state().get("enabled", False)
        self._w.update(preview_enabled=enabled, forms={})
        self._audition = Audition(parent, self, enabled)
        self._name_editor(parent, name)
        self._w["preview_note"] = self._muted(
            parent, "Enable the Den for desktop previews. Adoption requires confirmation.",
            pady=(0, u(7)))
        actions = tk.Frame(parent, bg=T.C_BG)
        actions.pack(fill="x", padx=u(14))
        if not enabled:
            b = self._action(actions, "Enable the Den to try", self._enable_previews,
                             width=186, height=40)
            b.pack(side="left")
            self._w["enable_preview"] = b
        meet = self._action(actions, "Meet in the Den" if enabled else "Enable & open the Den",
                            self._meet_in_den, icon="den", width=216, height=40,
                            kind="primary")
        meet.pack(side="right")
        self._w["open_meeting"] = meet

    def _sync_companion_story(self, snapshot):
        from ..creature.profile import recollection
        from .den_chooser import SPECIES_TRAITS
        creature = snapshot.get("creature") or {}
        look = portraits.appearance(snapshot.get("theme"), snapshot.get("n_outer"))
        art = self._w["portrait"]
        if not hasattr(art, "image") or self._w.get("portrait_look") != look:
            self._w["portrait_look"] = look
            art.image = portraits.portrait(art, creature.get("species"), self._u(PAGE_W-44),
                                          self._u(148), bg=T.C_BG, look=look)
            art.configure(image=art.image)
        days = int(creature.get("age", 0) // 86400)
        age = "First day together" if days == 0 else f"{days} day{'s' if days != 1 else ''} together"
        form = creature.get("form_name")
        trait = SPECIES_TRAITS.get(creature.get("species"), "")
        detail = f"{age}    ·    {form} form\n{trait}" if form else f"{age}    ·    {trait}"
        self._w["companion_info"].configure(text=detail)
        from ..creature.profile import growing_up
        profile = self.bridge.companion_profile()
        self._w["recollection"].configure(text=recollection(profile))
        growth = self.bridge.evolution_state()
        next_form = growth.get("pending") or growth.get("branch")
        next_name = (growth.get("names") or {}).get(next_form, {}).get("name")
        first = (creature.get("species") or "").title()
        if growth.get("pending"):
            title, hint = f"{first}   →   {next_name}", "I’m ready. Come watch me change in the Den."
        elif growth.get("ripe"):
            title = f"Ready to become {next_name}"
            hint = "I feel a new shape stirring. We can meet in the Den when you’re ready."
        elif profile.get("attained"):
            title = first + "   →   " + profile["attained"][-1]
            if profile.get("taught"):
                hint = "I slow down a little for Zi now. He watches the turn, then tries it on his own."
            else:
                hint = growing_up(profile)
        else:
            title = ("First steps", "Finding a rhythm", "Taking shape")[min(growth.get("clue", 0), 2)]
            hint = growth.get("hint") or "Experience memory is off."
        self._w["growth_title"].configure(text=title)
        self._w["growth_note"].configure(text=hint)

    def _show_growth(self):
        self._show("trust")
        self._jump_to("Growth")

    def _sync_companions(self, s):
        species = (s.get("creature") or {}).get("species")
        if species != self._w["identity"]:
            self._show("companions")
            return
        if species:
            self._sync_companion_story(s)
            return
        if self._audition is not None:
            self._audition.sync()
        den = self.bridge.den_state()
        if den.get("enabled", False) != self._w["preview_enabled"]:
            self._show("companions")
            return
        if not den.get("enabled"):
            return
        for key, btn in self._w["forms"].items():
            active = den.get("form") == key
            btn.display(active=active, text="End preview" if active else f"Try {key.title()}")
        key = den.get("form")
        self._w["preview_note"].configure(text=(
            f"Trying {key.title()} on your desktop until you end the preview." if key else
            "Try any on your desktop. Adoption requires confirmation in the Den."))

    def _enable_previews(self):
        if self.bridge.set_den_enabled(True):
            self._show("companions")
        else:
            self._w["preview_note"].configure(text="The Den couldn’t start. Try again in The Den.")

    def _try_form(self, key):
        current = self.bridge.den_state().get("form")
        if self.bridge.set_den_form(None if key == current else key):
            self._refresh_all()
        else:
            self._w["preview_note"].configure(text="This preview is unavailable.")

    def _meet_in_den(self):
        # The Den alone presents adoption. This entry point only starts
        # the meeting, including after a previous preview or postponement.
        if self.bridge.set_den_enabled(True) and self.bridge.set_den_open(True):
            if self.bridge.den_replay_meet():
                self.close_window(interact=False)
                return
        self._refresh_all()
        line = self._w.get("preview_note") or self._w.get("den_status")
        if line is not None:
            line.configure(text="The meeting couldn’t start. Check the Den and try again.")

    def show_den_story(self, section):
        if self.is_open:
            self._show("den")
            self._jump_to(section)

    def _view_den(self, parent):
        name = self.bridge.creature_data().get("name") or APP_NAME
        self._view_header(parent, "The Den",
                          f"A home for {name} to make things and keep memories.")
        self._toggle_row(
            parent, "Enable the Den", "Allow a room, visitors and inventions.",
            "den_enabled", lambda: self.bridge.set_den_enabled(None))
        self._toggle_row(
            parent, "Show the room", "Open the Den at the edge of your desktop.",
            "den_open", lambda: self.bridge.set_den_open(
                not self._w["tog_den_open"].get()))
        self._toggle_row(
            parent, "Make things while you’re away",
            f"{name} can visit the workbench when you’re idle.",
            "den_expeditions", lambda: self.bridge.set_den_expeditions(None))
        self._w["den_status"] = self._muted(
            parent, "", pady=(self._u(2), self._u(4)))
        from .den_playdate import Playdates
        self._jumps["Playdates"] = self._section(parent, "Playdates")
        self._w["playdates"] = Playdates(parent, self)
        self._link_row(parent, "Companion and species", self.show_companions)

        self._jumps["Inventions"] = self._section(parent, "Inventions")
        self._w["den_made"] = self._muted(parent, "")
        self._w["den_objects"] = tk.Frame(parent, bg=T.C_BG)
        self._w["den_objects"].pack(fill="x", padx=self._u(14))
        self._jumps["Keepsakes"] = self._section(parent, "Keepsakes")
        self._link_row(parent, "Playdate keepsakes", self._w["playdates"].show_keepsakes)
        self._w["den_keepsakes"] = self._muted(parent, "")
        self._keepsake_rows = []
        from .den_lessons import Lessons
        self._jumps["Lessons"] = self._section(parent, f"{name} & Zi")
        self._w["lessons"] = Lessons(parent, self)
        self._link_row(parent, "Growth and forms", self._show_growth)

        self._section(parent, "The meeting")
        self._w["den_meet"] = self._link_row(parent, "Replay the meeting", self._meet_in_den)
        self._section(parent, "Start over")
        self._link_row(parent, "Reset the Den (toy, meeting, placement)",
                       self._den_reset_confirm)

    def _let_go_keepsake(self, kid):
        """One click lets the object go — reversible-in-spirit like the
        reset: the moment itself is never erased, only the object."""
        try:
            self.bridge.discard_keepsake(kid)
        except Exception:
            pass

    def _object_image(self, parent, key, size):
        frame = self.bridge.den_portrait(key)
        if frame is None:
            return
        bg = parent.cget("bg")
        base = np.array(T.hex_to_rgb255(bg), dtype=np.float32)
        rgb = np.clip(frame[..., 2::-1] + base*(1-frame[..., 3:4]/255.), 0, 255)
        # Keep the image within the same logical bounds at high DPI.
        ix = np.linspace(0, len(rgb)-1, self._u(size)).round().astype(int)
        art = tk.Label(parent, bg=bg, bd=0)
        art.image = portraits.photo(art, rgb[ix[:, None], ix].astype(np.uint8))
        art.configure(image=art.image)
        art.pack(side="left", padx=(0, self._u(7)))

    def _invention_card(self, parent, inv):
        u = self._u
        card = tk.Frame(parent, bg=T.C_CARD, padx=u(12), pady=u(9))
        card.pack(fill="x", pady=(0, u(6)))
        self._object_image(card, inv["iid"], 84)
        body = tk.Frame(card, bg=T.C_CARD)
        body.pack(side="left", fill="x", expand=True)
        card = body
        title = inv["blueprint"].replace("_", " ").capitalize()
        if inv.get("age"):
            title += "   ·   " + inv["age"]
        if inv.get("helper"):
            title += "   ·   With " + inv["helper"]
        tk.Label(card, text=title, bg=T.C_CARD, fg=T.C_TEXT, font=self._f(10, "semi"),
                 anchor="w", wraplength=u(340), justify="left").pack(fill="x")
        if inv.get("story"):
            tk.Label(card, text=inv["story"], bg=T.C_CARD, fg=T.C_MUTED, font=self._f(9.5),
                     anchor="w", wraplength=u(340), justify="left").pack(fill="x")
        if "dream_woven" in inv.get("sources", ()):
            text = {"constellation": "An imagined constellation inspired these lights.",
                    "lattice": "A dream inspired the woven pattern."}.get(
                        inv.get("woven"), "A dream was among the moments behind this piece.")
            tk.Label(card, text="✦  " + text, font=self._f(9.5), bg=T.C_CARD, fg=T.C_ACCENT_HI,
                     anchor="w", wraplength=u(340), justify="left").pack(fill="x", pady=u(4))
            self._action(card, "Explore dreams in Glasshouse", lambda: self.bridge.open_dreams(inv["iid"]),
                         width=222, height=31, size=12, kind="primary").pack(anchor="w")

    def _den_reset_confirm(self):
        if messagebox.askyesno("Reset the Den?",
                "Remove the Den’s contents, Zi, learned gestures and all saved friends "
                "and playdates? Your companion keeps its forms and other experiences.",
                parent=self.win, default="no"):
            if not self.bridge.den_reset():
                messagebox.showerror("Den reset", "Couldn’t finish resetting the Den. Check your data folder.",
                                     parent=self.win)

    def _sync_den(self, s, st=None):
        if st is None:
            st = self.bridge.den_state()
        previous = self._w.get("den_last")
        self._w["den_last"] = st
        sw = self._w.get("tog_den_enabled")
        if sw is not None:
            sw.set(bool(st.get("enabled", False)))
        enabled = bool(st.get("enabled"))
        opened = st.get("state", "closed") != "closed"
        sw = self._w["tog_den_open"]
        sw.set_disabled(not enabled)
        sw.set(enabled and opened)
        tl, dl = self._w["labels_den_open"]
        tl.configure(fg=T.C_TEXT if enabled else T.C_MUTED)
        dl.configure(text="Open the Den at the edge of your desktop." if enabled
                     else "Enable the Den to open the room.")
        self._w["den_meet"].configure(text=(
            "Replay the meeting  ›" if enabled else "Enable the Den and replay the meeting  ›"))
        state = st.get("state", "closed")
        if not enabled:
            txt = "The Den is off."
        elif state == "home":
            txt = "At home   ·   " + ("The toy is assembled" if st.get("assembled")
                                      else f"{st.get('pieces', 0)} pieces in the room")
        elif state == "meet":
            txt = "The meeting is playing."
        elif state == "recall":
            txt = "Heading home."
        else:
            txt = "The Den is closed."
        self._w["den_status"].configure(text=txt)
        sw = self._w.get("tog_den_expeditions")
        if sw is not None:
            sw.set(bool(st.get("expeditions", True)))
        self._w["lessons"].sync(st)
        visits = self._w.get("playdates")
        if visits:
            visits.sync()
            sw.set_disabled(not enabled or visits.active)
            self._w["tog_den_open"].set_disabled(not enabled or visits.active)
        if previous and all(st.get(k) == previous.get(k) for k in ("inventions", "keepsakes")):
            return
        made = self._w.get("den_made")
        if made is not None:
            invs = st.get("inventions") or []
            cards = self._w["den_objects"]
            for child in cards.winfo_children():
                child.destroy()
            if invs:
                made.pack_forget()
            else:
                made.configure(text="The story behind each invention will appear here.")
                made.pack(before=cards, fill="x", padx=self._u(14))
            for inv in reversed(invs):
                self._invention_card(cards, inv)
        kline = self._w.get("den_keepsakes")
        if kline is not None:
            ks = st.get("keepsakes") or []
            # clear last sync's rows
            for row in self._keepsake_rows:
                try:
                    row.destroy()
                except Exception:
                    pass
            self._keepsake_rows = []
            kline.configure(text="" if ks else
                            "A shared moment can become a keepsake in the Den.")
            after = kline
            for k in ks:
                row = tk.Frame(kline.master, bg=T.C_BG)
                row.pack(fill="x", padx=self._u(14), pady=self._u(2), after=after)
                after = row
                self._mini_btn(row, "Let go",
                               lambda kid=k["kid"]: self._let_go_keepsake(kid),
                               fg=T.C_MUTED).pack(side="right")
                self._object_image(row, k["kid"], 48)
                name = k.get("phrase") or "A keepsake"
                if k.get("age"):
                    name += "   ·   " + k["age"]
                tk.Label(row, text=name, font=self._f(9.5), fg=T.C_TEXT, bg=T.C_BG,
                         wraplength=self._u(305), justify="left").pack(side="left")
                self._keepsake_rows.append(row)

    def _view_playground(self, parent):
        from .movement_playground import MovementPlayground
        self._sub_nav(parent, "playground")
        self._view_header(parent, "Movement playground")
        self._playground = MovementPlayground(
            parent, scale=self._scale,
            theme=str(self.bridge.get("render.theme", "cosmos")))
        self._playground.pack(fill="x", padx=self._u(14), pady=self._u(8))

    # ----------------------------------- senses & awareness hub
    def _view_perception(self, parent):
        self._sub_nav(parent, "perception")
        self._view_header(parent, "Perception",
                          "What the creature can sense and do")
        self._toggle_row(parent, "Adaptive behavior",
                         "Let energy and comfort influence how Dïffy moves.",
                         "adaptive", self.bridge.toggle_adaptive)
        self._toggle_row(parent, "Desktop awareness",
                         "Reads window shapes to navigate around them",
                         "spatial", self.bridge.toggle_spatial)
        self._toggle_row(parent, "Avoid windows",
                         "Prefers uncovered desktop when roaming",
                         "avoid", self.bridge.toggle_avoid_windows)
        self._toggle_row(parent, "Playful interactions",
                         "Pets, waves, circles, calls and movement duets",
                         "interact", self.bridge.toggle_interact)
        self._section(parent, "Interaction intensity")
        seg = Seg(parent, [(n, n.capitalize()) for n in INTERACTION_LEVELS],
                  "playful", self.bridge.set_interaction_level,
                  scale=self._scale, font=self._f(7.5))
        seg.pack(fill="x", padx=self._u(14))
        self._w["seg_ilevel"] = seg

    def _sync_perception(self, s):
        for key, val in (("adaptive", "adaptive"), ("spatial", "spatial"),
                         ("avoid", "avoid_windows"),
                         ("interact", "interact")):
            sw = self._w.get(f"tog_{key}")
            if sw is not None:
                sw.set(s.get(val))
        seg = self._w.get("seg_ilevel")
        if seg is not None:
            seg.set(s.get("ilevel"))

    # ----------------------------------------- mind & voice hub
    def _view_persona(self, parent):
        self._sub_nav(parent, "persona")
        self._view_header(parent, "Personality",
                          "Choose a starting temperament. Your companion’s species stays the same.")
        grid = tk.Frame(parent, bg=T.C_BG)
        grid.pack(fill="x", padx=self._u(14))
        grid.columnconfigure((0, 1), weight=1, uniform="pers")
        self._w["pers"] = {}
        for i, name in enumerate(PERSONALITIES):
            t = Tile(grid, "", name.capitalize(), PERS_DESC.get(name, ""),
                     lambda n=name: self.bridge.set_personality(n),
                     scale=self._scale,
                     font_title=self._f(9, "semi"),
                     font_desc=self._f(7))
            t.grid(row=i // 2, column=i % 2, sticky="nsew",
                   padx=(0 if i % 2 == 0 else self._u(6), self._u(6)),
                   pady=(0, self._u(6)))
            self._w["pers"][name] = t
        self._section(parent, "Learned traits")
        self._muted(parent, "Current value  /  starting value")
        for row in self.bridge.trait_rows():
            line = tk.Frame(parent, bg=T.C_BG)
            line.pack(fill="x", padx=self._u(16), pady=self._u(3))
            tk.Label(line, text=row["name"].capitalize(), anchor="w",
                     font=self._f(9), fg=T.C_TEXT, bg=T.C_BG, width=14).pack(side="left")
            meter = tk.Frame(line, height=self._u(5), bg=T.C_CARD_HI)
            meter.pack(side="left", expand=True, fill="x", padx=self._u(8))
            tk.Frame(meter, bg=T.C_ACCENT_HI).place(
                relheight=1, relwidth=max(0, min(1, row["value"]/100)))
            tk.Label(line, text=f'{row["value"]:.0f}  /  {row["baseline"]:.0f}',
                     fg=T.C_MUTED, bg=T.C_BG, font=self._f(9),
                     width=10, anchor="e").pack(side="right")
        self._section(parent, "Quirks")
        self._muted(parent, "Quirks grow slowly from repeated observations and can be turned off.")
        for row in self.bridge.quirk_rows():
            state = "off" if row["disabled"] else ("active" if row["active"] else f"{row['progress']}/{row['need']}")
            trow, _sw = toggle(
                parent, row["label"], not row["disabled"],
                lambda on, q=row["id"]: self.bridge.set_quirk(q, not on),
                scale=self._scale, bg=T.C_BG, wrap=310)
            trow.pack(fill="x", padx=self._u(14), pady=(self._u(5), 0))
            self._muted(parent, f"{state}. {row['reason'] or row['detail']}")
        self._link_row(parent, "Reset learned traits and quirks", self.bridge.reset_character)

    def _sync_persona(self, s):
        for n, t in self._w.get("pers", {}).items():
            t.set(n == s.get("personality"))

    def _view_voice(self, parent):
        self._sub_nav(parent, "voice")
        self._view_header(parent, "Voice & presence",
                          "How much the creature expresses")
        self._toggle_row(parent, "Voice",
                         "Soft synthesized calls — a wave answered, a "
                         "traded line sung. Off by default",
                         "voice", self.bridge.toggle_voice)
        vrow = tk.Frame(parent, bg=T.C_BG)
        vrow.pack(fill="x", padx=self._u(14), pady=(0, self._u(5)))
        tk.Label(vrow, text="Call loudness", bg=T.C_BG, fg=T.C_MUTED,
                 font=self._f(7)).pack(side="left",
                                       padx=(self._u(10), self._u(8)))
        vsl = LiveScale(vrow, 0.0, 1.0, 0.45,
                        on_preview=self.bridge.preview_voice_volume,
                        on_commit=self.bridge.commit_voice_volume,
                        length=self._u(140), scale=self._scale)
        vsl.pack(side="left")
        self._w["voice_scale"] = vsl
        self._w["voice_pct"] = tk.Label(vrow, text="", bg=T.C_BG,
                                        fg=T.C_CYAN,
                                        font=self._f(8, "semi"), width=4)
        self._w["voice_pct"].pack(side="left", padx=(self._u(8), 0))
        vsl.bind_readout(self._w["voice_pct"])
        self._section(parent, "Ears")
        self._toggle_row(parent, "Ambient hearing",
                         "Hears laughter, whistles, claps, shushes and "
                         "how your voice sounds — moods, not words. "
                         "Nothing is ever recorded",
                         "ears", self.bridge.toggle_ears)
        self._w["ears_line"] = self._muted(parent, "")
        self._toggle_row(parent, "Word cues",
                         "A tiny fixed word list — hello, dance, sleep, "
                         "good — spotted on-device with a Vosk model in "
                         "your data folder. Quietly off without one",
                         "ears_keywords", self.bridge.toggle_ears_keywords)
        dev_row = tk.Frame(parent, bg=T.C_CARD,
                           highlightthickness=1,
                           highlightbackground=T.C_BORDER)
        dev_row.pack(fill="x", padx=self._u(14), pady=(0, self._u(5)))
        tk.Label(dev_row, text="Microphone", bg=T.C_CARD, fg=T.C_MUTED,
                 font=self._f(7), anchor="w").pack(
            side="left", padx=self._u(10), pady=self._u(7))
        self._ears_dev_var = tk.StringVar(value="Default input")
        dev_cb = ttk.Combobox(dev_row, textvariable=self._ears_dev_var,
                              values=["Default input"], state="readonly",
                              width=26, font=self._f(7.5))
        dev_cb.pack(side="right", padx=self._u(10), pady=self._u(5))
        dev_cb.bind("<<ComboboxSelected>>", self._on_ears_device)
        self._w["ears_device_cb"] = dev_cb
        self._toggle_row(parent, "Listen to music",
                         "Shares whatever plays on the line you pick — "
                         "Stereo Mix or a cable carries your songs to "
                         "it. It sways along, sometimes dances. Nothing "
                         "is ever recorded",
                         "ears_music", self.bridge.toggle_ears_music)
        self._w["music_line"] = self._muted(parent, "")
        mus_row = tk.Frame(parent, bg=T.C_CARD,
                           highlightthickness=1,
                           highlightbackground=T.C_BORDER)
        mus_row.pack(fill="x", padx=self._u(14), pady=(0, self._u(5)))
        tk.Label(mus_row, text="Music line", bg=T.C_CARD, fg=T.C_MUTED,
                 font=self._f(7), anchor="w").pack(
            side="left", padx=self._u(10), pady=self._u(7))
        self._music_dev_var = tk.StringVar(value="Default input")
        mus_cb = ttk.Combobox(mus_row, textvariable=self._music_dev_var,
                              values=["Default input"], state="readonly",
                              width=26, font=self._f(7.5))
        mus_cb.pack(side="right", padx=self._u(10), pady=self._u(5))
        mus_cb.bind("<<ComboboxSelected>>", self._on_music_device)
        self._w["music_device_cb"] = mus_cb
        self._toggle_row(parent, "Mood glow",
                         "Its colors follow how it feels — and words "
                         "like 'love' or 'hate' (repeats sink in). "
                         "Overrides your theme while on",
                         "mood_coloring", self.bridge.toggle_mood_coloring)
        self._w["glow_line"] = self._muted(parent, "")
        self._section(parent, "Presence")
        seg = Seg(parent, [("quiet", "Quiet"), ("normal", "Natural"),
                           ("lively", "Lively")],
                  self.bridge.get("diffy.intrusion", "normal"),
                  self._presence, scale=self._scale, font=self._f(7.5))
        seg.pack(fill="x", padx=self._u(14))
        self._w["seg_presence"] = seg
        self._section(parent, "Reduced motion")
        seg = Seg(parent, [("auto", "Follow Windows"), ("on", "Reduce"),
                           ("off", "Full")],
                  self.bridge.get("nest.reduce_motion", "auto"),
                  self.bridge.set_reduce_motion,
                  scale=self._scale, font=self._f(7.5))
        seg.pack(fill="x", padx=self._u(14))
        self._w["seg_reduce_motion"] = seg
        self._section(parent, "Commentary")
        seg = Seg(parent, [("rare", "Rare"), ("occasional", "Occasional"), ("often", "Often")],
                  self.bridge.get("diffy.commentary", "occasional"),
                  lambda name: self.bridge.set_diffy("commentary", name),
                  scale=self._scale, font=self._f(7.5))
        seg.pack(fill="x", padx=self._u(14))
        self._w["seg_commentary"] = seg

    def _sync_voice(self, s):
        sw = self._w.get("tog_voice")
        if sw is not None:
            sw.set(s.get("voice"))
        esw = self._w.get("tog_ears")
        if esw is not None:
            esw.set(s.get("ears"))
        ksw = self._w.get("tog_ears_keywords")
        if ksw is not None:
            ksw.set(s.get("ears_keywords"))
        gsw = self._w.get("tog_ears_music")
        if gsw is not None:
            gsw.set(s.get("ears_music"))
        msw = self._w.get("tog_mood_coloring")
        if msw is not None:
            msw.set(s.get("mood_coloring"))
        eline = self._w.get("ears_line")
        if eline is not None:
            eline.configure(text=s.get("ears_status") or "")
        gline = self._w.get("glow_line")
        if gline is not None:
            gline.configure(text=s.get("mood_glow_status") or "")
        mline = self._w.get("music_line")
        if mline is not None:
            mline.configure(text=s.get("music_status") or "")
        pairs = list(s.get("ears_devices") or [])
        self._sync_dev_combo(self._w.get("ears_device_cb"),
                             self._ears_dev_var, pairs,
                             s.get("ears_device", -1))
        self._sync_dev_combo(self._w.get("music_device_cb"),
                             self._music_dev_var, pairs,
                             s.get("ears_music_device", -1))
        vsl = self._w.get("voice_scale")
        if vsl is not None:
            vsl.set(float(s.get("voice_volume", 0.45)))
        for key, val in (("seg_presence", "intrusion"),
                         ("seg_reduce_motion", "reduce_motion"),
                         ("seg_commentary", "commentary")):
            seg = self._w.get(key)
            if seg is not None:
                seg.set(s.get(val))

    def _sync_dev_combo(self, dcb, var, pairs, cur):
        """Refresh an input-line combobox from (idx, name) pairs and the
        persisted spec (index, name, or -1 for the system default)."""
        if dcb is None:
            return
        names = ["Default input"] + [n for _i, n in pairs]
        # While the popdown is posted it holds the grab — reconfiguring
        # the widget then can unpost it mid-selection, so defer until
        # it closes (the next sync after unpost applies the refresh).
        try:
            posted = bool(dcb.tk.call("grab", "current"))
        except tk.TclError:
            posted = False
        if posted:
            return
        try:
            cur_vals = list(dcb.tk.splitlist(dcb.cget("values")))
        except tk.TclError:
            cur_vals = []
        if cur_vals != names:
            dcb.configure(values=names)
        shown = "Default input"
        if isinstance(cur, str) and cur in names:
            shown = cur
        elif isinstance(cur, int) and cur >= 0:
            shown = next((n for i, n in pairs if i == cur),
                         "Default input")
        if var.get() != shown:
            var.set(shown)

    def _on_ears_device(self, _e=None):
        name = self._ears_dev_var.get()
        self.bridge.set_ears_device(
            -1 if name in ("", "Default input") else name)

    def _on_music_device(self, _e=None):
        name = self._music_dev_var.get()
        self.bridge.set_ears_music_device(
            -1 if name in ("", "Default input") else name)

    def _view_intelligence(self, parent):
        self._sub_nav(parent, "intelligence")
        self._view_header(parent, "Conversation & memory",
                          "Local and optional")
        self._muted(parent, "Open Chat from the footer or the shortcut. Touching Dïffy stays playful. Remarks never take keyboard focus.")
        self._section(parent, "Intelligence window")
        self._link_row(parent, "Setup & preferences", self.bridge.open_mind_settings)
        self._link_row(parent, "Personality profile", lambda: self.bridge.open_mind_settings("personality"))
        self._link_row(parent, "Saved memories & chat history", lambda: self.bridge.open_mind_settings("memories"))
        self._section(parent, "Learning")
        self._link_row(parent, "The Glasshouse — lessons & theories",
                       self.bridge.open_glasshouse)
        self._w["learning_line"] = self._muted(
            parent, self._learning_status(self._snap()),
            pady=(0, self._u(6)))
        self._section(parent, "Noticing history")
        self._muted(parent, "Difference history is separate from chat memory.")
        self._link_row(parent, "Clear difference history", self.bridge.clear_awareness)

    def _presence(self, name):
        reaction = {"quiet": 0.25, "normal": 0.65, "lively": 1.0}[name]
        self.bridge.set_diffy("reaction", reaction)
        self.bridge.set_diffy("intrusion", name)

    def _view_awareness(self, parent):
        self._sub_nav(parent, "awareness")
        self._view_header(parent, "Awareness")
        self._muted(parent, self.bridge.get("diffy.paused") and "Observation is paused." or self.bridge.awareness_blurb())
        self._toggle_row(parent, "Application in front",
                         "Executable name only. No window titles.",
                         "app_activity", lambda: self.bridge.toggle_permission("app_activity"))
        self._toggle_row(parent, "Idle state",
                         "How long since the last input. Not which keys.",
                         "idle_state", lambda: self.bridge.toggle_permission("idle_state"))
        self._toggle_row(parent, "Pause noticing",
                         "Stops new observations until you resume.",
                         "awareness_paused", lambda: self.bridge.toggle_diffy("paused"))
        self._toggle_row(parent, "Occasional remarks",
                         "Separate from noticing and from the journal.",
                         "speech", lambda: self.bridge.toggle_diffy("speech"))
        self._toggle_row(parent, "Quiet mode",
                         "No proactive lines until you turn this off.",
                         "quiet", lambda: self.bridge.toggle_quiet())
        self._muted(parent, "Screen text, clipboard, and keystrokes are a different, still-off switch inside Intelligence.")
        self._section(parent, "The glass")
        self._toggle_row(
            parent, "Impressions",
            "A faint mark where Dïffy settled, and a stronger one where a difference was worth keeping. They fade with the session.",
            "glass", lambda: self.bridge.toggle_diffy("glass"))
        self._w["glass_line"] = self._muted(parent, "", pady=(self._u(4), 0))
        self._link_row(parent, "Wipe the glass", self.bridge.clear_glass)
        self._section(parent, "Game commentary")
        self._toggle_row(
            parent, "Game detection",
            "When a known game holds the foreground, Dïffy commentates. "
            "League of Legends gets the full broadcast.",
            "games", self.bridge.toggle_games)
        self._toggle_row(
            parent, "League live feed",
            "Reads the game's own loopback match feed — kills, dragons, "
            "Barons. No screen reading; nothing leaves the machine.",
            "games_live", self.bridge.toggle_games_live_data)
        self._toggle_row(
            parent, "In-game HUD tips",
            "Commentary pinned under the score strip — click-through, "
            "fades on its own. Off falls back to floating asides.",
            "games_hud", self.bridge.toggle_games_hud)
        seg = Seg(parent, [("quiet", "Quiet"), ("normal", "Normal"),
                           ("lively", "Lively")],
                  self.bridge.get("games.chatty", "normal"),
                  self.bridge.set_game_chatty,
                  scale=self._scale, font=self._f(7.5))
        seg.pack(fill="x", padx=self._u(14), pady=(self._u(4), 0))
        self._w["seg_games"] = seg
        self._w["game_line"] = self._muted(parent, "", pady=(self._u(4), 0))

    def _sync_awareness(self, s):
        for key in ("app_activity", "idle_state", "awareness_paused",
                    "speech", "quiet", "glass", "games", "games_live",
                    "games_hud"):
            sw = self._w.get(f"tog_{key}")
            if sw is not None:
                sw.set(s.get(key))
        line = self._w.get("glass_line")
        if line is not None:
            line.configure(text=s.get("glass_line") or "")
        seg = self._w.get("seg_games")
        if seg is not None:
            seg.set(s.get("games_chatty") or "normal")
        gline = self._w.get("game_line")
        if gline is not None:
            gline.configure(text=s.get("game_status") or "")

    def _view_journal(self, parent):
        self._view_header(parent, "Journal", "What Dïffy kept")
        self._link_row(parent, "Open Discovery Journal & Glasshouse", self.bridge.open_glasshouse)
        self._w["initiative_line"] = self._muted(
            parent, self.bridge.initiative_status(), pady=(0, self._u(6)))
        self._w["learning_line"] = self._muted(
            parent, self._learning_status(self._snap()),
            pady=(0, self._u(6)))
        self._toggle_row(parent, "Record the journal",
                         "New entries land here. Ones already kept stay until you delete them.",
                         "journal_enabled", lambda: self.bridge.toggle_diffy("journal_enabled"))
        self._toggle_row(parent, "Application in front",
                         "Executable name only. This is what fills the journal.",
                         "app_activity", lambda: self.bridge.toggle_permission("app_activity"))
        self._toggle_row(parent, "Idle state",
                         "How long since the last input. Not which keys.",
                         "idle_state", lambda: self.bridge.toggle_permission("idle_state"))
        self._section(parent, "Keep entries")
        seg = Seg(parent, [(7, "7 days"), (14, "14 days"),
                           (30, "30 days")],
                  int(self.bridge.get("diffy.journal_days", 14) or 14),
                  lambda d: self.bridge.set_diffy("journal_days", d),
                  scale=self._scale, font=self._f(7.5))
        seg.pack(fill="x", padx=self._u(14))
        self._w["seg_journal_days"] = seg
        entries = self.bridge.journal_entries()
        self._w["journal_count"] = self.bridge.journal_count()
        if not entries:
            perms_on = bool(self.bridge.get("diffy.permissions.app_activity")
                            or self.bridge.get("diffy.permissions.idle_state"))
            recording = bool(self.bridge.get("diffy.journal_enabled"))
            if recording and perms_on:
                self._muted(parent, "Recording is on. Nothing has been worth keeping yet.")
            elif recording:
                self._muted(parent, "Recording is on. Turn on Application in front or Idle state and entries will start to appear here.")
            else:
                self._muted(parent, "Recording is off. Turn it on to keep what Dïffy notices and when it speaks up.")
        if entries:
            self._section(parent, "Latest")
        for row in entries[:40]:
            title = _JOURNAL_LABELS.get(row.get("category") or "", row.get("category") or "Note")
            when = str(row.get("created") or "").replace("T", " ")[:16]
            self._section(parent, title)
            self._muted(parent, when + (" · " + row.get("source", "") if row.get("source") else ""))
            self._muted(parent, row.get("observation") or "")
            if row.get("commentary"):
                self._muted(parent, row.get("commentary") or "")
            self._link_row(parent, "Delete this entry", lambda i=row.get("id"): self._delete_journal(i))
        self._link_row(parent, "Export journal to the data folder", self._export_journal)
        self._link_row(parent, "Clear journal", self.bridge.clear_journal)

    def _sync_journal(self, s):
        for key in ("journal_enabled", "app_activity", "idle_state"):
            sw = self._w.get(f"tog_{key}")
            if sw is not None:
                sw.set(s.get(key))
        seg = self._w.get("seg_journal_days")
        if seg is not None:
            seg.set(int(s.get("journal_days", 14) or 14))
        line = self._w.get("initiative_line")
        if line is not None:
            line.configure(text=s.get("initiative_status") or "")

    def _delete_journal(self, entry_id):
        self.bridge.delete_journal(entry_id)
        self._show("journal")

    def _export_journal(self):
        self.bridge.export_journal()

    # ----------------------------------------------- body & appearance
    def _view_body(self, parent):
        self._sub_nav(parent, "body")
        self._view_header(parent, "Body & Appearance")
        self._section(parent, "Creature size")
        row = tk.Frame(parent, bg=T.C_BG)
        row.pack(fill="x", padx=self._u(14))
        sl = LiveScale(row, 0.5, 2.0, 1.0,
                       on_preview=self.bridge.preview_size,
                       on_commit=self.bridge.commit_size,
                       length=self._u(220), scale=self._scale)
        sl.pack(side="left", fill="x", expand=True)
        self._w["size_scale"] = sl
        self._w["size_pct"] = tk.Label(row, text="100%", bg=T.C_BG,
                                       fg=T.C_CYAN, font=self._f(9, "semi"),
                                       width=5)
        self._w["size_pct"].pack(side="left", padx=(self._u(8), 0))
        sl.bind_readout(self._w["size_pct"])
        chips = tk.Frame(parent, bg=T.C_BG)
        chips.pack(fill="x", padx=self._u(14), pady=(self._u(6), 0))
        for label, val in SIZE_PRESET_CHIPS:
            b = tk.Label(chips, text=label, bg=T.C_CARD, fg=T.C_MUTED,
                         font=self._f(7.5), padx=self._u(8),
                         pady=self._u(4), cursor="hand2", takefocus=1,
                         highlightthickness=1,
                         highlightbackground=T.C_CARD,
                         highlightcolor=T.C_ACCENT)
            b.pack(side="left", fill="x", expand=True, padx=(0, self._u(4)))
            b.bind("<Button-1>",
                   lambda _e, v=val: self.bridge.commit_size(v))
            b.bind("<Return>", lambda _e, v=val: self.bridge.commit_size(v))
            _hover(b, T.C_CARD, T.C_CARD_HI)

        self._section(parent, "Theme")
        # 4-per-row grid — the themes list overflows a single packed row
        # (~11 cards x ~70px vs ~356px content width) and clipped.
        trow = tk.Frame(parent, bg=T.C_BG)
        trow.pack(fill="x", padx=self._u(14))
        trow.columnconfigure((0, 1, 2, 3), weight=1, uniform="themes")
        self._w["themes"] = {}
        snap = self._snap()
        for i, name in enumerate(snap.get("themes", [])):
            hexes = theme_swatch_hexes(name)
            card = tk.Frame(trow, bg=T.C_CARD, cursor="hand2",
                            highlightthickness=1,
                            highlightbackground=T.C_BORDER,
                            highlightcolor=T.C_ACCENT,
                            takefocus=1)
            card.grid(row=i // 4, column=i % 4, sticky="nsew",
                      padx=(0 if i % 4 == 0 else self._u(5), self._u(5)),
                      pady=(0, self._u(5)))
            sw = tk.Frame(card, bg=T.C_CARD)
            sw.pack(padx=self._u(6), pady=(self._u(7), self._u(2)))
            for hx in hexes:
                tk.Frame(sw, bg=hx, width=self._u(17),
                         height=self._u(19)).pack(side="left")
            tk.Label(card, text=name.capitalize(), bg=T.C_CARD,
                     fg=T.C_TEXT, font=self._f(6.5)).pack(
                pady=(0, self._u(3)))
            for wgt in (card, sw, *sw.winfo_children(),
                        *card.winfo_children()):
                wgt.bind("<Button-1>",
                         lambda _e, n=name: self.bridge.set_theme(n))
                wgt.bind("<Enter>", lambda _e, c=card: c.configure(
                    highlightbackground=T.C_ACCENT_HI))
                wgt.bind("<Leave>", lambda _e, c=card, n=name:
                         self._paint_theme_sel())
            card.bind("<Return>",
                      lambda _e, n=name: self.bridge.set_theme(n))
            self._w["themes"][name] = card
        brow = tk.Frame(parent, bg=T.C_BG)
        brow.pack(fill="x", padx=self._u(14), pady=(self._u(2), 0))
        rb = tk.Label(brow, text=f"{T.GLYPHS['surprise']} Randomize colors",
                      bg=T.C_CARD, fg=T.C_ACCENT_HI, font=self._f(8),
                      padx=self._u(8), pady=self._u(5), cursor="hand2",
                      takefocus=1, highlightthickness=1,
                      highlightbackground=T.C_CARD,
                      highlightcolor=T.C_ACCENT)
        rb.pack(side="left")
        rb.bind("<Button-1>", lambda _e: self.bridge.randomize_theme())
        rb.bind("<Return>", lambda _e: self.bridge.randomize_theme())
        _hover(rb, T.C_CARD, T.C_CARD_HI)
        self._link_row(parent, "Customize palette in Trail Studio",
                       lambda: self.bridge.open_trail_studio("appearance"))
        self._toggle_row(parent, "Lock these colors",
                         "This palette always wins — mood glow, glass "
                         "stains, and other recoloring are ignored",
                         "color_lock", self.bridge.toggle_color_lock)

        self._section(parent, "Effects level")
        seg = Seg(parent, [(i, FX_LABELS[i]) for i in (0, 1, 2)],
                  2, self.bridge.set_effects,
                  scale=self._scale, font=self._f(8))
        seg.pack(fill="x", padx=self._u(14))
        self._w["seg_fx"] = seg
        self._muted(parent, "Flat · glow · full interior shading",
                    pady=(self._u(4), 0))

        self._section(parent, "Opacity")
        orow = tk.Frame(parent, bg=T.C_BG)
        orow.pack(fill="x", padx=self._u(14))
        osl = LiveScale(orow, 0.25, 1.0, 0.92,
                        on_preview=self.bridge.preview_opacity,
                        on_commit=self.bridge.commit_opacity,
                        length=self._u(220), scale=self._scale)
        osl.pack(side="left", fill="x", expand=True)
        self._w["op_scale"] = osl
        self._w["op_pct"] = tk.Label(orow, text="", bg=T.C_BG,
                                     fg=T.C_CYAN, font=self._f(9, "semi"),
                                     width=5)
        self._w["op_pct"].pack(side="left", padx=(self._u(8), 0))
        osl.bind_readout(self._w["op_pct"])

        self._toggle_row(parent, "Trails scale with body",
                         "Stroke widths follow creature size",
                         "match", self.bridge.toggle_match_trails)

    def _paint_theme_sel(self, theme=None):
        cur = theme or str(self.bridge.get("render.theme", "cosmos"))
        for n, c in self._w.get("themes", {}).items():
            try:
                c.configure(highlightbackground=(
                    T.C_ACCENT_HI if n == cur else T.C_BORDER))
            except tk.TclError:
                pass

    def _sync_body(self, s):
        sl = self._w.get("size_scale")
        if sl is not None:
            sl.set(float(s.get("size", 1.0)))
        self._paint_theme_sel(s.get("theme"))
        seg = self._w.get("seg_fx")
        if seg is not None:
            seg.set(int(s.get("effects", 2)))
        osl = self._w.get("op_scale")
        if osl is not None:
            osl.set(float(s.get("opacity", 0.92)))
        sw = self._w.get("tog_match")
        if sw is not None:
            sw.set(s.get("match_trails"))
        csw = self._w.get("tog_color_lock")
        if csw is not None:
            csw.set(s.get("color_lock"))

    # ---------------------------------------------------------- trails
    def _view_trails(self, parent):
        self._sub_nav(parent, "trails")
        self._view_header(parent, "Trails & Effects")
        self._toggle_row(parent, "Motion trails",
                         "Living ribbon of motion behind Dïffy",
                         "trails", self.bridge.toggle_trails)
        self._toggle_row(parent, "Adaptive tail",
                         "Dïffy picks the tail and wave rate for the moment",
                         "adaptive_trail", self.bridge.toggle_trails_adaptive)
        self._w["worn_line"] = self._muted(parent, "")

        self._section(parent, "Active preset")
        self._w["preset_cur"] = self._muted(parent, "—")
        self._w["preset_rows"] = {}
        snap = self._snap()
        presets = snap.get("presets", [])
        # favorites / recents first, then everything by name
        favs = set(snap.get("trail_favorites", []))
        recs = list(snap.get("trail_recents", []))
        ordered = sorted(presets,
                         key=lambda p: (0 if p["id"] in favs else
                                        1 if p["id"] in recs else 2,
                                        p["name"].lower()))
        list_wrap = tk.Frame(parent, bg=T.C_BG)
        list_wrap.pack(fill="x", padx=self._u(14),
                       pady=(self._u(6), 0))
        for p in ordered:
            pid = p["id"]
            tags = []
            if pid in favs:
                tags.append("★")
            elif pid in recs[:3]:
                tags.append("recent")
            if not p.get("builtin"):
                tags.append("yours")
            tag = (" · " + " ".join(tags)) if tags else ""
            row = tk.Frame(list_wrap, bg=T.C_CARD, cursor="hand2",
                           highlightthickness=1, takefocus=1,
                           highlightbackground=T.C_BORDER,
                           highlightcolor=T.C_ACCENT)
            row.pack(fill="x", pady=(0, self._u(4)))
            tl = tk.Label(row, text=p["name"], bg=T.C_CARD, fg=T.C_TEXT,
                          font=self._f(8.5, "semi"), anchor="w",
                          padx=self._u(10), pady=self._u(5))
            tl.pack(side="left", fill="x", expand=True)
            cl = tk.Label(row, text=f"{p['category']}{tag}",
                          bg=T.C_CARD, fg=T.C_MUTED, font=self._f(7),
                          padx=self._u(8))
            cl.pack(side="right")
            chk = tk.Label(row, text=T.GLYPHS["check"], bg=T.C_CARD,
                           fg=T.C_CYAN, font=self._f(9),
                           padx=self._u(6))
            chk.pack(side="right")
            for wgt in (row, tl, cl, chk):
                wgt.bind("<Button-1>",
                         lambda _e, i=pid: self.bridge.set_trail_preset(i))
                wgt.bind("<Return>",
                         lambda _e, i=pid: self.bridge.set_trail_preset(i))
                wgt.bind("<space>",
                         lambda _e, i=pid: self.bridge.set_trail_preset(i))
                wgt.bind("<MouseWheel>", self._passthrough_wheel)
            self._w["preset_rows"][pid] = (row, chk)

        self._section(parent, "Intensity")
        irow = tk.Frame(parent, bg=T.C_BG)
        irow.pack(fill="x", padx=self._u(14))
        isl = LiveScale(irow, 0.10, 1.50, 0.85,
                        on_preview=self.bridge.preview_intensity,
                        on_commit=self.bridge.commit_intensity,
                        length=self._u(220), scale=self._scale)
        isl.pack(side="left", fill="x", expand=True)
        self._w["int_scale"] = isl
        self._w["int_pct"] = tk.Label(irow, text="", bg=T.C_BG,
                                      fg=T.C_CYAN, font=self._f(9, "semi"),
                                      width=5)
        self._w["int_pct"].pack(side="left", padx=(self._u(8), 0))
        isl.bind_readout(self._w["int_pct"], "{:.2f}×")

        self._section(parent, "Quality")
        qseg = Seg(parent, [(q, q.capitalize()) for q in QUALITY_LEVELS],
                   "balanced", self.bridge.set_trail_quality,
                   scale=self._scale, font=self._f(7.5))
        qseg.pack(fill="x", padx=self._u(14))
        self._w["seg_quality"] = qseg
        self._w["quality_desc"] = self._muted(parent, "")

        brow = tk.Frame(parent, bg=T.C_BG)
        brow.pack(fill="x", padx=self._u(14), pady=(self._u(10), 0))
        cb = tk.Label(brow, text="Clear current trails", bg=T.C_CARD,
                      fg=T.C_WARN, font=self._f(8.5),
                      padx=self._u(10), pady=self._u(6), cursor="hand2",
                      takefocus=1, highlightthickness=1,
                      highlightbackground=T.C_BORDER,
                      highlightcolor=T.C_ACCENT)
        cb.pack(side="left")
        cb.bind("<Button-1>", lambda _e: self.bridge.clear_trails())
        cb.bind("<Return>", lambda _e: self.bridge.clear_trails())
        _hover(cb, T.C_CARD, T.C_CARD_HI)
        self._link_row(parent, "Open Trail Studio for deep editing",
                       lambda: self.bridge.open_trail_studio("presets"))

    def _sync_trails(self, s):
        cur = self._w.get("preset_cur")
        if cur is not None:
            cur.configure(
                text=f"{s.get('trail_preset_name', '—')}"
                     f"   ({s.get('trail_preset', '?')})")
        for pid, (row, chk) in self._w.get("preset_rows", {}).items():
            sel = pid == s.get("trail_preset")
            try:
                row.configure(highlightbackground=(
                    T.C_ACCENT if sel else T.C_BORDER))
                chk.configure(fg=T.C_CYAN if sel else T.C_CARD)
            except tk.TclError:
                pass
        isl = self._w.get("int_scale")
        if isl is not None:
            isl.set(float(s.get("trail_intensity", 0.85)))
        q = self._w.get("seg_quality")
        if q is not None:
            q.set(s.get("trail_quality", "balanced"))
        qd = self._w.get("quality_desc")
        if qd is not None:
            qd.configure(text=QUALITY_DESC.get(
                s.get("trail_quality", "balanced"), ""))
        sw = self._w.get("tog_trails")
        if sw is not None:
            sw.set(s.get("trails_enabled"))
        sw = self._w.get("tog_adaptive_trail")
        if sw is not None:
            sw.set(s.get("trail_adaptive"))
        wl = self._w.get("worn_line")
        if wl is not None:
            wl.configure(
                text=f"Wearing {s.get('trail_worn_name', '—')}"
                     f" · {s.get('trail_adaptive_status', '')}")

    # ------------------------------------------- creature · stardust
    def _flip_nested(self, snap_key, dotkey, setter):
        """Toggle a normalized settings leaf through the bridge —
        the switch reads the last snapshot, never the widget."""
        cur = (self._last_snap or {}).get(snap_key) or {}
        node = cur
        parts = str(dotkey).split(".")
        for p in parts[:-1]:
            node = node.get(p) or {}
        setter(dotkey, not bool(node.get(parts[-1])))

    def _mini_btn(self, parent, text, cmd, fg=None):
        b = tk.Label(parent, text=text, bg=T.C_CARD,
                     fg=fg or T.C_TEXT, font=self._f(8),
                     padx=self._u(10), pady=self._u(6), cursor="hand2",
                     takefocus=1, highlightthickness=1,
                     highlightbackground=T.C_BORDER,
                     highlightcolor=T.C_ACCENT)
        b.bind("<Button-1>", lambda _e: cmd())
        b.bind("<Return>", lambda _e: cmd())
        b.bind("<space>", lambda _e: cmd())
        _hover(b, T.C_CARD, T.C_CARD_HI)
        return b

    def _view_stardust(self, parent):
        self._sub_nav(parent, "stardust")
        self._view_header(parent, "Stardust")
        self._toggle_row(parent, "Stardust",
                         "Expressive particles that show what Dïffy "
                         "is feeling and noticing",
                         "sd_enabled",
                         lambda: self._flip_nested(
                             "stardust", "enabled",
                             self.bridge.set_stardust))
        self._w["sd_stats"] = self._muted(parent, "")

        self._section(parent, "Look")
        for key, title, lo, hi, fmt in (
                ("density", "Density", 0.0, 1.0, "{:.0%}"),
                ("size", "Size", 0.5, 2.0, "{:.2f}×"),
                ("lifetime", "Lifetime", 0.4, 2.0, "{:.2f}×"),
                ("glow", "Glow", 0.0, 1.0, "{:.0%}"),
                ("trail", "Motion trail", 0.0, 1.0, "{:.0%}"),
                ("bursts", "Bursts", 0.0, 1.0, "{:.0%}")):
            self._slider_row(
                parent, title, lo, hi,
                lambda v, k=key: self.bridge.preview_stardust(k, v),
                lambda v, k=key: self.bridge.commit_stardust(k, v),
                fmt=fmt, key=f"sd_{key}")

        self._section(parent, "Behavior")
        for key, title in (("color_mapping", "Activity colours"),
                           ("residue", "Interest residue"),
                           ("constellations", "Living constellations"),
                           ("self_curiosity", "Self-curiosity"),
                           ("suppress_focus",
                            "Hush during focus & games")):
            self._toggle_row(
                parent, title, "", f"sd_{key}",
                (lambda k=key: self._flip_nested(
                    "stardust", k, self.bridge.set_stardust)))
        self._w["sd_motion"] = self._muted(parent, "")

        self._section(parent, "Quality")
        qseg = Seg(parent, [(q, q.capitalize())
                            for q in ("low", "balanced", "high")],
                   "balanced",
                   lambda q: self.bridge.set_stardust("quality", q),
                   scale=self._scale, font=self._f(7.5))
        qseg.pack(fill="x", padx=self._u(14))
        self._w["seg_sd_quality"] = qseg

        self._section(parent, "Playground")
        grid = tk.Frame(parent, bg=T.C_BG)
        grid.pack(fill="x", padx=self._u(14), pady=(0, self._u(2)))
        for i, kind in enumerate(STARDUST_PLAYGROUND):
            b = self._mini_btn(
                grid, kind.capitalize(),
                (lambda k=kind: self.bridge.stardust_preview(k)))
            b.grid(row=i // 2, column=i % 2, sticky="ew",
                   padx=(0, self._u(5)), pady=(0, self._u(5)))
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)
        self._muted(parent, "Previews play at Dïffy. They are never "
                            "learned or journaled.",
                    pady=(self._u(2), self._u(8)))

    def _sync_stardust(self, s):
        sd = s.get("stardust") or {}
        stats = sd.get("stats") or {}
        sw = self._w.get("tog_sd_enabled")
        if sw is not None:
            sw.set(bool(sd.get("enabled", True)))
        for key in ("density", "size", "lifetime", "glow", "trail",
                    "bursts"):
            sl = self._w.get(f"scale_sd_{key}")
            if sl is not None:
                sl.set(float(sd.get(key, 0.0)))
        for key in ("color_mapping", "residue", "constellations",
                    "self_curiosity", "suppress_focus"):
            sw = self._w.get(f"tog_sd_{key}")
            if sw is not None:
                sw.set(bool(sd.get(key)))
        q = self._w.get("seg_sd_quality")
        if q is not None:
            q.set(str(sd.get("quality", "balanced")))
        line = self._w.get("sd_stats")
        if line is not None:
            live, cap = stats.get("live", 0), stats.get("cap", 0)
            ms = stats.get("render_ms_avg", 0.0)
            note = " · paused by errors" if sd.get(
                "disabled_by_errors") else ""
            line.configure(
                text=f"{live}/{cap} particles · render {ms:.1f} ms{note}")
        motion = self._w.get("sd_motion")
        if motion is not None:
            pref = s.get("reduce_motion", "auto")
            if pref == "on":
                txt = ("Reduced motion is on — trails, twinkle and "
                       "turbulence are calmed.")
            elif pref == "off":
                txt = ""
            else:
                txt = ("Reduced motion follows Windows; stardust calms "
                       "when it asks.")
            motion.configure(text=txt)

    # -------------------------------------------- senses · curiosity
    def _view_curiosity(self, parent):
        self._sub_nav(parent, "curiosity")
        self._view_header(parent, "Curiosity")
        self._toggle_row(parent, "Curiosity",
                         "Notices things on its own — new windows, "
                         "changes, and (if you allow it) numbers",
                         "cur_enabled",
                         lambda: self._flip_nested(
                             "curiosity", "enabled",
                             self.bridge.set_curiosity))
        self._w["cur_status"] = self._muted(parent, "")

        self._section(parent, "Preset")
        seg = Seg(parent,
                  [(p, p.capitalize()) for p in
                   ("companion", "explorer", "focused", "observer")],
                  "companion", self.bridge.apply_curiosity_preset,
                  scale=self._scale, font=self._f(7.5))
        seg.pack(fill="x", padx=self._u(14))
        self._w["seg_cur_preset"] = seg
        self._w["cur_preset_desc"] = self._muted(parent, "")

        self._section(parent, "Character")
        self._slider_row(
            parent, "Intensity", 0.0, 1.0,
            lambda v: self.bridge.preview_curiosity("intensity", v),
            lambda v: self.bridge.commit_curiosity("intensity", v),
            key="cur_intensity")
        self._slider_row(
            parent, "Balance", 0.0, 1.0,
            lambda v: self.bridge.preview_curiosity("balance", v),
            lambda v: self.bridge.commit_curiosity("balance", v),
            key="cur_balance",
            left="Its own ideas", right="What you're doing")
        self._slider_row(
            parent, "Investigation frequency", 0.0, 1.0,
            lambda v: self.bridge.preview_curiosity("frequency", v),
            lambda v: self.bridge.commit_curiosity("frequency", v),
            key="cur_frequency")
        self._slider_row(
            parent, "Cooldown", 2.0, 120.0,
            lambda v: self.bridge.preview_curiosity("cooldown_s", v),
            lambda v: self.bridge.commit_curiosity("cooldown_s", v),
            fmt="{:.0f} s", key="cur_cooldown")
        self._toggle_row(parent, "Fly over to look",
                         "Off: it only looks — Observer",
                         "cur_investigate",
                         lambda: self._flip_nested(
                             "curiosity", "investigate",
                             self.bridge.set_curiosity))

        self._section(parent, "What catches its eye")
        for key, title in CURIOSITY_WEIGHT_LABELS.items():
            self._slider_row(
                parent, title, 0.0, 1.0,
                lambda v, k=key: self.bridge.preview_curiosity(
                    f"weights.{k}", v),
                lambda v, k=key: self.bridge.commit_curiosity(
                    f"weights.{k}", v),
                key=f"cur_w_{key}")
        for key, title in CURIOSITY_SENS_LABELS.items():
            self._slider_row(
                parent, title, 0.0, 1.0,
                lambda v, k=key: self.bridge.preview_curiosity(
                    f"sensitivity.{k}", v),
                lambda v, k=key: self.bridge.commit_curiosity(
                    f"sensitivity.{k}", v),
                key=f"cur_s_{key}")

        self._section(parent, "Seeing the screen")
        self._toggle_row(
            parent, "Watch the screen",
            "Low-resolution samples kept in memory only — never "
            "saved, never sent. Dïffy's own windows and your "
            "exclusions are skipped.",
            "cur_watch",
            lambda: self._flip_nested(
                "curiosity", "screen.watch",
                self.bridge.set_curiosity))
        self._toggle_row(
            parent, "Read numbers",
            "Local Windows OCR on small changed areas. Only numbers "
            "are kept, never words.",
            "cur_numbers",
            lambda: self._flip_nested(
                "curiosity", "screen.numbers",
                self.bridge.set_curiosity))
        self._toggle_row(
            parent, "Also during games",
            "Passive only; never touches game memory.",
            "cur_games",
            lambda: self._flip_nested(
                "curiosity", "screen.in_games",
                self.bridge.set_curiosity))

        self._section(parent, "Learning")
        self._toggle_row(parent, "Learn its interests",
                         "Affinity and habituation adapt from what "
                         "you engage with",
                         "cur_learning",
                         lambda: self._flip_nested(
                             "curiosity", "learning",
                             self.bridge.set_curiosity))
        self._toggle_row(parent, "Remember across restarts",
                         "Keeps learned interests in curiosity.json",
                         "cur_persist",
                         lambda: self._flip_nested(
                             "curiosity", "persist",
                             self.bridge.set_curiosity))
        self._toggle_row(parent, "Write discoveries to the journal",
                         "Rare, noteworthy moments only",
                         "cur_journal",
                         lambda: self._flip_nested(
                             "curiosity", "journal",
                             self.bridge.set_curiosity))
        self._w["cur_journal_note"] = self._muted(parent, "")

        self._section(parent, "Exclusions")
        self._excl_wrap = tk.Frame(parent, bg=T.C_BG)
        self._excl_wrap.pack(fill="x", padx=self._u(14))
        snap = self._snap()
        self._build_exclusions(snap.get("curiosity") or {})
        brow = tk.Frame(parent, bg=T.C_BG)
        brow.pack(fill="x", padx=self._u(14), pady=(self._u(6), 0))
        self._mini_btn(brow, "Exclude the app in front",
                       lambda: self.bridge.add_curiosity_exclusion_app(
                           None)).pack(side="left")
        self._muted(parent, "Regions are added from the Inspector "
                            "with “Ignore region”.",
                    pady=(self._u(4), 0))
        self._link_row(parent, "Open Curiosity Inspector",
                       self.bridge.open_curiosity_inspector)

        self._section(parent, "Home memory")
        self._toggle_row(parent, "Remember familiar places",
                         "Where it rests and settles — kind and "
                         "place-cell only, never pixels or titles",
                         "home_enabled",
                         lambda: self._flip_nested(
                             "home", "enabled",
                             self.bridge.set_home))
        self._toggle_row(parent, "Keep across restarts",
                         "Keeps the map in home.json beside the config",
                         "home_persist",
                         lambda: self._flip_nested(
                             "home", "persist",
                             self.bridge.set_home))
        self._toggle_row(parent, "Familiar windows",
                         "Opt-in: notices when a known spot's window "
                         "returns — still no titles, only place",
                         "home_windows",
                         lambda: self._flip_nested(
                             "home", "windows_opt_in",
                             self.bridge.set_home))
        self._toggle_row(parent, "Let it matter",
                         "Shared moments grow a quiet bond that "
                         "warms its comfort",
                         "home_fondness",
                         lambda: self._flip_nested(
                             "home", "fondness",
                             self.bridge.set_home))
        self._link_row(parent, "Open Home Map",
                       self.bridge.open_home_map)
        hrow = tk.Frame(parent, bg=T.C_BG)
        hrow.pack(fill="x", padx=self._u(14), pady=(self._u(2), 0))
        self._mini_btn(hrow, "Forget home",
                       self._forget_home, fg=T.C_WARN).pack(side="left")

    def _forget_home(self):
        try:
            ok = messagebox.askyesno(
                "Forget home",
                "Erase every familiar place, the day log, and the "
                "bond? It starts fresh — nothing can be restored.",
                parent=self.win)
        except tk.TclError:
            ok = False
        if ok:
            self.bridge.forget_home()

    def _build_exclusions(self, cur):
        wrap = getattr(self, "_excl_wrap", None)
        if wrap is None:
            return
        try:
            if not wrap.winfo_exists():
                return
        except tk.TclError:
            return
        for ch in wrap.winfo_children():
            ch.destroy()
        excl = cur.get("exclusions") or {}
        apps = list(excl.get("apps") or [])
        regions = list(excl.get("regions") or [])
        rows = [(f"{app}", "apps", i) for i, app in enumerate(apps)]
        for i, r in enumerate(regions):
            try:
                l, t, r_, b = (float(v) for v in r)
                label = (f"{r_ - l:.0f}×{b - t:.0f} at "
                         f"({l:.0f}, {t:.0f})")
            except (TypeError, ValueError):
                label = "a region"
            rows.append((f"region {label}", "regions", i))
        if not rows:
            tk.Label(wrap, text="Nothing excluded yet.", bg=T.C_BG,
                     fg=T.C_MUTED, font=self._f(7.5),
                     anchor="w").pack(fill="x")
            return
        for label, kind, idx in rows:
            row = tk.Frame(self._excl_wrap, bg=T.C_CARD,
                           highlightthickness=1,
                           highlightbackground=T.C_BORDER)
            row.pack(fill="x", pady=(0, self._u(4)))
            tk.Label(row, text=label, bg=T.C_CARD, fg=T.C_TEXT,
                     font=self._f(8), anchor="w",
                     padx=self._u(8), pady=self._u(4)).pack(
                side="left", fill="x", expand=True)
            x = tk.Label(row, text="✕", bg=T.C_CARD, fg=T.C_WARN,
                         font=self._f(8.5), padx=self._u(8),
                         cursor="hand2", takefocus=1)
            x.pack(side="right")
            x.bind("<Button-1>", lambda _e, k=kind, i=idx:
                   self.bridge.remove_curiosity_exclusion(k, i))
            x.bind("<Return>", lambda _e, k=kind, i=idx:
                   self.bridge.remove_curiosity_exclusion(k, i))
            _hover(x, T.C_CARD, T.C_CARD_HI)

    def _sync_curiosity(self, s):
        cur = s.get("curiosity") or {}
        sw = self._w.get("tog_cur_enabled")
        if sw is not None:
            sw.set(bool(cur.get("enabled", True)))
        st = self._w.get("cur_status")
        if st is not None:
            st.configure(text=str(cur.get("status") or ""))
        preset = str(cur.get("preset", "companion"))
        seg = self._w.get("seg_cur_preset")
        if seg is not None:
            seg.set(preset)
        pd = self._w.get("cur_preset_desc")
        if pd is not None:
            pd.configure(text=CURIOSITY_PRESET_DESC.get(preset, ""))
        for key, skey in (("intensity", "cur_intensity"),
                          ("balance", "cur_balance"),
                          ("frequency", "cur_frequency"),
                          ("cooldown_s", "cur_cooldown")):
            sl = self._w.get(f"scale_{skey}")
            v = float(cur.get(key, 0.0))
            if sl is not None:
                sl.set(v)
        home = s.get("home") or {}
        for key, skey in (("enabled", "home_enabled"),
                          ("persist", "home_persist"),
                          ("windows_opt_in", "home_windows"),
                          ("fondness", "home_fondness")):
            sw = self._w.get(f"tog_{skey}")
            if sw is not None:
                sw.set(bool(home.get(key, skey != "home_windows")))
        weights = cur.get("weights") or {}
        for key in CURIOSITY_WEIGHT_LABELS:
            sl = self._w.get(f"scale_cur_w_{key}")
            v = float(weights.get(key, 0.0))
            if sl is not None:
                sl.set(v)
        sens = cur.get("sensitivity") or {}
        for key in CURIOSITY_SENS_LABELS:
            sl = self._w.get(f"scale_cur_s_{key}")
            v = float(sens.get(key, 0.0))
            if sl is not None:
                sl.set(v)
        screen = cur.get("screen") or {}
        for tkey, val in (("cur_investigate",
                           cur.get("investigate", True)),
                          ("cur_watch", screen.get("watch")),
                          ("cur_numbers", screen.get("numbers")),
                          ("cur_games", screen.get("in_games")),
                          ("cur_learning", cur.get("learning", True)),
                          ("cur_persist", cur.get("persist")),
                          ("cur_journal", cur.get("journal", True))):
            sw = self._w.get(f"tog_{tkey}")
            if sw is not None:
                sw.set(bool(val))
        # numbers is meaningless without watch — dim the row honestly
        labels = self._w.get("labels_cur_numbers")
        if labels is not None:
            dim = not bool(screen.get("watch"))
            labels[0].configure(
                fg=T.C_MUTED if dim else T.C_TEXT)
        jn = self._w.get("cur_journal_note")
        if jn is not None:
            jn.configure(
                text="" if s.get("journal_enabled") else
                "The journal itself is off — turn it on in Journal.")
        excl = cur.get("exclusions") or {}
        sig = (tuple(excl.get("apps") or ()),
               tuple(tuple(r) for r in (excl.get("regions") or ())))
        if sig != self._w.get("cur_excl_sig"):
            self._w["cur_excl_sig"] = sig
            self._build_exclusions(cur)

    # ---------------------------------------------------- system page
    def _jump_to(self, target):
        row = self._jumps.get(target)
        if row is not None:
            # A large card may just have collapsed. The new bounds can
            # precede the Configure event that updates the scroll range.
            bounds = self._canvas.bbox("all")
            if bounds and bounds[3] > 0:
                self._canvas.configure(scrollregion=bounds)
                self._canvas.yview_moveto(max(0, row.winfo_y()-self._u(8)) / bounds[3])

    def _view_trust(self, parent):
        """The Trust Ledger — every permission and every file in one
        honest place. Mirrors, never copies: switches here are the same
        switches the owning pages flip, through the same bridge paths."""
        self._view_header(parent, "Trust & permissions")
        self._muted(parent, "Choose what Dïffy can notice, remember and share.")
        jumps = tk.Frame(self._tabs, bg=T.C_BG)
        jumps.pack(fill="x", padx=self._u(20), pady=(0, self._u(12)))
        for target in ("Memory", "Growth", "Permissions", "Streaming", "Files"):
            self._action(jumps, target, lambda t=target: self._jump_to(t),
                         width=84 if target != "Files" else 58, height=32).pack(
                             side="left", fill="x", expand=True, padx=self._u(2))

        # --- its own life: memory that observes nothing --------------
        self._jumps["Memory"] = self._section(parent, "Memory")
        self._w["trust_creature"] = self._muted(parent, "", pady=(0, self._u(4)))
        self._toggle_row(parent, "Experience memory",
                         "Remembers its own life — lines traded, "
                         "homecomings, moments it was allowed to notice. "
                         "Firsts and milestones never expire; everyday "
                         "detail fades after ninety days.",
                         "xp_enabled",
                         lambda: self._flip_nested(
                             "experience", "enabled",
                             self.bridge.set_experience))
        self._toggle_row(parent, "Keep across restarts",
                         "Keeps the memory in experience.json beside "
                         "the config. Off means this session only.",
                         "xp_persist",
                         lambda: self._flip_nested(
                             "experience", "persist",
                             self.bridge.set_experience))
        self._w["xp_stats"] = self._muted(parent, "", pady=(self._u(2), 0))
        self._xp_wrap = tk.Frame(parent, bg=T.C_BG)
        self._xp_wrap.pack(fill="x", padx=self._u(14))
        xrow = tk.Frame(parent, bg=T.C_BG)
        xrow.pack(fill="x", padx=self._u(14), pady=(self._u(2), 0))
        self._mini_btn(xrow, "Forget its whole life",
                       self._forget_experience, fg=T.C_WARN).pack(side="left")
        self._mini_btn(xrow, "Restart its development",
                       self._reset_drift).pack(side="left",
                                               padx=(self._u(6), 0))
        self._jumps["Growth"] = self._section(parent, "Growing together")
        self._muted(parent, "Shared experiences gradually shape these habits.")
        self._drift_wrap = tk.Frame(parent, bg=T.C_BG)
        self._drift_wrap.pack(fill="x", padx=self._u(14))

        # --- what it may become ---------------------------------------
        self._section(parent, "Growth and forms")
        self._muted(parent, "You decide when to change forms. Each shape you earn stays available.")
        self._evo_wrap = tk.Frame(parent, bg=T.C_BG)
        self._evo_wrap.pack(fill="x", padx=self._u(14))

        # --- what it may do on its own --------------------------------
        self._jumps["Permissions"] = self._section(parent, "Permissions")
        self._toggle_row(parent, "Make things while you're away",
                         "It may go home on its own initiative and "
                         "build while you are away — never during use. "
                         "The same switch the Den page flips.",
                         "den_expeditions",
                         lambda: self.bridge.set_den_expeditions(None))

        # --- what it may notice --------------------------------------
        self._section(parent, "What it may notice")
        self._toggle_row(parent, "Application in front",
                         "Executable name only — never window titles. "
                         "Game detection and the difference engine ride on this.",
                         "app_activity", lambda: self.bridge.toggle_permission("app_activity"))
        self._toggle_row(parent, "Idle state",
                         "How long since the last input. Never which keys.",
                         "idle_state", lambda: self.bridge.toggle_permission("idle_state"))
        self._toggle_row(parent, "Desktop geometry",
                         "Window rectangles and work areas only — where "
                         "things are, never what they are.",
                         "spatial", self.bridge.toggle_spatial)
        self._toggle_row(parent, "Screen pixels",
                         "Opt-in: low-resolution in-memory tiles so it can "
                         "notice motion and change. Never written, never sent.",
                         "cur_watch",
                         lambda: self._flip_nested(
                             "curiosity", "screen.watch",
                             self.bridge.set_curiosity))
        self._toggle_row(parent, "Number reading",
                         "Opt-in: bounded OCR crops read numbers only — "
                         "ratios, never values, and a sensitive screen voids the batch.",
                         "cur_numbers",
                         lambda: self._flip_nested(
                             "curiosity", "screen.numbers",
                             self.bridge.set_curiosity))
        self._toggle_row(parent, "Hearing",
                         "Opt-in: tone and vocal gestures — whistling, "
                         "claps, laughter. Nothing is transcribed or recorded.",
                         "ears", self.bridge.toggle_ears)
        self._toggle_row(parent, "Music ear",
                         "Opt-in: hears beat and mood in a line-in or "
                         "loopback source. Never identifies songs.",
                         "ears_music", self.bridge.toggle_ears_music)
        self._toggle_row(parent, "Game detection",
                         "Known games by process name, League match facts "
                         "by the game's own loopback feed. Needs Application in front.",
                         "games", self.bridge.toggle_games)
        self._section(parent, "Playdate privacy")
        self._muted(parent, "Both owners approve a visit. Dots share their public forms and moves. "
                    "Remember friends is optional and requires both owners for a network visit. "
                    "Each PC keeps its own private book, including planned times and reminders. "
                    "Requests never contact a friend. Pause requests or erase friends in the Den.")
        self._link_row(parent, "Playdates in the Den", lambda: self.show_den_story("Playdates"))
        self._jumps["Streaming"] = self._section(parent, "Streaming")
        self._w["stage_status"] = self._muted(parent, "", pady=(0, self._u(6)))
        self._toggle_row(parent, "Open public stage",
                         "A separate Den performance. No desktop, names, memories or audio. "
                         "Preview here before you go live.",
                         "capture", lambda: self._stage_choice("capture"))
        self._w["stage_controls"] = {}
        for choices in (
                (("Solo", "duo", False), ("With Zi", "duo", True),
                 ("Night", "background", "opaque"), ("Green", "background", "chroma")),
                (("320", "size", 320), ("480", "size", 480), ("640", "size", 640),
                 ("↙", "position", "bottom-left"), ("↘", "position", "bottom-right"),
                 ("↖", "position", "top-left"), ("↗", "position", "top-right")),
                (("Wave", "cue", "wave"), ("Cheer", "cue", "cheer"),
                 ("Ember", "cue", "ember"), ("Vote orbit", "cue", "orbit"))):
            grid = tk.Frame(parent, bg=T.C_BG)
            grid.pack(fill="x", padx=self._u(14), pady=(0, self._u(5)))
            grid.columnconfigure(tuple(range(len(choices))), weight=1, uniform="options")
            for i, (label, field, val) in enumerate(choices):
                btn = self._action(grid, label,
                                   lambda k=field, v=val: self._stage_choice(k, v),
                                   height=30, width=40)
                btn.grid(column=i, row=0, sticky="ew", padx=(self._u(4) if i else 0, 0))
                self._w["stage_controls"][field, val] = btn
        self._toggle_row(parent, "Viewer commands",
                         "!wave · !ember     10-second vote · !hop  !orbit  !bow",
                         "events", lambda: self._stage_choice("events"))
        help_box = tk.Frame(parent, bg=T.C_BG)
        help_box.pack(fill="x")
        link = self._link_row(help_box, "Connect a local chat bot", self._toggle_stage_guide)
        self._w["stage_help"] = link
        self._w["stage_guide"] = tk.Frame(help_box, bg=T.C_BG)
        self._muted(self._w["stage_guide"],
                    "In your bot, map each command to a fixed action on this PC. "
                    "For !wave, run this from the Dïffy folder.",
                    pady=(self._u(4), self._u(3)))
        command = (r".\Diffy-Chat.exe !wave" if getattr(sys, "frozen", False)
                   else "python -m diffy.events.relay !wave")
        example = self._muted(self._w["stage_guide"], command)
        example.configure(fg=T.C_ACCENT_HI)
        self._muted(self._w["stage_guide"],
                    "Use a separate fixed action for !cheer, !pat, !treat, !startle, !ember, "
                    "!hop, !orbit and !bow. Never insert chat text or names into a command. "
                    "Keep the port local. The helper connects automatically. "
                    "Use the tray to stop commands or close the stage to disconnect.",
                    pady=(self._u(3), self._u(5)))
        self._w["stage_obs"] = self._muted(parent, "", pady=(self._u(3), self._u(7)))
        self._toggle_row(parent, "Presentation mode",
                         "Hide private windows. End the session from the tray.",
                         "presentation", self.bridge.toggle_presentation)
        self._w["trust_mind"] = self._muted(parent, "", pady=(self._u(4), 0))
        self._link_row(parent, "Conversation, screen text and memory live in Mind & Voice",
                       lambda: self._show("intelligence"))

        # --- what it keeps -------------------------------------------
        self._jumps["Files"] = self._section(parent, "Local files")
        self._w["trust_files"] = self._muted(parent, "", pady=(0, self._u(2)))
        self._files_wrap = tk.Frame(parent, bg=T.C_BG)
        self._files_wrap.pack(fill="x", padx=self._u(14))
        self._link_row(parent, "Open the data folder", self.bridge.open_config_folder)

    def _toggle_stage_guide(self):
        guide = self._w["stage_guide"]
        if guide.winfo_manager():
            guide.pack_forget()
            label = "Connect a local chat bot"
        else:
            guide.pack(fill="x")
            label = "Hide bot instructions"
        self._w["stage_help"].configure(text=f"{label}  {T.GLYPHS['fwd']}")

    def _stage_choice(self, field, value=None):
        if field == "capture":
            self.bridge.toggle_capture()
        elif field == "events":
            self.bridge.toggle_events()
        elif field == "cue":
            self.bridge.stage_cue(value)
        else:
            self.bridge.set_capture_spec(**{field: value})
        self._refresh_all()

    def _sync_trust(self, s):
        sw = self._w.get("tog_den_expeditions")
        if sw is not None:
            try:
                sw.set(bool(self.bridge.den_state().get("expeditions",
                                                        True)))
            except Exception:
                pass
        for key in ("app_activity", "idle_state", "spatial", "ears",
                    "ears_music", "games", "presentation", "capture",
                    "events"):
            sw = self._w.get(f"tog_{key}")
            if sw is not None:
                sw.set(s.get(key))
        if "stage_status" in self._w:
            spec = s.get("stage_spec") or {}
            for (field, val), btn in self._w["stage_controls"].items():
                btn.display(active=spec.get(field) == val)
            self._w["tog_events"].set_disabled(not s.get("capture"))
            obs = ("OBS  ·  Window Capture → Diffy Capture. Require the exact title. "
                   "Leave cursor and audio off. Never share your display.")
            if spec.get("background") == "chroma":
                obs += " Green key for Glim · similarity 150, smoothness 55, spill 35."
            self._w["stage_obs"].configure(text=obs)
            name = (s.get("creature") or {}).get("name") or APP_NAME
            pair = spec.get("duo") and s.get("stage_zi")
            cast = f"{name} + Zi" if pair else name
            state = "Stage open" if s.get("capture") else "Stage closed"
            bot = "Bot listening" if s.get("events") else "Bot off"
            hint = "  ·  Zi can join once he lives in the Den." if spec.get("duo") and not pair else ""
            self._w["stage_status"].configure(
                text=s.get("stage_notice") or f"{cast}   /   {state}   ·   {bot}{hint}",
                fg=T.C_DANGER if s.get("stage_notice") else T.C_ACCENT_HI)
        xp = s.get("experience") or {}
        for key, leaf in (("xp_enabled", "enabled"), ("xp_persist", "persist")):
            sw = self._w.get(f"tog_{key}")
            if sw is not None:
                sw.set(bool(xp.get(leaf)))
        cur = s.get("curiosity") or {}
        screen = cur.get("screen") or {}
        for key, leaf in (("cur_watch", "watch"), ("cur_numbers", "numbers")):
            sw = self._w.get(f"tog_{key}")
            if sw is not None:
                sw.set(bool(screen.get(leaf)))
        stats = xp.get("stats") or {}
        line = self._w.get("xp_stats")
        if line is not None:
            if stats:
                line.configure(text=(
                    "%d moments remembered — %d of them milestones, "
                    "%d traded lines in the treasury." % (
                        stats.get("entries", 0), stats.get("milestones", 0),
                        stats.get("motifs", 0))))
            else:
                line.configure(text="The memory has not started yet.")
        c = s.get("creature") or {}
        cline = self._w.get("trust_creature")
        if cline is not None:
            if c.get("adopted"):
                age_d = int((c.get("age") or 0) // 86400)
                cline.configure(text=(
                    "%s the %s — %d day%s into its life." % (
                        c.get("name", "Dïffy"),
                        (c.get("species") or "").capitalize() or "creature",
                        age_d, "" if age_d == 1 else "s")))
            else:
                cline.configure(text=(
                    "%s — not yet anyone in particular. "
                    "Meet Que, Piv and Glim in Companions." % c.get("name", "Dïffy")))
        self._sync_trust_moments()
        self._sync_trust_drift()
        self._sync_trust_evolution()
        mind = self._w.get("trust_mind")
        if mind is not None:
            screen_on = bool(self.bridge.get("mind.screen_awareness", False))
            mind.configure(text=(
                "Screen text reading is %s — it lives with the conversation "
                "settings, behind its own switch." %
                ("ON" if screen_on else "off")))
        self._sync_trust_files()

    def _sync_trust_moments(self):
        wrap = getattr(self, "_xp_wrap", None)
        if wrap is None:
            return
        try:
            if not wrap.winfo_exists():
                return
        except tk.TclError:
            return
        for ch in wrap.winfo_children():
            ch.destroy()
        try:
            data = self.bridge.experience_data()
        except Exception:
            data = {}
        entries = (data or {}).get("entries") or []
        if not entries:
            return
        from ..experience.model import KINDS
        for row in entries[:6]:
            spec = KINDS.get(row.get("kind"))
            if spec is None:
                continue
            age = float(row.get("age", 0.0))
            if age < 120.0:
                when = "just now"
            elif age < 7200.0:
                when = "%d min ago" % max(1, int(age // 60))
            elif age < 86400.0:
                when = "%d hr ago" % int(age // 3600)
            else:
                when = "%d days ago" % int(age // 86400)
            mark = "◆" if row.get("tier") == "milestone" else "·"
            line = tk.Frame(wrap, bg=T.C_BG)
            line.pack(fill="x", pady=(0, self._u(2)))
            tk.Label(line, text=mark, bg=T.C_BG,
                     fg=T.C_ACCENT_HI if mark == "◆" else T.C_MUTED,
                     font=self._f(7), width=2).pack(side="left")
            tk.Label(line, text=spec[3] + (" — the first time"
                                           if row.get("first") else ""),
                     bg=T.C_BG, fg=T.C_TEXT, font=self._f(7),
                     anchor="w").pack(side="left", fill="x", expand=True)
            tk.Label(line, text=when, bg=T.C_BG, fg=T.C_MUTED,
                     font=self._f(7), anchor="e").pack(side="right")

    # param -> plain-words channel description for the ledger
    _DRIFT_WORDS = {
        "expressiveness": ("more expressive", "shared play — duets and echoes"),
        "curiosity": ("more curious", "things worth noticing"),
        "shyness": ("less shy", "gentle contact and homecomings"),
        "maneuver_cooldown": ("quicker to answer play", "a life of being played with"),
        "activity": ("a warmer ember", "shared time in games"),
    }

    def _sync_trust_drift(self):
        wrap = getattr(self, "_drift_wrap", None)
        if wrap is None:
            return
        try:
            if not wrap.winfo_exists():
                return
        except tk.TclError:
            return
        for ch in wrap.winfo_children():
            ch.destroy()
        try:
            data = self.bridge.drift_data()
        except Exception:
            data = {}
        rows = (data or {}).get("rows") or {}
        if not rows:
            tk.Label(wrap, text="nothing yet — its life is just beginning",
                     bg=T.C_BG, fg=T.C_MUTED, font=self._f(7),
                     anchor="w").pack(fill="x", pady=(0, self._u(2)))
            return
        any_lean = False
        for param, row in rows.items():
            mult = float(row.get("mult", 1.0))
            count = int(row.get("count", 0))
            words = self._DRIFT_WORDS.get(param, (param, ""))
            line = tk.Frame(wrap, bg=T.C_BG)
            line.pack(fill="x", pady=(0, self._u(2)))
            if abs(mult - 1.0) < 0.005:
                txt = "%s — not yet" % words[0]
                fg = T.C_MUTED
            else:
                any_lean = True
                pct = int(round(abs(mult - 1.0) * 100))
                txt = "%s — %d%% (%d %s)" % (
                    words[0], pct, count,
                    "moment" if count == 1 else "moments")
                fg = T.C_TEXT
            tk.Label(line, text=txt, bg=T.C_BG, fg=fg,
                     font=self._f(7), anchor="w").pack(side="left")
            if count and abs(mult - 1.0) >= 0.005:
                tk.Label(line, text="from " + words[1], bg=T.C_BG,
                         fg=T.C_MUTED, font=self._f(7),
                         anchor="e").pack(side="right")
        if not any_lean:
            tk.Label(wrap, text="developing evenly, so far",
                     bg=T.C_BG, fg=T.C_MUTED, font=self._f(7),
                     anchor="w").pack(fill="x")

    def _reset_drift(self):
        try:
            ok = messagebox.askyesno(
                "Restart its development",
                "Re-zero who it is becoming? Every memory stays — the "
                "creature keeps its whole life — but the leans it grew "
                "return to neutral and development starts from here.",
                parent=self.win)
        except tk.TclError:
            ok = False
        if ok:
            self.bridge.reset_drift()

    def _sync_trust_evolution(self):
        wrap = getattr(self, "_evo_wrap", None)
        if wrap is None:
            return
        try:
            if not wrap.winfo_exists():
                return
        except tk.TclError:
            return
        for ch in wrap.winfo_children():
            ch.destroy()
        try:
            data = self.bridge.evolution_state()
        except Exception:
            data = {}
        if not data.get("adopted"):
            return
        names = data.get("names") or {}
        attained = data.get("attained") or []
        expressed = data.get("expressed")
        pending = data.get("pending")
        clue = int(data.get("clue", 0))

        def _lbl(txt, fg=T.C_MUTED):
            tk.Label(wrap, text=txt, bg=T.C_BG, fg=fg,
                     font=self._f(9.5), anchor="w",
                     justify="left", wraplength=self._u(436)).pack(
                         fill="x", pady=(0, self._u(2)))

        error = data.get("save_error") or getattr(self, "_choice_error", "")
        if error:
            _lbl(error, fg=T.C_WARN)
        # --- what it is now -------------------------------------------
        if expressed and expressed in names:
            nm = names[expressed]
            _lbl("It is %s — %s. It will always also have been a %s."
                 % (nm.get("name"), nm.get("epithet"),
                    (data.get("species") or "creature")), fg=T.C_TEXT)
        # --- attained shapes may be remembered ------------------------
        if attained:
            row = tk.Frame(wrap, bg=T.C_BG)
            row.pack(fill="x", pady=(0, self._u(3)))
            if expressed:
                self._mini_btn(row, "remember its first shape",
                               lambda: self._express_and_sync(None),
                               fg=T.C_MUTED).pack(side="left",
                                                  padx=(0, self._u(6)))
            for key in attained:
                if key == expressed:
                    continue
                nm = names.get(key) or {}
                self._mini_btn(
                    row, "remember %s" % (nm.get("name") or key),
                    lambda k=key: self._express_and_sync(k),
                    fg=T.C_MUTED).pack(side="left", padx=(0, self._u(6)))
        # --- consent outstanding: the creature waits ------------------
        if pending and pending in names:
            nm = names[pending]
            _lbl("Becoming %s waits for a quiet moment at home, "
                 "with you there to see it." % nm.get("name"),
                 fg=T.C_TEXT)
            row = tk.Frame(wrap, bg=T.C_BG)
            row.pack(fill="x", pady=(0, self._u(3)))
            self._action(row, "Watch in Den", self._watch_growth, width=128,
                         height=34, kind="primary").pack(side="left", padx=(0, self._u(9)))
            self._mini_btn(row, "not yet, after all",
                           self._decline_evolution,
                           fg=T.C_MUTED).pack(side="left")
            return
        # --- ripeness: the offer itself --------------------------------
        if data.get("ripe") and data.get("branch") in names:
            nm = names[data["branch"]]
            _lbl(f"Ready to become {nm.get('name')}  ·  {nm.get('epithet')}", fg=T.C_ACCENT_HI)
            _lbl("Confirm twice, then visit the Den together. You can withdraw before the change.")
            row = tk.Frame(wrap, bg=T.C_BG)
            row.pack(fill="x", pady=(0, self._u(3)))
            self._consent_btn(row, data["branch"], nm)
            return
        # --- development short of ripeness: honest clues, never a bar -
        if data.get("hint"):
            _lbl(data["hint"], fg=T.C_ACCENT_HI)
        elif clue == 2:
            _lbl("Something is gathering in it — you can feel it in "
                 "how it moves.")
        elif clue == 1:
            _lbl("Small shifts — a creature becoming more itself.")
        elif not attained:
            _lbl("No sign yet — becoming takes a shared life, "
                 "not a clock.")

    def _watch_growth(self):
        if not self.bridge.den_state().get("enabled"):
            self._show("den")
        elif self.bridge.set_den_open(True):
            self.close_window()

    def _save_form_choice(self, action, *args):
        try:
            ok = action(*args)
        except Exception:
            ok = False
        self._choice_error = "" if ok else "Couldn’t save this choice. Check storage, then retry."
        self._sync_trust_evolution()

    def _express_and_sync(self, branch):
        self._save_form_choice(self.bridge.express_form, branch)

    def _decline_evolution(self):
        self._save_form_choice(self.bridge.decline_evolution)

    def _consent_btn(self, parent, branch, nm):
        """Two deliberate clicks, the adoption pattern exactly: the
        first arms, the second means it. Anything else disarms.
        Built directly — _mini_btn binds its closure at construction,
        so the arm/confirm label needs its own wiring."""
        state = {"armed": False}
        btn = tk.Label(parent, text="let it become", bg=T.C_CARD,
                       fg=T.C_WARN, font=self._f(8),
                       padx=self._u(10), pady=self._u(6), cursor="hand2",
                       takefocus=1, highlightthickness=1,
                       highlightbackground=T.C_BORDER,
                       highlightcolor=T.C_ACCENT)
        btn.pack(side="left")

        def _click(_e=None):
            if state["armed"]:
                state["armed"] = False
                try:
                    btn.configure(text="let it become")
                except tk.TclError:
                    pass
                self._save_form_choice(self.bridge.consent_evolution, branch)
                return
            state["armed"] = True
            try:
                btn.configure(text="truly — let it become %s"
                              % (nm.get("name") or ""))
            except tk.TclError:
                return

            def _disarm():
                state["armed"] = False
                try:
                    btn.configure(text="let it become")
                except tk.TclError:
                    pass
            try:
                self._later(4000, _disarm)
            except tk.TclError:
                pass

        btn.bind("<Button-1>", _click)
        btn.bind("<Return>", _click)
        btn.bind("<space>", _click)
        _hover(btn, T.C_CARD, T.C_CARD_HI)

    def _sync_trust_files(self):
        wrap = getattr(self, "_files_wrap", None)
        if wrap is None:
            return
        try:
            if not wrap.winfo_exists():
                return
        except tk.TclError:
            return
        for ch in wrap.winfo_children():
            ch.destroy()
        try:
            rows = self.bridge.data_files()
        except Exception:
            rows = []
        for row in rows:
            if not row.get("present"):
                continue
            size = row.get("size", 0)
            if row["name"].endswith("/"):
                qty = "%d files" % size
            elif size >= 1024:
                qty = "%.1f KB" % (size / 1024.0)
            else:
                qty = "%d B" % size
            line = tk.Frame(wrap, bg=T.C_BG)
            line.pack(fill="x", pady=(0, self._u(3)))
            tk.Label(line, text=row["name"], bg=T.C_BG, fg=T.C_TEXT,
                     font=self._f(7.5, "semi"), anchor="w",
                     width=16).pack(side="left")
            tk.Label(line, text=qty, bg=T.C_BG, fg=T.C_MUTED,
                     font=self._f(7), anchor="w", width=8).pack(side="left")
            tk.Label(line, text=row["blurb"], bg=T.C_BG, fg=T.C_MUTED,
                     font=self._f(7), anchor="w", wraplength=self._u(150),
                     justify="left").pack(side="left", fill="x", expand=True)
        if not rows:
            tk.Label(wrap, text="Nothing written yet.", bg=T.C_BG,
                     fg=T.C_MUTED, font=self._f(7), anchor="w").pack(fill="x")

    def _forget_experience(self):
        try:
            ok = messagebox.askyesno(
                "Forget its whole life",
                "Erase every remembered moment, every milestone and "
                "first, the friend book, playdates and the treasury of traded lines? Den objects and "
                "paintings will stay, without their links to these memories. "
                "You can’t undo this.",
                parent=self.win)
        except tk.TclError:
            ok = False
        if ok:
            if not self.bridge.forget_experience():
                messagebox.showerror("Forget its whole life", "Couldn’t finish erasing memories. Check your data folder.",
                                     parent=self.win)

    def _view_system(self, parent):
        self._view_header(parent, "Desktop & System")
        self._section(parent, "Roaming ground")
        snap = self._snap()
        opts = [("auto", "Roam all")] + [
            (i, n) for i, n in enumerate(snap.get("monitors", []))]
        seg = Seg(parent, opts, "auto", self.bridge.set_monitor,
                  scale=self._scale, font=self._f(7.5))
        seg.pack(fill="x", padx=self._u(14))
        self._w["seg_monitor"] = seg
        self._w["monitors"] = snap.get("monitors", [])
        self._muted(parent, "Pin Dïffy to one display or let it roam "
                            "your whole desktop.", pady=(self._u(4), 0))

        self._section(parent, "Frame rate")
        frow = tk.Frame(parent, bg=T.C_BG)
        frow.pack(fill="x", padx=self._u(14))
        fseg = Seg(frow, [(f, f"{f} fps") for f in FPS_TARGETS],
                   60, self.bridge.set_fps,
                   scale=self._scale, font=self._f(8))
        fseg.pack(side="left")
        self._w["seg_fps"] = fseg
        self._w["fps_meas"] = tk.Label(frow, text="", bg=T.C_BG,
                                       fg=T.C_MUTED, font=self._f(7.5))
        self._w["fps_meas"].pack(side="left", padx=(self._u(10), 0))

        self._section(parent, "Behavior")
        self._toggle_row(parent, "Hide on fullscreen",
                         "Steps aside for games & presentations",
                         "hfs", self.bridge.toggle_hide_on_fullscreen)
        self._toggle_row(parent, "Launch on login",
                         "Start Dïffy with Windows",
                         "autostart", self.bridge.toggle_autostart)

        self._section(parent, "Developer")
        self._toggle_row(parent, "Debug mode",
                         "Console + reticles + telemetry marks",
                         "debug_mode", self.bridge.toggle_debug_mode)
        self._link_row(parent, "Open debug console",
                       self.bridge.open_debug)
        self._toggle_row(parent, "Focus reticles",
                         "Colored rings at whatever Dïffy is attending",
                         "debug_marks", self.bridge.toggle_debug_marks)
        self._toggle_row(parent, "Debug overlay",
                         "Developer frame & telemetry marks",
                         "debug", self.bridge.toggle_debug)

        self._section(parent, "Files")
        self._link_row(parent, "Open config folder",
                       self.bridge.open_config_folder)
        self._link_row(parent, "Trail Studio — full editor",
                       lambda: self.bridge.open_trail_studio())

    def _sync_system(self, s):
        seg = self._w.get("seg_monitor")
        if seg is not None:
            seg.set(s.get("monitor", "auto"))
        fseg = self._w.get("seg_fps")
        if fseg is not None:
            fseg.set(int(s.get("fps_target", 60)))
        fm = self._w.get("fps_meas")
        if fm is not None:
            m = s.get("fps_measured", 0.0)
            fm.configure(
                text=f"measured {m:.0f} fps" if m else "measuring…")
        for key, val in (("hfs", "hide_on_fullscreen"),
                         ("debug", "debug"),
                         ("debug_marks", "debug_marks"),
                         ("debug_mode", "debug_mode"),
                         ("autostart", "autostart")):
            sw = self._w.get(f"tog_{key}")
            if sw is not None:
                sw.set(s.get(val))
        # monitor list changed while open? rebuild the section honestly
        mons = s.get("monitors", [])
        if mons != self._w.get("monitors", mons):
            self._w["monitors"] = mons
            try:
                self._show("system")
            except Exception:
                pass
