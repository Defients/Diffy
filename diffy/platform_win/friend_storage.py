"""User-scoped Windows data protection for the playdate book."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt


class _Blob(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("data", ct.c_void_p)]


def protect(data: bytes, companion: str, *, opening=False) -> bytes:
    """Use the current Windows user and keep different companion profiles separate."""
    api = ct.WinDLL("crypt32", use_last_error=True)
    call = api.CryptUnprotectData if opening else api.CryptProtectData
    pointer = ct.POINTER(_Blob)
    call.argtypes = (pointer, ct.c_void_p, pointer, ct.c_void_p, ct.c_void_p, wt.DWORD, pointer)
    call.restype = wt.BOOL
    free = ct.WinDLL("kernel32").LocalFree
    free.argtypes = (ct.c_void_p,)
    free.restype = ct.c_void_p
    payload = ct.create_string_buffer(data)
    purpose = ct.create_string_buffer(("Diffy/friends/1/" + companion).encode())
    source = _Blob(len(data), ct.addressof(payload))
    entropy = _Blob(len(purpose)-1, ct.addressof(purpose))
    result = _Blob()
    # CRYPTPROTECT_UI_FORBIDDEN. Never switch to machine scope or plaintext.
    if not call(ct.byref(source), None, ct.byref(entropy), None, None, 1, ct.byref(result)):
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(result.data, result.size)
    finally:
        if opening:
            ct.memset(result.data, 0, result.size)
        free(result.data)
