"""Presentation mode — the provable privacy gate.

The acceptance bar is not "we believe surfaces are hidden" — it is a
test that ENUMERATES the private surfaces and contents and proves each
one is actually wired to a suppression seam. A new window added to the
app without a matrix entry fails the audit; a suppression branch
removed from app code fails the audit.
"""

import re
import types
import unittest

from diffy import presentation


class MatrixAuditTests(unittest.TestCase):
    """The matrix must describe reality — every key a real surface."""

    def test_every_private_window_names_a_real_app_attribute(self):
        src = open('diffy/app.py', encoding='utf-8').read()
        missing = [name for name in presentation.PRIVATE_WINDOWS
                   if f'self.{name}' not in src]
        self.assertEqual(missing, [],
                         f'matrix keys with no app surface: {missing}')

    def test_every_private_content_has_a_suppression_seam(self):
        """Each composited-content class must be gated by the active
        check in app code. The audit is structural: the seam names the
        check, and the check is the matrix."""
        src = open('diffy/app.py', encoding='utf-8').read()
        # blooms: both composite seams conditional on the active check
        bloom_gates = len(re.findall(
            r'_presentation_active\(\)[^}]{0,200}blooms|blooms[^}]{0,120}'
            r'_presentation_active\(\)', src, re.S))
        self.assertGreaterEqual(
            len(re.findall(r'\[\] if self\._presentation_active\(\)|'
                           r'if self\._presentation_active\(\)\s*\n\s*else'
                           r'[^\n]*blooms', src)), 1,
            'glass sigils must empty under presentation')
        # asides/proactive: can_show gate
        self.assertIn('and not self._presentation_active()', src,
                      'proactive/aside gate missing')
        # gamecast: early return before the ticker
        self.assertRegex(src, r'if self\._presentation_active\(\):\s*\n\s*return',
                         'gamecast suppression missing')

    def test_enforcement_enumerates_the_same_matrix(self):
        """The enforcement tick must iterate exactly the window matrix —
        no side list that can drift."""
        src = open('diffy/app.py', encoding='utf-8').read()
        self.assertIn('for name in presentation.PRIVATE_WINDOWS', src)

    def test_fail_closed_on_corrupt_config(self):
        class BadCfg:
            def get(self, k, d=None):
                raise RuntimeError('corrupt')
        self.assertTrue(presentation.active(BadCfg()))

    def test_default_off(self):
        import os
        import tempfile
        from diffy.config import Config
        tmp = tempfile.mkdtemp()
        cfg = Config(os.path.join(tmp, 'config.json'))
        self.assertFalse(presentation.active(cfg))


class EnforcementTests(unittest.TestCase):
    """The tick closes what is open — no matter how it opened."""

    def _fake_app(self, active=True):
        import os
        import tempfile
        from diffy.config import Config
        tmp = tempfile.mkdtemp()
        cfg = Config(os.path.join(tmp, 'config.json'))
        cfg.set('presentation.enabled', active)
        app = types.SimpleNamespace(cfg=cfg)
        closed = []

        class FakeSurface:
            def __init__(self, open_):
                self.is_open = open_

            def close_window(self):
                closed.append(self)
                self.is_open = False

        for name in presentation.PRIVATE_WINDOWS:
            setattr(app, name, FakeSurface(open_=True))
        from diffy.app import DiffyApp
        app._presentation_active = types.MethodType(
            DiffyApp._presentation_active, app)
        return app, closed

    def test_active_mode_closes_every_private_window(self):
        from diffy.app import DiffyApp
        app, closed = self._fake_app(active=True)
        DiffyApp._tick_presentation(app, 1.0)
        # every surface in the matrix received close
        self.assertEqual(len(closed), len(presentation.PRIVATE_WINDOWS))
        for name in presentation.PRIVATE_WINDOWS:
            self.assertFalse(getattr(app, name).is_open,
                             f'{name} still open under presentation')

    def test_live_aside_toast_is_dismissed(self):
        """The aside is a separate transient window — model text
        floating beside the creature, the single most leak-prone
        surface. Enforcement must kill it even when chat is closed."""
        from diffy.app import DiffyApp
        app, closed = self._fake_app(active=True)

        class FakeToast:
            def __init__(self):
                self.closed = False

            def close_window(self):
                self.closed = True

        toast = FakeToast()
        app.chat._toast = toast
        # chat itself already closed — the toast must still die
        app.chat.is_open = False
        for name in presentation.PRIVATE_WINDOWS:
            if name != 'chat':
                getattr(app, name).is_open = False
        DiffyApp._tick_presentation(app, 1.0)
        self.assertTrue(toast.closed, 'live aside survived enforcement')
        self.assertIsNone(app.chat._toast)

    def test_inactive_mode_touches_nothing(self):
        from diffy.app import DiffyApp
        app, closed = self._fake_app(active=False)
        DiffyApp._tick_presentation(app, 1.0)
        self.assertEqual(closed, [])

    def test_enforcement_recovers_after_toggle(self):
        """A window opened mid-presentation (a path without a bar) is
        closed on the next enforcement pass — the bars are the polite
        layer, enforcement is the guarantee."""
        from diffy.app import DiffyApp
        app, closed = self._fake_app(active=True)
        DiffyApp._tick_presentation(app, 1.0)
        self.assertEqual(len(closed), len(presentation.PRIVATE_WINDOWS))
        # user reopens one through some unbarred path
        app.chat.is_open = True
        DiffyApp._tick_presentation(app, 2.0)
        self.assertFalse(app.chat.is_open)

    def test_open_bars_exist_in_source(self):
        src = open('diffy/app.py', encoding='utf-8').read()
        for method in ('open_conversation', 'open_mind_settings',
                       'open_nest'):
            m = re.search(
                rf'def {method}\([^)]*\):\s*\n(\s+)if self\._presentation_active\(\)',
                src)
            self.assertIsNotNone(m, f'{method} lacks the presentation bar')

    def test_tray_escape_hatch_exists(self):
        """While presenting the user is never locked out: the tray
        answers with end-presentation as its head command."""
        src = open('diffy/app.py', encoding='utf-8').read()
        self.assertIn('End presentation mode', src)
        self.assertIn('CMD_PRESENTATION', src)

    def test_toggle_round_trip(self):
        import os
        import tempfile
        from diffy.config import Config
        tmp = tempfile.mkdtemp()
        cfg = Config(os.path.join(tmp, 'config.json'))
        cfg.set('presentation.enabled', True)
        cfg.save()
        cfg2 = Config(os.path.join(tmp, 'config.json'))
        self.assertTrue(presentation.active(cfg2))


if __name__ == '__main__':
    unittest.main()
