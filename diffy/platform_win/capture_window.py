"""Opaque OBS window. The only input is the public stage's own BGRA plate.

Keep WS_EX_APPWINDOW and the stable title for Window Capture. No desktop
copy, layered-window source, chrome, or fallback to any other surface.
"""

import ctypes
import ctypes.wintypes as wintypes

from .defs import user32, gdi32, POINT, RECT, SRCCOPY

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

class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wintypes.HDC), ("fErase", wintypes.BOOL),
                ("rcPaint", RECT), ("fRestore", wintypes.BOOL),
                ("fIncUpdate", wintypes.BOOL),
                ("rgbReserved", wintypes.BYTE * 32)]


WNDPROC_TYPE = ctypes.WINFUNCTYPE(
    wintypes.LPARAM, wintypes.HWND, wintypes.UINT,
    wintypes.WPARAM, wintypes.LPARAM)


class CaptureWindow:
    """Owns the opaque stage window + backing DIB. Single-threaded."""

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
        # A pre-existing class would route paints to the previous
        # instance's callback (possibly already freed after a resize).
        if not user32.RegisterClassExW(ctypes.byref(wc)):
            raise OSError(f"RegisterClassEx failed: {kernel32.GetLastError()}")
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
    def present(self, frame):
        """Blit exactly the public image. A missing window ends the session."""
        if not self.hwnd or self.frame is None:
            raise RuntimeError("Capture window closed")
        self.frame[:] = frame
        if not self.visible:
            return
        hdc = user32.GetDC(self.hwnd)
        if not hdc:
            raise OSError("Stage DC unavailable")
        try:
            if not gdi32.BitBlt(hdc, 0, 0, self.size, self.size,
                                self.dc_mem, 0, 0, SRCCOPY):
                raise OSError("Stage paint failed")
            gdi32.GdiFlush()
        finally:
            user32.ReleaseDC(self.hwnd, hdc)

    # ------------------------------------------------------------ visibility
    def set_visible(self, on: bool):
        if not self.hwnd:
            self.visible = False
            return
        self.visible = bool(on)
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE if on else SW_HIDE)

    def destroy(self):
        self.visible = False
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
        self.frame = self.dib_bits = None
        if self._class_registered:
            from .defs import kernel32
            user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
            user32.UnregisterClassW(self.class_name, kernel32.GetModuleHandleW(None))
            self._class_registered = False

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
            self.visible = False
            self.hwnd = None
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
