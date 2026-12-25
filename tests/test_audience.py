"""Connected readiness acceptance — the harness replay gates.

The directive's acceptance, executable: harness-injected events produce
bounded finite effects and never reach private data.
"""

import unittest

from tools.audience_sim import SCRIPTS, run_headless
from diffy.mind.contracts import AnimationIntent


class ReplayGates(unittest.TestCase):
    def test_quiet_evening_bounded_and_finite(self):
        v = run_headless('quiet_evening', verbose=False)
        self.assertNotIn('error', v)
        self.assertTrue(v['effects_finite'])
        self.assertGreater(v['accepted'], 0,
                           'a real evening must reach the creature')
        self.assertLessEqual(v['bridge_requests'], v['accepted'])
        # every gesture is a finite enum member
        for g in v['gestures']:
            self.assertIn(g, [a.value for a in AnimationIntent])

    def test_raid_is_bounded(self):
        """240 requests compress to a handful of hops — the creature
        reacts to a raid as a sustained happy moment, never a seizure."""
        v = run_headless('raid', verbose=False)
        self.assertTrue(v['effects_finite'])
        self.assertLessEqual(v['bridge_requests'], 8,
                             f"raid leaked {v['bridge_requests']} gestures")
        self.assertGreaterEqual(v['rejected'], v['sent'] - 8)

    def test_garbage_never_lands(self):
        """Malformed, injected, mis-cased, empty — zero effects."""
        v = run_headless('garbage', verbose=False)
        self.assertEqual(v['accepted'], 0)
        self.assertEqual(v['bridge_requests'], 0)
        self.assertEqual(v['drained'], 0)

    def test_clip_train_is_shaped_not_absent(self):
        """A treat train is a real audience shape — some of it must
        arrive, paced. Zero would be as wrong as unlimited."""
        v = run_headless('clip_train', verbose=False)
        self.assertTrue(v['effects_finite'])
        self.assertGreater(v['accepted'], 0)
        self.assertLessEqual(v['bridge_requests'], 4)

    def test_scripts_are_data(self):
        for name, rows in SCRIPTS.items():
            self.assertIsInstance(rows, list)
            for row in rows:
                self.assertEqual(len(row), 3)
                delay, event, count = row
                self.assertIsInstance(delay, float)
                self.assertIsInstance(event, str)
                self.assertIsInstance(count, int)


class PrivacyGates(unittest.TestCase):
    """Never reach private data — structural proofs."""

    def test_interface_has_no_read_paths(self):
        """The only route is POST /event. GET/PUT/DELETE are closed by
        construction — verified live in test_events; here the structural
        audit: no file io, no config import, no sim import inside the
        server module."""
        src = open('diffy/events/server.py', encoding='utf-8').read()
        for forbidden in ('open(', 'import sqlite', 'sqlite3',
                          'creature.json', 'den.json', 'experience.json',
                          'from ..config', 'import config'):
            self.assertNotIn(forbidden, src,
                             f'event server references {forbidden}')

    def test_schema_module_is_pure(self):
        src = open('diffy/events/schema.py', encoding='utf-8').read()
        for forbidden in ('open(', 'import socket', 'import urllib',
                          'http.client', 'from ..config'):
            self.assertNotIn(forbidden, src)

    def test_effects_cannot_write_memory(self):
        """The drain seam in the app touches exactly one object: the
        behavior bridge. No experience note, no journal, no file."""
        src = open('diffy/app.py', encoding='utf-8').read()
        import re
        m = re.search(r'def _tick_events\(self, now\):(.*?)'
                      r'\n    def (?!_tick_events)', src, re.S)
        self.assertIsNotNone(m, 'tick seam missing')
        body = m.group(1)
        self.assertIn('bridge.request', body)
        for forbidden in ('experience_events', '.note(', 'journal',
                          'cfg.set', 'cfg.save', 'open('):
            self.assertNotIn(forbidden, body,
                             f'event drain references {forbidden}')


if __name__ == '__main__':
    unittest.main()
