"""Return to the same real friend after process restarts and a role swap.

Uses only temporary profiles, a test invitation in a pipe and loopback TLS.
Captures our own generated Nest windows and the playroom, never the screen.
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
PLANS = "--plans" in sys.argv
CHARMS = "--keepsakes" in sys.argv
REQUESTS = "--requests" in sys.argv
TRADITIONS = REQUESTS or "--traditions" in sys.argv
LAST = 3 if TRADITIONS else 2
OUT = ROOT / "build" / ("plans" if PLANS else "requests" if REQUESTS else "traditions" if TRADITIONS else "charms" if CHARMS else "friends")


def run(path, resident, phase, pipe, record):
    assert (Path(path) / ".test").is_file()
    os.environ["APPDATA"] = path
    from PIL import ImageGrab
    from diffy.app import CMD_LEAVE, DiffyApp
    from diffy.config import Config
    from diffy.den.pairing import LOCAL, REMEMBER
    from diffy.den.traditions import favorites
    from diffy.room import ExpressionRoom
    from diffy.ui.cosmotech import frame_hwnd

    if PLANS:
        from diffy.den import plans
        start_minute = plans.parse_time("2027-01-12 19:00 UTC")
        calendar = patch("diffy.den.plans.now_minute",
                         return_value=start_minute+(0, 30, 65)[phase]).start()
    if REQUESTS:
        # Only the book clock moves forward, never Windows or the simulation.
        clock = patch("diffy.den.friends.current_hour",
                      return_value=(500000, 500001, 500050, 500075)[phase]).start()
    cfg = Config(str(Path(path)/"config.json"))
    host = resident != (phase == 1)
    if not phase:
        for flag in ("den.enabled", "nest.pinned", "diffy.onboarded", "mind.persist",
                     "experience.enabled", "experience.persist"):
            cfg.set(flag, True)
        cfg.save()
    marker = "private local note " + str(resident)
    app = DiffyApp(cfg, use_tray=False)
    errors = []
    video = None
    last = time.perf_counter()

    def tick():
        nonlocal last, card
        now = time.perf_counter()
        root.update()
        app.ui_host.pump(now)
        app._tick_playdate(now-last)
        # The Nest can rebuild its page during UI events. Never keep a
        # detached button from a previous page across a pump.
        assert nest.is_open and nest._view == "den", (phase, resident, nest._view)
        card = nest._w["playdates"]
        last = now
        assert not errors, errors
        time.sleep(.012)

    def until(check, timeout=16):
        deadline = time.perf_counter()+timeout
        while not check():
            tick()
            if time.perf_counter() > deadline:
                raise AssertionError((phase, resident, app.playdate_state(), list(card.buttons)))
        tick()

    def press(key):
        until(lambda: key in card.buttons)
        button = card.buttons[key]
        assert button.winfo_exists() and button.command is not None, (phase, resident, key)
        button.invoke()
        tick()

    def barrier():
        pipe.send(True)
        until(pipe.poll, timeout=32 if PLANS else 16)
        assert pipe.recv() is True

    def shot(name):
        for _ in range(6):
            tick()
        nest._jump_to("Playdates")
        root.update()
        assert nest.win.winfo_viewable()
        ImageGrab.grab(window=frame_hwnd(nest.win)).save(OUT / (name+".png"))

    def ask(text, includes):
        app.open_conversation()
        chat = app.chat
        assert chat.is_open
        chat.input.insert("1.0", text)
        chat.send()
        tick()
        assert includes in chat.transcript.get("1.0", "end")
        assert app.mind.store.history() == history
        assert app.mind.friend_turn and not app.mind.busy
        chat.close_window()
        assert not app.mind.friend_turn

    try:
        with patch("diffy.platform_win.autostart.migrate_startup_entry"):
            app.setup()
        root = app.ui_host.acquire_root()
        root.report_callback_exception = lambda _, exc, _tb: errors.append(exc)
        app._room = ExpressionRoom(app, {"locked": False, "proactive": False, "fullscreen": False})
        assert not app._visit_link and not app.den.playroom and app._visit_phase == "idle"
        identity = Path(path)/".test"
        if not phase:
            assert app.rename_companion("Defster" if resident else "Guest-only name")
            assert app.adopt_species("piv" if resident else "que")
            if resident:
                app.den.world["apprentice"] = {"key": "zi", "x": .33, "y": .76, "development": {
                    "lessons": {"loop": {"style": "piv", "copies": 4, "practice": 1}}}}
                assert app.den.store.save(app.den.world)
            app.mind.store.add_message("user", marker)
            app.experience.note("pet")
            app.experience.flush()
            identity.write_text(app.creature.cid)
        assert app.creature.cid == identity.read_text()
        history = app.mind.store.history()
        assert history[-1]["content"] == marker
        if resident:
            assert app.den.world["apprentice"]["development"]["lessons"]["loop"]["copies"] == 4
        private = json.dumps([app.creature.to_dict(), app.den.world, app.experience.to_dict()], sort_keys=True)
        nest = app.nest
        app.open_nest()
        if PLANS and phase == 1:
            root.update()
            prompt = nest._w["request"]
            assert "planned" in prompt.text and prompt.winfo_viewable()
            calendar.return_value += 15
            nest._tick_status()
            assert "starts soon" in prompt.text
            calendar.return_value += 15
            nest._tick_status()
            root.update()
            assert "time for our playdate" in prompt.text and not app._visit_link
            if resident:
                ImageGrab.grab(window=frame_hwnd(nest.win)).save(OUT/"home.png")
            prompt.invoke()
        elif REQUESTS and phase == 2:
            root.update()
            prompt = nest._w["request"]
            assert prompt.winfo_viewable()
            assert "miss a friend" in prompt.text and not app._visit_link
            if resident:
                ImageGrab.grab(window=frame_hwnd(nest.win)).save(OUT/"home.png")
            prompt.invoke()
        else:
            nest.show_den_story("Playdates")
        card = nest._w["playdates"]
        tick()
        if phase == 0:
            assert not app.friend_rows()
            press("remember")
            assert cfg.get("den.remember_friends")
            if resident:
                press("glim")
                until(lambda: app.friend_rows())
                press("leave")
                assert app.friend_rows()[0]["name"] == "Glim"
                shot("choose")
                if PLANS:
                    calendar.return_value -= 15
                    press("friends")
                    press("see_Glim")
                    press("schedule")
                    press("plus15")
                    press("save_time")
                    calendar.return_value += 15
                    press("meet")
                    assert app.den.playroom.local and app.den.playroom.zi_welcome
                    assert not app._visit_link
                    until(lambda: app.friend_rows()[0]["visits"] == 2)
                    press("leave")
                    assert not app.playdate_plans()
                    print("Local calendar and return with Zi passed", flush=True)
        else:
            rows = app.friend_rows()
            contact = next(r for r in rows if not r["local"])
            name = contact["name"]
            assert contact["visits"] == phase
            assert contact["zi_visits"] == (phase if resident else 0)
            if PLANS:
                if phase == 1:
                    date, = app.playdate_plans()
                    assert date.plan.minute == start_minute+60 and date.plan.zi == resident
                    assert date.name == name and date.status == "Time to play"
                    ask("When is our next playdate?", name)
                    ask("When is Zi’s next playdate?", name if resident else "No matching")
                    if resident:
                        shot("due")
                        press("meet_join")
                        press("back")
                        assert not app._visit_link and app.playdate_plans() == (date,)
                else:
                    assert not app.playdate_plans()
                    ask("When is our next playdate?", "No matching")
            if REQUESTS:
                if phase == 2:
                    if resident:
                        assert app.playdate_wish().local_form == "glim"
                        press("plan")
                        assert app.den.playroom.local and not app._visit_link
                        press("leave")
                        assert app.playdate_wish().local_form == "glim"
                        press("skip")
                        assert not app.playdate_wish()
                    else:
                        press("later")
                        assert not app.playdate_wish()
                    app._release_friends()
                    assert not app.playdate_wish()
                    clock.return_value += 24
                    until(lambda: "plan" in card.buttons)
                    wish = app.playdate_wish()
                    assert wish.name == name and wish.zi == resident and "orbit" in wish.message
                    ask("Who do you miss?", name)
                    ask("Who does Zi miss?", name if resident else "No playdate request")
                    assert not card.response
                    if resident:
                        shot("request")
                    press("plan")
                    assert not app._visit_link and card.mode == "host"
                    press("back")
                    assert app.playdate_wish() == wish
                    print("Private request, owner choices and invitation review passed", resident, flush=True)
                else:
                    assert not app.playdate_wish()
                    ask("Who do you miss?", "No playdate request")
            if TRADITIONS:
                if phase >= 2:
                    assert favorites(contact)[0].move == "loop"
                    assert favorites(contact)[0].visits == phase
                    assert bool(favorites(contact, zi=True)) == resident
                else:
                    assert not favorites(contact)
                ask(f"What’s our tradition with {name}?", "Moon dance" if phase >= 2 else "still finding")
                ask(f"What does Zi like to do with {name}?",
                    "don’t have" if not resident else "Moon dance" if phase >= 2 else "still finding")
            orbit_only = TRADITIONS and phase == LAST
            assert ("loop" if orbit_only else "star") in contact["recent"][0][0]
            assert not app._visit_link
            if CHARMS:
                shelf = app.playdate_shelf()
                assert len(shelf) == (1 if phase == 1 else 3)
                assert all(n == name and k.zi == resident for n, k in shelf)
                assert shelf[-1][1].hanging == resident
                ask(f"What did we make with {name}?", "Wish star")
                ask("What keepsakes did Zi make?", "Wish star" if resident else "don’t have")
            ask("Who did we play with?", name)
            ask(f"Do you remember {name}?", "orbit" if orbit_only else "star")
            zi_memory = "orbit" if orbit_only else "caught"
            ask("What did Zi play?", zi_memory if resident else "don’t have")
            if resident:
                ask("What does Zi remember?", zi_memory)
                if CHARMS:
                    card.show_keepsakes()
                    tick()
                else:
                    press("friends")
                if phase == LAST:
                    shot("friends")
                press("see_"+name)
                if phase == LAST:
                    shot("story")
                    if CHARMS:
                        assert "Little planet" in [k.design.title for n, k in app.playdate_shelf()]
                        press("hang")
                        assert app._friend_book().hanging().title == "Little planet"
                        shot("shelf")
                        press("newer")
                        with patch("tkinter.messagebox.askyesno", return_value=True):
                            press("remove")
                        assert len(app.playdate_shelf()) == 2
                    with patch("tkinter.messagebox.askyesno", return_value=True):
                        press("forget")
                    assert all(r["local"] for r in app.friend_rows())
                    if CHARMS:
                        assert not app.playdate_shelf()
                        assert app._friend_book().hanging() is None
                        ask(f"What did we make with {name}?", "don’t have")
                    if TRADITIONS:
                        ask(f"What’s our tradition with {name}?", "don’t have")
                    ask("Who did we play with?", "Glim")
                    ask(f"Do you remember {name}?", "don’t have")
                    press("glim")
                    assert app.den.playroom.welcome and app.den.playroom.zi_welcome
                    press("leave")
                    assert app.friend_rows()[0]["visits"] == (2 if PLANS else 1)
                else:
                    press("back")
                    press("back")
            if phase == LAST:
                assert app.mind.store.history() == history
                print(f"Reopened {phase} visits, checked Zi attribution and local chat", resident, flush=True)

        barrier()
        if host:
            press("meet" if PLANS and phase == 1 else "plan" if REQUESTS and phase == 2 else "host")
            press(LOCAL)
            until(lambda: "copy" in card.buttons)
            codes = []
            with patch.object(card.frame, "clipboard_clear"), patch.object(
                    card.frame, "clipboard_append", side_effect=codes.append):
                press("copy")
            invitation = codes.pop()
            assert invitation.startswith(REMEMBER)
            pipe.send(invitation)
            until(lambda: app._visit_phase == "knock")
            assert app._visit_link.friend is None and not app._friend_visit
            press("approve")
        else:
            press("meet_join" if PLANS and phase == 1 else "join")
            until(pipe.poll)
            invitation = pipe.recv()
            card.entry.insert(0, invitation)
            press("review")
            press("request")
        until(lambda: app.den.playroom and app.den.playroom.beat)
        room = app.den.playroom
        assert room.welcome == (0 < phase < LAST)
        assert room.zi_welcome == (0 < phase < LAST and resident)
        special = TRADITIONS and phase == 2
        assert room.tradition == ("loop" if special else None)
        assert room.zi_tradition == ("loop" if special and resident else None)
        assert room.players[int(host)].form == ("que" if resident else "piv")
        assert app._friend_visit and app._friend_visit.zi == resident
        if phase == LAST:
            # One owner forgot. Neither recognizes the other, even at the
            # same address and with the same form. Stop before a new memory.
            barrier()
        else:
            if phase:
                assert app._friend_visit.before.name == name
            if resident:
                if phase == LAST-1 and record:
                    filename = ("Defster-Zi-traditions.mp4" if TRADITIONS else
                                "Defster-Zi-keepsakes.mp4" if CHARMS else "Defster-Zi-reunion.mp4")
                    w, h = app.den.frame_size()
                    video = subprocess.Popen([
                        "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "rawvideo",
                        "-pix_fmt", "bgra", "-s", f"{w}x{h}", "-r", "24", "-i", "-", "-an",
                        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "14", "-movflags",
                        "+faststart", str(OUT/filename)], stdin=subprocess.PIPE)
                if not special:
                    press("again" if phase else "star")
            start = time.perf_counter()
            frames = 0
            capture = resident and phase == LAST-1
            requested = False
            target = "loop" if TRADITIONS else "star"
            while target not in app._friend_visit.moves:
                tick()
                assert time.perf_counter()-start < (21 if TRADITIONS else 13)
                if capture and room.elapsed >= 1.55:
                    shot("return")
                    capture = False
                    if special:
                        assert not app._friend_visit.moves
                        assert "Little orbit" in card.buttons["again"].text
                        press("again")
                if TRADITIONS and host and not special and not requested and room.turn.move == "star":
                    press("loop")
                    requested = True
                if video:
                    while frames/24 < time.perf_counter()-start:
                        video.stdin.write(app.den_window.frame.tobytes())
                        frames += 1
            if TRADITIONS:
                expected = ("wave", "loop") if special else ("wave", "star", "loop")
                assert app._friend_visit.moves == expected
                if special:
                    assert not app._friend_visit.kept
                assert bool(favorites(app.friend_rows()[0])) == bool(phase)
            assert app.friend_rows()[0]["visits"] == phase+1
            if not TRADITIONS:
                assert app.friend_rows()[0]["recent"][0][0] == ("wave", "star")
            if CHARMS:
                first = app._friend_visit.kept[0]
                assert first.design.title == "Wish star" and first.zi == resident
                if phase == 1:
                    # One owner chooses the orbit, the other starts a new pass.
                    if resident:
                        press("loop")
                    requested = False
                    while len(app._friend_visit.kept) < 2 or room.elapsed < 20.:
                        tick()
                        assert time.perf_counter()-start < 25
                        if host and not requested and room.turn.move == "loop":
                            press("star")
                            requested = True
                        if video:
                            while frames/24 < time.perf_counter()-start:
                                video.stdin.write(app.den_window.frame.tobytes())
                                frames += 1
                    assert app._friend_visit.kept[0].design.title == "Little planet"
                    if resident:
                        shot("made")
                # Compare the public designs via the test channel, never the app.
                designs = [k.design for k in app._friend_visit.kept]
                pipe.send(designs)
                until(pipe.poll)
                assert pipe.recv() == designs
            barrier()
        if host:
            app._on_command(CMD_LEAVE)
        else:
            until(lambda: app._visit_phase == "idle")
        assert not app.den.playroom and app._visit_link is None
        assert app.mind.store.history() == history
        assert json.dumps([app.creature.to_dict(), app.den.world, app.experience.to_dict()],
                          sort_keys=True) == private
        if PLANS and phase == 0:
            name = app.friend_rows()[0]["name"]
            press("friends")
            press("see_"+name)
            press("schedule")
            if resident:
                press("plus60")
                shot("picker")
                press("save_time")
                times = []
                with patch.object(card.frame, "clipboard_clear"), patch.object(
                        card.frame, "clipboard_append", side_effect=times.append):
                    press("time_"+name)
                assert times == ["2027-01-12 20:00 UTC"]
                pipe.send(times[0])
            else:
                until(pipe.poll)
                with patch.object(card.when, "clipboard_get", return_value=pipe.recv()):
                    card.when.event_generate("<<Paste>>")
                assert card.when.get() == "2027-01-12 20:00 UTC"
                press("save_time")
            meeting, = app.playdate_plans()
            assert meeting.name == name and meeting.plan.minute == start_minute+60
            assert meeting.plan.zi == resident and not app._visit_link
            assert not app.playdate_wish()
            ask("When is our next playdate?", name)
            print("Owner-approved UTC time and private recall passed", resident, flush=True)
            barrier()
        if PLANS and phase == 1:
            assert not app.playdate_plans()
            print("Correct reunion cleared reminder", resident, flush=True)
        if CHARMS and resident and phase == 0:
            press("friends")
            press("see_"+app.friend_rows()[0]["name"])
            press("hang")
            assert app._friend_book().hanging().title == "Wish star"
        if CHARMS and resident and phase == 1:
            from PIL import Image
            from diffy.den import charms
            assert app.set_den_open(True)
            with patch.object(charms, "hang", wraps=charms.hang) as draw:
                app._tick_den(time.perf_counter(), .02)
                assert draw.call_args.args[1].title == "Wish star"
            Image.fromarray(app.den_window.frame[..., [2, 1, 0, 3]]).save(OUT/"home.png")
            app.set_den_open(False)
        if CHARMS and not resident and phase == 2:
            assert len(app.playdate_shelf()) == 3
        if TRADITIONS and phase == LAST and not resident:
            assert favorites(app.friend_rows()[0])[0].visits == 3
        label = ("No recognition after forgetting" if phase == LAST else
                 ("First playdate", "Return after role swap", "Traditional greeting and replay")[phase])
        print(label,
              "resident" if resident else "visitor", "passed", flush=True)
    finally:
        if video:
            video.stdin.close()
            assert video.wait(timeout=25) == 0
        app.shutdown()
    for f in Path(path).rglob("*"):
        if f.is_file():
            raw = f.read_bytes()
            assert invitation.encode() not in raw and ("private local note "+str(not resident)).encode() not in raw
            if f.name == "friends.json":
                assert all(word not in raw for word in (b'"visits"', b"Defster", b"Guest-only name", b"127.0.0.1"))


def tradition_preview():
    """Four simulated reunions for comparing the greetings side by side."""
    import numpy as np
    from PIL import Image
    from diffy.den.pairing import Player
    from diffy.den.playroom import Playroom
    from diffy.den.traditions import TRADITIONS

    frames = []
    w, h = 560, 420
    for move in TRADITIONS:
        room = Playroom((w, h), (Player("piv", True), Player("que")), local=True)
        room.welcome = room.zi_welcome = True
        room.tradition = room.zi_tradition = move
        for _ in range(7):
            room.advance(.25)
        frame = np.empty((h, w, 4), np.uint8)
        room.render_into(frame, 1/60)
        frames.append(frame[..., [2, 1, 0, 3]])
    Image.fromarray(np.hstack(frames)).save(OUT/"greetings.png")


def main():
    assert not (CHARMS and TRADITIONS), "Run each journey separately"
    OUT.mkdir(parents=True, exist_ok=True)
    if TRADITIONS:
        tradition_preview()
    if CHARMS:
        from PIL import Image
        from diffy.den.charms import Design, MOTIFS, hang
        from diffy.den.playroom import _sky
        sheet = _sky(900, 252)
        for i, motif in enumerate(MOTIFS):
            hang(sheet, Design(motif, "que", "piv", True), 144+204*i, 125, 168)
        Image.fromarray(sheet[..., [2, 1, 0, 3]]).save(OUT/"designs.png")
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        for folder in (a, b):
            (Path(folder)/".test").touch()
        for phase in range(LAST+1):
            pipes = mp.Pipe()
            processes = [mp.Process(target=run, args=(folder, i == 0, phase, pipes[i],
                                                       "--record" in sys.argv))
                         for i, folder in enumerate((a, b))]
            for proc in processes:
                proc.start()
            for proc in processes:
                proc.join(55)
                if proc.is_alive():
                    proc.terminate()
                    proc.join()
            for pipe in pipes:
                pipe.close()
            assert all(p.exitcode == 0 for p in processes), [p.exitcode for p in processes]


if __name__ == "__main__":
    main()
