"""Audience events — bounded finite effects, never private data.

Named for the interface they test: the audience-event endpoint in
diffy/events/. (tests/test_events.py is the V1.4.1 tactile event bus
suite — a different events domain entirely.)

The acceptance gates, as tests:

  * harness-injected events produce bounded finite effects — the only
    thing an event can become is one gesture request on the behavior
    bridge, drawn from the same finite enum a model reply uses
  * never reach private data — the interface cannot read state, write
    files, or accept content; validated structurally and behaviorally
  * offline functionality unaffected with the interface disabled —
    the default is off, and off means no socket, no thread, no cost
"""

import http.client
import ipaddress
import json
from pathlib import Path
import time
import unittest

from diffy.events.schema import EVENT_EFFECTS, RateLimiter, validate_event
from diffy.events.server import BIND_HOST, EventInterface, generate_token
from diffy.mind.contracts import AnimationIntent


class SchemaTests(unittest.TestCase):
    """The finite validation — fail-closed on everything but the enum."""

    def test_every_known_event_validates(self):
        for name in EVENT_EFFECTS:
            out = validate_event({'event': name})
            self.assertIsNotNone(out, f'{name} should validate')
            event, gesture, priority, cooldown, tag = out
            self.assertEqual(event, name)
            self.assertIsInstance(gesture, AnimationIntent)
            self.assertGreater(cooldown, 0)

    def test_effects_are_finite_body_gestures_only(self):
        """The entire reachable effect space is the table — every value
        a behavior-bridge gesture at priority ≤ 1. Nothing else exists."""
        for name, (gesture, priority, cooldown) in EVENT_EFFECTS.items():
            self.assertIsInstance(gesture, AnimationIntent)
            self.assertLessEqual(priority, 1,
                                 'audience must never outrank the creature')

    def test_unknown_events_reject(self):
        for bad in ({'event': 'explode'}, {'event': ''},
                    {'event': 'CHEER'}, {'event': 'Cheer'},
                    {'event': 'cheer '}, {'event': None}, {'event': 7},
                    {'event': ['cheer']}):
            self.assertIsNone(validate_event(bad), bad)

    def test_content_injection_rejects(self):
        for bad in ({'event': 'cheer', 'text': 'say this'},
                    {'event': 'cheer', 'hack': True},
                    {'event': 'cheer', 'tag': 'x' * 1000},
                    {'event': 'cheer', 'tag': 5},
                    {'event': 'cheer", "extra'},
                    ['cheer'], 'cheer', None, 42):
            self.assertIsNone(validate_event(bad), bad)

    def test_validation_never_raises(self):
        class Evil(dict):
            def keys(self):
                raise RuntimeError('evil')
        self.assertIsNone(validate_event(Evil()))


class RateLimiterTests(unittest.TestCase):
    def test_burst_then_paced(self):
        clock = [100.0]
        lim = RateLimiter(rate=0.5, burst=4, clock=lambda: clock[0])
        # burst of 4 allowed back-to-back
        for _ in range(4):
            self.assertTrue(lim.allow('cheer', 0.0))
        self.assertFalse(lim.allow('cheer', 0.0))
        # two seconds refill one token
        clock[0] += 2.0
        self.assertTrue(lim.allow('cheer', 0.0))
        self.assertFalse(lim.allow('cheer', 0.0))

    def test_per_event_cooldown(self):
        clock = [0.0]
        lim = RateLimiter(rate=100.0, burst=100, clock=lambda: clock[0])
        self.assertTrue(lim.allow('cheer', 4.0))
        clock[0] += 2.0
        self.assertFalse(lim.allow('cheer', 4.0))   # inside cooldown
        self.assertTrue(lim.allow('treat', 4.0))    # different event fine
        clock[0] += 2.5
        self.assertTrue(lim.allow('cheer', 4.0))    # cooldown elapsed

    def test_sustained_spam_degrades_to_trickle(self):
        """A raid is bounded: over 100 s of maximal spam, accepted
        events stay near rate*time + burst, nowhere near request count."""
        clock = [0.0]
        lim = RateLimiter(rate=0.5, burst=4, clock=lambda: clock[0])
        accepted = 0
        for i in range(1000):
            clock[0] = float(i) * 0.1   # spam every 100 ms for 100 s
            if lim.allow('cheer', 0.0):
                accepted += 1
        self.assertLess(accepted, 60)   # ~54 expected; spam was 1000


