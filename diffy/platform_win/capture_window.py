"""Capture surface — a plain opaque window mirroring the creature.

The desktop overlay is a layered per-pixel-alpha window: composited by
DWM, invisible to OBS window capture, erratic under game capture. That
is correct for the desktop — the creature floats over the owner's work
— and useless for streaming, where the capture software must find a
window it can read.

This window is the answer capture software understands: an ordinary
opaque square, no layering, no click-through, no alpha tricks. Each
frame it fills itself with the configured background — chroma green
for keying, or a deep charcoal — and AlphaBlends the creature's own
premultiplied frame into the middle, scaled to fit. GDI does the
composite; nothing re-renders. OBS window-captures it, virtual cameras
restream it, chroma-key strips the green, and the creature performs in
the stream exactly as it does on the desktop.

Deliberately not topmost: it is a layout element in a streaming scene,
not an overlay on the owner's work. Dragging anywhere moves it (the
client area answers HTCAPTION) so a borderless square stays placeable.

Zero cost when disabled — the app only constructs this when the
capture gate opens, and destroys it when the gate closes.
"""

import ctypes
import ctypes.wintypes as wintypes

from .defs import user32, gdi32, POINT, RECT, SRCCOPY

msimg32 = ctypes.WinDLL("msimg32")


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", wintypes.BYTE), ("BlendFlags", wintypes.BYTE),
                ("SourceConstantAlpha", wintypes.BYTE),
                ("AlphaFormat", wintypes.BYTE)]


msimg32.AlphaBlend.argtypes = [
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    _BLENDFUNCTION]
msimg32.AlphaBlend.restype = wintypes.BOOL

AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01

WS_POPUP = 0x80000000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_APPWINDOW = 0x00040000
SW_HIDE = 0
SW_SHOWNOACTIVATE = 8
WM_DESTROY = 0x0002
WM_PAINT = 0x000F
WM_ERASEBKGND = 0x0014
WM_NCHITTEST = 0x0084
WM_EXITSIZEMOVE = 0x0232
HTCAPTION = 2

COLOR_CHROMA = (0x00, 0xFF, 0x00)       # pure keying green (RGB)
COLOR_OPAQUE = (0x14, 0x14, 0x1E)       # deep charcoal (RGB)

class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wintypes.HDC), ("fErase", wintypes.BOOL),
                ("rcPaint", RECT), ("fRestore", wintypes.BOOL),
                ("fIncUpdate", wintypes.BOOL),
                ("rgbReserved", wintypes.BYTE * 32)]


WNDPROC_TYPE = ctypes.WINFUNCTYPE(
    wintypes.LPARAM, wintypes.HWND, wintypes.UINT,
    wintypes.WPARAM, wintypes.LPARAM)


