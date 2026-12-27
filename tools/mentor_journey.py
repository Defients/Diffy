"""Real Windows adoption, lesson, growth and solo practice in temporary profiles.

Supply a nearly ripe life and an available owner, then drive the production
fixed steps, Tk controls and stores. Optional clips use the two native render
buffers only. No desktop imagery or audio is recorded.
"""
from __future__ import annotations

from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "build" / "mentor"


class Clips:
    def __init__(self, app):
        self.app = app
        self.writers = {}

    def frame(self, label):
        import numpy as np
        from diffy.den.render import _composite
        app = self.app
        rt = app.den
        width, height = rt.frame_size()
        frame = np.zeros((height, width, 4), dtype=np.uint8)
        rt.render_into(frame, 1/20)
        snap = app.sim.snapshot()
        size = app.overlay.size
        body = np.zeros((size, size, 4), dtype=np.uint8)
        x, y = snap["center"] - size/2
        app.raster.render(body, snap, (x, y), dt=1/20)
        ox, oy = rt.origin()
        _composite(frame, body, round(x-ox), round(y-oy), alpha=rt.creature_alpha)
        if label not in self.writers:
            self.writers[label] = subprocess.Popen([
                "ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo",
                "-pix_fmt", "bgra", "-s", f"{width}x{height}", "-r", "20", "-i", "-",
                "-an", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "16",
                "-movflags", "+faststart", str(OUT / (label+".mp4"))], stdin=subprocess.PIPE)
        self.writers[label].stdin.write(frame.tobytes())

    def close(self):
        for writer in self.writers.values():
            writer.stdin.close()
            assert writer.wait(timeout=30) == 0


