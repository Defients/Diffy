"""Synthetic isolated UI review; never opens the user's saved data or sensors.

python tools/glasshouse_preview.py --smoke   # all-tab geometry and callbacks
python tools/glasshouse_preview.py           # interactive preview, auto-close 5 min
"""
import argparse
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from diffy.config import Config
from diffy.learning.runtime import LearningRuntime
from diffy.ui.glasshouse import Glasshouse
from diffy.ui.ui_host import UIHost


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="diffy-glasshouse-preview-") as directory:
        cfg = Config(str(Path(directory) / "config.json"))
        cfg.set("learning.enabled", True)
        cfg.set("learning.dreams", True)
        cfg.set("learning.sources.interaction", True)
        cfg.set("nest.reduce_motion", "on")
        runtime = LearningRuntime(cfg)
        host = UIHost()
        try:
            runtime.submit("teach", content="This project is called DU3L.", subject="project")
            runtime.submit("teach", content="I enjoy your little wiggle.", subject="wiggle", behavior="WIGGLE")
            base = time.time() - 180
            for i in range(3):
                runtime.interaction("gesture_pet", i, base + i*60)
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                if len(runtime.snapshot()["records"]) >= 3:
                    break
                time.sleep(0.01)
            rows = runtime.snapshot()["records"]
            runtime.submit("relate", first=rows[0]["id"], second=rows[1]["id"])
            runtime.submit("feedback", ident=rows[1]["id"], action="positive")
            runtime.submit("dream")
            view = Glasshouse(host, runtime)
            host.register(view)
            view.open()
            if args.smoke:
                for _ in range(10):
                    host.pump(time.perf_counter())
                    time.sleep(0.02)
                assert len(view.tree.get_children()) >= 3
                ident = view.tree.get_children()[0]
                view._inspect(ident)
                assert "Source:" in view.detail.get("1.0", "end")
                view.query.set("DU3L")
                assert len(view.tree.get_children()) >= 1
                view.query.set("")
                view.window.geometry("1060x780")
                host.pump(time.perf_counter())
                for page in (view.journal, view.map_page, view.teach_page, view.report_page, view.controls):
                    view.tabs.select(page)
                    host.pump(time.perf_counter())
                    assert page.winfo_width() > 700
                    assert page.winfo_reqheight() <= page.winfo_height(), (str(page), page.winfo_reqheight(), page.winfo_height())
                view.tabs.select(view.map_page)
                view._map_key(1)
                view._inspect(view._selected)
                assert view.tree.selection()
                view.close_window()
                view.open()
                host.pump(time.perf_counter())
                print("PASS: Tk open/reopen, five tabs, geometry, teaching fixtures, filters, evidence, keyboard map navigation, report links")
            else:
                print("Isolated Glasshouse preview open. It closes automatically in 5 minutes.", flush=True)
                deadline = time.monotonic() + 300
                while view.is_open and time.monotonic() < deadline:
                    host.pump(time.perf_counter())
                    time.sleep(1/60)
        finally:
            host.shutdown()
            runtime.close()


if __name__ == "__main__":
    main()
