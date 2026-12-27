"""Private-room boundaries, shared choreography and real TLS invitation lifetimes."""
from __future__ import annotations

import json
from pathlib import Path
import socket
import ssl
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from diffy.den import pairing
from diffy.den.pairing import LOCAL, Cue, Link, Player, parse_invite
from diffy.den.playroom import Playroom

HOST, FRIEND = Player("piv.lumen", True), Player("que")


def wait_for(check, seconds=4.):
    deadline = time.monotonic()+seconds
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError("Playdate state transition timed out")
        time.sleep(.01)


class Contract(unittest.TestCase):
    def test_only_fixed_private_endpoints(self):
        key = bytes(32)
        for ip in (LOCAL, "10.0.0.9", "172.30.0.1", "192.168.0.1"):
            text = pairing._encode(ip, 54321, key)
            self.assertEqual(parse_invite(text), (ip, 54321, key))
        for ip in ("0.0.0.0", "127.0.0.2", "169.254.0.1", "239.0.0.1",
                   "203.0.113.10", "192.0.2.9", "host.example", "::1"):
            with self.assertRaises(ValueError):
                Link.host(HOST, ip)
        for bad in (text+"x", text[:-1], text.replace("den1", "den2"), None,
                    pairing._encode(LOCAL, 80, key), "den1-"+"é"*51):
            with self.assertRaises(ValueError):
                parse_invite(bad)

    def test_all_and_only_known_forms(self):
        for i in range(1, 13):
            self.assertEqual(Player.read(i).code(), i)
        for bad in (0, 13, 32, 255):
            self.assertRaises(ValueError, Player.read, bad)
        self.assertRaises(ValueError, Player("my private name").code)

    def test_a_tap_during_an_automatic_turn_keeps_its_slot(self):
        for hosting in (False, True):
            link = Link(HOST, hosting)
            peer = Mock()

            def incoming(_size):
                # Both sides have already chosen this beat. The local tap
                # arrives while the worker is receiving the response.
                self.assertTrue(link.suggest("star"))
                link._stop.set()
                return bytes([0 if hosting else len(pairing.MOVES) + 2])

            peer.recv = incoming
            link._play(peer)
            link._stop.clear()
            self.assertIsNotNone(link.poll())
            self.assertFalse(link.suggest("hop"))

    def test_idle_has_no_network(self):
        with patch("socket.socket") as sock:
            room = Playroom((320, 240), (HOST, FRIEND), local=True)
            self.assertFalse(room.suggest("remember this"))
            self.assertTrue(room.suggest("star"))
            self.assertFalse(room.suggest("loop"))
            for _ in range(20):
                room.advance(.25)
            self.assertEqual(room.turn, Cue(0, "star"))
            self.assertTrue(room.suggest("loop"))
            sock.assert_not_called()


