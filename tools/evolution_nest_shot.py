"""Capture the Nest Trust page with the evolution offer live.

    python tools/evolution_nest_shot.py

Writes docs/vitatrix_nest_evolution.png. Real Tk on the shared UIHost,
a throwaway fake bridge — no config is ever touched. The evolution
state fed is the honest shape evolution_state() returns for a ripe
creature awaiting only consent.
"""
import sys
import time

sys.path.insert(0, ".")
from PIL import ImageGrab  # noqa: E402

from diffy.ui.control_nest import ControlNest  # noqa: E402
from diffy.ui.ui_host import UIHost  # noqa: E402

OUT = "docs/vitatrix_nest_evolution.png"


class Bridge:
    can_revert_surprise = False

    def get(self, dotted, default=None):
        return default

    def version(self):
        return 1

    def snapshot(self):
        return {"creature": {"adopted": True, "name": "Momo",
                             "species": "que"},
                "experience": {"enabled": True, "persist": True,
                               "stats": {"entries": 48, "milestones": 9}}}

    def evolution_state(self):
        return {"adopted": True, "species": "que",
                "attained": [], "expressed": None, "pending": None,
                "branch": "que.edge", "ripe": True, "mean": 0.88,
                "clue": 3,
                "names": {"que.edge": {"name": "Qir",
                                       "epithet": "the edge that never doubts"}}}

    def drift_data(self):
        return {"available": True, "rows": {
            "expressiveness": {"mult": 1.08, "count": 14,
                               "kinds": "duets and echoes"},
            "curiosity": {"mult": 1.05, "count": 9,
                          "kinds": "discoveries"}}}

    def experience_data(self):
        return {"enabled": True, "persist": True,
                "stats": {"entries": 48, "milestones": 9},
                "moments": []}

    def creature_data(self):
        return {"available": True, "adopted": True, "species": "que",
                "name": "Momo", "age_days": 19}

    def den_state(self):
        return {"enabled": True, "open": False, "expeditions": True}

    def data_files(self):
        return []

    def __getattr__(self, k):
        if k.startswith("__"):
            raise AttributeError(k)
        return lambda *a, **kw: True


def main():
    host = UIHost()
    bridge = Bridge()
    nest = ControlNest(bridge, host)
    nest.open_window(anchor=(700, 400))
    nest._show("trust")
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
    try:
        nest._canvas.yview_moveto(0.30)
        win.update()
        for i in range(6):
            host.pump(now + 1.0 + i * 0.02)
            if host.root is not None:
                host.root.update()
    except Exception:
        pass
    try:
        x = win.winfo_rootx()
        y = win.winfo_rooty()
        w = win.winfo_width()
        h = win.winfo_height()
        img = ImageGrab.grab((x, y, x + w, y + h))
        img.save(OUT)
        print("saved:", OUT, img.size)
    finally:
        try:
            nest.close()
        except Exception:
            pass
        try:
            host.root.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    main()
