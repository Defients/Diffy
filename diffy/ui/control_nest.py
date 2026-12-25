"""The Nest — Diffy's persistent living control center (V1.6).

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
from .trail_studio import _rgb_to_photoimage

log = logging.getLogger("diffy.ui.nest")

PANEL_W = 384          # logical px at 96 dpi — scaled by monitor DPI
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
MIN_H = 240
HOME_VIEW = "home"
# Four primary hubs (Strategy B): every view belongs to exactly one hub,
# every hub is reachable in one click from home, and each sub-page keeps
# its siblings one click away through the Seg nav — no dead-end link
# pages, no routing-only views.
NAV_GROUPS = (
    ("creature", "Creature", T.GLYPHS["body"],
     "size · trails · movement",
     (("body", "Body"), ("trails", "Trails"),
      ("stardust", "Stardust"), ("move", "Movement"),
      ("playground", "Playground"))),
    ("den", "The Den", T.GLYPHS["den"],
     "home · forms · the toy",
     (("den", "Den"),)),
    ("senses", "Senses & Awareness", T.GLYPHS["eye"],
     "perception · noticing",
     (("perception", "Perception"), ("awareness", "Noticing"),
      ("curiosity", "Curiosity"))),
    ("mind", "Mind & Voice", T.GLYPHS["mind"],
     "personality · voice · conversation",
     (("persona", "Personality"), ("voice", "Voice & presence"),
      ("intelligence", "Conversation & memory"))),
    ("system", "Journal & System", T.GLYPHS["system"],
     "entries · desktop · files",
     (("journal", "Journal"), ("trust", "Trust"),
      ("system", "Desktop & system"))),
)
# view id -> (hub id, hub title, sub-tab list)
SUB_NAV = {sub: (gid, title, subs)
           for gid, title, _g, _d, subs in NAV_GROUPS
           for sub, _label in subs}
# home grid cards: (landing view, hub title, glyph, blurb)
HUBS = tuple((subs[0][0], title, glyph, blurb)
             for _gid, title, glyph, blurb, subs in NAV_GROUPS)
# pre-hub view ids absorbed by the reorganization — kept so old
# callers land somewhere sensible instead of a blank panel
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
MODE_GLYPHS = {"roam": T.GLYPHS["roam"], "play": T.GLYPHS["play_mode"],
               "focus": T.GLYPHS["focus"], "rest": T.GLYPHS["sleep"]}


def _wheel_chain(widget, canvas):
    """Bind mouse-wheel scrolling on a widget + all current children."""
    def _w(e):
        canvas.yview_scroll(int(-e.delta / 120), "units")
        return "break"
    widget.bind("<MouseWheel>", _w)
    for ch in widget.winfo_children():
        _wheel_chain(ch, canvas)


# ---------------------------------------------------------------------------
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
        self._placed = False
        self._shell = None
        self._canvas = None
        self._scrollbar = None
        # dynamic widget refs (rebuilt per view)
        self._w = {}
        self._pv_rast = None
        self._pv_photo = None
        self._last_snap = None
        self._surprise_info = None
        self._playground = None

    # ------------------------------------------------------------ units
    def _u(self, px: float) -> int:
        """Logical px -> physical px for the current monitor DPI."""
        return int(round(px * self._scale))

    def _f(self, pt: float, weight: str = "normal"):
        fam = T.FONT_SEMI if weight == "semi" else T.FONT_MAIN
        # negative size = pixels; scale pt->px by monitor dpi
        px = max(7, int(round(pt * self._scale * 96.0 / 72.0)))
        return (fam, -px)

    # -------------------------------------------------------- lifecycle
    @property
    def is_open(self) -> bool:
        return bool(self._is_open and self.win is not None)

    def hwnd(self) -> int:
        return frame_hwnd(self.win)

    def _tk_died(self):
        self._is_open = False
        self._playground = None
        self._w = {}
        self._pv_photo = None
        self._shell = None
        w, self.win = self.win, None
        if w is not None:
            try:
                w.destroy()          # never leave a ghost panel behind
            except Exception:
                pass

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
        self._scale = nw.dpi_for_point(*self._anchor) / 96.0 \
            if hasattr(nw, "dpi_for_point") else 1.0

        self.win, self._shell = toplevel(
            root, on_close=lambda: self.close_window(interact=False),
            on_escape=self.close_window)
        w = self.win
        self._configure_ttk_styles()

        self._placed = False
        self._had_fg = False
        self._fg_lost_t = 0.0
        self._btn_prev = nw.mouse_buttons_down()
        self._reduced_motion = None      # re-read the pref each open
        try:
            self._show(HOME_VIEW)    # positions the (still hidden) window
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
            w.after(60, self._claim_foreground)
        except tk.TclError:
            pass
        self._start_fade()
        log.info("Nest opened @%s scale=%.2f", self._anchor, self._scale)

    def _configure_ttk_styles(self):
        """The shared CosmoTech theme is installed once on the UIHost
        root; the Nest only re-asserts the DPI-scaled slider thumb."""
        try:
            install(self.win)
            st = ttk.Style(self.win)
            st.configure("Horizontal.TScale",
                         sliderthickness=self._u(14))
        except Exception:
            pass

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

    def _position(self, w, keep=False):
        """Measure content, then place via work-area math (physical px).

        keep=True preserves a user-dragged position (view swaps rebuild
        content); the rect is just re-fitted and clamped into the work
        area under it. keep=False anchors at the tray interaction point.
        """
        try:
            w.update_idletasks()
        except tk.TclError:
            return
        pw = self._u(PANEL_W)
        ph = max(self._u(MIN_H), int(w.winfo_reqheight()))
        margin = self._u(10)
        ref = (w.winfo_x(), w.winfo_y()) if keep else self._anchor
        _mon, work = nw.monitor_work_area(*ref)
        # cap height to the work area so low-res displays stay usable
        max_h = max(self._u(MIN_H), work[3] - work[1] - 2 * margin)
        if ph > max_h:
            ph = max_h
        if keep:
            x, y = nw.clamp_inside(work, w.winfo_x(), w.winfo_y(), pw, ph)
        else:
            x, y = nw.place_for_cursor(self._anchor, pw, ph, margin=margin)
        w.geometry(f"{pw}x{ph}{x:+d}{y:+d}")
        self._placed = True

    def close_window(self, interact: bool = True):
        if not self._is_open and self.win is None:
            return
        self._is_open = False
        self._playground = None
        self._w = {}
        self._pv_photo = None
        self._shell = None
        self._placed = False
        self._fg_lost_t = 0.0
        self._btn_prev = 0
        self._anim = None
        self._exit_armed_until = 0.0
        if self.win is not None:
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
        if self._playground is not None and self.is_open:
            self._playground.tick(now)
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
    def _build_window_chrome(self, parent):
        hdr = tk.Frame(parent, bg=T.C_BG)
        hdr.pack(fill="x", padx=self._u(14), pady=(self._u(12), 0))
        mark = tk.Label(hdr, text=T.GLYPHS["diffy"], bg=T.C_BG,
                        fg=T.C_ACCENT_HI, font=self._f(15, "semi"))
        mark.pack(side="left", padx=(0, self._u(8)))
        titles = tk.Frame(hdr, bg=T.C_BG)
        titles.pack(side="left")
        lbl_title = tk.Label(titles, text=APP_NAME, bg=T.C_BG, fg=T.C_TEXT,
                             font=self._f(10.5, "semi"))
        lbl_title.pack(anchor="w")
        self._w["sub"] = tk.Label(titles, text="The Nest — living control",
                                  bg=T.C_BG, fg=T.C_MUTED, font=self._f(7.5))
        self._w["sub"].pack(anchor="w")
        self._w["companion"] = tk.Label(titles, text="", bg=T.C_BG, fg=T.C_CYAN,
                                        font=self._f(7), anchor="w")
        self._w["companion"].pack(anchor="w")
        # drag the undecorated panel by its header — every surface of it,
        # including the title labels themselves
        bind_drag(self.win,
                  (hdr, mark, titles, lbl_title, self._w["sub"]))

        self._w["btn_close"] = self._chrome_btn(hdr, T.GLYPHS["close"],
                                                self._on_close)
        self._w["btn_close"].pack(side="right")
        self._w["btn_pin"] = self._chrome_btn(
            hdr, T.GLYPHS["pin"], self._on_pin)
        self._w["btn_pin"].pack(side="right", padx=(0, self._u(4)))
        self._paint_pin()
        return hdr

    def _chrome_btn(self, parent, glyph, cmd):
        b = tk.Label(parent, text=glyph, bg=T.C_BG, fg=T.C_MUTED,
                     font=self._f(10), padx=self._u(6), pady=self._u(2),
                     cursor="hand2", takefocus=1,
                     highlightthickness=1, highlightbackground=T.C_BG,
                     highlightcolor=T.C_ACCENT)
        b.bind("<Button-1>", lambda _e: cmd())
        b.bind("<Return>", lambda _e: cmd())
        _hover(b, T.C_BG, T.C_CARD_HI)
        return b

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
        b = self._w.get("btn_pin")
        if b is None:
            return
        b.configure(fg=T.C_CYAN if self._pinned else T.C_MUTED)

    def _on_close(self):
        self.close_window()

    # ------------------------------------------------------------ views
    def _show(self, view: str):
        """Swap the content region to `view`; header+footer persist.

        Pack order matters: header (top) → divider → footer (bottom) →
        scrollable body (fill). The footer is packed *before* the body so
        it can never be squeezed out when the panel is height-capped.
        """
        self._playground = None
        view = VIEW_ALIASES.get(view, view)
        self._view = view
        shell = self._shell if self._shell is not None else self.win
        for ch in shell.winfo_children():
            ch.destroy()
        self._w = {}
        self._canvas = None
        self._scrollbar = None

        self._build_window_chrome(shell)
        tk.Frame(shell, bg=T.C_BORDER, height=1).pack(
            fill="x", padx=self._u(14), pady=(self._u(8), 0))
        self._build_footer(shell)

        body = self._scrollable(shell)
        if view == HOME_VIEW:
            self._build_home(body)
        else:
            builder = getattr(self, f"_view_{view}", None)
            if builder is not None:
                builder(body)
            nav = SUB_NAV.get(view)
            if nav is not None and "sub" in self._w:
                # breadcrumb — the panel always names its hub
                self._w["sub"].configure(text=nav[1])
        _wheel_chain(self._canvas, self._canvas)
        if self._scrollbar is not None:
            self._scrollbar.bind("<MouseWheel>", self._passthrough_wheel)

        # A Canvas never propagates its embedded frame's natural size —
        # without this the panel sits at MIN_H and every view scrolls,
        # which is exactly the ~950px forced-scroll Home defect. Request
        # the real content height; _position still caps to the work area
        # and the overlay scrollbar appears only when truly needed.
        if self._canvas is not None:
            try:
                shell.update_idletasks()
                need = body.winfo_reqheight()
                if need:
                    self._canvas.configure(height=need)
            except tk.TclError:
                pass

        self._seen_ver = -1
        self._sync_if_stale()
        # measure+place after rebuild so the panel hugs its content;
        # keep the current position when this was a mid-session rebuild
        self._position(self.win, keep=self._placed)

    def _scrollable(self, w) -> tk.Frame:
        """Canvas+inner frame with mouse-wheel support; returns content.

        The scrollbar *overlays* the canvas' right edge (place, not
        pack) so showing/hiding it never reflows content width — no
        rewrap jitter, no oscillation, no clipped-and-shifting rows.
        """
        wrap = tk.Frame(w, bg=T.C_BG)
        wrap.pack(fill="both", expand=True)
        canv = tk.Canvas(wrap, bg=T.C_BG, highlightthickness=0, bd=0)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=canv.yview,
                            style="Vertical.TScrollbar")
        canv.configure(yscrollcommand=vsb.set)
        canv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(canv, bg=T.C_BG)
        win_id = canv.create_window((0, 0), window=inner, anchor="nw")

        def _cfg(_e=None):
            canv.configure(scrollregion=canv.bbox("all"))
            canv.itemconfigure(win_id, width=canv.winfo_width())
        inner.bind("<Configure>", _cfg)
        canv.bind("<Configure>", lambda e: canv.itemconfigure(
            win_id, width=e.width))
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
        return inner

    def _section(self, parent, text):
        fr = tk.Frame(parent, bg=T.C_BG)
        fr.pack(fill="x", padx=self._u(14), pady=(self._u(12), self._u(6)))
        tk.Frame(fr, bg=T.C_ACCENT, width=3,
                 height=self._u(13)).pack(side="left",
                                          padx=(0, self._u(7)))
        tk.Label(fr, text=text.upper(), bg=T.C_BG, fg=T.C_ACCENT_HI,
                 font=self._f(8.5, "semi")).pack(side="left")
        return fr

    def _muted(self, parent, text, pady=(0, 0)):
        lb = tk.Label(parent, text=text, bg=T.C_BG, fg=T.C_MUTED,
                      font=self._f(7.5), anchor="w", justify="left",
                      wraplength=self._u(PANEL_W - 40))
        lb.pack(fill="x", padx=self._u(14), pady=pady)
        return lb

    # ------------------------------------------------------------ HOME
    def _build_home(self, body):
        self._build_status_card(body)
        self._build_quick_actions(body)
        self._build_modes(body)
        self._build_categories(body)
        self._build_surprise(body)
        self._after_build_hooks(body)

    def _build_status_card(self, parent):
        card = tk.Frame(parent, bg=T.C_CARD,
                        highlightthickness=1,
                        highlightbackground=T.C_BORDER)
        card.pack(fill="x", padx=self._u(14), pady=(self._u(10), 0))
        inner = tk.Frame(card, bg=T.C_CARD)
        inner.pack(fill="x", padx=self._u(10), pady=self._u(8))

        pv = self._u(64)
        self._w["pv_canvas"] = tk.Canvas(
            inner, width=pv, height=pv, bg=T.C_CARD,
            highlightthickness=0, bd=0)
        self._w["pv_canvas"].pack(side="left", padx=(0, self._u(10)))
        if self._pv_rast is None:
            self._pv_rast = Rasterizer(64, res_scale=2, effects=2,
                                       trail=False)

        right = tk.Frame(inner, bg=T.C_CARD)
        right.pack(side="left", fill="both", expand=True)
        self._w["state"] = tk.Label(right, text="—", bg=T.C_CARD,
                                    fg=T.C_TEXT, font=self._f(10, "semi"),
                                    anchor="w")
        self._w["state"].pack(fill="x")
        self._w["substate"] = tk.Label(right, text="", bg=T.C_CARD,
                                       fg=T.C_MUTED, font=self._f(7.5),
                                       anchor="w")
        self._w["substate"].pack(fill="x")
        self._w["journal_preview"] = tk.Label(
            right, text="", bg=T.C_CARD, fg=T.C_CYAN, font=self._f(7.5),
            anchor="w", justify="left", wraplength=self._u(210),
            cursor="hand2")
        self._w["journal_preview"].pack(fill="x", pady=(self._u(2), self._u(6)))
        self._w["journal_preview"].bind("<Button-1>", lambda _e: self._show("journal"))

        self._w["bars"] = {}
        for key, label in (("energy", "Energy"), ("comfort", "Comfort"),
                           ("engagement", "Engaged")):
            row = tk.Frame(right, bg=T.C_CARD)
            row.pack(fill="x", pady=self._u(1))
            tk.Label(row, text=label, bg=T.C_CARD, fg=T.C_MUTED,
                     font=self._f(7), width=7,
                     anchor="w").pack(side="left")
            track = tk.Frame(row, bg=T.C_RAISED, height=self._u(5))
            track.pack(side="left", fill="x", expand=True,
                       padx=(self._u(6), 0), pady=self._u(3))
            track.pack_propagate(False)
            fill = tk.Frame(track, bg=T.C_CYAN)
            fill.place(relheight=1.0, relwidth=0.0)
            self._w["bars"][key] = fill

    def _build_quick_actions(self, parent):
        self._section(parent, "Quick actions")
        grid = tk.Frame(parent, bg=T.C_BG)
        grid.pack(fill="x", padx=self._u(14))
        grid.columnconfigure((0, 1), weight=1, uniform="qa")

        self._w["qa"] = {}
        actions = [
            ("pause", "Pause", "pause", self._act_pause),
            ("hide", "Hide", "eye", self._act_hide),
            ("trails", "Trails", "trails", self._act_trails),
            ("studio", "Trail Studio", "studio", self._act_studio),
        ]
        for i, (key, label, glyph, cmd) in enumerate(actions):
            b = tk.Label(grid, text="", bg=T.C_CARD, fg=T.C_TEXT,
                         font=self._f(8.5), cursor="hand2",
                         pady=self._u(8), takefocus=1,
                         highlightthickness=1,
                         highlightbackground=T.C_BORDER,
                         highlightcolor=T.C_ACCENT)
            b.grid(row=i // 2, column=i % 2, sticky="nsew",
                   padx=(0 if i % 2 == 0 else self._u(6), 0),
                   pady=(0, self._u(6)))
            b.bind("<Button-1>", lambda _e, c=cmd: c())
            b.bind("<Return>", lambda _e, c=cmd: c())
            b.bind("<space>", lambda _e, c=cmd: c())
            _hover(b, T.C_CARD, T.C_CARD_HI)
            self._w["qa"][key] = (b, label, glyph)

    def _act_pause(self):
        self.bridge.toggle_pause()
    def _act_hide(self):
        self.bridge.toggle_hidden()
    def _act_trails(self):
        self.bridge.toggle_trails()
    def _act_studio(self):
        self.bridge.open_trail_studio()

    def _build_modes(self, parent):
        self._section(parent, "Creature mode")
        # 2x2 uniform grid — a side-packed row of four Tiles overflows:
        # each requests ~160px (140px wrap + padding) against ~356px of
        # content width, so Focus/Rest clipped off the panel's right edge.
        grid = tk.Frame(parent, bg=T.C_BG)
        grid.pack(fill="x", padx=self._u(14))
        grid.columnconfigure((0, 1), weight=1, uniform="modes")
        self._w["modes"] = {}
        for i, name in enumerate(QUICK_MODE_NAMES):
            spec = QUICK_MODES[name]
            t = Tile(grid, MODE_GLYPHS.get(name, ""), spec["label"],
                     spec["desc"], lambda n=name: self._pick_mode(n),
                     scale=self._scale,
                     font_title=self._f(8.5, "semi"),
                     font_desc=self._f(6.8))
            t.grid(row=i // 2, column=i % 2, sticky="nsew",
                   padx=(0 if i % 2 == 0 else self._u(6), self._u(6)),
                   pady=(0, self._u(6)))
            self._w["modes"][name] = t
        self._muted(parent, "A live overlay — your personality is kept "
                            "safe underneath.", pady=(self._u(4), 0))

    def _pick_mode(self, name):
        self.bridge.set_quick_mode(name)

    def _build_categories(self, parent):
        """Four primary hubs as a 2x2 tile grid — one click from home."""
        self._section(parent, "Configure")
        grid = tk.Frame(parent, bg=T.C_BG)
        grid.pack(fill="x", padx=self._u(14))
        grid.columnconfigure((0, 1), weight=1, uniform="hubs")
        for i, (landing, title, glyph, blurb) in enumerate(HUBS):
            t = Tile(grid, glyph, title, blurb,
                     lambda v=landing: self._show(v),
                     scale=self._scale,
                     font_title=self._f(8.5, "semi"),
                     font_desc=self._f(6.8))
            t.grid(row=i // 2, column=i % 2, sticky="nsew",
                   padx=(0 if i % 2 == 0 else self._u(6), self._u(6)),
                   pady=(0, self._u(6)))

    def _passthrough_wheel(self, e):
        c = getattr(self, "_canvas", None)
        if c is not None:
            c.yview_scroll(int(-e.delta / 120), "units")
        return "break"

    def _build_surprise(self, parent):
        row = tk.Frame(parent, bg=T.C_BG)
        row.pack(fill="x", padx=self._u(14), pady=(self._u(8), 0))
        b = tk.Label(row, text=f"{T.GLYPHS['surprise']}  Surprise me",
                     bg=T.C_CARD, fg=T.C_ACCENT_HI, font=self._f(9, "semi"),
                     padx=self._u(10), pady=self._u(7), cursor="hand2",
                     takefocus=1, highlightthickness=1,
                     highlightbackground=T.C_BORDER,
                     highlightcolor=T.C_ACCENT)
        b.pack(side="left", fill="x", expand=True)
        b.bind("<Button-1>", lambda _e: self._do_surprise())
        b.bind("<Return>", lambda _e: self._do_surprise())
        _hover(b, T.C_CARD, T.C_CARD_HI)
        self._w["btn_revert"] = tk.Label(
            row, text="Revert", bg=T.C_CARD, fg=T.C_MUTED,
            font=self._f(9), padx=self._u(10), pady=self._u(7),
            cursor="hand2", takefocus=1,
            highlightthickness=1, highlightbackground=T.C_BORDER,
            highlightcolor=T.C_ACCENT)
        self._w["btn_revert"].bind("<Button-1>",
                                   lambda _e: self._do_revert())
        self._w["btn_revert"].bind("<Return>",
                                   lambda _e: self._do_revert())
        _hover(self._w["btn_revert"], T.C_CARD, T.C_CARD_HI)
        self._sync_surprise_row()

    def _do_surprise(self):
        try:
            self._surprise_info = self.bridge.surprise()
        except Exception as e:
            log.warning("surprise failed: %s", e)
        self._sync_surprise_row()
        self._refresh_all()

    def _do_revert(self):
        if self.bridge.revert_surprise():
            self._surprise_info = None
        self._sync_surprise_row()
        self._refresh_all()

    def _sync_surprise_row(self):
        b = self._w.get("btn_revert")
        if b is None:
            return
        if self.bridge.can_revert_surprise:
            b.pack(side="right", padx=(self._u(6), 0))
        else:
            b.pack_forget()

    def _after_build_hooks(self, body):
        """Bind mouse wheel anywhere inside the panel content (home has
        no scroll canvas on its own — nothing to wire then)."""
        if self._canvas is not None:
            _wheel_chain(body, self._canvas)

    # --------------------------------------------------------- footer
    def _build_footer(self, w):
        ftr = tk.Frame(w, bg=T.C_PANEL,
                       highlightthickness=1,
                       highlightbackground=T.C_BORDER)
        ftr.pack(fill="x", side="bottom")
        tk.Label(ftr, text=f"v{__version__}", bg=T.C_PANEL, fg=T.C_MUTED,
                 font=self._f(7.5)).pack(side="left", padx=self._u(12),
                                        pady=self._u(7))
        self._w["btn_exit"] = tk.Label(
            ftr, text="Exit Dïffy", bg=T.C_PANEL, fg=T.C_DANGER,
            font=self._f(8, "semi"), padx=self._u(8), pady=self._u(4),
            cursor="hand2", takefocus=1,
            highlightthickness=1, highlightbackground=T.C_PANEL,
            highlightcolor=T.C_ACCENT)
        self._w["btn_exit"].pack(side="right", padx=self._u(8))
        self._w["btn_exit"].bind("<Button-1>", lambda _e: self._on_exit())
        self._w["btn_exit"].bind("<Return>", lambda _e: self._on_exit())
        cfg = tk.Label(ftr, text="Config", bg=T.C_PANEL, fg=T.C_MUTED,
                       font=self._f(8), padx=self._u(8), pady=self._u(4),
                       cursor="hand2", takefocus=1,
                       highlightthickness=1, highlightbackground=T.C_PANEL,
                       highlightcolor=T.C_ACCENT)
        cfg.pack(side="right")
        cfg.bind("<Button-1>", lambda _e: self.bridge.open_config_folder())
        cfg.bind("<Return>", lambda _e: self.bridge.open_config_folder())
        _hover(cfg, T.C_PANEL, T.C_CARD_HI)
        chat = tk.Label(ftr, text="Chat", bg=T.C_PANEL, fg=T.C_ACCENT_HI,
                        font=self._f(8, "semi"), padx=self._u(8), pady=self._u(4),
                        cursor="hand2", takefocus=1, highlightthickness=1,
                        highlightbackground=T.C_PANEL, highlightcolor=T.C_ACCENT)
        chat.pack(side="right")
        chat.bind("<Button-1>", lambda _e: self._open_conversation())
        chat.bind("<Return>", lambda _e: self._open_conversation())
        chat.bind("<space>", lambda _e: self._open_conversation())
        self._w["btn_chat"] = chat
        _hover(chat, T.C_PANEL, T.C_CARD_HI)
        journal = tk.Label(ftr, text="Journal", bg=T.C_PANEL, fg=T.C_ACCENT_HI,
                           font=self._f(8, "semi"), padx=self._u(8), pady=self._u(4),
                           cursor="hand2", takefocus=1, highlightthickness=1,
                           highlightbackground=T.C_PANEL, highlightcolor=T.C_ACCENT)
        journal.pack(side="right")
        journal.bind("<Button-1>", lambda _e: self._show("journal"))
        journal.bind("<Return>", lambda _e: self._show("journal"))
        journal.bind("<space>", lambda _e: self._show("journal"))
        _hover(journal, T.C_PANEL, T.C_CARD_HI)
        if self._view != HOME_VIEW:
            back = tk.Label(ftr, text=f"{T.GLYPHS['back']} Back",
                            bg=T.C_PANEL, fg=T.C_CYAN, font=self._f(8, "semi"),
                            padx=self._u(8), pady=self._u(4),
                            cursor="hand2", takefocus=1,
                            highlightthickness=1,
                            highlightbackground=T.C_PANEL,
                            highlightcolor=T.C_ACCENT)
            back.pack(side="left")
            back.bind("<Button-1>", lambda _e: self._show(HOME_VIEW))
            back.bind("<Return>", lambda _e: self._show(HOME_VIEW))
            _hover(back, T.C_PANEL, T.C_CARD_HI)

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
            b.configure(
                text="Confirm exit?" if armed else "Exit Dïffy",
                fg="#FFFFFF" if armed else T.C_DANGER,
                bg=T.C_DANGER if armed else T.C_PANEL)

    # ------------------------------------------------------------ sync
    def _sync_home(self, s):
        if not self.is_open:
            return
        w = self._w
        if "state" in w:
            st = s.get("state_label", "—")
            if s.get("paused"):
                st = "Paused"
            elif s.get("hidden"):
                st = "Hidden"
            w["state"].configure(text=st)
            mode = s.get("quick_mode", "roam")
            sub = []
            if mode != "roam":
                sub.append(f"mode: {mode}")
            if s.get("fps_measured"):
                sub.append(f"{s['fps_measured']:.0f} fps")
            w["substate"].configure(text=" · ".join(sub))
            if "journal_preview" in w:
                w["journal_preview"].configure(text=s.get("journal_preview") or "")
            if "companion" in w:
                w["companion"].configure(text=s.get("companion_status", ""))
        ctx = s.get("ctx") or {}
        for k, fill in w.get("bars", {}).items():
            fill.place(relwidth=float(ctx.get(k, 0.0) if ctx else 0.0))
        qa = w.get("qa", {})
        if "pause" in qa:
            b, _, _g = qa["pause"]
            b.configure(text=("▶  Resume" if s.get("paused")
                              else "⏸  Pause"))
        if "hide" in qa:
            b, _, _g = qa["hide"]
            b.configure(text=("◉  Show" if s.get("hidden")
                              else "◉  Hide"))
        if "trails" in qa:
            b, _, _g = qa["trails"]
            on = s.get("trails_enabled")
            b.configure(text=("✦  Trails on" if on else "✦  Trails off"),
                        fg=T.C_CYAN if on else T.C_MUTED)
        if "studio" in qa:
            b, _, _g = qa["studio"]
            b.configure(text="▤  Trail Studio")
        for name, t in w.get("modes", {}).items():
            t.set(name == s.get("quick_mode"))

    def _tick_status(self):
        s = self._snap()
        self._last_snap = s
        self._sync_home(s)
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
        """Live creature portrait — one small raster from the real sim
        snapshot, fitted to the card. Not a second simulation."""
        canv = self._w.get("pv_canvas")
        if canv is None or self._pv_rast is None:
            return
        app = self.bridge.app
        if app is None or app.sim is None:
            return
        try:
            snap = dict(app.sim.snapshot())
        except Exception:
            return
        pv = 64
        try:
            br = max(float(snap.get("body_radius", 20.0)), 8.0)
            k = (pv * 0.36) / (br * 1.74)     # fit ring+core into card
            c = np.asarray(snap["center"], dtype=np.float32)
            snap["pos"] = (np.asarray(snap["pos"]) - c) * k + pv / 2.0
            snap["vel"] = np.asarray(snap["vel"]) * k
            snap["center"] = np.array([pv / 2.0, pv / 2.0],
                                      dtype=np.float32)
            snap["radius"] = np.asarray(snap["radius"]) * k
            self._pv_rast.set_theme(
                str(app.cfg.get("render.theme", "cosmos")))
            self._pv_rast.opacity = float(
                getattr(app.raster, "opacity", 0.92))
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
            canv.delete("all")
            canv.create_image(0, 0, anchor="nw", image=self._pv_photo)
        except Exception:
            pass

    # ------------------------------------------------------------ pages
    def _view_header(self, parent, title, sub=""):
        fr = tk.Frame(parent, bg=T.C_BG)
        fr.pack(fill="x", padx=self._u(14), pady=(self._u(10), 0))
        tk.Label(fr, text=title, bg=T.C_BG, fg=T.C_TEXT,
                 font=self._f(11, "semi"), anchor="w").pack(side="left")
        if sub:
            tk.Label(fr, text=sub, bg=T.C_BG, fg=T.C_MUTED,
                     font=self._f(7.5), anchor="w").pack(
                side="left", padx=(self._u(8), 0), pady=(self._u(3), 0))

    def _toggle_row(self, parent, title, desc, key, cmd):
        row = tk.Frame(parent, bg=T.C_CARD,
                       highlightthickness=1,
                       highlightbackground=T.C_BORDER)
        row.pack(fill="x", padx=self._u(14), pady=(0, self._u(5)))
        txts = tk.Frame(row, bg=T.C_CARD)
        txts.pack(side="left", fill="x", expand=True,
                  padx=self._u(10), pady=self._u(6))
        tl = tk.Label(txts, text=title, bg=T.C_CARD, fg=T.C_TEXT,
                      font=self._f(8.5, "semi"), anchor="w")
        tl.pack(fill="x")
        dl = None
        if desc:
            dl = tk.Label(txts, text=desc, bg=T.C_CARD, fg=T.C_MUTED,
                          font=self._f(7), anchor="w",
                          wraplength=self._u(230),
                          justify="left")
            dl.pack(fill="x")
        sw = Switch(row, on=False, command=lambda _o, c=cmd: c(),
                    scale=self._scale, bg=T.C_CARD)
        sw.pack(side="right", padx=self._u(10))
        self._w[f"tog_{key}"] = sw
        self._w[f"labels_{key}"] = (tl, dl)
        for wgt in (row, txts):
            wgt.bind("<Button-1>", lambda _e, c=cmd: c())
        return sw

    def _slider_row(self, parent, title, lo, hi, on_preview, on_commit,
                    fmt="{:.0%}", key=None, left=None, right=None):
        """One labelled LiveScale + live value readout — preview while
        dragging, commit (persist) on release. key stores the scale and
        label in _w for sync."""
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
                       on_commit=on_commit, length=self._u(220))
        sl.pack(side="left")
        vl = tk.Label(body, text="", bg=T.C_BG, fg=T.C_CYAN,
                      font=self._f(8, "semi"), width=6, anchor="w")
        vl.pack(side="left", padx=(self._u(8), 0))
        if key:
            self._w[f"scale_{key}"] = sl
            self._w[f"val_{key}"] = vl
            self._w[f"fmt_{key}"] = fmt
        return sl, vl

    def _sub_nav(self, parent, active):
        """Sibling sub-pages of the current hub — always one click away."""
        _gid, _title, subs = SUB_NAV[active]
        seg = Seg(parent, [(s, label) for s, label in subs], active,
                  self._show, scale=self._scale, font=self._f(7.5))
        seg.pack(fill="x", padx=self._u(14), pady=(self._u(4), 0))
        return seg

    def _link_row(self, parent, text, cmd):
        b = tk.Label(parent, text=f"{text}  {T.GLYPHS['fwd']}",
                     bg=T.C_BG, fg=T.C_CYAN, font=self._f(8.5, "semi"),
                     anchor="w", cursor="hand2", takefocus=1,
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
        self._muted(parent, "At Playful or Interactive intensity, draw one smooth loop around Dïffy, then hold the cursor still. It watches, then echoes your shape. Give it room and stay off the skin.")
        self._muted(parent, "After you: finish the loop, then retreat outward instead of pausing. Dïffy offers its own line and waits for your turn.")
        self._muted(parent, "A line traded well is remembered for the session. A later offer may bring it back, changed a little — echo it again and the melody drifts on.")
        self._muted(parent, "It asks: stay near and calm, and a comfortable Dïffy may fly a line of its own — or the one you share — then wait for your answer. Draw that contour back.")
        self._muted(parent, "Give me space: two slow outward pushes beside Dïffy, returning between them. It keeps its distance for 30 seconds. Beckon to invite it back sooner.")
        self._muted(parent, "Take it somewhere: hold the button on its skin, lift, and set it gently above a window's title bar. A calm set-down is a placement — it finds its feet on the ledge. A fling stays a throw.")
        self._muted(parent, "Remember this: circle a visible impression away from Dïffy's body, then pause. It relights the mark. A remembered line can sing and, when Dïffy is ready to play, give you another turn.")
        self._muted(parent, "It shows you: a comfortable Dïffy may fly to a mark, stand beside it, and glance between the light and you. Circle the beckoning mark to remember together — or let it go, and it politely drops the ask.")
        self._w["duet_line"] = self._muted(parent, "", pady=(self._u(4), 0))
        self._link_row(parent, "Advanced motion tuning in Trail Studio",
                       lambda: self.bridge.open_trail_studio())

    def _sync_move(self, s):
        line = self._w.get("duet_line")
        if line is not None:
            line.configure(text=s.get("duet_status") or "")
        for n, t in self._w.get("motion", {}).items():
            t.set(n == s.get("motion_style"))

    # ------------------------------------------- creature · the den
    def _view_den(self, parent):
        self._sub_nav(parent, "den")
        self._view_header(parent, "The Den",
                          "a home, not a menu — a small place that is "
                          "hers, where what she makes stays")
        self._toggle_row(
            parent, "The Den", "off means no den at all — no surface, "
            "no actors, no cost", "den_enabled",
            lambda: self.bridge.set_den_enabled(None))
        self._toggle_row(
            parent, "Open now", "the bounded room appears on a monitor "
            "edge — never over your work", "den_open",
            lambda: self.bridge.set_den_open(None))
        self._toggle_row(
            parent, "Make things while you're away",
            "she may go home on her own initiative and build while "
            "you are away — never during use, always in the ledger",
            "den_expeditions",
            lambda: self.bridge.set_den_expeditions(None))
        self._w["den_status"] = self._muted(
            parent, "", pady=(self._u(2), self._u(4)))

        self._section(parent, "Her form")
        self._w["den_form_copy"] = self._muted(
            parent, "try a temperament on — a form is a coat, not a cage. "
                    "The real choosing happens in the meeting, once, "
                    "and it keeps")
        grid = tk.Frame(parent, bg=T.C_BG)
        grid.pack(fill="x", padx=self._u(14), pady=(self._u(2), 0))
        grid.columnconfigure((0, 1), weight=1, uniform="forms")
        self._w["forms"] = {}
        forms = self.bridge.den_forms()
        for i, spec in enumerate(forms):
            t = Tile(grid, "", spec["name"], spec["blurb"],
                     lambda k=spec["id"]: self.bridge.set_den_form(k),
                     scale=self._scale,
                     font_title=self._f(9, "semi"),
                     font_desc=self._f(7))
            t.grid(row=i // 2, column=i % 2, sticky="nsew",
                   padx=(0 if i % 2 == 0 else self._u(6), self._u(6)),
                   pady=(0, self._u(6)))
            self._w["forms"][spec["id"]] = t
        none_tile = Tile(grid, "", "No form", "just herself, as configured",
                         lambda: self.bridge.set_den_form(None),
                         scale=self._scale,
                         font_title=self._f(9, "semi"),
                         font_desc=self._f(7))
        none_tile.grid(row=(len(forms) + 1) // 2, column=0, sticky="nsew",
                       padx=(0, self._u(6)), pady=(0, self._u(6)))
        self._w["forms"]["__none__"] = none_tile

        self._section(parent, "What she has made")
        self._w["den_made"] = self._muted(
            parent, "nothing yet — the things she makes will be "
                    "listed here, with the story each one tells")
        self._w["den_stories"] = []

        self._section(parent, "What the moments became")
        self._w["den_keepsakes"] = self._muted(
            parent, "no keepsakes yet — when a moment between you is "
                    "strong enough, it may crystallize into a small "
                    "object here at home")
        self._keepsake_rows = []

        self._section(parent, "The little one")
        self._w["den_apprentice"] = self._muted(
            parent, "none yet — dens that are lived in long enough "
                    "sometimes attract a small creature who moves in, "
                    "watches, and learns")

        self._section(parent, "The meeting")
        self._link_row(parent, "Watch the meeting again",
                       self.bridge.den_replay_meet)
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

    def _den_reset_confirm(self):
        # destructive-ish but reversible-in-spirit: the world forgets,
        # the meeting replays. One click confirms inline — no dialogs.
        self.bridge.den_reset()

    def _sync_den(self, s):
        try:
            st = self.bridge.den_state()
        except Exception:
            st = {}
        sw = self._w.get("tog_den_enabled")
        if sw is not None:
            sw.set(bool(st.get("enabled", False)))
        sw = self._w.get("tog_den_open")
        if sw is not None:
            sw.set(bool(st.get("open", False)))
        line = self._w.get("den_status")
        if line is not None:
            state = st.get("state", "closed")
            pieces = st.get("pieces", 0)
            if not st.get("enabled"):
                txt = "no den — the wide world is enough"
            elif state == "home":
                txt = ("she is home" +
                       (" — the toy is one thing now"
                        if st.get("assembled") else
                        f" — {pieces} pieces in the room"))
            elif state == "meet":
                txt = "the meeting is playing"
            elif state == "recall":
                txt = "she is on her way home"
            else:
                txt = "the den is closed"
            line.configure(text=txt)
        sw = self._w.get("tog_den_expeditions")
        if sw is not None:
            sw.set(bool(st.get("expeditions", True)))
        ap_line = self._w.get("den_apprentice")
        if ap_line is not None:
            ap = st.get("apprentice")
            if not ap:
                ap_line.configure(
                    text="none yet — dens that are lived in long enough "
                         "sometimes attract a small creature who moves "
                         "in, watches, and learns")
            else:
                name = ap.get("name") or "the little one"
                bits = ["%s lives here — %s" % (name,
                                                ap.get("stage_phrase") or
                                                "watching everything")]
                watched = ap.get("watched") or []
                if watched:
                    nice = {"line-work": "the lines you trade",
                            "making": "how things get made",
                            "play": "how games go",
                            "stillness": "the quiet of just being here"}
                    learned = ", ".join(nice.get(w, w) for w in watched[:3])
                    bits.append("he studies " + learned)
                harvests = int(ap.get("harvests") or 0)
                assists = int(ap.get("assists") or 0)
                fumbles = int(ap.get("fumbles") or 0)
                deeds = []
                if harvests:
                    deeds.append("%d vein%s worked" % (
                        harvests, "" if harvests == 1 else "s"))
                if assists:
                    deeds.append("%d build%s helped along" % (
                        assists, "" if assists == 1 else "s"))
                if deeds:
                    bits.append("so far: " + ", ".join(deeds))
                if fumbles:
                    bits.append("and %d small thing%s dropped, picked "
                                "straight back up" % (
                                    fumbles, "" if fumbles == 1 else "s"))
                ap_line.configure(text="\n".join(bits))
        made = self._w.get("den_made")
        if made is not None:
            invs = st.get("inventions") or []
            if not invs:
                made.configure(
                    text="nothing yet — the things she makes will be "
                         "listed here, with the story each one tells")
            else:
                lines = []
                for inv in invs[:6]:
                    blurb = {"weather_machine": "a weather machine",
                             "constellation_vessel":
                             "a constellation vessel",
                             "chime_column": "a chime column"}.get(
                                 inv.get("blueprint"), "a made thing")
                    age = inv.get("age") or ""
                    head = "\u25c6 " + blurb + (" — " + age if age else "")
                    story = inv.get("story")
                    lines.append(head + ("\n   " + story if story else ""))
                made.configure(text="\n".join(lines))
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
            if not ks:
                kline.configure(
                    text="no keepsakes yet — when a moment between you "
                         "is strong enough, it may crystallize into a "
                         "small object here at home")
            else:
                lines = []
                for k in ks[:8]:
                    head = "\u25c8 " + (k.get("phrase") or "a keepsake")
                    if k.get("age"):
                        head += " — " + k["age"]
                    lines.append(head)
                kline.configure(text="\n".join(lines))
                # the let-go affordance: one small honest button per
                # object. Owner-sovereign, immediate, no dialog — the
                # same inline-confirm spirit as the den reset.
                parent = kline.master
                for k in ks[:8]:
                    row = tk.Frame(parent, bg=T.C_BG)
                    row.pack(fill="x", pady=(self._u(1), 0),
                             after=kline)
                    kid = k.get("kid")
                    self._mini_btn(
                        row, "let go",
                        lambda kid=kid: self._let_go_keepsake(kid),
                        fg=T.C_MUTED).pack(side="right")
                    self._keepsake_rows.append(row)
        form = st.get("form")
        for k, t in self._w.get("forms", {}).items():
            t.set((k == "__none__" and form is None) or k == form)
        copy_lbl = self._w.get("den_form_copy")
        if copy_lbl is not None:
            c = (self._last_snap or {}).get("creature") or {}
            if c.get("adopted"):
                copy_lbl.configure(text=(
                    "%s is %s now — the coats are put away; "
                    "identity is not a costume" % (
                        c.get("name", "Dïffy"),
                        (c.get("species") or "").capitalize())))

    def _view_playground(self, parent):
        from .movement_playground import MovementPlayground
        self._sub_nav(parent, "playground")
        self._view_header(parent, "Movement playground")
        self._playground = MovementPlayground(
            parent, scale=self._scale,
            theme=str(self.bridge.get("render.theme", "cosmos")))
        self._playground.pack(fill="x", padx=self._u(14), pady=self._u(8))
        # A Canvas does not propagate its embedded frame's natural height.
        # Keep the stage and its controls together; _position still caps
        # the complete panel to the monitor work area on smaller displays.
        parent.update_idletasks()
        self._canvas.configure(height=parent.winfo_reqheight())

    # ----------------------------------- senses & awareness hub
    def _view_perception(self, parent):
        self._sub_nav(parent, "perception")
        self._view_header(parent, "Perception",
                          "What the creature can sense and do")
        self._toggle_row(parent, "Adaptive behavior",
                         "Felt-state modulation (energy, comfort, …)",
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
                          "Designed tendencies, not measurements")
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
        for row in self.bridge.trait_rows():
            self._muted(parent, f"{row['name']}: {row['value']:.0f}  (designed {row['baseline']:.0f})")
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
                        length=self._u(140))
        vsl.pack(side="left")
        self._w["voice_scale"] = vsl
        self._w["voice_pct"] = tk.Label(vrow, text="", bg=T.C_BG,
                                        fg=T.C_CYAN,
                                        font=self._f(8, "semi"), width=4)
        self._w["voice_pct"].pack(side="left", padx=(self._u(8), 0))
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
        vpct = self._w.get("voice_pct")
        if vpct is not None:
            vpct.configure(
                text=f"{int(round(float(s.get('voice_volume', 0.45)) * 100))}%")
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
        self._sub_nav(parent, "journal")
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
                       length=self._u(220))
        sl.pack(side="left")
        self._w["size_scale"] = sl
        self._w["size_pct"] = tk.Label(row, text="100%", bg=T.C_BG,
                                       fg=T.C_CYAN, font=self._f(9, "semi"),
                                       width=5)
        self._w["size_pct"].pack(side="left", padx=(self._u(8), 0))
        chips = tk.Frame(parent, bg=T.C_BG)
        chips.pack(fill="x", padx=self._u(14), pady=(self._u(6), 0))
        for label, val in SIZE_PRESET_CHIPS:
            b = tk.Label(chips, text=label, bg=T.C_CARD, fg=T.C_MUTED,
                         font=self._f(7.5), padx=self._u(8),
                         pady=self._u(4), cursor="hand2", takefocus=1,
                         highlightthickness=1,
                         highlightbackground=T.C_CARD,
                         highlightcolor=T.C_ACCENT)
            b.pack(side="left", padx=(0, self._u(4)))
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
            sw.pack(padx=self._u(4), pady=(self._u(4), self._u(2)))
            for hx in hexes:
                tk.Frame(sw, bg=hx, width=self._u(10),
                         height=self._u(16)).pack(side="left")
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
                        length=self._u(220))
        osl.pack(side="left")
        self._w["op_scale"] = osl
        self._w["op_pct"] = tk.Label(orow, text="", bg=T.C_BG,
                                     fg=T.C_CYAN, font=self._f(9, "semi"),
                                     width=5)
        self._w["op_pct"].pack(side="left", padx=(self._u(8), 0))

        self._toggle_row(parent, "Trails scale with body",
                         "Stroke widths follow creature size",
                         "match", self.bridge.toggle_match_trails)

    def _paint_theme_sel(self):
        cur = str(self.bridge.get("render.theme", "cosmos"))
        for n, c in self._w.get("themes", {}).items():
            try:
                c.configure(highlightbackground=(
                    T.C_ACCENT if n == cur else T.C_BORDER))
            except tk.TclError:
                pass

    def _sync_body(self, s):
        sl = self._w.get("size_scale")
        if sl is not None:
            sl.set(float(s.get("size", 1.0)))
        lbl = self._w.get("size_pct")
        if lbl is not None:
            lbl.configure(
                text=f"{int(round(float(s.get('size', 1.0)) * 100))}%")
        self._paint_theme_sel()
        seg = self._w.get("seg_fx")
        if seg is not None:
            seg.set(int(s.get("effects", 2)))
        osl = self._w.get("op_scale")
        if osl is not None:
            osl.set(float(s.get("opacity", 0.92)))
        op = self._w.get("op_pct")
        if op is not None:
            op.configure(
                text=f"{int(round(float(s.get('opacity', 0.92)) * 100))}%")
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
                        length=self._u(220))
        isl.pack(side="left")
        self._w["int_scale"] = isl
        self._w["int_pct"] = tk.Label(irow, text="", bg=T.C_BG,
                                      fg=T.C_CYAN, font=self._f(9, "semi"),
                                      width=5)
        self._w["int_pct"].pack(side="left", padx=(self._u(8), 0))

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
        ip = self._w.get("int_pct")
        if ip is not None:
            ip.configure(
                text=f"{float(s.get('trail_intensity', 0.85)):.2f}×")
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
            vl = self._w.get(f"val_sd_{key}")
            fmt = self._w.get(f"fmt_sd_{key}", "{:.0%}")
            if sl is not None:
                sl.set(float(sd.get(key, 0.0)))
            if vl is not None:
                vl.configure(text=fmt.format(float(sd.get(key, 0.0))))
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
            vl = self._w.get(f"val_{skey}")
            fmt = self._w.get(f"fmt_{skey}", "{:.0%}")
            v = float(cur.get(key, 0.0))
            if sl is not None:
                sl.set(v)
            if vl is not None:
                vl.configure(text=fmt.format(v))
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
            vl = self._w.get(f"val_cur_w_{key}")
            v = float(weights.get(key, 0.0))
            if sl is not None:
                sl.set(v)
            if vl is not None:
                vl.configure(text=f"{v:.0%}")
        sens = cur.get("sensitivity") or {}
        for key in CURIOSITY_SENS_LABELS:
            sl = self._w.get(f"scale_cur_s_{key}")
            vl = self._w.get(f"val_cur_s_{key}")
            v = float(sens.get(key, 0.0))
            if sl is not None:
                sl.set(v)
            if vl is not None:
                vl.configure(text=f"{v:.0%}")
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
    def _view_trust(self, parent):
        """The Trust Ledger — every permission and every file in one
        honest place. Mirrors, never copies: switches here are the same
        switches the owning pages flip, through the same bridge paths."""
        self._sub_nav(parent, "trust")
        self._view_header(parent, "Trust & permissions")
        self._muted(parent,
                    "Everything Dïffy may notice or keep, in one place. "
                    "These are the same switches the other pages flip — "
                    "there is no second copy of the truth.")

        # --- its own life: memory that observes nothing --------------
        self._section(parent, "Its own life")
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
        self._section(parent, "Who it is becoming")
        self._muted(parent, "the life it has lived leans its behavior — "
                            "a little, never much, and never backwards")
        self._drift_wrap = tk.Frame(parent, bg=T.C_BG)
        self._drift_wrap.pack(fill="x", padx=self._u(14))

        # --- what it may become ---------------------------------------
        self._section(parent, "What it may become")
        self._muted(parent, "a shared life ripens toward transformation — "
                            "never a clock, never a count, and never "
                            "without you")
        self._evo_wrap = tk.Frame(parent, bg=T.C_BG)
        self._evo_wrap.pack(fill="x", padx=self._u(14))

        # --- what it may do on its own --------------------------------
        self._section(parent, "What it may do on its own")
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
        self._toggle_row(parent, "Presentation mode",
                         "For streaming and recording: chat, journals, "
                         "inspectors and notices hide completely while it "
                         "holds. The creature performs on. End it from the "
                         "tray — the Nest itself is private and closes.",
                         "presentation", self.bridge.toggle_presentation)
        self._toggle_row(parent, "Capture window",
                         "A plain square window mirroring the creature, "
                         "for OBS window capture and virtual cameras — the "
                         "desktop overlay is invisible to them. Green "
                         "background keys out in your streaming software.",
                         "capture", self.bridge.toggle_capture)
        self._toggle_row(parent, "Audience events",
                         "Lets streaming tools on this PC ask the creature "
                         "to react — cheers, treats, pats — over a local "
                         "token-locked endpoint. Gestures only: no text, "
                         "no memory, no settings. Paced and finite.",
                         "events", self.bridge.toggle_events)
        self._w["events_token_row"] = self._muted(parent, "", pady=(self._u(2), 0))

        # capture layout chips — small reachability for the streaming
        # layout decisions: how big, keyed or solid, which corner.
        cap = tk.Frame(parent, bg=T.C_BG)
        cap.pack(fill="x", padx=self._u(14), pady=(self._u(3), 0))
        for label, kind, val in (
                ("320px", "size", 320), ("480px", "size", 480),
                ("640px", "size", 640),
                ("chroma", "background", "chroma"),
                ("charcoal", "background", "opaque"),
                ("↙", "position", "bottom-left"),
                ("↘", "position", "bottom-right"),
                ("↖", "position", "top-left"),
                ("↗", "position", "top-right")):
            b = tk.Label(cap, text=label, bg=T.C_CARD, fg=T.C_MUTED,
                         font=self._f(7), padx=self._u(6),
                         pady=self._u(3), cursor="hand2", takefocus=1,
                         highlightthickness=1,
                         highlightbackground=T.C_CARD,
                         highlightcolor=T.C_ACCENT)
            b.pack(side="left", padx=(0, self._u(3)))
            b.bind("<Button-1>",
                   lambda _e, k=kind, v=val: self._capture_chip(k, v))
            b.bind("<Return>",
                   lambda _e, k=kind, v=val: self._capture_chip(k, v))
            _hover(b, T.C_CARD, T.C_CARD_HI)
        self._w["trust_mind"] = self._muted(parent, "", pady=(self._u(4), 0))
        self._link_row(parent, "Conversation, screen text and memory live in Mind & Voice",
                       lambda: self._show("intelligence"))

        # --- what it keeps -------------------------------------------
        self._section(parent, "What it keeps")
        self._w["trust_files"] = self._muted(parent, "", pady=(0, self._u(2)))
        self._files_wrap = tk.Frame(parent, bg=T.C_BG)
        self._files_wrap.pack(fill="x", padx=self._u(14))
        self._link_row(parent, "Open the data folder", self.bridge.open_config_folder)

    def _capture_chip(self, kind, val):
        try:
            if kind == "size":
                self.bridge.set_capture_spec(size=val)
            elif kind == "background":
                self.bridge.set_capture_spec(background=val)
            else:
                self.bridge.set_capture_spec(position=val)
        except Exception:
            pass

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
        lbl = self._w.get("events_token_row")
        if lbl is not None:
            try:
                tok = self.bridge.events_token()
                if tok:
                    lbl.configure(
                        text=f"event token for your streaming tool: {tok}")
                elif s.get("events"):
                    lbl.configure(text="event token generates on first enable")
                else:
                    lbl.configure(text="")
            except Exception:
                pass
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
                    "The audition is coming." % c.get("name", "Dïffy")))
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
                     font=self._f(7), anchor="w",
                     justify="left", wraplength=self._u(300)).pack(
                         fill="x", pady=(0, self._u(2)))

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
            self._mini_btn(row, "not yet, after all",
                           self._decline_evolution,
                           fg=T.C_MUTED).pack(side="left")
            return
        # --- ripeness: the offer itself --------------------------------
        if data.get("ripe") and data.get("branch") in names:
            nm = names[data["branch"]]
            _lbl("It is ready to become %s — %s. This is permanent: "
                 "it will always have been both. When you are ready, "
                 "open the Den and watch — it will not happen without "
                 "you there." % (nm.get("name"), nm.get("epithet")),
                 fg=T.C_TEXT)
            row = tk.Frame(wrap, bg=T.C_BG)
            row.pack(fill="x", pady=(0, self._u(3)))
            self._consent_btn(row, data["branch"], nm)
            return
        # --- development short of ripeness: honest clues, never a bar -
        if clue == 2:
            _lbl("Something is gathering in it — you can feel it in "
                 "how it moves.")
        elif clue == 1:
            _lbl("Small shifts — a creature becoming more itself.")
        elif not attained:
            _lbl("No sign yet — becoming takes a shared life, "
                 "not a clock.")

    def _express_and_sync(self, branch):
        try:
            self.bridge.express_form(branch)
        except Exception:
            pass
        self._sync_trust_evolution()

    def _decline_evolution(self):
        try:
            self.bridge.decline_evolution()
        except Exception:
            pass
        self._sync_trust_evolution()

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
                self.bridge.consent_evolution(branch)
                self._sync_trust_evolution()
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
                self.win.after(4000, _disarm)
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
                "first, and the treasury of traded lines? The creature "
                "starts its life fresh — nothing can be restored.",
                parent=self.win)
        except tk.TclError:
            ok = False
        if ok:
            self.bridge.forget_experience()

    def _view_system(self, parent):
        self._sub_nav(parent, "system")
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