@unittest.skipUnless(getattr(ssl, "HAS_PSK", False), "requires Python TLS-PSK support")
class TwoPeers(unittest.TestCase):
    def setUp(self):
        self.a = Link.host(HOST, LOCAL)
        self.addCleanup(self.a.close)
        wait_for(lambda: self.a.state == "inviting")
        self.invite = self.a.code

    def join(self, code=None):
        b = Link.join(FRIEND, code or self.invite)
        self.addCleanup(b.close)
        return b

    def pair(self):
        b = self.join()
        wait_for(lambda: self.a.state == "knock" and b.state == "waiting")
        self.assertFalse(self.a.code)
        self.assertIsNone(self.a.cast)
        self.assertIsNone(b.cast)
        self.assertFalse(b.approve())
        self.assertFalse(b.suggest("wave"))
        self.assertTrue(self.a.approve())
        wait_for(lambda: b.state == self.a.state == "playing")
        return b

    def test_owner_confirmation_then_both_lead(self):
        with patch.object(pairing, "TURN", .6):
            b = self.pair()
            self.assertEqual(self.a.cast, b.cast)
            self.assertEqual(b.cast, (HOST, FRIEND))

            def shared():
                wait_for(lambda: not b._cues.empty() and not self.a._cues.empty())
                cue = b.poll()
                self.assertEqual(cue, self.a.poll())
                return cue

            self.assertEqual(shared(), Cue(0, "wave"))
            self.assertFalse(b.suggest("free text"))
            self.assertTrue(b.suggest("star"))
            self.assertFalse(b.suggest("hop"))
            self.assertEqual(shared(), Cue(1, "star"))
            self.assertTrue(self.a.suggest("bow"))
            self.assertEqual(shared(), Cue(0, "bow"))
            b.close()
            wait_for(lambda: self.a.state == "disconnected")
            self.assertFalse(self.a.suggest("loop"))
            self.assertIsNone(self.a.poll())
            self.assertIsNone(self.a.cast)

    def test_invalid_key_does_not_admit_or_spend_invite(self):
        ip, port, _ = parse_invite(self.invite)
        bad = self.join(pairing._encode(ip, port, bytes(32)))
        wait_for(lambda: bad.state == "unavailable")
        self.assertEqual(self.a.state, "inviting")
        self.assertIsNone(self.a.cast)
        self.assertEqual(self.pair().cast, (HOST, FRIEND))

    def test_one_guest_no_replay_and_no_listener_while_playing(self):
        b = self.pair()
        old = self.join()
        wait_for(lambda: old.state == "unavailable")
        self.assertEqual(b.state, "playing")
        self.a.close()
        wait_for(lambda: b.state == "disconnected")
        replay = self.join()
        wait_for(lambda: replay.state == "unavailable")
        self.assertIsNone(replay.cast)

    def test_decline_before_disclosure(self):
        b = self.join()
        wait_for(lambda: self.a.state == "knock" and b.state == "waiting")
        self.a.close()
        wait_for(lambda: b.state == "declined")
        self.assertIsNone(b.cast)
        self.assertIsNone(b.poll())
        self.assertFalse(self.a._thread.is_alive())

    def test_expire_waiting_and_active(self):
        self.a.expires = 0
        wait_for(lambda: self.a.state == "expired")
        self.assertFalse(self.a.code)
        self.a = Link.host(HOST, LOCAL)
        self.addCleanup(self.a.close)
        wait_for(lambda: self.a.state == "inviting")
        self.invite = self.a.code
        b = self.pair()
        self.a.expires = 0
        wait_for(lambda: self.a.state == "expired" and b.state == "disconnected")
        self.assertIsNone(self.a.cast)

    def test_close_during_handshake_and_no_fallback(self):
        ip, port, _ = parse_invite(self.invite)
        with socket.create_connection((ip, port), timeout=2):
            wait_for(lambda: isinstance(self.a._socket, ssl.SSLSocket))
            self.a.close()
            wait_for(lambda: not self.a._thread.is_alive())
        self.assertFalse(self.a.code)
        with patch.object(pairing, "_context", side_effect=NotImplementedError):
            disabled = Link.host(HOST, LOCAL)
            self.addCleanup(disabled.close)
            wait_for(lambda: disabled.state == "unavailable")
            self.assertFalse(disabled.code)

    def test_unknown_frame_is_not_an_action(self):
        for code in (0, 11, 42, 255):
            with self.assertRaises(ValueError):
                self.a._publish(code)
        self.assertTrue(self.a._cues.empty())


