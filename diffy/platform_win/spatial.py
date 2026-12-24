"""Desktop spatial observation — read-only window geometry via Win32.

PRIVACY CONTRACT (hard rules, enforced by design — not config):
  * geometry only: window rects, work areas, taskbar rect, z-order
  * NEVER reads window titles, window text, or any pixel content —
    GetClassNameW is used ONLY to identify windows that are not
    workspace at all: our own surfaces and a small hardcoded set of
    fixed Windows system-surface classes (the desktop shell, the input
    host). Class names of system furniture are not user content.
  * no input hooks, no simulated input, no elevation, no network
  * observation only — nothing here can affect other applications

Cadence-gated (~2 Hz default): EnumWindows + GetWindowRect per visible
top-level window, cloaked/minimized/ours filtered out, bounded to
MAX_WINDOWS rects. Consumed by diffy/sim/spatial.py (pure model).
"""

from __future__ import annotations

import ctypes
import logging
import time
from ctypes import wintypes

from .defs import (
    MONITORINFOEXW, RECT, POINT, MONITOR_DEFAULTTONEAREST,
    shell32, user32,
)
from ..sim.region import Rect
from ..sim.spatial import SpatialSnapshot

log = logging.getLogger("diffy.spatial")

# Win32 constants used only here
WS_MINIMIZE = 0x20000000
WS_EX_TRANSPARENT = 0x00000020
GWL_STYLE = -16
GWL_EXSTYLE = -20
DWMWA_CLOAKED = 14
ABM_GETTASKBARPOS = 0x00000005
MAX_WINDOWS = 24                 # bounded: topmost N windows only
MIN_WIN_DIM = 40                 # px — ignore tooltip-sized floaters

# Fixed Windows system-surface classes — furniture of the room itself,
# never user workspace. The desktop shell (Progman/WorkerW) is what the
# creature lives on; the CoreWindow top-level host is the input system's
# invisible full-screen surface. Identifying them by class reads no
# titles, text, or pixels — same privacy weight as excluding our own.
SYSTEM_SURFACE_CLASSES = frozenset({
    "progman", "workerw", "windows.ui.core.corewindow",
})


def is_workspace_window(ex_style, cls_name, rect, monitor_rects,
                        is_foreground) -> bool:
    """Pure verdict: does this window occupy user workspace, or is it
    furniture the creature should treat as room? Kept free of Win32
    calls so the policy is headless-testable.

    Excluded as furniture:
      * fixed system-surface classes (desktop shell, input host)
      * click-through windows (WS_EX_TRANSPARENT) — input falls through
        them; nothing is being worked in there
      * monitor-blanketing overlays — a window covering effectively the
        whole monitor *including* the taskbar strip at the bottom edge,
        while it is not the foreground window. Real maximized windows
        stop at the work area; a genuinely fullscreen app the user is
        inside is foreground. What remains are always-on overlay shells
        that would otherwise blanket every lane with phantom coverage.
    """
    if cls_name and cls_name.lower() in SYSTEM_SURFACE_CLASSES:
        return False
    if ex_style & WS_EX_TRANSPARENT:
        return False
    if not is_foreground and monitor_rects:
        for m in monitor_rects:
            mw = m.right - m.left
            mh = m.bottom - m.top
            if mw <= 0 or mh <= 0:
                continue
            left = max(rect.left, m.left)
            top = max(rect.top, m.top)
            right = min(rect.right, m.right)
            bottom = min(rect.bottom, m.bottom)
            if right <= left or bottom <= top:
                continue
            cover = ((right - left) * (bottom - top)) / float(mw * mh)
            reaches_bottom = rect.bottom >= m.bottom - 8 and \
                rect.top <= m.top + 8
            if cover >= 0.98 and reaches_bottom:
                return False
    return True

try:
    dwmapi = ctypes.WinDLL("dwmapi")
except OSError:
    dwmapi = None

user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.GetWindowLongW.restype = wintypes.LONG

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                ("uCallbackMessage", wintypes.UINT), ("uEdge", wintypes.UINT),
                ("rc", RECT), ("lParam", wintypes.LPARAM)]


def _is_cloaked(hwnd) -> bool:
    """DWM cloaked windows (UWP background, virtual desktops) — skip."""
    if dwmapi is None or not hasattr(dwmapi, "DwmGetWindowAttribute"):
        return False
    val = wintypes.DWORD(0)
    try:
        hr = dwmapi.DwmGetWindowAttribute(
            hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
        return hr == 0 and val.value != 0
    except Exception:
        return False


def _window_rect(hwnd) -> Rect | None:
    rc = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):
        return None
    r = Rect(rc.left, rc.top, rc.right, rc.bottom)
    if r.right - r.left < MIN_WIN_DIM or r.bottom - r.top < MIN_WIN_DIM:
        return None
    return r


