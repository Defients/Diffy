"""The companion in the Windows notification area and its native menus."""

from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes

import numpy as np

from .defs import (ICONINFO, BITMAPINFO, DIB_RGB_COLORS, NOTIFYICONDATAW,
                   NIM_ADD, NIM_MODIFY, NIM_DELETE, NIF_ICON, NIF_MESSAGE,
                   NIF_TIP, NIF_SHOWTIP, WM_USER, WM_RBUTTONUP,
                   WM_LBUTTONDBLCLK, WM_DESTROY, WM_TIMER, WNDCLASSEXW,
                   MF_STRING, MF_SEPARATOR, MF_CHECKED, MF_POPUP, MF_GRAYED,
                   TPM_LEFTALIGN, TPM_BOTTOMALIGN, TPM_RETURNCMD,
                   TPM_NONOTIFY, POINT, IMAGE_ICON, LR_LOADFROMFILE,
                   SM_CXSMICON, user32, gdi32, kernel32, shell32)
from ..icons import icon_path

log = logging.getLogger("diffy.tray")

WM_TRAY = WM_USER + 0x7A
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
_CLICK_TIMER = 1

user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT,
                            ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t
user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]

WNDPROC = ctypes.WINFUNCTYPE(
    wintypes.LPARAM, wintypes.HWND, wintypes.UINT,
    wintypes.WPARAM, wintypes.LPARAM)

SEP = ("-", None, None)   # separator sentinel in menu specs

# Each tiny jewel has a shadow edge for a light taskbar and an illuminated
# rim for a dark one. These are species colours, independent of costumes.
_PALETTE = {
    None: ((84, 61, 185), (203, 178, 255)),
    "que": ((182, 39, 81), (255, 157, 123)),
    "piv": ((31, 86, 190), (130, 225, 255)),
    "glim": ((5, 118, 114), (138, 255, 194)),
}


def _companion_pixels(px: int, species: str | None,
                      paused: bool, hidden: bool) -> np.ndarray:
    """Supersample the silhouette and mark into premultiplied BGRA."""
    shade, light = _PALETTE.get(species, _PALETTE[None])
    samples = 6
    axis = (np.arange(px * samples) + 0.5) / (px * samples / 2) - 1
    x, y = np.meshgrid(axis, axis)
    r = np.hypot(x, y)
    if species == "que":
        # Echo the eight-point body, even at the smallest shell size.
        r *= 1 - 0.035 * np.cos(8 * np.arctan2(y, x))
    t = np.clip(0.4 - 0.44 * y - 0.28 * x, 0, 1)[..., None]
    rgb = shade + t * np.subtract(light, shade)
    rgb[r > 0.79] = light
    rgb[r > 0.90] = (39, 32, 74)
    if hidden:
        mark = (r < 0.57) & (np.hypot(x - 0.29, y + 0.22) > 0.52)
    elif paused:
        mark = (abs(abs(x) - 0.25) < 0.13) & (abs(y) < 0.45)
    else:
        # Four-point star with gently concave sides.
        mark = (abs(x) ** 0.7 + abs(y) ** 0.7) < 0.77
    rgb[mark] = (255, 255, 255)
    bgra = np.dstack((rgb[:, :, ::-1], np.full_like(x, 255)))
    bgra[r >= 0.995] = 0
    return np.rint(bgra.reshape(px, samples, px, samples, 4)
                   .mean(axis=(1, 3))).astype(np.uint8)


