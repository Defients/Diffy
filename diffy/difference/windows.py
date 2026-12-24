"""Foreground application name and idle time. No titles, pixels, or keystrokes."""
from __future__ import annotations

import os
import sys

from .model import sanitize_app_id


def read_foreground_app() -> str | None:
    """Basename of the foreground process, or None for our own process."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    kernel32 = ctypes.WinDLL("kernel32")
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value or pid.value == os.getpid():
        return None
    access = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
    handle = kernel32.OpenProcess(access, False, pid.value)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(260)
        buf = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return None
        return sanitize_app_id(buf.value)
    finally:
        kernel32.CloseHandle(handle)


def read_idle_seconds() -> float:
    if sys.platform != "win32":
        return 0.0
    from ..platform_win.input import idle_seconds
    try:
        return float(idle_seconds())
    except Exception:
        return 0.0
