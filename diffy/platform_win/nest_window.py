"""Win32 helpers for The Nest — work-area lookup, taskbar-edge inference,
flyout placement math, foreground tracking, DPI, and motion preference.

All geometry math is pure (plain tuples in, tuples out) so it can be
unit-tested headless; every ctypes seam is isolated in a thin wrapper.
"""

from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes

from .defs import (MONITORINFOEXW, POINT, RECT, MONITOR_DEFAULTTONEAREST,
                   GA_ROOT, user32, shcore)

log = logging.getLogger("diffy.nest_window")

SPI_GETMENUANIMATION = 0x1002
SPI_GETMENUANIMATION_ON = 0x01

MIN_PANEL_W = 280
MIN_PANEL_H = 240


def taskbar_edge(monitor: tuple, work: tuple) -> str:
    """Infer which monitor edge the taskbar sits on.

    The work area is the monitor rect minus any app-bar space; the
    uncovered strip tells us where the bar lives. Returns
    'bottom'|'top'|'left'|'right'. Ambiguous -> 'bottom'.
    """
    ml, mt, mr, mb = monitor
    wl, wt, wr, wb = work
    gaps = {
        "left": wl - ml,
        "top": wt - mt,
        "right": mr - wr,
        "bottom": mb - wb,
    }
    edge, gap = max(gaps.items(), key=lambda kv: kv[1])
    return edge if gap > 0 else "bottom"


def compute_placement(cursor: tuple, monitor: tuple, work: tuple,
                      panel_w: int, panel_h: int,
                      margin: int = 12) -> tuple[int, int]:
    """Anchor the panel near the tray interaction point, inside `work`.

    Strategy: hug the taskbar edge of the work area, and align the
    panel's far corner with the cursor along the perpendicular axis —
    clamped so the whole panel stays reachable on any layout, including
    left/right/top taskbars and negative virtual-desktop coords.
    """
    w = max(MIN_PANEL_W, int(panel_w))
    h = max(MIN_PANEL_H, int(panel_h))
    wl, wt, wr, wb = work
    cx, cy = cursor
    edge = taskbar_edge(monitor, work)

    if edge == "bottom":
        y = wb - h - margin
        x = cx - w // 2                       # centered under cursor
        x = min(x, wr - w - margin)           # else hug right edge
    elif edge == "top":
        y = wt + margin
        x = cx - w // 2
        x = min(x, wr - w - margin)
    elif edge == "left":
        x = wl + margin
        y = cy - h // 2
        y = min(y, wb - h - margin)
    else:  # right
        x = wr - w - margin
        y = cy - h // 2
        y = min(y, wb - h - margin)

    # hard clamp inside the work area (covers tiny/strange work areas)
    x = max(wl, min(x, wr - w))
    y = max(wt, min(y, wb - h))
    return int(x), int(y)


def monitor_work_area(x: int, y: int) -> tuple[tuple, tuple]:
    """(monitor_rect, work_rect) in physical px for the display under
    point (x, y); falls back to the primary monitor."""
    pt = POINT(int(x), int(y))
    hmon = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
    info = MONITORINFOEXW()
    info.cbSize = ctypes.sizeof(MONITORINFOEXW)
    if not user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
        # degenerate fallback: current cursor monitor unknown -> use the
        # virtual screen so the panel still lands somewhere visible
        vx = user32.GetSystemMetrics(76)      # SM_XVIRTUALSCREEN
        vy = user32.GetSystemMetrics(77)      # SM_YVIRTUALSCREEN
        vw = user32.GetSystemMetrics(78)      # SM_CXVIRTUALSCREEN
        vh = user32.GetSystemMetrics(79)      # SM_CYVIRTUALSCREEN
        m = (vx, vy, vx + vw, vy + vh)
        return m, m
    m = info.rcMonitor
    w = info.rcWork
    return ((m.left, m.top, m.right, m.bottom),
            (w.left, w.top, w.right, w.bottom))


def place_for_cursor(cursor: tuple, panel_w: int, panel_h: int,
                     margin: int = 12) -> tuple[int, int]:
    """Physical-px (x, y) placement for a panel opened near `cursor`."""
    mon, work = monitor_work_area(*cursor)
    return compute_placement(cursor, mon, work, panel_w, panel_h, margin)


