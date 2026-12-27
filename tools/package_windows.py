"""Inspect the PyInstaller outputs and assemble only the portable release files."""
from __future__ import annotations

import hashlib
from importlib.metadata import distribution
from pathlib import Path
import shutil
import ssl
import sys
import tkinter as tk
from zipfile import ZipFile, ZIP_DEFLATED

import pefile
from PyInstaller.archive.readers import CArchiveReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from diffy import APP_NAME, __version__

DIST = ROOT / "dist"
BIN = DIST / ("v" + __version__)
NAMES = ("Diffy.exe", "Diffy-Chat.exe", "Diffy-Console.exe")


def inspect(path):
    with pefile.PE(str(path)) as pe:
        if pe.FILE_HEADER.Machine != 0x8664:
            raise ValueError(f"Expected Windows x64 executable: {path.name}")
        if pe.OPTIONAL_HEADER.Subsystem != (2 if path.name == "Diffy.exe" else 3):
            raise ValueError(f"Wrong Windows subsystem: {path.name}")
        fields = pe.FileInfo[0][0].StringTable[0].entries
        expected = {"ProductVersion": __version__, "FileVersion": __version__,
                    "ProductName": APP_NAME, "OriginalFilename": path.name}
        for name, value in expected.items():
            if fields[name.encode()].decode() != value:
                raise ValueError(f"{path.name}: incorrect {name}")
    exe = CArchiveReader(str(path))
    modules = exe.open_embedded_archive("PYZ.pyz").toc
    if path.name == "Diffy-Chat.exe":
        if "diffy.events.relay" not in modules or "diffy.app" in modules:
            raise ValueError("Incorrect viewer helper contents")
    else:
        required = {"numpy", "tkinter", "ssl", "sqlite3", "sounddevice", "vosk"}
        for file in (ROOT / "diffy").rglob("*.py"):
            stem = file.parent if file.name == "__init__.py" else file.with_suffix("")
            required.add(".".join(stem.relative_to(ROOT).parts))
        missing = required.difference(modules)
        missing.update({"Diffy-icon.ico", "_ssl.pyd", "_tkinter.pyd", r"vosk\libvosk.dll"}
                       .difference(exe.toc))
        if not any(item.endswith("libportaudio64bit.dll") for item in exe.toc):
            missing.add("PortAudio")
        if missing:
            raise ValueError(f"{path.name}: missing {sorted(missing)}")
    print(f"Verified {path.name} {__version__} • {len(modules)} modules")


def notices():
    yield f"Python {sys.version.split()[0]} • {ssl.OPENSSL_VERSION}"
    yield (Path(sys.base_prefix) / "LICENSE.txt").read_text("utf-8")
    root = tk.Tk()
    root.withdraw()
    try:
        for library in ("tcl", "tk"):
            yield library + " " + root.eval(f"package present {library.title()}")
            yield root.eval(f"set fd [open [file join ${library}_library license.terms]]; "
                            "try {read $fd} finally {close $fd}")
    finally:
        root.destroy()
    for package in ("certifi", "cffi", "charset_normalizer", "colorama", "idna",
                    "numpy", "packaging", "pyinstaller", "requests", "setuptools",
                    "sounddevice", "srt", "tqdm", "urllib3", "vosk"):
        dist = distribution(package)
        yield f"{package} {dist.version}"
        for file in dist.files:
            if file.name.lower().startswith(("license", "licence", "copying", "notice")):
                yield file.read_text(encoding="utf-8")
        if package == "vosk":
            yield dist.metadata["Home-page"]


def main():
    for name in NAMES:
        inspect(BIN / name)
    guide = BIN / "Start here.txt"
    shutil.copyfile(ROOT / "docs" / "WINDOWS_QUICKSTART.txt", guide)
    if __version__ not in guide.read_text("utf-8").splitlines()[0]:
        raise ValueError("Update the Windows guide to the release version")
    (BIN / "Third-party notices.txt").write_text("\n\n".join(notices()), encoding="utf-8")
    portable = ("Diffy.exe", "Diffy-Chat.exe", guide.name, "Third-party notices.txt")
    archive = DIST / f"Diffy-v{__version__}-Windows-x64.zip"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=5) as out:
        for name in portable:
            out.write(BIN / name, name)
    with ZipFile(archive) as check:
        if tuple(check.namelist()) != portable or check.testzip() is not None:
            raise ValueError("Portable package integrity check failed")
    with archive.with_suffix(".sha256").open("w", encoding="ascii") as checks:
        for file in [archive, *(BIN / name for name in NAMES)]:
            print(hashlib.sha256(file.read_bytes()).hexdigest(),
                  file.relative_to(DIST).as_posix(), sep="  ", file=checks)
    print(archive)


if __name__ == "__main__":
    main()