def _taskbar_rect() -> Rect | None:
    """Primary taskbar rect via SHAppBarMessage (ABM_GETTASKBARPOS)."""
    try:
        abd = APPBARDATA()
        abd.cbSize = ctypes.sizeof(APPBARDATA)
        if shell32.SHAppBarMessage(ABM_GETTASKBARPOS, ctypes.byref(abd)):
            r = abd.rc
            if r.right > r.left and r.bottom > r.top:
                return Rect(r.left, r.top, r.right, r.bottom)
    except Exception:
        pass
    return None


def _work_areas(monitor_rects: tuple) -> tuple:
    """Per-monitor work areas (rcWork excludes taskbar)."""
    out = []
    for m in monitor_rects:
        pt = POINT(int((m.left + m.right) / 2), int((m.top + m.bottom) / 2))
        hmon = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        try:
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                r = info.rcWork
                out.append(Rect(r.left, r.top, r.right, r.bottom))
            else:
                out.append(m)
        except Exception:
            out.append(m)
    return tuple(out)


class SpatialObserver:
    """Cadence-gated, read-only desktop window observer.

    own_hwnds: window handles owned by Diffy (creature, trail overlay,
    studio) — always excluded so we never chase our own reflection.
    """

    def __init__(self, enabled: bool = True, interval: float = 0.5,
                 own_hwnds=(), monitor_rects=()):
        self.enabled = enabled
        self.interval = max(0.2, float(interval))
        self._own = {int(h) for h in own_hwnds if h}
        self._monitor_rects = tuple(monitor_rects)
        self._next = 0.0
        self._enum_fn = None        # injectable for tests
        self.latest: SpatialSnapshot | None = None

    def set_own_windows(self, *hwnds) -> None:
        self._own = {int(h) for h in hwnds if h}

    def set_monitor_rects(self, rects) -> None:
        """Refresh the monitor layout used for work-area queries.

        Called on display-topology changes and on a tray monitor switch —
        without it, work areas go stale for the rest of the session."""
        self._monitor_rects = tuple(rects)

    # ------------------------------------------------------ enumeration
    def _enum_windows(self) -> list:
        """Collect visible top-level window rects (z-order: enum is
        top-down). Injectable seam: tests swap _enum_fn."""
        if self._enum_fn is not None:
            return list(self._enum_fn())
        found: list[Rect] = []
        own = self._own
        monitors = self._monitor_rects
        try:
            fg = int(user32.GetForegroundWindow() or 0)
        except Exception:
            fg = 0
        cls_buf = ctypes.create_unicode_buffer(64)

        @WNDENUMPROC
        def cb(hwnd, _lp):
            try:
                hwnd_i = int(hwnd)
                if hwnd_i in own:
                    return True
                if not user32.IsWindowVisible(hwnd):
                    return True
                style = user32.GetWindowLongW(hwnd, GWL_STYLE)
                if style & WS_MINIMIZE:
                    return True
                if _is_cloaked(hwnd):
                    return True
                r = _window_rect(hwnd)
                if r is not None:
                    ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & \
                        0xffffffff
                    user32.GetClassNameW(hwnd, cls_buf, 64)
                    if is_workspace_window(ex, cls_buf.value, r,
                                           monitors, hwnd_i == fg):
                        found.append(r)
                if len(found) >= MAX_WINDOWS:
                    return False          # stop: bounded at topmost N
            except Exception:
                pass
            return True

        try:
            user32.EnumWindows(cb, 0)
        except Exception as e:
            log.warning("window enumeration failed: %s", e)
        return found

    def _focused_rect(self) -> Rect | None:
        hwnd = user32.GetForegroundWindow()
        if not hwnd or int(hwnd) in self._own:
            return None
        return _window_rect(hwnd)

    # ------------------------------------------------------------ poll
    def poll(self, now: float | None = None) -> SpatialSnapshot | None:
        """Return a fresh SpatialSnapshot at the cadence, else None."""
        now = time.perf_counter() if now is None else now
        if now < self._next or not self.enabled:
            return None
        self._next = now + self.interval
        try:
            windows = tuple(self._enum_windows())
            work = _work_areas(self._monitor_rects) if self._monitor_rects else ()
            snap = SpatialSnapshot(
                t=now,
                windows=windows,
                work_areas=work,
                taskbar=_taskbar_rect(),
                focused=self._focused_rect(),
            )
            self.latest = snap
            return snap
        except Exception as e:
            log.warning("spatial observation failed: %s", e)
            return None