def foreground_root_hwnd() -> int:
    """HWND of the current foreground window, normalized to its root —
    so comparisons are stable whether focus sits on a frame or a child."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0
    try:
        return int(user32.GetAncestor(hwnd, GA_ROOT)) or int(hwnd)
    except Exception:
        return int(hwnd)


# ---------------------------------------------------------- click-away
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
VK_MBUTTON = 0x04


def mouse_buttons_down() -> int:
    """Bitmask of buttons currently held: bit0=left, bit1=right, bit2=middle."""
    mask = 0
    for i, vk in enumerate((VK_LBUTTON, VK_RBUTTON, VK_MBUTTON)):
        try:
            if user32.GetAsyncKeyState(vk) & 0x8000:
                mask |= 1 << i
        except Exception:
            pass
    return mask


def cursor_pos():
    """(x, y) in virtual desktop coords, or None on failure."""
    pt = POINT()
    try:
        return (pt.x, pt.y) if user32.GetCursorPos(
            ctypes.byref(pt)) else None
    except Exception:
        return None


def window_from_point_root(pt) -> int:
    """Root top-level HWND under physical-px point (x, y); 0 on miss."""
    try:
        h = user32.WindowFromPoint(POINT(int(pt[0]), int(pt[1])))
        if not h:
            return 0
        return int(user32.GetAncestor(h, GA_ROOT)) or int(h)
    except Exception:
        return 0


def window_rect(hwnd):
    """(l, t, r, b) physical-px rect of a top-level HWND; None on failure."""
    try:
        r = RECT()
        if user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r)):
            return (r.left, r.top, r.right, r.bottom)
    except Exception:
        pass
    return None


def point_in_rect(pt, rect) -> bool:
    try:
        return bool(rect) and (rect[0] <= pt[0] <= rect[2]
                               and rect[1] <= pt[1] <= rect[3])
    except Exception:
        return False


def clamp_inside(work, x, y, w, h):
    """Clamp a w×h rect's (x, y) so the whole rect lies inside `work`."""
    wl, wt, wr, wb = work
    x = max(wl, min(int(x), wr - int(w)))
    y = max(wt, min(int(y), wb - int(h)))
    return int(x), int(y)


def dpi_for_point(x: int, y: int) -> int:
    """DPI of the display under point (x, y) — per-monitor aware.

    Uses shcore!GetDpiForMonitor (Win8.1+); 96 on any failure so the
    panel degrades to unscaled logical size rather than vanishing.
    """
    try:
        pt = POINT(int(x), int(y))
        hmon = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
        if hmon and shcore is not None:
            gx = ctypes.c_uint(0)
            gy = ctypes.c_uint(0)
            fn = getattr(shcore, "GetDpiForMonitor", None)
            if fn is not None:
                hr = fn(hmon, 0, ctypes.byref(gx), ctypes.byref(gy))
                if hr == 0 and gx.value:
                    return int(gx.value)
    except Exception:
        pass
    return 96


def dpi_for_hwnd(hwnd: int) -> int:
    """Physical DPI of the display `hwnd` is on (96 = 100% scaling)."""
    if not hwnd:
        return 96
    try:
        dpi = user32.GetDpiForWindow(wintypes.HWND(hwnd))
        return int(dpi) if dpi else 96
    except Exception:
        pass
    # Older OS / failure path: derive from the monitor.
    try:
        hmon = user32.MonitorFromWindow(
            wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST)
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            # system DPI via GetDC of the monitor's top-left point is
            # overkill; LOGPIXELSY of the primary DC is the sane floor
            pass
    except Exception:
        pass
    return 96


def reduced_motion() -> bool:
    """Windows 'Show animations' preference — SPI_GETMENUANIMATION."""
    try:
        val = wintypes.BOOL(False)
        ok = user32.SystemParametersInfoW(
            SPI_GETMENUANIMATION, 0, ctypes.byref(val), 0)
        if ok:
            # menu animation ON means animations are desired
            return not bool(val.value)
    except Exception:
        pass
    return False


def set_foreground(hwnd: int) -> bool:
    """Best-effort foreground raise; returns True on success."""
    try:
        return bool(user32.SetForegroundWindow(wintypes.HWND(hwnd)))
    except Exception:
        return False