class RoomTests(unittest.TestCase):
    def test_same_pixels_and_physics_across_pump_rates(self):
        for trio in (True, False):
            players = (Player("glim.crown", trio), Player("que.edge"))
            a, b = [Playroom((320, 240), players) for _ in range(2)]
            self.assertEqual(len(a.dots), 3 if trio else 2)
            frames = []
            for room, hz in ((a, 30), (b, 60)):
                room.begin(Cue(1, "star"))
                for _ in range(hz):
                    room.advance(1/hz)
                frame = np.empty((240, 320, 4), dtype=np.uint8)
                room.render_into(frame, 1/30)
                frames.append(frame)
                for dot in room.dots:
                    self.assertAlmostEqual(dot.t, 1.)
                    self.assertTrue(room.region.contains(*dot.body.center))
            np.testing.assert_array_equal(*frames)

    def test_offline_pair_alternates_and_brings_species_moves(self):
        room = Playroom((320, 240), (HOST, FRIEND), local=True)
        turns = [room.turn]
        for _ in range(94):
            room.advance(.25)
            if room.turn != turns[-1]:
                turns.append(room.turn)
        self.assertEqual(turns, [Cue(0, "wave"), Cue(1, "star"), Cue(0, "loop"),
                                 Cue(1, "wave"), Cue(0, "star"), Cue(1, "hop")])

    def test_zi_intercepts_star_and_moves_are_distinct(self):
        room = Playroom((560, 420), (HOST, FRIEND))
        room.begin(Cue(0, "star"))
        seen = []
        for _ in range(270):
            room.advance(1/60)
            d = [np.linalg.norm(p.body.center-room.spark) for p in room.dots]
            if min(d) < 65 and (not seen or seen[-1] != int(np.argmin(d))):
                seen.append(int(np.argmin(d)))
        self.assertEqual(seen, [0, 2, 1, 0])
        paths = []
        for move in pairing.MOVES:
            room.begin(Cue(0, move))
            room.advance(.25)
            paths.append(tuple(room._target(0)))
        self.assertEqual(len(set(paths)), len(pairing.MOVES))
        self.assertRaises(ValueError, room.begin, Cue(3, "wave"))
        self.assertRaises(ValueError, room.begin, Cue(1, "save"))

    def test_public_visit_ignores_saved_world_and_never_persists_guest(self):
        from diffy.den.runtime import DenRuntime
        from diffy.den.store import DenStore
        from diffy.sim.region import Rect
        with tempfile.TemporaryDirectory() as temp:
            frames = []
            for n in (0, 1):
                path = Path(temp) / f"den{n}.json"
                rt = DenRuntime(DenStore(str(path)))
                rt.enabled = True
                rt.world["anchor"]["rx"] = .25+n*.55
                rt.world["apprentice"] = {"key": "zi", "development": {"assists": n+1}}
                rt._persist()
                before = json.loads(path.read_text())
                rt.begin_playdate((HOST, FRIEND))
                rt.stored_toy = Mock(side_effect=AssertionError("Private store accessed"))
                frame = np.zeros((420, 560, 4), np.uint8)
                rt.playdate_frame(frame, .2, [Rect(100*n, 0, 1920, 1080)])
                frames.append(frame)
                rt._persist()
                self.assertEqual(before, json.loads(path.read_text()))
                self.assertIsNone(DenRuntime(rt.store).playroom)
            np.testing.assert_array_equal(*frames)


class Holds(unittest.TestCase):
    def make_app(self):
        from diffy.app import DiffyApp
        from diffy.room import ExpressionRoom
        app = DiffyApp.__new__(DiffyApp)
        app.stage = None
        app.den = SimpleNamespace(enabled=True, playroom=None, ceremony=None, builder=None,
                                  pressing=None, lesson=None, state="closed", world={}, apprentice=None)
        app.den_window = SimpleNamespace(hwnd=1)
        app.sim = app.trail_engine = None
        app.cfg = {"den.enabled": True}
        app.creature = SimpleNamespace(species="piv", evolution={})
        app.hidden = app.paused = False
        app._visit_phase, app._visit_link, app._visit_note = "idle", None, ""
        app._room = ExpressionRoom(app, {"locked": False})
        return app

    def test_private_invitation_and_visit_hold_proactive_observations(self):
        app = self.make_app()
        self.assertFalse(app._room.social_hold())
        for phase in ("opening", "inviting", "knock", "connecting", "waiting", "playing"):
            app._visit_phase = phase
            self.assertTrue(app._room.social_hold())
        app.end_playdate()
        self.assertFalse(app._room.social_hold())

    def test_locked_unknown_disabled_and_air_gates(self):
        from diffy.room import ExpressionRoom
        with patch.object(Link, "host") as start:
            for probe in ({"locked": True}, {}):
                app = self.make_app()
                app._room = ExpressionRoom(app, probe)
                self.assertFalse(app.playdate_action("host", LOCAL))
            for key, value in (("den.enabled", False), ("presentation.enabled", True)):
                app = self.make_app()
                app.cfg[key] = value
                self.assertFalse(app.playdate_action("host", LOCAL))
            app = self.make_app()
            app.stage = object()
            self.assertFalse(app.playdate_action("host", LOCAL))
            start.assert_not_called()

    def test_permission_loss_and_failed_render_disconnect(self):
        for failure in ("hidden", "paused", "den", "window"):
            app = self.make_app()
            link = Mock(state="playing")
            app._visit_link, app._visit_phase = link, "playing"
            app.den.playroom = object()
            app.den_window = Mock(hwnd=1)
            app.overlay = Mock(visible=False)
            app.trail_overlay = None
            if failure in ("paused", "hidden"):
                setattr(app, failure, True)
            elif failure == "den":
                app.cfg["den.enabled"] = False
            else:
                app.den.playdate_frame = Mock(side_effect=RuntimeError("frame fault"))
                app.region = SimpleNamespace(rects=())
            self.assertFalse(app._tick_playdate(.1))
            link.close.assert_called_once()
            self.assertIsNone(app.den.playroom)
            self.assertIsNone(app._visit_link)
            app.den_window.present.assert_not_called()


if __name__ == "__main__":
    unittest.main()
