"""Copy legacy companion data into the Diffy folder without destroying it."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import shutil
import tempfile

from ..identity import (
    DATA_DIR_NAME, HOME_DIR_NAME, LEGACY_DATA_DIR_NAME, LEGACY_HOME_DIR_NAME,
    LEGACY_RUN_VALUE,
)


def data_root() -> str:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return os.path.join(appdata, DATA_DIR_NAME)
    return os.path.join(os.path.expanduser("~"), HOME_DIR_NAME)


def legacy_roots() -> list[str]:
    roots = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        roots.append(os.path.join(appdata, LEGACY_DATA_DIR_NAME))
    roots.append(os.path.join(os.path.expanduser("~"), LEGACY_HOME_DIR_NAME))
    return roots


def _marker(root: str) -> str:
    return os.path.join(root, "migration.json")


def _atomic_json(path: str, payload: dict) -> None:
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".diffy_mig_", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _copy_any(src: str, dest: str) -> None:
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.path.isdir(src):
        shutil.copytree(src, dest, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dest)


def migrate_legacy(new_root: str | None = None, legacy_root: str | None = None,
                   now: datetime | None = None) -> dict:
    """Copy a legacy config tree once. The source directory is left unchanged."""
    new_root = new_root or data_root()
    os.makedirs(new_root, exist_ok=True)
    marker = _marker(new_root)
    if os.path.exists(marker):
        try:
            with open(marker, "r", encoding="utf-8") as handle:
                previous = json.load(handle)
            if isinstance(previous, dict):
                previous["repeated"] = True
                return previous
        except (OSError, json.JSONDecodeError):
            return {"schema": 1, "status": "marker_unreadable", "repeated": True}
    if legacy_root is None:
        for candidate in legacy_roots():
            if os.path.isdir(candidate):
                legacy_root = candidate
                break
    interesting = ("config.json", "mind.sqlite3", "presets")
    if not legacy_root or not any(os.path.exists(os.path.join(legacy_root, name)) for name in interesting):
        return {"schema": 1, "status": "nothing_to_migrate"}
    if os.path.exists(os.path.join(new_root, "config.json")):
        report = {"schema": 1, "status": "diffy_config_already_present", "source": legacy_root}
        _atomic_json(marker, report)
        return report
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    backup = os.path.join(new_root, "rollback", stamp)
    report = {"schema": 1, "status": "migrated", "source": legacy_root, "backup": backup, "files": []}
    try:
        for name in interesting:
            src = os.path.join(legacy_root, name)
            if os.path.exists(src):
                _copy_any(src, os.path.join(backup, name))
                report["files"].append(name)
    except OSError as exc:
        report["status"] = "backup_failed"
        report["error"] = str(exc)
        _atomic_json(marker, report)
        return report
    config_src = os.path.join(legacy_root, "config.json")
    if os.path.exists(config_src):
        try:
            with open(config_src, "r", encoding="utf-8") as handle:
                loaded = json.load(handle)
            if not isinstance(loaded, dict):
                raise ValueError("legacy config was not an object")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            report["status"] = "malformed_legacy_left_intact"
            report["error"] = str(exc)
            _atomic_json(marker, report)
            return report
        _copy_any(config_src, os.path.join(new_root, "config.json"))
    for name in ("mind.sqlite3", "presets"):
        src = os.path.join(legacy_root, name)
        if os.path.exists(src):
            _copy_any(src, os.path.join(new_root, name))
    _atomic_json(marker, report)
    return report


def migrate_startup(new_command: str, registry: dict | None = None) -> dict:
    """Move a legacy Run value to Diffy. Does not leave both entries behind."""
    if registry is None:
        return _migrate_startup_winreg(new_command)
    legacy = registry.get(LEGACY_RUN_VALUE)
    current = registry.get("Diffy")
    if current and legacy:
        registry.pop(LEGACY_RUN_VALUE, None)
        return {"migrated": True, "removed_duplicate": True, "previous_command": legacy}
    if legacy and not current:
        registry["Diffy"] = new_command
        registry.pop(LEGACY_RUN_VALUE, None)
        return {"migrated": True, "previous_command": legacy}
    return {"migrated": False}


def _migrate_startup_winreg(new_command: str) -> dict:
    try:
        import winreg
    except ImportError:
        return {"migrated": False, "reason": "winreg_unavailable"}
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ) as key:
            try:
                legacy, _ = winreg.QueryValueEx(key, LEGACY_RUN_VALUE)
            except FileNotFoundError:
                legacy = None
            try:
                current, _ = winreg.QueryValueEx(key, "Diffy")
            except FileNotFoundError:
                current = None
    except OSError:
        return {"migrated": False}
    if not legacy:
        return {"migrated": False}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            if not current:
                winreg.SetValueEx(key, "Diffy", 0, winreg.REG_SZ, new_command)
            winreg.DeleteValue(key, LEGACY_RUN_VALUE)
    except OSError as exc:
        return {"migrated": False, "error": str(exc), "previous_command": legacy}
    return {"migrated": True, "previous_command": legacy}
