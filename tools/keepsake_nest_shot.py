"""Capture the Nest Den page with made things and crystallized moments.

    python tools/keepsake_nest_shot.py

Writes docs/vitatrix_nest_den.png. Real Tk on the shared UIHost, a
throwaway fake bridge — no config is ever touched. The den state fed
to the page is the honest shape den_state() returns after a life with
one invention and two keepsakes.
"""
import sys
import time

sys.path.insert(0, ".")
from PIL import ImageGrab  # noqa: E402

from diffy.ui.control_nest import ControlNest  # noqa: E402
from diffy.ui.ui_host import UIHost  # noqa: E402

OUT = "docs/vitatrix_nest_den.png"


class Bridge:
    can_revert_surprise = False

    def __init__(self):
        self._ver = 1

    def get(self, dotted, default=None):
        return default

    def version(self):
        return self._ver

    def snapshot(self):
        return {"creature": {"adopted": True, "name": "Momo",
                             "species": "piv"}}

    def _noop(self, *a, **k):
        return True

    def den_state(self):
        return {
            "enabled": True, "open": True, "form": None,
            "state": "home", "assembled": False, "pieces": 2,
            "expeditions": True,
            "inventions": [{
                "blueprint": "constellation_vessel",
                "story": "Made in its first week by Momo the piv, "
                         "after the lines you traded back and forth. "
                         "Mostly crystal, soft-edged, carrying a line "
                         "your hand once drew.",
                "age": "4 days old"}],
            "apprentice": {
                "key": "zi", "name": "Zi", "here": True, "stage": 2,
                "stage_phrase": "lending small hands",
                "watched": ["making", "line-work"],
                "harvests": 2, "assists": 1, "fumbles": 3,
                "arrived": 0.0},
            "keepsakes": [
                {"kid": "keep_1", "kind": "duet",
                 "phrase": "a keepsake of the lines you traded back "
                           "and forth",
                 "age": "3 days old", "shown": True},
                {"kid": "keep_2", "kind": "homecoming",
                 "phrase": "a keepsake of the times you came back",
                 "age": "a day old", "shown": False}],
        }

    def den_forms(self):
        return []

    set_den_enabled = set_den_open = set_den_expeditions = _noop
    set_den_form = den_reset = den_replay_meet = _noop
    discard_keepsake = _noop


def main():
    host = UIHost()
    bridge = Bridge()
    nest = ControlNest(bridge, host)
    nest.open_window(anchor=(700, 400))
    nest._show("den")
    try:
        nest.win.attributes("-alpha", 1.0)
    except Exception:
        pass
    now = time.perf_counter()
    for i in range(30):                     # let syncs settle
        host.pump(now + i * 0.02)
        if host.root is not None:
            host.root.update()
    win = nest.win
    win.update()
    # scroll the den page low enough to show the keepsake section
    try:
        nest._canvas.yview_moveto(0.55)
        win.update()
    except Exception:
        pass
    wx0, wy0 = win.winfo_rootx(), win.winfo_rooty()
    ww, wh = win.winfo_width(), win.winfo_height()
    ImageGrab.grab(bbox=(wx0, wy0, wx0 + ww, wy0 + wh)).save(OUT)
    print("saved", OUT, "(%dx%d)" % (ww, wh))
    try:
        nest.close_window(interact=False)
    except Exception:
        pass


if __name__ == "__main__":
    main()
