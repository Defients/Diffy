"""The Den's window — a rectangular click-through layered surface.

The narrow platform adapter for the platform-free den core: one
WS_EX_LAYERED window the size of the Den, composited per frame from a
premultiplied-alpha DIB exactly like the creature's own overlay. It
never takes input (WS_EX_TRANSPARENT), never activates, and is placed
behind the creature's body window in the topmost band so the resident
always renders over its own floor.

Everything here is presentation: all state, physics and choreography
live in diffy.den. If this window fails to create or present, the
creature must be unaffected — the app constructs it inside try/except
like every other subsystem.
"""

from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes

import numpy as np

from .defs import (BLENDFUNCTION, AC_SRC_OVER, AC_SRC_ALPHA, ULW_ALPHA,
                   BITMAPINFO, DIB_RGB_COLORS, POINT, SIZE, WNDCLASSEXW,
                   WS_POPUP, WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOPMOST,
                   WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, SW_SHOWNOACTIVATE,
                   SW_HIDE, WM_DESTROY, user32, gdi32, kernel32)
from .overlay import WNDPROC

log = logging.getLogger("diffy.den_window")


class DenWindow:
    """Owns the Den's layered window + persistent rectangular DIB.
    Single-threaded use, same as OverlayWindow."""

    def __init__(self, w: int, h: int, class_name="DiffyDenSurface"):
        self.w = int(w)
        self.h = int(h)
        self.hwnd = None
        self.dc_mem = None
        self.dib = None
        self.dib_bits = None
        self.old_bmp = None
        self.visible = False
        self._class_name = class_name
        self._wndproc = None
        self._blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        self.frame = None            # (h, w, 4) uint8 BGRA premultiplied

    # ------------------------------------------------------------- setup
    def create(self):
        self._register_class()
        ex = (WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST |
              WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        self.hwnd = user32.CreateWindowExW(
            ex, self._class_name, "Dïffy Den", WS_POPUP,
            -32000, -32000, self.w, self.h,
            None, None, kernel32.GetModuleHandleW(None), None)
        if not self.hwnd:
            raise OSError(
                f"Den CreateWindowEx failed: {ctypes.get_last_error()}")
        self._create_dib()
        self.visible = False           # shown only when the Den opens
        log.info("den window created (%dx%d)", self.w, self.h)

    def _register_class(self):
        self._wndproc = WNDPROC(self._wnd_proc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = ctypes.cast(self._wndproc, ctypes.c_void_p)
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.hCursor = None              # click-through: never sees input
        wc.lpszClassName = self._class_name
        if not user32.RegisterClassExW(ctypes.byref(wc)):
            err = kernel32.GetLastError()
            if err != 1410:            # ERROR_CLASS_ALREADY_EXISTS
                raise OSError(f"Den RegisterClassEx failed: {err}")

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_DESTROY:
            self.hwnd = None
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _create_dib(self):
        hdc_screen = user32.GetDC(None)
        try:
            self.dc_mem = gdi32.CreateCompatibleDC(hdc_screen)
            bmi = BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFO().bmiHeader)
            bmi.bmiHeader.biWidth = self.w
            bmi.bmiHeader.biHeight = -self.h       # top-down
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = 0        # BI_RGB
            bits = wintypes.LPVOID()
            self.dib = gdi32.CreateDIBSection(
                hdc_screen, ctypes.byref(bmi), DIB_RGB_COLORS,
                ctypes.byref(bits), None, 0)
            if not self.dib:
                raise OSError("Den CreateDIBSection failed")
            self.old_bmp = gdi32.SelectObject(self.dc_mem, self.dib)
            self.dib_bits = bits
            self.frame = np.ctypeslib.as_array(
                (ctypes.c_ubyte * (self.w * self.h * 4)
                 ).from_address(bits.value))
            self.frame = self.frame.reshape(self.h, self.w, 4)
            self.frame[:] = 0
        finally:
            user32.ReleaseDC(None, hdc_screen)

    # ------------------------------------------------------------ z-order
    def place_below(self, hwnd_above):
        """Stack the Den directly beneath the creature's body window —
        the resident renders over its own floor, and the floor never
        covers the creature. Best-effort: ordering is cosmetic."""
        if not self.hwnd or not hwnd_above:
            return
        try:
            SWP_NOMOVE_NOSIZE = 0x0001 | 0x0002 | 0x0010  # +NOACTIVATE
            user32.SetWindowPos(self.hwnd, hwnd_above, 0, 0, 0, 0,
                                SWP_NOMOVE_NOSIZE)
        except Exception as e:
            log.warning("den z-order placement: %s", e)

    # ------------------------------------------------------------ present
    def present(self, x: float, y: float):
        """Upload self.frame (filled by the den renderer) and position
        the window at the Den's desktop origin."""
        if not self.hwnd:
            return
        src = POINT(0, 0)
        dst = POINT(int(x), int(y))
        sz = SIZE(self.w, self.h)
        if not user32.UpdateLayeredWindow(
                self.hwnd, None, ctypes.byref(dst), ctypes.byref(sz),
                self.dc_mem, ctypes.byref(src), 0,
                ctypes.byref(self._blend), ULW_ALPHA):
            err = kernel32.GetLastError()
            log.warning("den UpdateLayeredWindow failed: %s", err)

    def set_visible(self, on: bool):
        if not self.hwnd:
            return
        if on and not self.visible:
            user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
            self.visible = True
        elif not on and self.visible:
            user32.ShowWindow(self.hwnd, SW_HIDE)
            self.visible = False

    def destroy(self):
        try:
            if self.dc_mem and self.dib:
                gdi32.SelectObject(self.dc_mem, self.old_bmp)
                gdi32.DeleteObject(self.dib)
                gdi32.DeleteDC(self.dc_mem)
        except Exception as e:
            log.warning("den GDI cleanup: %s", e)
        try:
            if self.hwnd:
                user32.DestroyWindow(self.hwnd)
        except Exception as e:
            log.warning("den DestroyWindow: %s", e)
        self.hwnd = None
        self.dc_mem = None
        self.dib = None
        self.frame = None