def watch_reel():
    """Join the observed scenes in order, with captions outside the room."""
    clips = [
        ("01-orbit", "Piv shows Zi a little orbit. Watch for the smaller mint trail."),
        ("02-growth", "After a restart, Defster becomes Pyrel with Zi watching."),
        ("03-bow", "In the new form, Defster teaches Zi a play bow."),
        ("04-solo", "Another restart. Zi remembers the orbit he learned from Piv."),
    ]
    fonts = Path(os.environ["WINDIR"]) / "Fonts"

    def label(text, x, y, size, color, bold=False):
        font = (fonts / ("seguisb.ttf" if bold else "segoeui.ttf")).as_posix().replace(":", r"\:")
        return (f"drawtext=fontfile='{font}':text='{text}':fontcolor={color}:"
                f"fontsize={size}:x={x}:y={y}")

    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y"]
    stages = []
    for i, (filename, caption) in enumerate(clips):
        cmd.extend(["-i", str(OUT / (filename + ".mp4"))])
        filters = ["pad=640:552:40:66:color=0x101320",
                   label("Defster & Zi", 40, 20, 24, "0xeceaff", True),
                   label(f"THE DEN     /     0{i+1}   OF   04", 441, 28, 13, "0xc6b8ff", True),
                   label(caption, 40, 504, 18, "0xd1d6e9")]
        stages.append(f"[{i}:v]" + ",".join(filters) + f"[v{i}]")
    stages.append("".join(f"[v{i}]" for i in range(len(clips))) + "concat=n=4:v=1:a=0[out]")
    cmd.extend(["-filter_complex", ";".join(stages), "-map", "[out]", "-an", "-c:v", "libx264",
                "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                str(OUT / "Defster-and-Zi.mp4")])
    subprocess.run(cmd, check=True)


def exercise(folder, phase, record):
    from PIL import ImageGrab
    from diffy.app import DiffyApp
    from diffy.config import Config
    from diffy.creature.identity import CreatureIdentity
    from diffy.room import ExpressionRoom
    from diffy.ui.cosmotech import frame_hwnd

    assert (folder / ".fixture").exists()
    cfg = Config(str(folder / "config.json"))
    if phase == "teach":
        for key in ("den.enabled", "experience.enabled", "experience.persist",
                    "nest.pinned", "diffy.onboarded", "curiosity.enabled"):
            cfg.set(key, True)
        cfg.set("nest.reduce_motion", "off")
        cfg.set("mind.quiet_start", (time.localtime().tm_hour + 6) % 24)
        cfg.set("mind.quiet_end", (time.localtime().tm_hour + 7) % 24)
        cfg.save()
    app = DiffyApp(cfg, use_tray=False)
    clips = Clips(app) if record else None
    errors = []

    def pump():
        for _ in range(4):
            root.update()
            app.ui_host.pump(time.perf_counter())
            time.sleep(.03)
        assert not errors, errors

    def shot(window, name):
        pump()
        assert window.winfo_viewable()
        ImageGrab.grab(window=frame_hwnd(window)).save(OUT / (name+".png"))

    def run_to(check, *, seconds=90, clip=None, present=True):
        with patch("diffy.app.idle_seconds", return_value=0 if present else 100), patch.object(app, "den_window", None):
            for step in range(seconds*60):
                app.sim.step(1/120)
                app.sim.step(1/120)
                app._tick_den(app.sim.t, 1/60)
                if clips and clip and step % 3 == 0:
                    if (rt.lesson and rt.lesson.phase != "gather") or (
                            rt.ceremony and rt.ceremony.phase != "gather"):
                        clips.frame(clip)
                if check():
                    pump()
                    return
                if step % 120 == 0:
                    pump()
        raise AssertionError((phase, rt.state, rt.lesson, rt.lesson_result, rt.builder, rt.ceremony))

    def lessons():
        app.open_nest()
        nest.show_den_story("Lessons")
        pump()
        nest._tick_status()
        return nest._w["lessons"]

    def move(key, solo=False, clip=None):
        panel = lessons()
        assert (key, solo) in panel.buttons, (key, panel.status["text"])
        panel.buttons[key, solo].invoke()
        assert rt.lesson_request == (key, solo)
        run_to(lambda: rt.lesson_result is not None, clip=clip)
        assert rt.lesson_result == (key, "practice" if solo else "learned"), rt.lesson_result
        saved = json.loads((folder / "den.json").read_text(encoding="utf8"))
        row = saved["apprentice"]["development"]["lessons"][key]
        assert row["practice" if solo else "copies"] > 0
        print("  ", key, row, flush=True)

    def press(prefix):
        def walk(parent):
            for child in parent.winfo_children():
                if child.winfo_class() == "Label" and child["text"].startswith(prefix):
                    yield child
                yield from walk(child)
        widget, = walk(nest._evo_wrap)
        widget.event_generate("<Button-1>")
        pump()

    def ask(question):
        if not app.chat.is_open:
            nest._w["btn_chat"].invoke()
            pump()
        app.chat.input.delete("1.0", "end")
        app.chat.input.insert("1.0", question)
        app.chat.send_button.invoke()
        pump()
        row = app.mind.store.history(1)[0]
        assert row["role"] == "assistant"
        return row["content"]

    try:
        with patch("diffy.platform_win.autostart.migrate_startup_entry"):
            app.setup()
        root = app.ui_host.acquire_root()
        root.report_callback_exception = lambda _, e, tb: errors.append(e)
        app._room = ExpressionRoom(app, {"locked": False, "proactive": False, "fullscreen": False})
        nest, rt, cr, xp = app.nest, app.den, app.creature, app.experience
        if phase == "teach":
            assert app.rename_companion("Defster") and app.adopt_species("piv")
            (folder / ".fixture").write_text(cr.cid)
            xp.set_permissions({"curiosity.enabled": True})
            xp.note_motif([(i/12, (i%4)/4) for i in range(13)])
            for kind, count in (("discovery", 10), ("pet", 13), ("duet", 8)):
                for _ in range(count):
                    xp.note(kind)
            assert not app.evolution_state()["ripe"]
            assert app.set_den_open(True)
            run_to(lambda: xp.count("invention") == 1 and not rt.builder)
            invite = lessons()
            invite.buttons["invite", False].invoke()
            run_to(lambda: rt.apprentice is not None)
            assert not app.evolution_state()["ripe"] and not xp.count("taught_zi")
            move("loop", clip="01-orbit")
            assert app.evolution_state()["ripe"] and xp.count("taught_zi") == 1
            app.bridge.open_companions()
            shot(nest.win, "ready")
            nest._show_growth()
            pump()
            press("let it become")
            assert not cr.evolution.get("pending")
            press("truly")
            assert CreatureIdentity(cr.path).evolution["pending"] == "piv.lumen"
            app.set_den_open(False)
            return

        assert cr.name == "Defster" and cr.cid == (folder / ".fixture").read_text()
        assert rt.state == "closed" and xp.count("apprentice_arrived") == 1
        assert app.den_state()["apprentice"]["lessons"]["loop"]["style"] == "piv"
        if phase == "grow":
            assert cr.evolution["pending"] == "piv.lumen" and not xp.count("evolution")
            assert app.set_den_open(True)
            run_to(lambda: rt.state == "home", present=False)
            assert not rt.ceremony and not cr.evolution.get("branch")
            run_to(lambda: xp.count("evolution") and not rt.ceremony, clip="02-growth")
            assert cr.evolution["branch"] == "piv.lumen"
            assert app.sim.body.p.n_outer == 19 and xp.count("taught_zi") == 1
            move("bow", clip="03-bow")
            assert xp.count("taught_zi") == 2
            app.set_den_open(False)
            return

        assert cr.evolution["branch"] == "piv.lumen" and xp.count("evolution") == 1
        assert app.sim.body.p.n_outer == 19
        if phase == "practice":
            assert xp.count("taught_zi") == 2
            move("loop", solo=True, clip="04-solo")
            assert xp.count("taught_zi") == 2
            move("hop")
            assert xp.count("taught_zi") == 3
            run_to(lambda: rt.apprentice.development["harvests"] > 0)
            move("hop")
            assert xp.count("taught_zi") == 3
            app.set_den_open(False)
            return

        assert phase == "remember"
        ap = app.den_state()["apprentice"]
        assert set(ap["lessons"]) == {"bow", "loop", "hop"} and ap["stage"] == 3
        assert ap["lessons"]["bow"]["style"] == "piv.lumen"
        assert ap["lessons"]["loop"]["practice"] and ap["lessons"]["hop"]["copies"] >= 2
        assert ap["harvests"] and xp.count("taught_zi") == 3
        app.bridge.open_companions()
        shot(nest.win, "mentor")
        lessons()
        shot(nest.win, "lessons")
        assert "Pyrel" in ask("How have you grown?")
        assert "play bow" in ask("What did you teach Zi?")
        assert "on his own" in ask("What does Zi remember?")
        shot(app.chat.win, "memories")
        app.set_den_enabled(False)
        assert "little orbit" not in ask("What did you teach Zi?")
        assert "little orbit" not in ask("What does Zi remember?")
        app.set_den_enabled(True)
        app.set_experience("enabled", False)
        assert "double hop" not in ask("What did you teach Zi?")
        assert "double hop" not in ask("What did Zi learn?")
        app.set_experience("enabled", True)
        assert "double hop" in ask("What did Zi learn?")
    finally:
        app.shutdown()
        if clips:
            clips.close()


if __name__ == "__main__":
    if sys.platform != "win32" or not __debug__:
        raise SystemExit("Run with Windows Python on an interactive desktop.")
    record = "--clips" in sys.argv
    if record and not shutil.which("ffmpeg"):
        raise SystemExit("Install ffmpeg or run without --clips.")
    if len(sys.argv) >= 3:
        exercise(Path(sys.argv[1]), sys.argv[2], record)
    else:
        OUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="diffy-mentor-") as tmp:
            (Path(tmp) / ".fixture").touch()
            for step in ("teach", "grow", "practice", "remember"):
                subprocess.run([sys.executable, "-u", __file__, tmp, step, *sys.argv[1:]], check=True)
                print("PASS", step, flush=True)
        if record:
            watch_reel()
        print("All four launches passed.", OUT)
