"""Two real Tk/Win32 processes, separate disposable profiles and loopback TLS.

The private invitation goes through an in-memory pipe in lieu of a person
copying it into a private message. Never read or overwrite the user's clipboard.
Only the generated test windows and the public Den frame can be captured.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "build" / "playdates"


def exercise(path, hosting, pipe, restart, record):
    os.environ["APPDATA"] = path
    from PIL import ImageGrab
    from diffy.app import CMD_PASS, CMD_LEAVE, CMD_VISIT, DiffyApp
    from diffy.config import Config
    from diffy.den.pairing import LOCAL, Cue
    from diffy.room import ExpressionRoom
    from diffy.ui.cosmotech import frame_hwnd

    folder = Path(path)
    assert (folder / ".disposable").exists()
    cfg = Config(str(folder / "config.json"))
    if not restart:
        for k in ("den.enabled", "nest.pinned", "diffy.onboarded", "mind.persist",
                  "experience.enabled", "experience.persist"):
            cfg.set(k, True)
        cfg.save()
    app = DiffyApp(cfg, use_tray=True)
    role = "host" if hosting else "guest"
    marker = "Private history of " + role
    video = None
    errors = []
    last = time.perf_counter()

    def tick():
        nonlocal last
        now = time.perf_counter()
        root.update()
        app.ui_host.pump(now)
        app._tick_playdate(now-last)
        last = now
        assert not errors, errors
        time.sleep(.012)

    def until(condition, timeout=12.):
        deadline = time.perf_counter()+timeout
        while not condition():
            tick()
            if time.perf_counter() > deadline:
                raise AssertionError((role, app.playdate_state(), list(card.buttons)))
        tick()

    def press(key):
        until(lambda: key in card.buttons)
        card.buttons[key].invoke()
        tick()

    def shot(name):
        for _ in range(5):
            tick()
        nest._jump_to("Playdates")
        root.update()
        assert nest.win.winfo_viewable()
        ImageGrab.grab(window=frame_hwnd(nest.win)).save(OUT / (name+".png"))

    def private():
        return json.dumps([app.mind.store.history(), app.creature.to_dict(),
                           app.experience.to_dict(), app.den.world], sort_keys=True)

    try:
        with patch("diffy.platform_win.autostart.migrate_startup_entry"):
            app.setup()
        root = app.ui_host.acquire_root()
        root.report_callback_exception = lambda _, e, tb: errors.append(e)
        app._room = ExpressionRoom(app, {"locked": False, "fullscreen": False, "proactive": False})
        assert not app._visit_link and not app.den.playroom and not app.stage
        assert not app.event_interface and app._visit_phase == "idle"
        if restart:
            assert app.creature.cid == (folder / ".disposable").read_text()
            assert app.mind.store.history(1)[0]["content"] == marker
            if hosting:
                assert app.den.world["apprentice"]["development"]["lessons"]["loop"]["copies"] == 4
            assert not app.den.visible
            print(role, "restart offline with private history intact", flush=True)
            if hosting:
                # Drive the real production loop too. Borrow a visible private
                # Den and verify its resident doesn't advance during the visit.
                app.open_nest()
                assert app.nest.is_open
                assert app.set_den_open(True)
                prior = app.den.state, app.sim.t
                assert app.playdate_action("local", "glim", zi=True)
                samples = []
                def check_resume():
                    # Windows may be running a full-screen app during this
                    # test. First verify suppression, then use the real toggle
                    # in this disposable profile to also exercise resume.
                    assert app.den.playroom is None
                    if app.awareness.should_hide:
                        assert app.awareness.reason == "fullscreen"
                        assert not app.den_window.visible and not app.overlay.visible
                        print("Private room hidden under fullscreen after leaving", flush=True)
                        app.set_hide_on_fullscreen(False)
                        root.after(800, app.request_exit)
                    else:
                        app.request_exit()

                def check_loop():
                    try:
                        samples.append((app.den.state, app.sim.t, app.den_window.visible,
                                        app.den.playroom is not None, app.overlay.visible))
                        app._on_command(CMD_LEAVE)
                    finally:
                        root.after(320, check_resume)
                root.after(550, check_loop)
                import threading
                timeout = threading.Timer(5., lambda: setattr(app, "running", False))
                timeout.start()
                try:
                    app.run()
                finally:
                    timeout.cancel()
                assert not errors, errors
                assert samples == [(*prior, True, True, False)], samples
                assert not app.den.playroom and app.sim.t > prior[1]
                print("Production pump paused and restored an open private Den", flush=True)
            return
        assert app.rename_companion("Defster" if hosting else "Private visitor")
        assert app.adopt_species("piv" if hosting else "que")
        (folder / ".disposable").write_text(app.creature.cid)
        if hosting:
            app.den.world["apprentice"] = {"key": "zi", "x": .33, "y": .76, "development": {
                "lessons": {"loop": {"style": "piv", "copies": 4, "practice": 1}}}}
            assert app.den.store.save(app.den.world)
        app.mind.store.add_message("user", marker)
        app.experience.note("pet")
        app.experience.flush()
        nest = app.nest
        app.open_nest()
        nest.show_den_story("Playdates")
        card = nest._w["playdates"]
        before = private()
        if hosting:
            shot("friends")
            for form in ("que", "piv", "glim"):
                press(form)
                assert app.den.playroom.local and app._visit_link is None
                assert len(app.den.playroom.dots) == 3 and app.den_window.visible
                press("leave")
                assert not app.den_window.visible
            press("zi")
            press("que")
            assert len(app.den.playroom.dots) == 2
            press("leave")
            press("zi")
            press("host")
            press(LOCAL)
            until(lambda: "copy" in card.buttons)
            capture = []
            with patch.object(card.frame, "clipboard_clear"), patch.object(
                    card.frame, "clipboard_append", side_effect=capture.append):
                press("copy")
            assert len(capture) == 1 and capture[0] not in repr(app.bridge.snapshot())
            invitation = capture.pop()
            pipe.send(invitation)
            # Sending the code in another app normally dismisses the Nest.
            app.close_nest()
            until(lambda: app._visit_phase == "knock")
            assert not nest.is_open
            with patch.object(app.tray, "show_menu") as menu:
                app._on_menu_request()
                items = [row[1] for row in menu.call_args.args[0] if isinstance(row, tuple)]
                assert CMD_VISIT in items and CMD_LEAVE in items and CMD_PASS not in items
            app._on_command(CMD_VISIT)
            card = nest._w["playdates"]
            assert not app.den.playroom and app._visit_link.cast is None
            assert app.bridge.playdate_code() == ""
            shot("approval")
            press("approve")
        else:
            press("join")
            card.entry.insert(0, "not an invitation")
            press("review")
            assert app._visit_link is None and not card.entry.get()
            until(lambda: pipe.poll())
            invitation = pipe.recv()
            card.entry.insert(0, invitation)
            press("review")
            assert app._visit_link is None
            press("request")
        until(lambda: app.den.playroom and app.den.playroom.beat)
        room = app.den.playroom
        assert len(room.dots) == 3 and room.turn == Cue(0, "wave")
        assert [p.form for p in room.players] == ["piv", "que"]
        assert not app.set_capture(True) and not app.set_events(True)
        assert app.den_window.visible and not app.overlay.visible
        if hosting:
            app._on_command(CMD_PASS)
        if hosting and record:
            w, h = app.den.frame_size()
            video = subprocess.Popen([
                "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "rawvideo",
                "-pix_fmt", "bgra", "-s", f"{w}x{h}", "-r", "24", "-i", "-",
                "-an", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "14",
                "-movflags", "+faststart", str(OUT / "Defster-Zi-playdate.mp4")],
                stdin=subprocess.PIPE)
        start = time.perf_counter()
        frames = 0
        turns = []
        while time.perf_counter()-start < 13.:
            tick()
            assert app.den.playroom is room, app.playdate_state()
            if room.turn not in turns:
                turns.append(room.turn)
                if room.turn == Cue(0, "star"):
                    if hosting:
                        shot("together")
                    else:
                        press("loop")
            if video:
                while frames/24 < time.perf_counter()-start:
                    video.stdin.write(app.den_window.frame.tobytes())
                    frames += 1
        assert turns == [Cue(0, "wave"), Cue(0, "star"), Cue(1, "loop")], turns
        assert private() == before
        # The two recording loops start a few frames apart. Leave only
        # when both have observed the full performance.
        pipe.send("finished")
        until(lambda: pipe.poll())
        assert pipe.recv() == "finished"
        if hosting:
            until(lambda: app._visit_phase == "idle")
            assert app._visit_link is app.den.playroom is None and not app.den_window.visible
            press("host")
            press(LOCAL)
            until(lambda: app._visit_phase == "inviting")
            app.set_presentation(True)
            assert app._visit_link is None and not nest.is_open
            app.set_presentation(False)
            assert app.playdate_action("local", "glim")
            app._on_command(CMD_LEAVE)
        else:
            press("leave")
        assert not app.den.playroom and not app._visit_link and private() == before
        print(role, "approval, both leaders, Zi, leave and private stores passed", flush=True)
    finally:
        if video:
            video.stdin.close()
            assert video.wait(timeout=30) == 0
        app.shutdown()
        assert not (folder / "friends.json").exists(), "Temporary play left a friend book"
    if not restart:
        forbidden = [invitation.encode(), b"Private history of " + (b"guest" if hosting else b"host")]
        for path in folder.rglob("*"):
            if path.is_file():
                raw = path.read_bytes()
                assert all(item not in raw for item in forbidden), "Private data crossed profiles"
        print(role, "no invitation or peer chat in saved profile", flush=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        for folder in (a, b):
            (Path(folder) / ".disposable").touch()
        for restart in (False, True):
            pipes = mp.Pipe()
            procs = [mp.Process(target=exercise, args=(folder, i == 0, pipes[i], restart,
                                                       "--record" in sys.argv))
                     for i, folder in enumerate((a, b))]
            for proc in procs:
                proc.start()
            for proc in procs:
                proc.join(60)
            for pipe in pipes:
                pipe.close()
            assert all(p.exitcode == 0 for p in procs), [p.exitcode for p in procs]


if __name__ == "__main__":
    main()
