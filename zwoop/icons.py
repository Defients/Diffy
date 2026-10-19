"""Runtime location of the application icon (Zwoop-icon.ico).

Resolution order:
  1. PyInstaller bundle dir (``sys._MEIPASS``) when frozen — the .spec
     files bundle the ico via ``datas``.
  2. Directory of the frozen executable.
  3. Source-tree root (this file's parent directory).
"""

from __future__ import annotations

import os
import sys

ICON_NAME = "Zwoop-icon.ico"


def icon_path() -> str | None:
    """Absolute path to Zwoop-icon.ico, or None if not found."""
    cands = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        cands.append(os.path.join(bundle, ICON_NAME))
    if getattr(sys, "frozen", False):
        cands.append(os.path.join(
            os.path.dirname(sys.executable), ICON_NAME))
    cands.append(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), os.pardir, ICON_NAME))
    for p in cands:
        p = os.path.normpath(p)
        if os.path.isfile(p):
            return p
    return None
