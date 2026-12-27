"""Release metadata, Windows launch paths and profile continuity."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from diffy import APP_NAME, __version__
from diffy.config import Config


class ReleaseTests(unittest.TestCase):
    def test_viewer_helper_from_package_and_checkout(self):
        from diffy.events.relay import COMMANDS
        for launcher in (["-m", "diffy.events.relay"], ["tools/stream_chat.py"]):
            with self.subTest(launcher=launcher):
                result = subprocess.run([sys.executable, *launcher, "--help"],
                                        capture_output=True, text=True, check=True, timeout=20)
                self.assertEqual(set(result.stdout.splitlines()[-1].split()), set(COMMANDS))
                rejected = subprocess.run([sys.executable, *launcher, "!wave", "extra"],
                                          capture_output=True, text=True, timeout=20)
                self.assertEqual(rejected.returncode, 1)
                self.assertEqual(rejected.stdout.strip(), "rejected")
                self.assertFalse(rejected.stderr)

    def test_launcher_versions_match_package(self):
        metadata = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text("utf-8")
        self.assertIn(f'\nversion = "{__version__}"\n', metadata)
        for module in ("diffy", "zwoop"):
            with self.subTest(module=module):
                result = subprocess.run([sys.executable, "-m", module, "--version"],
                    env=dict(os.environ, PYTHONIOENCODING="utf-8"), capture_output=True,
                    encoding="utf-8", check=True, timeout=30)
                self.assertEqual(result.stdout.strip(), f"{APP_NAME} v{__version__}")

    def test_31_preferences_survive_upgrade_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            profile = Path(folder) / "config.json"
            profile.write_text(json.dumps({"version": "3.1.0", "diffy": {"onboarded": True},
                               "nest": {"pinned": True}, "den": {"enabled": True},
                               "mind": {"enabled": False}}), encoding="utf-8")
            cfg = Config(str(profile))
            cfg.save()
            again = Config(str(profile))
            self.assertFalse(again.default_profile)
            self.assertEqual(again.get("version"), __version__)
            for key in ("diffy.onboarded", "nest.pinned", "den.enabled"):
                self.assertIs(again.get(key), True)
            self.assertIs(again.get("mind.enabled"), False)


@unittest.skipUnless(sys.platform == "win32", "Win32 startup")
class WindowsLaunchTests(unittest.TestCase):
    def test_quit_while_sleeping_stops_the_pump(self):
        from diffy.app import DiffyApp
        app = Mock(running=True, paused=True, stage=None)
        with patch("diffy.app.cursor_pos", return_value=(0, 0)), \
                patch("diffy.app.wait_or_messages", return_value=False) as wait:
            DiffyApp._sleep_step(app, 0.)
        wait.assert_called_once_with(120)
        self.assertFalse(app.running)

    def test_login_uses_installed_executable(self):
        from diffy.platform_win.autostart import _command
        with patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "executable", r"C:\My Apps\Diffy.exe"):
            self.assertEqual(_command(), r'"C:\My Apps\Diffy.exe"')

    def test_interpreter_launchers(self):
        from diffy.platform_win.autostart import _command
        with patch.object(sys, "executable", r"C:\My Python\python.exe"):
            self.assertTrue(_command().endswith('run_diffy.pyw"'))
            with patch("os.path.isfile", return_value=False):
                self.assertEqual(_command(), r'"C:\My Python\pythonw.exe" -m diffy')

    def test_only_one_writer_per_profile(self):
        from diffy.platform_win.instance import exclusive_profile
        with tempfile.TemporaryDirectory() as directory:
            with exclusive_profile(directory) as first:
                self.assertTrue(first)
                with exclusive_profile(os.path.join(directory.upper(), ".")) as second:
                    self.assertFalse(second)
                with exclusive_profile(os.path.join(directory, "other")) as other:
                    self.assertTrue(other)
            with exclusive_profile(directory) as reopened:
                self.assertTrue(reopened)


if __name__ == "__main__":
    unittest.main()
