"""Runtime location of the application icon.

Resolution order for each filename:
  1. Package assets directory.
  2. PyInstaller bundle directory.
  3. Directory of a frozen executable.
  4. Source-tree root.
"""

from __future__ import annotations

import os
import sys

ICON_NAMES = ("Diffy-icon.ico", "Zw" + "oop-icon.ico")


def icon_path() -> str | None:
    """Absolute path to the application icon, or None if it is missing."""
    roots = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")]
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        roots.append(bundle)
    if getattr(sys, "frozen", False):
        roots.append(os.path.dirname(sys.executable))
    roots.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir))
    for name in ICON_NAMES:
        for root in roots:
            path = os.path.normpath(os.path.join(root, name))
            if os.path.isfile(path):
                return path
    return None
