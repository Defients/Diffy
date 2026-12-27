"""Public pixel boundary, anonymous polls, local bot and session teardown."""
import http.client
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from diffy.config import Config
from diffy.den.stage import Stage, HZ, POLL_SECONDS
from diffy.events.relay import COMMANDS, send, session_path
from diffy.events.schema import validate_event
from diffy.events.server import BIND_HOST, EventInterface, generate_token


class PublicPerformance(unittest.TestCase):
    def test_same_output_despite_private_lives(self):
        from diffy.app import DiffyApp

        def cast(private):
            app = DiffyApp.__new__(DiffyApp)
            app.cfg = {"den.enabled": True, "capture.size": 320, "capture.duo": True,
                       "render.theme": "custom", "render.custom_theme": private}
            app.creature = SimpleNamespace(species="piv", evolution={"branch": "piv.lumen"},
                                           name=private, cid=private)
            app.den = SimpleNamespace(world={"apprentice": {"key": "zi", "development": private},
                                             "toy": {"keepsakes": private}}, apprentice=None)
            app.sim = app.overlay = app.experience = app.mind = app.den_window = private
            stage = app._make_stage()
            self.assertIsNot(stage.sim, app.sim)
            self.assertIsNotNone(stage.zi)
            self.assertNotEqual(stage.actors[0][1]["theme"], "custom")
            stage.request("cheer")
            stage.request("bow")
            stage.advance(.25)
            return stage.render(.25)

        a = cast("private user text and remembered words")
        b = cast({"motif": (33, 62), "screen": "a different desktop"})
        np.testing.assert_array_equal(a, b)
        self.assertTrue(np.all(a[..., 3] == 255))
        self.assertGreater(np.std(a[..., :3]), 10)

    def test_distinct_bodies_sizes_and_key_matte(self):
        for size in (320, 480, 640):
            with self.subTest(size=size):
                stage = Stage(size, "chroma", species="piv", zi=True)
                stage.request("hop")
                stage.advance(.1)
                plate = stage.render(.1)
                self.assertEqual(plate.shape, (size, size, 4))
                self.assertEqual(tuple(plate[0, 0]), (0, 255, 0, 255))
                self.assertTrue(np.all(plate[..., 3] == 255))
                # Cyan cores must never be composited over green before OBS sees them.
                for _, _, actor, _ in stage.actors:
                    x, y = np.round(actor.body.center).astype(int)
                    b, g, _, _ = map(int, plate[y, x])
                    self.assertGreater(b, 115)
                    self.assertLess(g-b, 20)
                self.assertAlmostEqual(stage.zi.t, stage.sim.t)
                self.assertLess(stage.zi.body.radius[0], stage.sim.body.radius[0])

    def test_pair_responds_together_without_learning(self):
        stage = Stage(480, "opaque", species="que", zi=True)
        before = stage.zi.to_dict((0, 0, 480, 480))["development"]
        stage.request("cheer")
        for _ in range(3):
            stage.advance(.25)
        self.assertLess(stage.sim.body.center[1], stage.left[1] - 35)
        # Zi follows a little later.
        stage.advance(.25)
        stage.advance(.25)
        self.assertLess(stage.zi.body.center[1], stage.right[1] - 25)
        self.assertEqual(stage.zi.to_dict((0, 0, 480, 480))["development"], before)

    def test_vote_countdown_tie_break_and_forgetting(self):
        stage = Stage(320, "opaque", species="piv", zi=True)
        for name in ("hop", "orbit"):
            self.assertTrue(stage.request(name))
        stage.step_count = int(POLL_SECONDS * HZ) - 2
        stage.advance(1/HZ)
        self.assertIsNone(stage.winner)
        self.assertFalse(stage.embers)
        stage.advance(1/HZ)
        self.assertEqual(stage.winner, "loop")
        self.assertIsNone(stage.deadline)
        self.assertEqual(sum(stage.votes.values()), 0)
        self.assertTrue(stage.request("wave"))
        self.assertEqual(stage.action, "loop")
        stage.request("bow")
        stage.reset_audience()
        self.assertFalse(stage.embers)
        self.assertIsNone(stage.deadline)
        self.assertIsNone(stage.action)
        self.assertIsNone(stage.winner)
        self.assertFalse(any(stage.votes.values()))

    def test_absent_zi_invalid_input_and_bounded_state(self):
        stage = Stage(320, "opaque", species="que", branch="glim.crown")
        self.assertIsNone(stage.zi)
        self.assertEqual(stage.style[0], "hop")
        for name in ("say this", "chat", "!cheer", "memory", ["wave"]):
            self.assertFalse(stage.request(name))
        for _ in range(1000):
            stage.request("bow")
        self.assertLessEqual(len(stage.embers), 24)
        self.assertLessEqual(stage.votes["bow"], 99)
        stage.advance(600)
        self.assertLessEqual(stage.step_count, HZ//4)
        self.assertRaises(ValueError, Stage, 1024, "opaque")
        self.assertRaises(ValueError, Stage, 480, "desktop")


class LocalBot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        self.clock = 0.
        self.feed = EventInterface(generate_token(), 0, stage=True, clock=lambda: self.clock)
        self.assertTrue(self.feed.start())
        self.addCleanup(self.feed.close)
        self.port = self.feed._httpd.server_port
        self.link = session_path(self.folder)
        self.link.write_text(json.dumps({"token": self.feed.token, "port": self.port}))

    def post(self, raw, token=None, method="POST"):
        conn = http.client.HTTPConnection(BIND_HOST, self.port, timeout=2)
        try:
            conn.request(method, "/event", raw, {"X-Diffy-Token": token or self.feed.token})
            res = conn.getresponse()
            body = res.read()
            self.assertNotIn(b"PRIVATE", body)
            self.assertNotIn(self.feed.token.encode(), body)
            return res.status
        finally:
            conn.close()

    def test_exact_commands_only_and_no_viewer_content(self):
        for name in COMMANDS:
            self.clock += 10
            self.assertEqual(send(name, folder=self.folder), 202)
            self.assertEqual(self.feed.drain()[0][0], name[1:])
        # The stage shows uppercase prompts. Only the bot helper folds case.
        self.clock += 1.
        self.assertEqual(send("!BOW", folder=self.folder), 202)
        self.assertEqual(self.feed.drain()[0][0], "bow")
        self.assertEqual(self.post('{"event":"BOW"}'), 400)
        for command in ("!wave extra", "!chat", "A: !bow", "!wave\n", "!BO W", "wave"):
            self.assertEqual(send(command, folder=self.folder), 400)
        self.assertIsNone(validate_event({"event": "hop"}))
        self.assertEqual(self.post('{"event":"orbit","tag":"PRIVATE"}'), 202)
        self.assertNotIn("PRIVATE", repr(self.feed.drain()))
        self.assertEqual(self.post('{"event":"bow"}', token="PRIVATE"), 401)
        for bad in ('{"event":"wave","event":"hop"}', '{"event":"orbit","text":"PRIVATE"}',
                    '{"event":"chat"}', '{"event":"PRIVATE"}'):
            self.assertEqual(self.post(bad), 400)
        for method in ("GET", "DELETE", "PUT", "PRIVATE"):
            self.assertGreaterEqual(self.post("", method=method), 400)
        self.assertFalse(self.feed.drain())

    def test_simultaneous_arrivals_share_one_cooldown(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=5) as pool:
            codes = list(pool.map(lambda _: send("!wave", folder=self.folder), range(10)))
        self.assertEqual(codes.count(202), 1)
        self.assertEqual(codes.count(429), 9)
        self.assertEqual(len(self.feed.drain()), 1)

    def test_failed_frame_disconnects_without_using_private_pixels(self):
        from diffy.app import DiffyApp
        app = DiffyApp.__new__(DiffyApp)
        app.event_interface, app._session_file = self.feed, self.link
        app.hidden = app.paused = False
        app._stage_last = 0.
        app.stage = Mock()
        app.stage.render.side_effect = RuntimeError("render failed")
        cw = app.capture_window = Mock(visible=True, hwnd=100)
        app.overlay = Mock()
        with self.assertLogs(level="ERROR"):
            app._tick_capture(.1)
        self.assertIsNone(app.stage)
        self.assertIsNone(app.event_interface)
        self.assertFalse(self.link.exists())
        cw.present.assert_not_called()
        cw.destroy.assert_called_once()
        self.assertFalse(app.overlay.mock_calls)

    def test_pacing_and_stop_discard(self):
        for command in ("!hop", "!wave", "!orbit", "!cheer", "!bow", "!pat"):
            self.assertEqual(send(command, folder=self.folder), 202)
            self.assertEqual(send(command, folder=self.folder), 429)
        self.feed.close()
        self.assertFalse(self.feed.drain())
        self.assertFalse(self.feed.token)
        self.assertFalse(self.feed._accepting)
        self.assertEqual(self.feed._enqueue(validate_event({"event": "wave"}))[0], 403)

    def test_bad_link_and_missing_link_do_not_connect(self):
        with patch("diffy.events.relay.http.client.HTTPConnection") as http:
            for info in ([], {"port": True, "token": "a"*32}, {"port": 8471, "token": "no"},
                         {"port": 99999, "token": "a"*32}):
                self.link.write_text(json.dumps(info))
                self.assertEqual(send("!wave", folder=self.folder), 0)
            self.link.unlink()
            self.assertEqual(send("!wave", folder=self.folder), 0)
            http.assert_not_called()

    def test_stage_events_never_enter_private_bridge(self):
        from diffy.app import DiffyApp
        app = DiffyApp.__new__(DiffyApp)
        app.event_interface = self.feed
        private = Mock()
        app.sim = SimpleNamespace(mind_bridge=private)
        app.stage = Stage(320, "opaque", zi=True)
        app.paused = app.hidden = False
        self.assertEqual(send("!wave", folder=self.folder), 202)
        self.clock += 4.
        self.assertEqual(send("!ember", folder=self.folder), 202)
        app._tick_events(self.clock)
        self.assertEqual(app.stage.action, "ember")
        self.assertEqual(len(app.stage.embers), 1)
        private.request.assert_not_called()

    def test_restart_cannot_reopen_old_capture_or_listener(self):
        path = Path(self.folder) / "config.json"
        path.write_text(json.dumps({"capture": {"enabled": True, "size": 320},
                                    "events": {"enabled": True, "token": "OLD"}}))
        cfg = Config(str(path))
        self.assertFalse(cfg.get("capture.enabled"))
        self.assertFalse(cfg.get("events.enabled"))
        self.assertEqual(cfg.get("events.token"), "")
        self.assertEqual(cfg.get("capture.size"), 320)


if __name__ == "__main__":
    unittest.main()