class TrayIcon:
    """NIF icon + right-click menu. `on_command(cmd_id)` dispatches."""

    def __init__(self, tooltip="Dïffy", on_command=None, on_double=None,
                 get_spec=None, on_menu=None, on_click=None):
        self.tooltip = tooltip
        self.on_command = on_command or (lambda cid: None)
        self.on_double = on_double or (lambda: None)
        self.get_spec = get_spec or (lambda: [])
        # V1.6: right-click is delegated (opens The Nest). on_menu=None
        # keeps the classic TrackPopupMenu behavior for standalone use.
        self.on_menu = on_menu or self.show_menu
        self.on_click = on_click
        self.hwnd = None
        self.hicon = None
        self._wndproc = None
        self._class_name = None
        self._taskbar_created = 0
        self._anchor = None
        self._double = False
        self._appearance = (None, False, False)

    # ------------------------------------------------------------ setup
    def create(self, class_name="DiffyTray"):
        self._taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        self._register(class_name)
        # a never-shown overlapped window: invisible, but it CAN take
        # foreground — message-only windows can't, and TrackPopupMenu
        # needs a foregroundable owner to dismiss on click-away.
        self.hwnd = user32.CreateWindowExW(
            0, class_name, "DiffyTray", 0, 0, 0, 0, 0,
            None, None,
            kernel32.GetModuleHandleW(None), None)
        if not self.hwnd:
            self._unregister()
            raise OSError("tray window creation failed")
        self._refresh_icon()
        self._notify(NIM_ADD)

    def _register(self, name):
        self._wndproc = WNDPROC(self._wnd_proc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = ctypes.cast(self._wndproc, ctypes.c_void_p)
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.lpszClassName = name
        if not user32.RegisterClassExW(ctypes.byref(wc)):
            raise OSError("tray RegisterClassEx failed")
        self._class_name = name

    def _unregister(self):
        # A registered class retains the address of this instance's
        # WNDPROC. Never leave a stale callback for a future tray.
        if self._class_name:
            user32.UnregisterClassW(self._class_name, kernel32.GetModuleHandleW(None))
            self._class_name = None

    def _cancel_click(self):
        if self._anchor is not None:
            user32.KillTimer(self.hwnd, _CLICK_TIMER)
            self._anchor = None

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAY:
            # version<4: lParam IS the mouse message; version 4: LOWORD.
            ev = lparam & 0xFFFF
            if ev == WM_RBUTTONUP:
                self._cancel_click()
                self.on_menu()
                return 0
            if ev == WM_LBUTTONDBLCLK:
                self._cancel_click()
                self._double = True
                self.on_double()
                return 0
            if ev == WM_LBUTTONDOWN:
                self._double = False
            if ev == WM_LBUTTONUP and self.on_click and not self._double:
                # Wait for Windows to distinguish single and double. Keep
                # the original anchor even if the pointer has moved on.
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                if user32.SetTimer(hwnd, _CLICK_TIMER,
                                   user32.GetDoubleClickTime(), None):
                    self._anchor = (pt.x, pt.y)
                return 0
        elif msg == WM_TIMER and wparam == _CLICK_TIMER:
            anchor = self._anchor
            self._cancel_click()
            if anchor is not None:
                self.on_click(anchor)
            return 0
        elif self._taskbar_created and msg == self._taskbar_created and self.hwnd:
            # Explorer restarted. The tray is the presentation escape hatch.
            self._notify(NIM_ADD)
            return 0
        elif msg == WM_DESTROY:
            # Tearing down the tray icon is not an app-shutdown request:
            # only the Exit menu command or a real WM_QUIT ends the pump.
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _notify(self, op):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_SHOWTIP | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        if self.hicon:
            nid.uFlags |= NIF_ICON
            nid.hIcon = self.hicon
        nid.szTip = self.tooltip[:127]
        if not shell32.Shell_NotifyIconW(op, ctypes.byref(nid)):
            log.warning("Shell_NotifyIconW op=%d failed", op)

    # ------------------------------------------------------------- icon
    def update(self, tooltip: str, species: str | None,
               paused: bool, hidden: bool):
        """Reflect a settings change, avoiding redundant shell traffic."""
        appearance = (species, paused, hidden)
        changed = appearance != self._appearance
        if not changed and self.tooltip == tooltip:
            return
        self._appearance = appearance
        self.tooltip = tooltip
        if self.hwnd:
            if changed:
                self._refresh_icon()
            self._notify(NIM_MODIFY)

    def _refresh_icon(self):
        try:
            icon = self._make_orb_icon(user32.GetSystemMetrics(SM_CXSMICON) or 16)
        except Exception:
            log.exception("Could not render the companion tray icon")
            icon = None
        if not icon:
            icon = self._load_file_icon()
        if icon:
            if self.hicon:
                user32.DestroyIcon(self.hicon)
            self.hicon = icon

    def _load_file_icon(self):
        """Fallback to the bundled application icon if drawing fails."""
        path = icon_path()
        if not path:
            return None
        px = user32.GetSystemMetrics(SM_CXSMICON) or 16
        return user32.LoadImageW(
            None, path, IMAGE_ICON, px, px, LR_LOADFROMFILE) or None

    def _make_orb_icon(self, px=32):
        pixels = _companion_pixels(px, *self._appearance)
        ii = ICONINFO()
        ii.fIcon = True
        try:
            ii.hbmColor = self._color_bitmap(px, pixels)
            # CreateBitmap expects WORD-aligned rows for a 1bpp mask.
            mask = np.zeros((px, (px + 15) // 16 * 2), dtype=np.uint8)
            bits = np.packbits(pixels[:, :, 3] < 128, axis=1)
            mask[:, :bits.shape[1]] = bits
            ii.hbmMask = gdi32.CreateBitmap(px, px, 1, 1, mask.ctypes.data)
            if ii.hbmColor and ii.hbmMask:
                return user32.CreateIconIndirect(ctypes.byref(ii))
        finally:
            if ii.hbmColor:
                gdi32.DeleteObject(ii.hbmColor)
            if ii.hbmMask:
                gdi32.DeleteObject(ii.hbmMask)

    @staticmethod
    def _color_bitmap(px, pixels):
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(bmi.bmiHeader)
        bmi.bmiHeader.biWidth = px
        bmi.bmiHeader.biHeight = -px
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bits = wintypes.LPVOID()
        bmp = gdi32.CreateDIBSection(None, ctypes.byref(bmi), DIB_RGB_COLORS,
                                     ctypes.byref(bits), None, 0)
        if bmp:
            ctypes.memmove(bits, pixels.ctypes.data, pixels.nbytes)
        return bmp

    # ------------------------------------------------------------- menu
    def build_menu(self, spec):
        """spec: list of (label, cmd_id|None|'sub', submenu|None)."""
        menu = user32.CreatePopupMenu()
        self._fill(menu, spec)
        return menu

    def _fill(self, menu, spec):
        for item in spec:
            if item == SEP:
                user32.AppendMenuW(menu, MF_SEPARATOR, 0, "")
                continue
            label, payload, extra = item
            flags = MF_STRING
            if extra:
                flags |= MF_CHECKED
            if isinstance(payload, list):           # submenu
                sub = user32.CreatePopupMenu()
                self._fill(sub, payload)
                user32.AppendMenuW(menu, flags | MF_POPUP, sub, label)
            elif payload is None:
                user32.AppendMenuW(menu, flags | MF_GRAYED, 0, label)
            else:
                user32.AppendMenuW(menu, flags, payload, label)

    def show_menu(self, spec=None):
        """Right-click menu; spec comes from the app's get_spec callback."""
        if spec is None:
            spec = self.get_spec()
        menu = self.build_menu(spec)
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)   # so the menu dismisses right
        cmd = user32.TrackPopupMenu(
            menu, TPM_RETURNCMD | TPM_NONOTIFY | TPM_LEFTALIGN |
            TPM_BOTTOMALIGN, pt.x, pt.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, 0, 0, 0)  # WM_NULL — menu cleanup
        user32.DestroyMenu(menu)
        if cmd:
            self.on_command(cmd)

    def set_tip(self, tip):
        self.update(tip, *self._appearance)

    def destroy(self):
        """Idempotent teardown — safe to call more than once."""
        if self.hwnd is None and self.hicon is None:
            return
        self._cancel_click()
        try:
            self._notify(NIM_DELETE)
        except Exception:
            pass
        if self.hicon:
            user32.DestroyIcon(self.hicon)
            self.hicon = None
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
        self._unregister()
