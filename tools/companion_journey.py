"""Exercise the Windows companion journey across fresh processes.

Run python tools/companion_journey.py from the checkout. All app data is
temporary. Screenshots of these generated windows go to build/companion/.
The test supplies recorded-life fixtures so it needn't wait days for growth.
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "build" / "companion"


def exercise(folder, phase):
    from PIL import ImageGrab
    from diffy.app import DiffyApp
    from diffy.config import Config
    from diffy.creature.identity import CreatureIdentity
    from diffy.creature.species import channels
    from diffy.ui.cosmotech import frame_hwnd
    from diffy.ui.nest_controls import Action

    assert (folder / ".journey").is_file()
    cfg = Config(str(folder / "config.json"))
    app = DiffyApp(cfg, use_tray=False)
    errors = []

    def check_expression(key, branch=None):
        assert (app.voice.timbre, app.curiosity.taste) == channels(key, branch)
        assert not app.voice.enabled

    def pump():
        for _ in range(5):
            app.ui_host.pump(time.perf_counter())
            time.sleep(.04)
        assert not errors, errors

    def shot(win, name):
        pump()
        assert win.winfo_viewable(), name
        hwnd = frame_hwnd(win)
        assert hwnd
        ImageGrab.grab(window=hwnd).save(OUT / (name + ".png"))

    def actions(win):
        for child in win.winfo_children():
            if isinstance(child, Action):
                yield child
            yield from actions(child)

    def click(win, text):
        button, = [a for a in actions(win) if a.text == text and a.winfo_viewable()]
        button.invoke()
        pump()

    def rename(value):
        entry = nest._w["name_input"]
        entry.delete(0, "end")
        entry.insert(0, value)
        nest._w["save_name"].invoke()
        pump()
        assert app.creature.name == value, nest._w["name_note"]["text"]
        assert CreatureIdentity(app.creature.path).name == value

    def advance_meeting():
        for i in range(1600):
            rt.tick(i/60, 1/60, app.sim)
            if rt.chooser_requested:
                app._open_den_chooser()
                pump()
                assert app.den_chooser.is_open
                return app.den_chooser
            if rt.director is None:
                return None
        raise AssertionError("Meeting did not finish")

    def growth_button(prefix):
        def labels(parent):
            for child in parent.winfo_children():
                if child.winfo_class() == "Label" and child["text"].startswith(prefix):
                    yield child
                yield from labels(child)
        button, = labels(nest._evo_wrap)
        button.event_generate("<Button-1>")
        pump()

    def approve_form():
        growth_button("let it become")
        assert not cr.evolution.get("pending")
        growth_button("truly")
        assert CreatureIdentity(cr.path).evolution["pending"] == "piv.lumen"

    def wait_at_home(check):
        # Accelerate the real fixed steps and provide a present owner.
        # The layered Den window stays constructed. Skip desktop frame
        # presentation during the accelerated portion only.
        with patch("diffy.app.idle_seconds", return_value=0), patch.object(app, "den_window", None):
            for i in range(90 * 60):
                app.sim.step(1 / 120)
                app.sim.step(1 / 120)
                app._tick_den(app.sim.t, 1 / 60)
                if check():
                    return
                if i % 120 == 0:
                    app.ui_host.pump(time.perf_counter())
            raise AssertionError((app.den.state, app.den.ceremony, app.den.pressing))

    def ask(question):
        chat = app.chat
        assert chat.is_open and chat._title["text"] == app.creature.name
        chat.input.insert("1.0", question)
        chat.send_button.invoke()
        pump()
        return app.mind.store.history(1)[0]["content"]

    try:
        with patch("diffy.platform_win.autostart.migrate_startup_entry"):
            app.setup()
        nest, xp, rt = app.nest, app.experience, app.den
        app.ui_host.acquire_root().report_callback_exception = lambda _, e, tb: errors.append(e)
        cr = app.creature
        if phase == "meet":
            (folder / ".journey").write_text(cr.cid)
            assert not cr.adopted and not cfg.get("mind.persist")
            xp.note("pet")
            app._maybe_onboard()
            pump()
            click(app.onboarding.win, "Meet the three")
            assert nest.is_open and nest._view == "companions"
            nest._w["btn_pin"].invoke()
            rename("Defster")
            assert not cfg.get("den.enabled") and not cfg.get("mind.enabled")
            nest._w["enable_preview"].invoke()
            for key in ("que", "piv", "glim"):
                nest._w["forms"][key].invoke()
                assert cfg.get("den.form") == key and not cr.adopted
                check_expression(key)
            shot(nest.win, "compare")
            return
        assert cr.cid == (folder / ".journey").read_text() and cr.name == "Defster"
        assert cfg.get("nest.pinned") and nest._pinned
        assert xp.count("pet") >= 1
        if phase == "choose":
            assert not cr.adopted and cfg.get("den.form") == "glim"
            assert app.raster.theme_name == "verdant" and app.sim.body.p.n_outer == 13
            check_expression("glim")
            app.bridge.open_companions()
            pump()
            nest._w["open_meeting"].invoke()
            assert rt.state == "meet" and app.den_window is not None
            dialog = advance_meeting()
            dialog._cards["que"][0].event_generate("<Button-1>")
            pump()
            assert dialog._armed == "que"
            click(dialog.window, "Compare in Nest")
            assert nest.is_open and nest._audition and not dialog.is_open
            assert not cr.adopted and dialog._armed is None and rt.state == "recall"
            nest._w["open_meeting"].invoke()
            dialog = advance_meeting()
            assert dialog._armed is None
            click(dialog.window, "Not yet")
            assert not cr.adopted and rt.state == "recall"
            assert app.den_replay_meet()
            dialog = advance_meeting()
            for fail in (True, False):
                dialog._cards["piv"][0].event_generate("<Button-1>")
                pump()
                assert not cr.adopted and dialog._armed == "piv"
                if fail:
                    with patch("diffy.creature.identity.atomic_json", side_effect=OSError("fixture")):
                        dialog._confirm.invoke()
                    assert dialog.is_open and cfg.get("den.form") == "glim"
                    assert not cr.adopted and not xp.count("adopted")
                    check_expression("glim")
                    shot(dialog.window, "retry")
                else:
                    dialog._confirm.invoke()
            assert cr.species == "piv" and not dialog.is_open and cfg.get("den.form") is None
            assert CreatureIdentity(cr.path).species == "piv" and xp.count("adopted") == 1
            assert app.sim.body.p.n_outer == 15 and app.raster.theme_name == "arctic"
            check_expression("piv")
            app.bridge.surprise()
            assert app.bridge.revert_surprise()
            assert app.raster.theme_name == "arctic" and not cfg.get("render.theme_selected")
            assert app.bridge.set_theme("orchid") and app.bridge.set_quick_mode("focus")
            assert app.den_replay_meet() and advance_meeting() is None
            assert not rt.chooser_requested and not dialog.is_open
            app.bridge.open_companions()
            pump()
            rename("Star")
            rename("Defster")
            # Feed a synthetic duet, a real assembled object with supplied
            # provenance, and a visitor. Physical delivery is covered by
            # test_apprenticeship, real autonomous making by test_milestone.
            contour = [(0., .5), (.2, .8), (.4, .65), (.5, .25),
                       (.6, .1), (.7, .2), (.8, .4), (1., .5)]
            app.sim.brain.experience_events.append(("duet", app.sim.t, contour))
            app._drain_experience()
            key = xp.recent(1, {"duet"})[0]["refs"]["motif"]
            assert app._motif_points_for(key) == xp.motif(key)
            rt._spawn_apprentice("zi")
            xp.note("apprentice_arrived")
            made = rt.toy.assemble("weather_machine", motif={"type": "traded", "key": key},
                                   created={"species": "piv", "t": time.time(),
                                            "assisted_by": "zi", "inspiration": dict(xp.counts)})
            assert made
            xp.note("invention")
            xp.note("build_assisted")
            app.set_den_open(False)
            app.mind.configure(persist=True)
            nest._w["btn_chat"].invoke()
            pump()
            shot(app.chat.win, "hello")
            click(app.chat.win, "Our memories")
            assert app.chat.input.get("1.0", "end-1c") == "What do you remember about us?"
            assert not app.mind.store.history()
            app.chat.input.delete("1.0", "end")
            assert "Defster" in ask("Who are you?")
            ask("Remember that our favorite flower is a snowdrop.")
            assert not app.mind.store.memories()
            click(app.chat.win, "Save memory")
            assert "snowdrop" in app.mind.store.memories()[0].content
            return
        assert cr.species == "piv" and xp.count("adopted") == 1
        assert app.raster.theme_name == app.bridge.snapshot()["theme"] == "orchid"
        assert cfg.get("nest.quick_mode") == "focus"
        assert "snowdrop" in app.mind.store.memories()[0].content
        if phase == "remember":
            assert rt.state == "closed" and app.sim.body.p.n_outer == 15
            profile = app.companion_profile()
            assert profile["first_creation"]["helper"] == "Zi", profile
            assert profile.get("apprentice") == "Zi", profile
            app.bridge.open_companions()
            shot(nest.win, "profile")
            assert "Zi" in nest._w["recollection"]["text"]
            nest._show("den")
            shot(nest.win, "den")
            nest._show("home")
            shot(nest.win, "home")
            nest._w["btn_chat"].invoke()
            pump()
            assert "Defster" in app.chat.transcript.get("1.0", "end")
            assert "Piv" in ask("Who are you, Defster?")
            assert "Zi" in ask("What do you remember about us?")
            answer = ask("What did you make first?")
            assert "weather machine" in answer and "line" in answer and "Zi" in answer
            shot(app.chat.win, "conversation")
            assert app.chat.transcript.yview()[1] > .98
            assert "snowdrop" in ask("What do you remember about me?")
            app.set_presentation(True)
            app._tick_presentation(time.perf_counter())
            assert not app.chat.is_open and not app.companion_profile()
            app.set_presentation(False)
            app.set_den_open(True)
            app.set_den_enabled(False)
            assert not rt.enabled and rt.state == "closed"
            assert "latest_creation" not in app.companion_profile()
            return
        check_expression("piv", cr.evolution.get("branch"))
        if phase == "grow":
            assert cr.evolution["pending"] == "piv.lumen"
            app.bridge.open_companions()
            nest._show("trust")
            pump()
            growth_button("not yet, after all")
            assert not CreatureIdentity(cr.path).evolution.get("pending")
            approve_form()
            nest.close_window(interact=False)
            assert app.set_den_open(True)
            previous_brain = app.sim.brain
            wait_at_home(lambda: xp.count("evolution") and rt.ceremony is None)
            check_expression("piv", "piv.lumen")
            assert previous_brain is app.sim.brain and cr.evolution["branch"] == "piv.lumen"
            assert app.raster.theme_name == "orchid"
            app.set_den_open(False)
            return
        if phase == "grown":
            assert cr.evolution["branch"] == "piv.lumen" and xp.count("evolution") == 1
            assert app.companion_profile()["kept_moments"] == ["duet"]
            assert app.companion_profile()["first_creation"]["helper"] == "Zi"
            app.bridge.open_companions()
            shot(nest.win, "grown")
            assert "Pyrel" in nest._w["companion_info"]["text"]
            nest._show("trust")
            pump()
            growth_button("remember its first shape")
            assert not CreatureIdentity(cr.path).evolution.get("branch")
            check_expression("piv")
            growth_button("remember Pyrel")
            check_expression("piv", "piv.lumen")
            assert CreatureIdentity(cr.path).evolution["branch"] == "piv.lumen"
            nest._w["btn_chat"].invoke()
            pump()
            assert "Pyrel" in ask("Who are you?")
            assert "keepsake" in ask("Do you remember our first duet?")
            assert "snowdrop" in ask("What do you remember about me?")
            assert xp.count("evolution") == 1 and xp.count("adopted") == 1
            return
        assert not cfg.get("den.enabled") and not cfg.get("den.open") and rt is None
        assert app.set_den_enabled(True)
        assert app.companion_profile()["first_creation"]["helper"] == "Zi"
        assert app.set_den_open(True)
        assert app.den.state == "recall"
        wait_at_home(lambda: xp.count("keepsake") == 1)
        assert xp.count("invention") == 1
        assert app.companion_profile()["kept_moments"] == ["duet"]
        app.set_den_open(False)
        app.set_experience("enabled", False)
        assert "shared" not in app.companion_profile()
        app.set_experience("enabled", True)
        assert app.companion_profile()["shared"]["duet"] == 1
        # Supply enough recorded moments for eligibility, then use real
        # assessment and both deliberate confirmations in Trust.
        xp.set_permissions({"curiosity.enabled": True})
        for kind, count in {"duet": 11, "discovery": 10, "echo": 4, "pet": 9, "homecoming": 4}.items():
            for _ in range(count):
                xp.note(kind)
        assert app.evolution_state()["ripe"]
        app.bridge.open_companions()
        nest._show("trust")
        pump()
        approve_form()
        assert not errors, errors
    finally:
        app.shutdown()


if __name__ == "__main__":
    if not __debug__ or sys.platform != "win32":
        raise SystemExit("Use normal Windows Python with Tk and an interactive desktop.")
    if len(sys.argv) == 3:
        exercise(Path(sys.argv[1]), sys.argv[2])
    else:
        OUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="diffy-continuity-") as tmp:
            (Path(tmp) / ".journey").touch()
            for phase in ("meet", "choose", "remember", "reopen", "grow", "grown"):
                subprocess.run([sys.executable, "-u", __file__, tmp, phase], check=True)
                print("PASS", phase, flush=True)
        print("All six launches passed.", OUT)