class ServerTests(unittest.TestCase):
    """Real loopback sockets, OS-assigned ports — no collisions."""

    def setUp(self):
        self.token = generate_token()
        self.iface = EventInterface(self.token, 0)  # port 0 = ephemeral
        self.assertTrue(self.iface.start())
        self.port = self.iface._httpd.server_port

    def tearDown(self):
        self.iface.close()

    def post(self, obj, token=None, path='/event', raw=None):
        conn = http.client.HTTPConnection(BIND_HOST, self.port, timeout=3)
        body = raw if raw is not None else json.dumps(obj)
        conn.request('POST', path, body,
                     {'X-Diffy-Token': self.token if token is None else token,
                      'Content-Type': 'application/json'})
        resp = conn.getresponse()
        resp.read()
        code = resp.status
        conn.close()
        return code

    def test_bind_is_loopback_by_construction(self):
        self.assertTrue(ipaddress.ip_address(BIND_HOST).is_loopback)
        # and it is a module constant, not config — no path to remote
        src = Path('diffy/events/server.py').read_text(encoding='utf-8')
        self.assertIn('BIND_HOST = "127.0.0.1"', src)

    def test_valid_event_accepted_and_bounded(self):
        self.assertEqual(self.post({'event': 'cheer'}), 202)
        items = self.iface.drain()
        self.assertEqual(len(items), 1)
        name, gesture, priority, _t = items[0]
        self.assertEqual(name, 'cheer')
        self.assertIsInstance(gesture, AnimationIntent)

    def test_no_token_rejected(self):
        self.assertEqual(self.post({'event': 'cheer'}, token=''), 401)
        self.assertEqual(self.post({'event': 'cheer'}, token='wrong'), 401)

    def test_rejects_before_body_and_closes_cleanly(self):
        # A bot may send its headers and body separately. The server should
        # answer immediately even when the client has yet to send the body.
        conn = http.client.HTTPConnection(BIND_HOST, self.port, timeout=2)
        self.addCleanup(conn.close)
        conn.putrequest("POST", "/event")
        conn.putheader("Content-Length", "16")
        conn.endheaders()
        response = conn.getresponse()
        self.assertEqual(response.status, 401)
        self.assertEqual(json.loads(response.read()), {"status": "unauthorized"})
        for _ in range(20):
            self.assertEqual(self.post({"event": "wave"}, token="wrong"), 401)
        self.assertEqual(self.iface.drain(), [])
        self.assertEqual(self.post({"event": "wave"}), 202)

    def test_malformed_rejected(self):
        self.assertEqual(self.post({'event': 'fly-to-moon'}), 400)
        self.assertEqual(self.post({'event': 'cheer', 'x': 1}), 400)
        self.assertEqual(self.post(None, raw='not json'), 400)
        self.assertEqual(self.post(None, raw='x' * 5000), 413)

    def test_wrong_route_rejected(self):
        self.assertEqual(self.post({'event': 'cheer'}, path='/config'), 404)
        self.assertEqual(self.post({'event': 'cheer'}, path='/'), 404)

    def test_rate_limit_enforced_end_to_end(self):
        # burst 4, then paced — the endpoint itself says 429
        codes = [self.post({'event': 'wave'}) for _ in range(8)]
        self.assertIn(429, codes)
        self.assertLessEqual(codes.count(202), 4)

    def test_queue_is_bounded(self):
        src = Path('diffy/events/server.py').read_text(encoding='utf-8')
        self.assertIn('maxsize=MAX_QUEUE', src)

    def test_no_token_no_service(self):
        iface = EventInterface('', 0)
        self.assertFalse(iface.start())
        self.assertFalse(iface.reachable)

    def test_close_leaves_nothing(self):
        self.iface.close()
        conn = http.client.HTTPConnection(BIND_HOST, self.port, timeout=1)
        with self.assertRaises(Exception):
            conn.request('POST', '/event', '{}', {})
            conn.getresponse()

    def test_interface_carries_no_private_surface(self):
        """No file writes, no state reads, no config mutation — the
        interface object exposes exactly: start/close/drain and its
        bookkeeping. Anything else would be a design violation."""
        public = [n for n in dir(self.iface) if not n.startswith('_')]
        self.assertEqual(sorted(public),
                         ['close', 'drain', 'limiter', 'outbox',
                          'port', 'reachable', 'start', 'token'])


class OfflineDefaultTests(unittest.TestCase):
    """Disabled means zero: no socket, no thread, no cost — and nothing
    else in the app changes behavior."""

    def test_default_config_off(self):
        import os
        import tempfile
        from diffy.config import Config
        tmp = tempfile.mkdtemp()
        cfg = Config(os.path.join(tmp, 'config.json'))
        self.assertFalse(bool(cfg.get('events.enabled', True)))
        self.assertEqual(str(cfg.get('events.token', 'x')), '',
                         'no token before first enable')

    def test_no_thread_without_enable(self):
        import threading
        before = {t.name for t in threading.enumerate()}
        self.assertNotIn('DiffyEventFeed', before)

    def test_tick_events_noop_without_interface(self):
        import types
        from diffy.app import DiffyApp
        app = types.SimpleNamespace(event_interface=None, sim=None)
        DiffyApp._tick_events(app, 1.0)   # must not raise, must not touch sim

    def test_drain_maps_only_to_bridge_requests(self):
        """The wiring seam: drained events become bridge.request calls
        and nothing else. A fake bridge records what arrives."""
        import types
        from diffy.app import DiffyApp

        class FakeIface:
            def drain(self):
                return [('cheer', AnimationIntent.HAPPY_HOP, 1, 0.0),
                        ('pat', AnimationIntent.TILT, 1, 0.0)]

        class FakeBridge:
            def __init__(self):
                self.requests = []

            def request(self, gesture, now, priority=1):
                self.requests.append((gesture, priority))
                return True

        bridge = FakeBridge()
        sim = types.SimpleNamespace(mind_bridge=bridge)
        app = types.SimpleNamespace(event_interface=FakeIface(), sim=sim)
        DiffyApp._tick_events(app, 10.0)
        self.assertEqual(len(bridge.requests), 2)
        for gesture, priority in bridge.requests:
            self.assertIsInstance(gesture, AnimationIntent)
            self.assertLessEqual(priority, 1)


if __name__ == '__main__':
    unittest.main()
