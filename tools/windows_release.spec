# -*- mode: python ; coding: utf-8 -*-
"""Build both launchers from one analysis, with a separate small viewer relay."""
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_dynamic_libs
from PyInstaller.utils.win32 import versioninfo as vi

root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from diffy import APP_NAME, __version__

icon = str(root / "diffy" / "assets" / "Diffy-icon.ico")


def version_info(name, description):
    numeric = (*map(int, __version__.split(".")), 0)
    values = {
        "FileDescription": description,
        "FileVersion": __version__,
        "ProductVersion": __version__,
        "ProductName": APP_NAME,
        "InternalName": name,
        "OriginalFilename": name + ".exe",
    }
    return vi.VSVersionInfo(
        ffi=vi.FixedFileInfo(filevers=numeric, prodvers=numeric, flags=0,
                             OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
        kids=[vi.StringFileInfo([vi.StringTable("040904B0", [
            vi.StringStruct(key, value) for key, value in values.items()
        ])]), vi.VarFileInfo([vi.VarStruct("Translation", [1033, 1200])])],
    )


def executable(analysis, archive, name, description, console):
    return EXE(archive, analysis.scripts, analysis.binaries, analysis.datas, [],
               name=name, icon=icon, version=version_info(name, description),
               upx=False, console=console)


# The sounddevice hook selects PortAudio for the target architecture.
# Vosk loads its own DLLs relative to its package directory.
app = Analysis([str(root / "run_diffy.pyw")], pathex=[str(root)],
               binaries=collect_dynamic_libs("vosk"), datas=[(icon, ".")],
               hiddenimports=["sounddevice", "vosk"])
app_archive = PYZ(app.pure)
desktop = executable(app, app_archive, "Diffy", APP_NAME, False)
diagnostics = executable(app, app_archive, "Diffy-Console", APP_NAME + " Console", True)

relay = Analysis([str(root / "tools" / "stream_chat.py")], pathex=[str(root)])
chat = executable(relay, PYZ(relay.pure), "Diffy-Chat", APP_NAME + " Viewer Commands", True)
