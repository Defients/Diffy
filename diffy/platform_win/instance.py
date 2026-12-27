"""Keep simultaneous launches from writing the same companion and Den."""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import os


@contextmanager
def exclusive_profile(folder):
    # Sidecar files are shared by every config in one directory. Use a
    # session-local object so a crash leaves no stale lock file behind.
    path = os.path.normcase(os.path.realpath(folder))
    key = hashlib.sha256(os.fsencode(path)).hexdigest()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, False, "Local\\Diffy-" + key)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    if error == 183:  # ERROR_ALREADY_EXISTS
        kernel.CloseHandle(handle)
        yield False
        return
    try:
        yield True
    finally:
        kernel.CloseHandle(handle)
