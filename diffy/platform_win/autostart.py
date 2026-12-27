"""Launch-on-login via the standard HKCU\\...\\Run key. Opt-in only."""

from __future__ import annotations

import os
import sys
import winreg

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Diffy"
LEGACY_VALUE_NAME = "Zw" + "oop"


def _command() -> str:
    exe = sys.executable
    if getattr(sys, "frozen", False):
        # A one-file executable unpacks into a different temporary directory
        # on every run. The executable itself is the permanent launcher.
        return f'"{exe}"'
    if exe.lower().endswith("python.exe"):
        exe = os.path.join(os.path.dirname(exe), "pythonw.exe")
    # The Run key has no working directory, so the launcher finds the package itself.
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "..", "..", "run_diffy.pyw")
    if os.path.isfile(script):
        return f'"{exe}" "{os.path.normpath(script)}"'
    return f'"{exe}" -m diffy'


def is_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(val)
    except OSError:
        return False


def set_enabled(on: bool) -> bool:
    try:
        access = winreg.KEY_SET_VALUE if on else \
            winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            access) as key:
            if on:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, _command())
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def migrate_startup_entry() -> dict:
    """If an older Run entry exists and Diffy does not, move it. Never keep both."""
    from ..difference.migrate import migrate_startup
    try:
        return migrate_startup(_command())
    except Exception:
        return {"migrated": False}
