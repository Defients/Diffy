"""Screenshot the Nest curiosity/stardust views + Curiosity Inspector.

    python tools/nest_shots.py

Writes docs/shots/nest_curiosity.png, docs/shots/nest_stardust.png and
docs/shots/curiosity_inspector.png. Real Tk windows on the shared
UIHost, grabbed with PIL ImageGrab; tall views are captured in
scrollable pieces and stitched. A throwaway fake bridge supplies every
snapshot — no config file is ever touched. The inspector shot is fed by
a real CuriosityEngine run for a few simulated seconds (a new window +
a number jump), so every section carries honest content.

Tools/ may use PIL; diffy/ itself never does.
"""

from __future__ import annotations

import sys
import time

sys.path.insert(0, ".")
from PIL import Image, ImageGrab  # noqa: E402

from diffy.curiosity.engine import CuriosityEngine  # noqa: E402
from diffy.curiosity.settings import normalize_curiosity  # noqa: E402
from diffy.stardust.settings import normalize_stardust  # noqa: E402
from diffy.ui.control_nest import ControlNest  # noqa: E402
from diffy.ui.curiosity_inspector import CuriosityInspector  # noqa: E402
from diffy.ui.ui_host import UIHost  # noqa: E402

OUT = "docs/shots"
ANCHOR = (700, 500)


class Bridge:
    """Minimal bridge surface the two UIs actually touch."""

    can_revert_surprise = False

    def __init__(self, snap, inspector_data=None):
        self.snap = snap
        self.inspector_data = inspector_data or {}
        self._ver = 1

    def get(self, dotted, default=None):
        node = self.snap
        for p in str(dotted).split("."):
            if not isinstance(node, dict):
                return default
            node = node.get(p)
        return default if node is None else node

    def version(self):
        return self._ver

    def snapshot(self):
        return dict(self.snap)

    def _noop(self, *a, **k):
        return True

    # every setter the views may call
    set_curiosity = preview_curiosity = commit_curiosity = _noop
    apply_curiosity_preset = _noop
    curiosity_feedback = _noop
    add_curiosity_exclusion_app = _noop
    remove_curiosity_exclusion = _noop
    set_stardust = preview_stardust = commit_stardust = _noop
    stardust_preview = _noop
    open_curiosity_inspector = _noop

    def curiosity_inspector(self):
        return dict(self.inspector_data)


def _curiosity_snap():
    cur = normalize_curiosity({
        "screen": {"watch": True, "numbers": True, "in_games": False},
        "exclusions": {"apps": ["obsidian.exe", "spotify.exe"],
                       "regions": [[120, 120, 760, 320]]},
    })
    cur["status"] = "Curious about magnitude (investigate)."
    sd = normalize_stardust({})
    sd["stats"] = {"live": 184, "cap": 320, "residue": 2,
                   "constellations": 1, "render_ms_avg": 2.3,
                   "emitted_per_s": 41.0}
    return {"curiosity": cur, "stardust": sd,
            "journal_enabled": False, "reduce_motion": "auto"}


def _pump(host, n=4):
    now = time.perf_counter()
    for i in range(n):
        host.pump(now + i * 0.02)
        if host.root is not None:
            host.root.update()       # unregistered clients still render


def _grab_window(win, canvas, inner, path):
    """Grab the toplevel; when the scrollable content exceeds what the
    screen shows, stitch scroll-position pieces of the canvas column.

    The window is moved to y=0 and grown to full content height first;
    only rows inside the physical screen are grab-able, so each piece
    is clamped to the on-screen canvas rect."""
    win.update()
    need = inner.winfo_reqheight()
    wx0, wy0 = win.winfo_rootx(), win.winfo_rooty()
    ww, wh = win.winfo_width(), win.winfo_height()
    cx0, cy0 = canvas.winfo_rootx(), canvas.winfo_rooty()
    cw, ch = canvas.winfo_width(), canvas.winfo_height()
    chrome_h = cy0 - wy0
    footer_h = max(0, (wy0 + wh) - (cy0 + ch))
    screen_h = win.winfo_screenheight()
    if need <= ch + 4:
        ImageGrab.grab(bbox=(wx0, wy0, wx0 + ww,
                             wy0 + wh)).save(path)
        print(f"  {path}  ({ww}x{wh})")
        return
    # grow the window so the canvas shows as much content as the screen
    # allows, then stitch scroll pieces of the canvas column
    win.geometry(f"{ww}x{need + chrome_h + footer_h}{wx0:+d}{0:+d}")
    win.update()
    cx0, cy0 = canvas.winfo_rootx(), canvas.winfo_rooty()
    cw, ch = canvas.winfo_width(), canvas.winfo_height()
    vis = max(1, min(ch, screen_h - cy0))
    chrome = ImageGrab.grab(bbox=(cx0, 0, cx0 + cw, cy0))
    pieces = []
    seen = 0
    while seen < need:
        step = min(vis, need - seen)
        canvas.yview_moveto(seen / need)
        win.update()
        time.sleep(0.05)
        img = ImageGrab.grab(bbox=(cx0, cy0, cx0 + cw, cy0 + vis))
        if step < vis:
            img = img.crop((0, vis - step, cw, vis))
        pieces.append(img)
        seen += step
    parts = [chrome] + pieces
    out = Image.new("RGB", (cw, sum(p.height for p in parts)))
    y = 0
    for p in parts:
        out.paste(p, (0, y))
        y += p.height
    out.save(path)
    print(f"  {path}  ({cw}x{out.height}, stitched)")


