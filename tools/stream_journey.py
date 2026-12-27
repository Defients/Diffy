"""Exercise actual Win32/Tk controls and the local bot with a disposable life.

Run with --record to save silent public BGRA frames to build/stream. No display
grab, platform account or broadcast is involved. The Nest shot is window-only.
"""
from __future__ import annotations

from pathlib import Path
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "build" / "stream"


def journey(folder, restart=False, record=False):
    from PIL import Image, ImageGrab
    import numpy as np
    from diffy.app import DiffyApp, CMD_END_STAGE, CMD_VIEWERS, CMD_PRESENTATION
    from diffy.config import Config
    from diffy.events.relay import send, session_path
    from diffy.room import ExpressionRoom
    from diffy.ui.cosmotech import frame_hwnd

    assert (folder / ".fixture").exists()
    cfg = Config(str(folder / "config.json"))
    if not restart:
        for key in ("den.enabled", "experience.enabled", "experience.persist",
                    "nest.pinned", "diffy.onboarded", "mind.persist"):
            cfg.set(key, True)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            cfg.set("events.port", sock.getsockname()[1])
        cfg.save()
    app = DiffyApp(cfg, use_tray=True)
    errors = []
    video = None

    def pump():
        for _ in range(4):
            root.update()
            app.ui_host.pump(time.perf_counter())
            time.sleep(.035)
        assert not errors, errors

    def controls():
        app.open_nest()
        nest._show("trust")
        pump()
        nest._jump_to("Streaming")
        pump()
        return nest._w

    def click(key):
        w["tog_" + key].event_generate("<Button-1>")
        pump()

    try:
        with patch("diffy.platform_win.autostart.migrate_startup_entry"):
            app.setup()
        app._room = ExpressionRoom(app, {"locked": False, "proactive": False, "fullscreen": False})
        root = app.ui_host.acquire_root()
        root.report_callback_exception = lambda _, e, tb: errors.append(e)
        nest, den = app.nest, app.den
        assert app.stage is app.event_interface is app.capture_window is None
        assert not session_path().exists() and send("!wave") == 0
        if restart:
            assert app.creature.cid == (folder / ".fixture").read_text()
            assert app.creature.name == "Defster" and app.creature.species == "piv"
            assert den.world["apprentice"]["development"]["lessons"]["loop"]["copies"] == 3
            assert app.mind.store.history(1)[0]["content"] == "PRIVATE TEST MESSAGE"
            assert app.set_capture(True) and app.stage.zi
            assert app.event_interface is None and app.set_events(True)
            app.set_paused(True)
            assert app.stage is app.event_interface is None and send("!wave") == 0
            print("Restart offline, private history, lessons, identity, new session and pause passed")
            return
        assert app.rename_companion("Defster") and app.adopt_species("piv")
        (folder / ".fixture").write_text(app.creature.cid)
        den.world["apprentice"] = {"key": "zi", "x": .81, "y": .6, "development": {
            "lessons": {"loop": {"style": "piv", "copies": 3, "practice": 2}}}}
        assert den.store.save(den.world)
        app.mind.store.add_message("user", "PRIVATE TEST MESSAGE")
        app.experience.note("pet")
        app.experience.flush()
        with patch.object(sys, "frozen", True, create=True):
            w = controls()
        assert w["tog_events"]._disabled
        w["stage_help"].event_generate("<Button-1>")
        pump()
        assert w["stage_guide"].winfo_viewable()
        assert any(child.cget("text") == r".\Diffy-Chat.exe !wave"
                   for child in w["stage_guide"].winfo_children())
        w["stage_help"].event_generate("<Button-1>")
        pump()
        assert not w["stage_guide"].winfo_viewable()
        click("capture")
        assert app.stage and app.stage.zi and app.capture_window.visible
        stage_btn = w["stage_controls"]
        stage_btn["duo", False].invoke()
        assert app.stage and not app.stage.zi
        stage_btn["duo", True].invoke()
        stage_btn["background", "chroma"].invoke()
        for size in (320, 640, 480):
            stage_btn["size", size].invoke()
            pump()
            assert "150" in w["stage_obs"].cget("text")
            assert app.capture_window.size == size
            stage_btn["cue", "orbit"].invoke()
            app._tick_capture(time.perf_counter()+.04)
            frame = app.capture_window.frame
            assert tuple(frame[0, 0]) == (0, 255, 0, 255)
            Image.fromarray(frame[..., 2::-1]).save(OUT / f"green-{size}.png")
        stage_btn["background", "opaque"].invoke()
        print("Solo, duo, window recreation and three green plates passed", flush=True)
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", cfg.get("events.port")))
            busy.listen()
            click("events")
            assert app.event_interface is None and not session_path().exists()
            assert "unavailable" in w["stage_status"].cget("text")
        click("events")
        assert app.event_interface and session_path().exists()
        assert w["tog_events"].get() and "Bot listening" in w["stage_status"].cget("text")
        secret = app.event_interface.token
        assert secret and secret not in str(app.bridge.snapshot())
        ImageGrab.grab(window=frame_hwnd(nest.win)).save(OUT / "setup.png")
        app.open_conversation()
        pump()
        assert app.chat.is_open
        click("presentation")
        assert app._presentation_active() and not nest.is_open and not app.chat.is_open
        app.open_conversation()
        app.open_nest()
        assert not app.chat.is_open and not nest.is_open
        assert app.tray.hwnd and CMD_VIEWERS in [row[1] for row in app._stage_actions()]
        before = (app.mind.store.history(), app.experience.to_dict(), app.creature.to_dict(),
                  json.dumps(den.world, sort_keys=True))
        assert send("!cheer private text") == 400
        cli = subprocess.run([sys.executable, str(ROOT / "tools" / "stream_chat.py"), "!wave"],
                             capture_output=True, text=True, check=True)
        assert cli.stdout.strip() == "accepted" and send("!wave") == 429
        app._tick_events(time.perf_counter())
        assert app.stage.action == "wave"
        print("Port conflict, listener, ratelimit, private window suppression passed", flush=True)
        if record:
            video = subprocess.Popen([
                "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "rawvideo",
                "-pix_fmt", "bgra", "-s", "480x480", "-r", "24", "-i", "-", "-an",
                "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "15", "-movflags",
                "+faststart", str(OUT / "Defster-Zi-stage.mp4")], stdin=subprocess.PIPE)
        origin = app._stage_last
        actions = {61: "!orbit", 82: "!hop", 96: "!ember", 148: "!orbit", 180: "!cheer",
                   206: "!bow", 265: "!orbit"}
        for i in range(1, 24*18+1):
            if i in actions:
                assert send(actions[i]) == 202
                app._tick_events(time.perf_counter())
            app._tick_capture(origin+i/24)
            assert app.stage and np.array_equal(app.capture_window.frame, app.stage.frame)
            if i == 322:
                assert app.stage.winner == "loop"
            if video:
                video.stdin.write(app.capture_window.frame.tobytes())
            if i % 12 == 0:
                root.update()
        if video:
            video.stdin.close()
            assert video.wait(timeout=30) == 0
            video = None
        assert before == (app.mind.store.history(), app.experience.to_dict(), app.creature.to_dict(),
                          json.dumps(den.world, sort_keys=True))
        print("Observed orbit win, identical public DIB, private stores unchanged", flush=True)
        assert send("!pat") == 202
        app._on_command(CMD_VIEWERS)
        assert app.stage and not app.stage.embers and sum(app.stage.votes.values()) == 0
        assert not session_path().exists() and send("!wave") == 0
        app._on_command(CMD_VIEWERS)
        assert app.event_interface.token != secret
        app._on_command(CMD_END_STAGE)
        assert app.stage is app.event_interface is None and app._presentation_active()
        app._on_command(CMD_PRESENTATION)
        assert not app._presentation_active()
        assert app.set_capture(True) and app.set_events(True)
        app.set_hidden(True)
        assert app.stage is app.event_interface is None
        app.set_hidden(False)
        assert app.set_capture(True) and app.set_events(True)
        from diffy.platform_win.defs import user32
        user32.SendMessageW(app.capture_window.hwnd, 0x0010, 0, 0)  # WM_CLOSE
        app._tick_capture(time.perf_counter())
        assert app.stage is app.event_interface is None
        assert app.set_capture(True) and app.set_events(True)
        assert not errors, errors
        print("Tray pause, fresh credentials, stop, end privacy, hide and exit live passed")
    finally:
        if video:
            video.stdin.close()
            video.wait(timeout=30)
        app.shutdown()
        assert not session_path().exists()


if __name__ == "__main__":
    from diffy.difference.migrate import data_root
    OUT.mkdir(parents=True, exist_ok=True)
    if "--phase" in sys.argv:
        journey(Path(data_root()), "--restart" in sys.argv, "--record" in sys.argv)
    else:
        with tempfile.TemporaryDirectory() as temp:
            import site
            os.environ["PYTHONPATH"] = site.getusersitepackages() + os.pathsep + os.environ.get("PYTHONPATH", "")
            os.environ["APPDATA"] = temp
            profile = Path(data_root())
            profile.mkdir(parents=True)
            (profile / ".fixture").touch()
            for flags in (["--record"] if "--record" in sys.argv else [], ["--restart"]):
                subprocess.run([sys.executable, "-u", __file__, "--phase", *flags], check=True)