class CaptureWindow:
    """Owns the opaque mirror window + backing DIB. Single-threaded."""

    def __init__(self, size: int = 480, class_name="DiffyCaptureSurface"):
        self.size = int(size)
        self.class_name = class_name
        self.hwnd = None
        self.dc_mem = None
        self.dib = None
        self.old_bmp = None
        self.dib_bits = None
        self.frame = None
        self.visible = False
        self.on_placed = None         # (x, y) after a user drag
        self._wm_proc = WNDPROC_TYPE(self._wnd_proc)
        self._class_registered = False

    # ------------------------------------------------------------ lifecycle
    def create(self):
        if self.hwnd:
            return True
        self._register_class()
        # NOT a toolwindow: capture software enumerates ordinary
        # application windows, and WS_EX_TOOLWINDOW is the filter that
        # removes them — an invisible-to-OBS capture surface is a
        # contradiction. The taskbar presence this implies is honest:
        # it is a utility window in a streaming layout, and streaming
        # tools live in the taskbar.
        ex = WS_EX_NOACTIVATE | WS_EX_APPWINDOW
        self.hwnd = user32.CreateWindowExW(
            ex, self.class_name, "Diffy Capture",
            WS_POPUP, 0, 0, self.size, self.size,
            None, None, None, None)
        if not self.hwnd:
            return False
        hdc_screen = user32.GetDC(None)
        self.dc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        self._alloc_dib(hdc_screen)
        user32.ReleaseDC(None, hdc_screen)
        return self.dib is not None

    def _register_class(self):
        if self._class_registered:
            return
        from .defs import WNDCLASSEXW, kernel32
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = ctypes.cast(self._wm_proc, ctypes.c_void_p)
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.hCursor = None
        wc.lpszClassName = self.class_name
        if not user32.RegisterClassExW(ctypes.byref(wc)):
            err = kernel32.GetLastError()
            if err != 1410:  # ERROR_CLASS_ALREADY_EXISTS
                raise OSError(f"RegisterClassEx failed: {err}")
        self._class_registered = True

    def _alloc_dib(self, hdc_screen):
        from .defs import BITMAPINFO, DIB_RGB_COLORS
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFO().bmiHeader)
        bmi.bmiHeader.biWidth = self.size
        bmi.bmiHeader.biHeight = -self.size   # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0       # BI_RGB
        bits = wintypes.LPVOID()
        self.dib = gdi32.CreateDIBSection(
            hdc_screen, ctypes.byref(bmi), DIB_RGB_COLORS,
            ctypes.byref(bits), None, 0)
        if not self.dib:
            return
        self.old_bmp = gdi32.SelectObject(self.dc_mem, self.dib)
        self.dib_bits = bits
        import numpy as np
        self.frame = np.ctypeslib.as_array(
            (ctypes.c_ubyte * (self.size * self.size * 4)
             ).from_address(bits.value))
        self.frame = self.frame.reshape(self.size, self.size, 4)
        self.frame[:] = 0

    # ------------------------------------------------------------ placement
    def place(self, x: int, y: int):
        if self.hwnd:
            user32.SetWindowPos(self.hwnd, None, int(x), int(y), 0, 0,
                                0x0001 | 0x0004)  # NOSIZE|NOACTIVATE

    def position(self):
        if not self.hwnd:
            return None
        rc = RECT()
        if user32.GetWindowRect(self.hwnd, ctypes.byref(rc)):
            return (int(rc.left), int(rc.top))
        return None

    def corner_position(self, preset: str, margin: int = 24):
        """Preset corners of the primary work area."""
        rc = RECT()
        # work area of the primary display
        if not user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rc), 0):
            rc.left, rc.top, rc.right, rc.bottom = 0, 0, 1920, 1080
        s = self.size
        if preset == "bottom-right":
            return (rc.right - s - margin, rc.bottom - s - margin)
        if preset == "bottom-left":
            return (rc.left + margin, rc.bottom - s - margin)
        if preset == "top-right":
            return (rc.right - s - margin, rc.top + margin)
        if preset == "top-left":
            return (rc.left + margin, rc.top + margin)
        cx = (rc.left + rc.right - s) // 2
        cy = (rc.top + rc.bottom - s) // 2
        return (cx, cy)

    # ------------------------------------------------------------ painting
    def present_from(self, overlay, background: str = "chroma"):
        """One frame: fill background, AlphaBlend the creature's frame
        centered and scaled to fit, push to the screen. Returns cost ms."""
        if not self.hwnd or not self.visible or self.dc_mem is None:
            return 0.0
        import time
        t0 = time.perf_counter()
        rgb = COLOR_CHROMA if background == "chroma" else COLOR_OPAQUE
        # The fill dominates cost if done as a broadcast assignment —
        # 0.7 ms vs 0.015 ms for a memcpy of a cached template. The
        # template rebuilds only when the background choice changes.
        key = (rgb, self.size)
        tmpl = getattr(self, "_bg_template", None)
        if tmpl is None or getattr(self, "_bg_key", None) != key:
            import numpy as np
            tmpl = np.empty_like(self.frame)
            tmpl[:, :] = (rgb[2], rgb[1], rgb[0], 255)  # BGRA memory order
            self._bg_template = tmpl
            self._bg_key = key
        np.copyto(self.frame, tmpl)
        src_size = int(getattr(overlay, "size", 0) or 0)
        src_dc = getattr(overlay, "dc_mem", None)
        if src_dc and src_size:
            # fit the creature frame inside the capture square with a
            # small margin — the overlay frame already centers the body
            margin = max(4, self.size // 32)
            fit = self.size - margin * 2
            scale = min(fit / src_size, 1.6)  # never upscale absurdly
            dw = max(1, int(src_size * scale))
            dx = (self.size - dw) // 2
            blend = _BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
            msimg32.AlphaBlend(
                self.dc_mem, dx, dx, dw, dw,
                src_dc, 0, 0, src_size, src_size, blend)
        hdc = user32.GetDC(self.hwnd)
        if hdc:
            gdi32.BitBlt(hdc, 0, 0, self.size, self.size,
                         self.dc_mem, 0, 0, SRCCOPY)
            user32.ReleaseDC(self.hwnd, hdc)
        return (time.perf_counter() - t0) * 1000.0

    # ------------------------------------------------------------ visibility
    def set_visible(self, on: bool):
        if not self.hwnd:
            self.visible = False
            return
        self.visible = bool(on)
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE if on else SW_HIDE)

    def destroy(self):
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
        if self.dc_mem:
            if self.dib:
                gdi32.SelectObject(self.dc_mem, self.old_bmp)
                gdi32.DeleteObject(self.dib)
                self.dib = None
            gdi32.DeleteDC(self.dc_mem)
            self.dc_mem = None
        self.frame = None

    # ------------------------------------------------------------ messages
    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_NCHITTEST:
            # the whole borderless square drags like a title bar
            return HTCAPTION
        if msg == WM_ERASEBKGND:
            return 1  # we paint every pixel — no background flicker
        if msg == WM_PAINT:
            ps = PAINTSTRUCT()
            hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
            if hdc and self.dc_mem:
                gdi32.BitBlt(hdc, 0, 0, self.size, self.size,
                             self.dc_mem, 0, 0, SRCCOPY)
            user32.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == WM_EXITSIZEMOVE:
            if self.on_placed is not None:
                pos = self.position()
                if pos is not None:
                    try:
                        self.on_placed(*pos)
                    except Exception:
                        pass
            return 0
        if msg == WM_DESTROY:
            self.hwnd = None
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
