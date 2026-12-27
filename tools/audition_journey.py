"""Windows Tk comparison smoke using temporary settings and real native calls.

Run python tools/audition_journey.py. This plays three quiet, non-musical
coos through the normal output, without changing system volume.
"""

from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "build" / "audition"


def exercise(folder):
    from PIL import ImageGrab
    from diffy.app import DiffyApp
    from diffy.config import Config
    from diffy.creature.species import SPECIES, channels
    from diffy.den.audition import CUES
    from diffy.platform_win import nest_window as nw
    from diffy.ui.cosmotech import frame_hwnd
    from diffy.voice import SR

    cfg = Config(str(folder / "config.json"))
    cfg.set("nest.pinned", True)
    cfg.set("nest.reduce_motion", "off")
    cfg.set("voice.volume", .2)
    cfg.set("mind.quiet_start", (time.localtime().tm_hour + 8) % 24)
    cfg.set("mind.quiet_end", (time.localtime().tm_hour + 9) % 24)
    app = DiffyApp(cfg, use_tray=False)
    errors = []

    def pump():
        app.ui_host.pump(time.perf_counter())
        root.update()
        assert not errors, errors

    def shot(label):
        root.update()
        assert nest.win.winfo_viewable()
        ImageGrab.grab(window=frame_hwnd(nest.win)).save(OUT / f"{label}.png")

    def open_view():
        assert app.bridge.open_companions()
        for _ in range(5):
            pump()
            time.sleep(.05)
        assert nest._audition
        return nest._audition

    try:
        with patch("diffy.platform_win.autostart.migrate_startup_entry"):
            app.setup()
        nest = app.nest
        root = app.ui_host.acquire_root()
        root.report_callback_exception = lambda _, e, tb: errors.append(e)
        rng = app.sim.rng.bit_generator.state
        name = app.creature.name
        counts = app.experience.counts.copy()
        demo = open_view()
        shot("start")
        assert not cfg.get("voice.enabled") and not app.voice.out.played
        for cue in CUES:
            demo.buttons[cue].invoke()
            assert demo.cue == cue and not demo.queue
            # Advance the UI clock without waiting for four full replays.
            for i in range(58):
                if demo.last is None:
                    break
                demo.tick(demo.last+.101)
                root.update_idletasks()
                if i == 12:
                    shot(cue + "-early")
            assert not demo.error and demo.last is None, demo.error
            assert all(s.response.steps > 0 for s in demo.stages.values())
            shot(cue)
        demo.stages["glim"].canvas.event_generate("<Button-1>", x=97, y=45)
        pump()
        assert demo.cue == "invite"
        assert len({tuple(s.response.target) for s in demo.stages.values()}) == 1
        # One complete flight through the normal Windows Tk pump.
        start = time.perf_counter()
        while demo.last is not None and time.perf_counter()-start < 15:
            pump()
            time.sleep(.01)
        assert not demo.error and demo.last is None
        assert all(s.response.steps for s in demo.stages.values())
        demo.reset()
        assert not cfg.get("den.enabled") and not app.creature.adopted
        assert not cfg.get("voice.enabled") and not app.voice.out.played
        assert app.creature.name == name and counts == app.experience.counts
        assert app.sim.rng.bit_generator.state == rng
        print("PASS cues, pointer, silent exploration, resident isolation", flush=True)
        demo.voice.invoke()
        assert cfg.get("voice.enabled") and not app.bridge.audition_hold(), demo.note["text"]
        with patch.object(app.voice.out, "play", wraps=app.voice.out.play) as play:
            demo.all.invoke()
            shot("listening")
            start = time.perf_counter()
            while demo.last is not None and time.perf_counter()-start < 8:
                pump()
                time.sleep(.01)
            assert not demo.error and app.voice.out.played == play.call_count == 3, demo.note["text"]
            with wave.open(str(OUT / "Que-Piv-Glim.wav"), "wb") as wav:
                wav.setparams((1, 2, SR, 0, "NONE", "not compressed"))
                for call in play.call_args_list:
                    wav.writeframes(call.args[0][44:] + bytes(round(.3*SR)*2))
        cfg.set("mind.quiet", True)
        demo.hear["que"].invoke()
        assert not demo.queue and "quiet" in demo.note["text"] and app.voice.out.played == 3
        cfg.set("mind.quiet", False)
        demo.voice.invoke()
        assert not cfg.get("voice.enabled")
        print("PASS three Windows calls and quiet mode", flush=True)
        nest._w["enable_preview"].invoke()
        pump()
        demo = nest._audition
        for key in SPECIES:
            nest._w["forms"][key].invoke()
            pump()
            assert cfg.get("den.form") == key and not app.creature.adopted
            assert app.sim.body.p.n_outer == SPECIES[key]["silhouette"]["n_outer"]
            assert (app.voice.timbre, app.curiosity.taste) == channels(key)
            assert app.raster.theme_name == SPECIES[key]["theme"]
        demo.buttons["explore"].invoke()
        for _ in range(30):
            demo.tick(demo.last+.101)
        shot("preview")
        nest._w["forms"]["glim"].invoke()
        assert cfg.get("den.form") is None and not app.creature.adopted
        assert app.sim.body.p.n_outer == 12 and not app.voice.timbre and not app.curiosity.taste
        nest._show("home")
        assert nest._audition is None and not demo.queue
        nest.close_window()
        cfg.set("nest.reduce_motion", "on")
        for dpi, height in ((144, 1200), (96, 490)):
            m = (0, 0, 1920, height)
            with patch.object(nw, "dpi_for_point", return_value=dpi), \
                    patch.object(nw, "monitor_work_area", return_value=(m, m)):
                demo = open_view()
                demo.buttons["explore"].invoke()
                pump()
                assert demo.reduced and all(not s.response.steps for s in demo.stages.values())
                shot(f"still-{dpi}")
                if height < 500:
                    nest._canvas.yview_moveto(1.)
                    pump()
                    shot("short-scrolled")
                nest.close_window()
        print("PASS three reversible trials, reduced motion, large and short layouts", flush=True)
    finally:
        app.shutdown()


if __name__ == "__main__":
    if not __debug__ or sys.platform != "win32":
        raise SystemExit("Run with normal Windows Python and an interactive desktop.")
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="diffy-audition-") as tmp:
        exercise(Path(tmp))

