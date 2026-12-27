"""Exercise a Windows portable build in throwaway profiles, outside the checkout.

Usage: python tools/windows_smoke.py [--previous dist/previous-3.1.0/Diffy.exe]
Requires an interactive desktop and Pillow. Saves only the test app's own windows.
"""
from __future__ import annotations

import argparse
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from diffy import APP_NAME, __version__
from diffy.creature.identity import CreatureIdentity
from diffy.events.relay import COMMANDS, SESSION
from diffy.events.server import EventInterface, generate_token

OUT = ROOT / "build" / ("smoke-" + __version__)
BIN = ROOT / "dist" / ("v" + __version__)
USER = ct.WinDLL("user32")
KERNEL = ct.WinDLL("kernel32")
KERNEL.OpenProcess.restype = wt.HANDLE
KERNEL.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD)]
KERNEL.CloseHandle.argtypes = [wt.HANDLE]
USER.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
USER.GetWindowThreadProcessId.restype = wt.DWORD
USER.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
USER.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]


def windows(exe):
    # One-file launchers fork. Match the exact temporary executable path,
    # never a caption alone, before accessing or messaging a window.
    found = {}

    @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(hwnd, _):
        pid = wt.DWORD()
        thread = USER.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        proc = KERNEL.OpenProcess(0x1000, False, pid.value)
        if not proc:
            return True
        try:
            size = wt.DWORD(32768)
            name = ct.create_unicode_buffer(size.value)
            if (KERNEL.QueryFullProcessImageNameW(proc, 0, name, ct.byref(size))
                    and Path(name.value) == exe):
                caption = ct.create_unicode_buffer(256)
                USER.GetWindowTextW(wt.HWND(hwnd), caption, 256)
                cls = ct.create_unicode_buffer(128)
                USER.GetClassNameW(wt.HWND(hwnd), cls, 128)
                if cls.value == "DiffyTray" or (
                        cls.value == "TkTopLevel" and USER.IsWindowVisible(wt.HWND(hwnd))):
                    found[caption.value] = (hwnd, thread)
        finally:
            KERNEL.CloseHandle(proc)
        return True

    USER.EnumWindows(visit, 0)
    return found


def launch(exe, folder, phase, duplicate=False):
    env = dict(os.environ, APPDATA=str(folder), LOCALAPPDATA=str(folder),
               USERPROFILE=str(folder), OPENBLAS_NUM_THREADS="1")
    profile = folder / "Diffy"
    log = profile / "diffy.log"
    proc = subprocess.Popen([exe], cwd=folder, env=env)
    tray = None

    def wait_for(title):
        until = time.monotonic() + 45
        while time.monotonic() < until and proc.poll() is None:
            visible = windows(exe)
            if title in visible:
                return visible[title]
            time.sleep(.2)
        raise RuntimeError(f"{phase} missing {title!r}, app windows {list(windows(exe))}")

    try:
        tray, thread = wait_for("DiffyTray")
        if phase == "welcome":
            hwnd, _ = wait_for(APP_NAME)
        elif phase != "previous":
            assert USER.PostMessageW(tray, 0x400 + 0x7A, 1, 0x205)  # tray right click
            hwnd, _ = wait_for(APP_NAME + " · The Nest")
        time.sleep(1.2)
        if phase != "previous":
            frame = ImageGrab.grab(window=hwnd)
            assert frame.width >= 350 and frame.height >= 300, frame.size
            frame.save(OUT / (phase + ".png"))
        if duplicate:
            again = subprocess.run([BIN / "Diffy-Console.exe"], cwd=folder, env=env,
                                   capture_output=True, timeout=40, check=True)
            assert b"already running" in again.stderr and proc.poll() is None
    finally:
        if tray and proc.poll() is None:
            # Request orderly teardown on the test app's own message pump.
            for _ in range(10):
                if windows(exe).get("DiffyTray") != (tray, thread):
                    break
                assert USER.PostThreadMessageW(thread, 0x12, 0, 0)  # WM_QUIT
                time.sleep(.5)
        try:
            result = proc.wait(timeout=12)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"], check=False)
            proc.wait(timeout=10)
            time.sleep(1)
            raise
        finally:
            if log.exists():
                shutil.copyfile(log, OUT / (phase + ".log"))
    assert result == 0, result
    text = log.read_text("utf-8")
    assert "shutting down" in text and "setup complete" in text
    if phase != "previous":
        assert " ERROR " not in text and " CRITICAL " not in text, text[-1200:]
    assert not (profile / SESSION).exists()
    print("PASS", phase, flush=True)


def relay(exe, temp):
    env = dict(os.environ, APPDATA=str(temp), USERPROFILE=str(temp))
    def call(cmd, code):
        action = subprocess.run([exe, cmd], env=env, cwd=temp, timeout=40, capture_output=True)
        assert action.returncode == code, action
        return action.stdout.decode().strip()

    assert set(call("--help", 0).splitlines()[-1].split()) == set(COMMANDS)
    assert call("!wave", 1) == "offline"
    api = EventInterface(generate_token(), 0, stage=True)
    assert api.start()
    try:
        path = temp / "Diffy" / SESSION
        path.write_text(json.dumps({"token": api.token, "port": api._httpd.server_port}))
        assert call("!wave private", 1) == "rejected" and not api.drain()
        assert call("!wave", 0) == "accepted"
        assert [item[0] for item in api.drain()] == ["wave"]
    finally:
        api.close()
        path.unlink(missing_ok=True)
    print("PASS packaged viewer helper and local stage endpoint", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    archive = ROOT / "dist" / f"Diffy-v{__version__}-Windows-x64.zip"
    with tempfile.TemporaryDirectory(prefix="Diffy test ") as directory:
        temp = Path(directory)
        target = temp / "Extracted copy"
        with ZipFile(archive) as bundle:
            bundle.extractall(target)
        exe = target / "Diffy.exe"
        assert exe.read_bytes() == (BIN / "Diffy.exe").read_bytes()
        fresh = temp / "Fresh"
        fresh.mkdir()
        launch(exe, fresh, "welcome")
        returning = temp / "Returning"
        profile = returning / "Diffy"
        profile.mkdir(parents=True)
        cfg = profile / "config.json"
        cfg.write_text(json.dumps({"version": "3.1.0", "diffy": {"onboarded": True},
                        "nest": {"pinned": True}, "den": {"enabled": True, "open": True},
                        "platform": {"hide_on_fullscreen": False}}))
        identity = CreatureIdentity(str(profile / "creature.json"))
        assert identity.adopt("piv", "Defster") and identity.save()
        if args.previous:
            previous = temp / "Previous"
            previous.mkdir()
            old = previous / "Diffy.exe"
            shutil.copyfile(args.previous, old)
            launch(old, returning, "previous")
            assert json.loads(cfg.read_text())["version"] == "3.1.0"
            (profile / "diffy.log").unlink()
        for phase in ("upgrade", "restart"):
            launch(exe, returning, phase, duplicate=phase == "upgrade")
            data = json.loads(cfg.read_text("utf-8"))
            assert data["version"] == __version__ and data["nest"]["pinned"]
            assert data["den"]["enabled"] and data["diffy"]["onboarded"]
            assert not data["den"]["remember_friends"] and not data["mind"]["enabled"]
            assert CreatureIdentity(identity.path).to_dict() == identity.to_dict()
        relay(target / "Diffy-Chat.exe", fresh)
        shutil.rmtree(target)
        assert not target.exists() and cfg.exists()
    print("PASS extraction, identity, preferences, duplicate launch and portable removal")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Use normal Windows Python to run assertions.")
    main()