def _canvas_inner(canvas):
    """The frame embedded in a scrollable canvas (single window item)."""
    ids = canvas.find_all()
    return canvas.nametowidget(canvas.itemcget(ids[0], "window"))


def _nest_view_shot(host, bridge, view, path):
    nest = ControlNest(bridge, host)
    nest.open_window(anchor=ANCHOR)
    nest._show(view)
    try:
        nest.win.attributes("-alpha", 1.0)   # skip the open fade
    except Exception:
        pass
    _pump(host)
    canvas = nest._canvas
    inner = _canvas_inner(canvas)
    _grab_window(nest.win, canvas, inner, path)
    nest.close_window(interact=False)


def _run_engine_for_inspector():
    """A few simulated seconds: new window appears, a number jumps —
    enough to populate every inspector section honestly."""
    now = [0.0]
    settings = normalize_curiosity({
        "screen": {"watch": True, "numbers": True},
        "learning": True, "journal": True,
    })
    eng = CuriosityEngine(lambda: settings, clock=lambda: now[0],
                          seed=5)
    base = [(100, 100, 900, 700)]
    for i in range(140):
        now[0] = i * 0.1
        windows = base + ([(1100, 200, 1600, 600)] if now[0] >= 2.0
                          else [])
        if now[0] < 4.0:
            words = [("100", (500, 300, 60, 24))]
        elif now[0] < 12.0:
            words = [("2,100", (500, 300, 80, 24))]
        else:
            words = [("2,140", (500, 300, 80, 24))]
        events = eng.tick(
            now[0], cursor=(1900, 900), cursor_vel=(0.0, 0.0),
            creature_pos=(120, 900), windows=windows,
            focused=windows[0], own_rects=[], foreground_app=None,
            brain_state="wander", brain_busy=False, energy=0.8,
            user_idle_s=60.0, focus_mode=False, game_live=False,
            covered=False, reduced_motion=False, ocr_words=words)
        for e in events:
            if e.topic == "INVESTIGATE_START":
                eng.investigation_done(now[0] + 1.5, "arrived")
    target = eng.director.target
    if target is not None:
        eng.feedback("more", target.cid)
    data = eng.inspector()
    data["sampler"] = {"fps": 1.4, "capture_ms_avg": 42.0,
                       "duty": 0.021, "status": "ok"}
    data["ocr"] = {"status": "ok", "queued": 0, "in_flight": False,
                   "latency_ms": 39.5, "reads_min": 6}
    data["stardust"] = {"live": 184, "cap": 320, "residue": 2,
                        "constellations": 1, "render_ms_avg": 2.3,
                        "emitted_per_s": 41.0}
    data["persist"] = False
    return data


def main():
    host = UIHost()
    try:
        bridge = Bridge(_curiosity_snap())
        _nest_view_shot(host, bridge, "curiosity",
                        f"{OUT}/nest_curiosity.png")
        _nest_view_shot(host, bridge, "stardust",
                        f"{OUT}/nest_stardust.png")

        data = _run_engine_for_inspector()
        bridge = Bridge(_curiosity_snap(), inspector_data=data)
        insp = CuriosityInspector(host, bridge)
        host.register(insp)
        insp.open()
        _pump(host)
        canvas = insp._canvas
        inner = _canvas_inner(canvas)
        _grab_window(insp.window, canvas, inner,
                     f"{OUT}/curiosity_inspector.png")
        insp.close_window()
    finally:
        host.shutdown()


if __name__ == "__main__":
    main()
