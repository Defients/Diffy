"""Notification gate and focus-safe own-popup style. No desktop content access."""
import ctypes
from .defs import (shell32, user32, WS_EX_LAYERED, WS_EX_NOACTIVATE,
                   WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_TRANSPARENT)
from ctypes import wintypes
from .monitors import _exclusive_fullscreen, _session_locked


# QUERY_USER_NOTIFICATION_STATE. Busy (2) is what Windows reports for an
# ordinary maximized window, so it has to stay open. Exclusive Direct3D,
# presentation mode, Focus Assist, and a full-screen Store app stay shut.
_WELCOME = (2, 5)
_HELD = (1, 3, 4, 6, 7)


def notification_blocks(state, *, exclusive_fullscreen: bool, locked: bool) -> bool:
    """True when an unsolicited message should wait.

    ``state`` is the Windows notification code, or None when it could
    not be read. Unknown codes wait. A maximized working window does not.
    """
    if locked or state is None:
        return True
    try:
        code = int(state)
    except (TypeError, ValueError):
        return True
    if code in _HELD or code not in _WELCOME:
        return True
    return bool(exclusive_fullscreen)


def proactive_blocked():
    try:
        if _session_locked():
            return True
        state = ctypes.c_int(0)
        query = getattr(shell32, "SHQueryUserNotificationState", None)
        if query is None or query(ctypes.byref(state)) != 0:
            return True
        return notification_blocks(
            state.value, exclusive_fullscreen=_exclusive_fullscreen(), locked=False)
    except Exception:
        return True


def make_nonactivating(hwnd):
    """An aside must not steal a foreground app's keyboard focus."""
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
    style = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
    user32.SetWindowLongW(hwnd, -20, style | WS_EX_NOACTIVATE)


def make_clickthrough(hwnd):
    """A HUD tip the cursor never sees: clicks fall straight through to
    the game beneath. Needs LAYERED for alpha + TRANSPARENT for input;
    TOPMOST/TOOLWINDOW/NOACTIVATE keep it visible, out of Alt-Tab, and
    off the keyboard focus chain."""
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
    style = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
    user32.SetWindowLongW(
        hwnd, -20,
        style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST |
        WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
