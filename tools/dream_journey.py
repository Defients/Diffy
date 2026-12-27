"""Windows journey from a taught lesson to an imagined design and a return.

Uses the real SQLite actor, app, Tk controls and fixed-step Den, in a
temporary profile. Supplies a traded line, a fourth material and simulated
owner absence. No model, desktop capture source or existing profile needed.
"""

from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "build" / "dreams"


def exercise(folder, phase):
    from PIL import ImageGrab
    from diffy.app import DiffyApp
    from diffy.config import Config
    from diffy.den.objects import Piece
    from diffy.room import ExpressionRoom
    from diffy.ui.cosmotech import frame_hwnd
    from diffy.ui.nest_controls import Action

    assert (folder / ".fixture").exists()
    cfg = Config(str(folder / "config.json"))
    if phase == "teach":
        for key in ("den.enabled", "den.expeditions", "experience.enabled", "experience.persist",
                    "learning.enabled", "learning.dreams", "learning.persist", "mind.persist",
                    "nest.pinned", "diffy.onboarded"):
            cfg.set(key, True)
        cfg.set("nest.reduce_motion", "on")
        cfg.set("learning.animations", False)
        cfg.set("mind.quiet_start", (time.localtime().tm_hour+6) % 24)
        cfg.set("mind.quiet_end", (time.localtime().tm_hour+7) % 24)
        cfg.save()
    app = DiffyApp(cfg, use_tray=False)
    errors = []

    def pump():
        for _ in range(4):
            app.ui_host.pump(time.perf_counter())
            root.update()
            time.sleep(.025)
        assert not errors, errors

    def until(check):
        end = time.monotonic()+8
        while not check():
            pump()
            assert time.monotonic() < end, (phase, learning.notice, errors)
        pump()

    def records():
        return learning.snapshot()["records"]

    def shot(win, label):
        pump()
        assert win.winfo_viewable()
        ImageGrab.grab(window=frame_hwnd(win)).save(OUT / (label+".png"))

    def click(win, label):
        def actions(w):
            for child in w.winfo_children():
                if isinstance(child, Action) and child.text == label:
                    yield child
                yield from actions(child)
        button, = actions(win)
        button.invoke()
        pump()

    def ask(question):
        if not app.chat.is_open:
            app.nest._w["btn_chat"].invoke()
            pump()
        assert app.chat.is_open
        app.chat.input.delete("1.0", "end")
        app.chat.input.insert("1.0", question)
        app.chat.send_button.invoke()
        pump()
        message = app.mind.store.history(1)[0]
        assert message["role"] == "assistant", message
        return message["content"]

    def visit(now):
        with patch("diffy.app.idle_seconds", return_value=0):
            app._tick_den(now, 1/60)
            pump()
        return getattr(app.chat, "_toast", None)

    try:
        with patch("diffy.platform_win.autostart.migrate_startup_entry"):
            app.setup()
        root = app.ui_host.acquire_root()
        root.report_callback_exception = lambda _, e, tb: errors.append(e)
        rt, xp, learning, journal = app.den, app.experience, app.learning, app.glasshouse
        app._room = ExpressionRoom(app, {"locked": False, "proactive": False, "fullscreen": False})
        if phase == "teach":
            assert app.rename_companion("Defster")
            # Use the actual two-step Den meeting before any making.
            assert app.set_den_open(True)
            for n in range(1800):
                rt.tick(n/60, 1/60, app.sim)
                if rt.chooser_requested:
                    break
            assert rt.chooser_requested
            app._open_den_chooser()
            pump()
            chooser = app.den_chooser
            chooser._cards["piv"][0].event_generate("<Button-1>")
            pump()
            chooser._confirm.invoke()
            assert app.creature.species == "piv"
            rt.toy.add_piece(Piece("ore_fixture", "silk", 220., 288.))
            assert len(rt.toy.pieces) == 4
            app.set_den_open(False)
            contour = [(0., .5), (.2, .8), (.4, .65), (.5, .25), (.6, .1), (.7, .2), (.8, .4), (1., .5)]
            app.sim.brain.experience_events.append(("duet", app.sim.t, contour))
            app._drain_experience()
            assert xp.count("duet") == 1
            app.open_glasshouse()
            for subject, text in (("flower", "My favorite flower is moonwort."),
                                  ("hobby", "I like to draw windmills.")):
                journal.tabs.select(journal.teach_page)
                journal.subject.set(subject)
                journal.lesson.insert("1.0", text)
                journal._teach()
            until(lambda: len(records()) == 2)
            journal.tabs.select(journal.teach_page)
            journal.weave_button.invoke()
            until(lambda: len(records()) == 3)
            assert journal.category.get() == "dream"
            app._tick_learning(time.perf_counter())
            assert xp.count("dream_woven") == 1 and not app.voice.enabled
            assert learning.submit("dream")  # the same pair is already woven
            assert app.mind.send("Remember that our shared word is sunbeam.")
            app.mind.approve_memory()
            (folder / ".fixture").write_text(app.creature.cid)
            return

        assert app.creature.name == "Defster" and app.creature.cid == (folder / ".fixture").read_text()
        assert xp.count("dream_woven") == 1
        for filename in ("den.json", "experience.json"):
            data = (folder / filename).read_text(encoding="utf-8")
            assert all(word not in data for word in ("moonwort", "windmills", "sunbeam"))
        if phase == "make":
            assert rt.state == "closed" and not rt.unseen
            until(lambda: len(records()) == 3)
            with patch("diffy.app.idle_seconds", return_value=1100), patch.object(app, "den_window", None):
                for step in range(120*60):
                    app.sim.step(1/120)
                    app.sim.step(1/120)
                    app._tick_den(app.sim.t, 1/60)
                    if xp.count("invention") and xp.count("keepsake"):
                        break
                    if step % 240 == 0:
                        pump()
            assert xp.count("invention") == xp.count("keepsake") == 1, (rt.state, xp.counts)
            assert len(rt.unseen) == 2, rt.unseen
            assert rt.last_expedition and rt.toy.inventions[0].bp == "constellation_vessel"
            row = rt.toy.inventions[0]
            assert row.created["influences"] == {"duet": 1, "dream_woven": 1}
            assert row.motif["type"] == "traded"
            assert rt.toy.keepsakes[0].origin["kind"] == "duet"
            return

        assert rt.state == "closed" and rt.last_expedition
        assert xp.count("invention") == xp.count("keepsake") == 1
        if phase in ("return", "dismiss"):
            assert len(rt.unseen) == 2
            cfg.set("mind.quiet", True)
            assert not visit(20) and len(rt.unseen) == 2
            cfg.set("mind.quiet", False)
            toast = visit(25)
            assert toast and toast.is_open and not rt.unseen
            assert not app.chat.is_open and not app.nest.is_open
            if phase == "dismiss":
                click(toast.win, "Dismiss")
                assert not toast.is_open and not visit(35).is_open
                assert not app.chat.is_open and not app.nest.is_open
                assert not json.loads((folder / "den.json").read_text(encoding="utf8"))["toy"].get("unseen")
                return
            shot(toast.win, "invitation")
            click(toast.win, "See in Den")
            assert app.nest.is_open and app.nest._view == "den" and rt.state == "closed"
            shot(app.nest.win, "story")
            click(app.nest.win, "Explore dreams in Glasshouse")
            assert journal.is_open and journal.category.get() == "dream"
            until(lambda: len(journal.tree.get_children()) == 1)
            assert "moonwort" in journal.detail.get("1.0", "end")
            assert journal._journal_actions["Confirm"]["state"] == "disabled"
            shot(journal.window, "imagined")
            journal._related()
            assert journal._rows[journal._selected]["category"] == "semantic"
            assert journal._journal_actions["Confirm"]["state"] == "normal"
            journal.close_window()
            answer = ask("What did you dream about?")
            assert "imagined" in answer and "moonwort" not in answer and "vessel" in answer
            why = ask("Why did you make it?")
            assert "constellation" in why and "line" in why and "Zi" not in why
            assert "keepsake" in ask("Do you remember our duet?")
            shot(app.chat.win, "recall")
            assert "moonwort" in ask("What did I teach you?")
            assert "sunbeam" in ask("What do you remember about me?")
            key = next(r["id"] for r in records() if r["subject"] == "flower")
            app.open_glasshouse()
            journal.refresh()
            journal._inspect(key)
            with patch("diffy.ui.glasshouse.simpledialog.askstring",
                       return_value="My favorite flower is lavender.") as change:
                journal._journal_actions["Correct…"].invoke()
                change.assert_called_once()
            journal.close_window()
            assert "moonwort" not in learning.prompt_block()
            until(lambda: len(records()) == 2 and "lavender" in learning.prompt_block())
            assert "moonwort" not in ask("What did I teach you?")
            assert not visit(45).is_open
            return

        assert not rt.unseen and not visit(20)
        app.bridge.open_companions()
        pump()
        if phase == "correct":
            until(lambda: "lavender" in learning.prompt_block())
            lessons = ask("What did I teach you?")
            assert "lavender" in lessons and "moonwort" not in lessons
            assert not any(r["category"] == "dream" for r in records())
            app.open_glasshouse()
            journal._set("dreams", False)
            journal.close_window()
            assert "vessel" not in ask("Did you dream?")
            assert "dream_woven" not in app.companion_profile()["latest_creation"]["sources"]
            assert "imagined" not in ask("What inspired it?")
            app.set_den_enabled(False)
            assert "vessel" not in ask("What did you make?")
            app.set_den_enabled(True)
            key = next(r["id"] for r in records() if r["subject"] == "flower")
            app.open_glasshouse()
            journal.refresh()
            journal._inspect(key)
            with patch("diffy.ui.glasshouse.messagebox.askyesno", return_value=True) as confirm:
                journal._journal_actions["Forget"].invoke()
                confirm.assert_called_once()
            assert not app.mind.store.history()
            journal.close_window()
            assert "lavender" not in ask("What did I teach you?")
            cfg.save()
            return

        assert phase == "forgotten"
        until(lambda: len(records()) == 1)
        assert "lavender" not in ask("What did I teach you?")
        assert "sunbeam" in ask("What do you remember about me?")
        assert "vessel" in ask("What did you make?")
        assert "dream_woven" not in app.companion_profile()["shared"]
        assert "moonwort" not in learning.prompt_block() and not rt.unseen
        assert len(json.loads((folder/"den.json").read_text(encoding="utf8"))["toy"]["inventions"]) == 1
    finally:
        app.shutdown()


if __name__ == "__main__":
    if sys.platform != "win32" or not __debug__:
        raise SystemExit("Use normal Windows Python with an interactive desktop.")
    if len(sys.argv) == 3:
        exercise(Path(sys.argv[1]), sys.argv[2])
    else:
        OUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="diffy-dream-") as tmp:
            (Path(tmp) / ".fixture").touch()
            for step in ("teach", "make", "return", "correct", "forgotten"):
                subprocess.run([sys.executable, "-u", __file__, tmp, step], check=True)
                print("PASS", step, flush=True)
                if step == "make":
                    # Fork the exact same pre-return state to exercise both buttons.
                    with tempfile.TemporaryDirectory(prefix="diffy-dismiss-") as alt:
                        shutil.copytree(tmp, alt, dirs_exist_ok=True)
                        subprocess.run([sys.executable, "-u", __file__, alt, "dismiss"], check=True)
                        print("PASS dismiss", flush=True)
        print("All six launches passed.", OUT)
