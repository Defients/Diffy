"""Open Trail Studio standalone, pump a few frames, and screenshot the window.

Uses PrintWindow so the capture works even when the window is mapped on a
non-interactive desktop (screen BitBlt sees only wallpaper there).

    python tools/studio_shot.py [tab_name] [out.png] [seconds]

tab_name: appearance | presets | basic | advanced | preview | manage
"""

from __future__ import annotations

import ctypes
import sys
import tempfile
import time

sys.path.insert(0, ".")

import numpy as np
from PIL import Image

from ctypes import wintypes

from zwoop.platform_win.defs import BITMAPINFO, DIB_RGB_COLORS, RECT, gdi32, user32

# defs.py leaves most restypes/argtypes undeclared (ctypes defaults c_int),
# which truncates 64-bit handles. Declare the ones this tool uses.
user32.FindWindowW.restype = wintypes.HWND
user32.GetWindowDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.PrintWindow.restype = wintypes.BOOL
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.restype = wintypes.HGDIOBJ
from zwoop.trails.presets import PresetStore
from zwoop.trails.schema import default_trails_config
from zwoop.ui.trail_studio import TrailStudio


def grab_window(win) -> Image.Image:
    """Capture a Tk window (incl. title bar) via PrintWindow."""
    hwnd = user32.FindWindowW(None, win.title())
    if not hwnd:
        raise RuntimeError("studio window not found")
    rect = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    hdc_scr = user32.GetWindowDC(hwnd)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_scr)
    bmp = gdi32.CreateCompatibleBitmap(hdc_scr, w, h)
    gdi32.SelectObject(hdc_mem, bmp)
    user32.PrintWindow(hwnd, hdc_mem, 2)  # PW_RENDERFULLCONTENT
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(bmi.bmiHeader)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = -h
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    buf = (ctypes.c_ubyte * (w * h * 4))()
    gdi32.GetDIBits(hdc_mem, bmp, 0, h, buf, ctypes.byref(bmi), DIB_RGB_COLORS)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(hwnd, hdc_scr)
    arr = np.frombuffer(buf, np.uint8).reshape(h, w, 4)
    return Image.fromarray(arr[..., :3][:, :, ::-1].copy(), "RGB")


def main() -> None:
    tab = sys.argv[1] if len(sys.argv) > 1 else "appearance"
    out = sys.argv[2] if len(sys.argv) > 2 else "studio_shot.png"
    secs = float(sys.argv[3]) if len(sys.argv) > 3 else 1.5

    store = PresetStore(user_dir=tempfile.mkdtemp(prefix="zwoop_presets_"))
    studio = TrailStudio(default_trails_config(), preset_store=store)
    studio.open_window()

    tabs = {
        "appearance": studio.tab_appearance,
        "presets": studio.tab_presets,
        "basic": studio.tab_basic,
        "advanced": studio.tab_advanced,
        "preview": studio.tab_preview,
        "manage": studio.tab_manage,
    }
    if tab in tabs:
        studio.notebook.select(tabs[tab])

    t_end = time.time() + secs
    while time.time() < t_end:
        studio.pump()
        time.sleep(1 / 60)

    for _ in range(5):
        studio.pump()
        time.sleep(0.02)

    grab_window(studio.win).save(out)
    print(f"saved {out}")

    studio.close_window(interact=False)


if __name__ == "__main__":
    main()
