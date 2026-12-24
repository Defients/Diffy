"""Bounded local journal, baselines, and quirk records. No screen contents."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import tempfile
import uuid


def utc_iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds")


def atomic_json(path: str, payload) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".diffy_", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _load(path: str) -> dict | None:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError, UnicodeError):
        broken = path + ".unreadable"
        try:
            if os.path.exists(path) and not os.path.exists(broken):
                os.replace(path, broken)
        except OSError:
            pass
        return {}


class BaselineBook:
    MAX_APPS = 40
    MAX_SAMPLES = 60

    def __init__(self, path: str | None):
        self.path = path
        self.data = {"schema": 1, "apps": {}, "switch_samples": []}
        if path:
            loaded = _load(path)
            if loaded:
                apps = loaded.get("apps") if isinstance(loaded.get("apps"), dict) else {}
                samples = loaded.get("switch_samples") if isinstance(loaded.get("switch_samples"), list) else []
                self.data["apps"] = {k: v for k, v in apps.items() if isinstance(v, dict)}
                self.data["switch_samples"] = [int(s) for s in samples if isinstance(s, (int, float))][-self.MAX_SAMPLES:]
        self.dirty = False

    def snapshot(self) -> dict:
        return json.loads(json.dumps(self.data))

    def note_visit(self, app_id: str, now: float) -> None:
        apps = self.data["apps"]
        row = apps.get(app_id)
        if not isinstance(row, dict):
            row = {"visits": 0, "total_seconds": 0, "dwell_samples": 0,
                   "last_seen": 0, "switches_to": 0}
            apps[app_id] = row
        row["visits"] = int(row.get("visits") or 0) + 1
        row["last_seen"] = now
        self._trim()
        self.dirty = True

    def note_seen(self, app_id: str, now: float) -> None:
        row = self.data["apps"].get(app_id)
        if isinstance(row, dict):
            row["last_seen"] = now
            self.dirty = True

    def note_dwell(self, app_id: str, seconds: float) -> None:
        if seconds < 30:
            return
        row = self.data["apps"].get(app_id)
        if not isinstance(row, dict):
            return
        seconds = min(float(seconds), 4 * 3600)
        row["total_seconds"] = float(row.get("total_seconds") or 0) + seconds
        row["dwell_samples"] = int(row.get("dwell_samples") or 0) + 1
        self.dirty = True

    def note_switch_sample(self, count: int) -> None:
        samples = self.data["switch_samples"]
        samples.append(max(0, min(500, int(count))))
        del samples[:-self.MAX_SAMPLES]
        self.dirty = True

    def _trim(self) -> None:
        apps = self.data["apps"]
        if len(apps) <= self.MAX_APPS:
            return
        ranked = sorted(apps, key=lambda name: float(apps[name].get("last_seen") or 0))
        for name in ranked[:len(apps) - self.MAX_APPS]:
            apps.pop(name, None)

    def clear(self) -> None:
        self.data = {"schema": 1, "apps": {}, "switch_samples": []}
        self.dirty = True
        self.flush()

    def flush(self) -> None:
        if self.path and self.dirty:
            atomic_json(self.path, self.data)
            self.dirty = False


QUIRKS = {
    "victory_swoop": {
        "label": "Tiny victory swoop",
        "detail": "A short celebratory move after a return that the history actually records.",
        "categories": ("return_visit",),
        "need": 3,
        "state": "triumphant",
    },
    "suspicious_hover": {
        "label": "Suspicious little hover",
        "detail": "Leans in when switching patterns repeat.",
        "categories": ("rapid_switching", "alternation"),
        "need": 3,
        "state": "curious",
    },
    "edge_orbit": {
        "label": "Quiet edge orbit",
        "detail": "Calmer movement during long recorded stays.",
        "categories": ("long_dwell",),
        "need": 2,
        "state": "sleepy",
    },
    "workflow_joke": {
        "label": "Familiar-workflow joke",
        "detail": "Allows a lighter line when two applications keep alternating.",
        "categories": ("alternation",),
        "need": 4,
        "state": "playful",
    },
    "app_fascination": {
        "label": "Favorite-application interest",
        "detail": "Extra attention toward an application that keeps returning in the record.",
        "categories": ("long_dwell", "return_visit"),
        "need": 5,
        "state": "curious",
    },
}


class QuirkBook:
    def __init__(self, path: str | None):
        self.path = path
        self.data = {"schema": 1, "quirks": {}}
        if path:
            loaded = _load(path) or {}
            quirks = loaded.get("quirks") if isinstance(loaded.get("quirks"), dict) else {}
            self.data["quirks"] = quirks
        self.dirty = False

    def rows(self) -> list[dict]:
        out = []
        saved = self.data.get("quirks") or {}
        for key, spec in QUIRKS.items():
            row = saved.get(key) if isinstance(saved.get(key), dict) else {}
            progress = int(row.get("progress") or 0)
            out.append({
                "id": key,
                "label": spec["label"],
                "detail": spec["detail"],
                "progress": progress,
                "need": spec["need"],
                "active": bool(row.get("active")) and not row.get("disabled"),
                "disabled": bool(row.get("disabled")),
                "reason": str(row.get("reason") or ""),
            })
        return out

    def state_for(self, category: str) -> str | None:
        saved = self.data.get("quirks") or {}
        for key, spec in QUIRKS.items():
            row = saved.get(key) if isinstance(saved.get(key), dict) else {}
            if row.get("active") and not row.get("disabled") and category in spec["categories"]:
                return spec["state"]
        return None

    def observe(self, category: str, now: float) -> dict | None:
        """Advance matching quirks. Returns a newly activated quirk, if any."""
        activated = None
        saved = self.data.setdefault("quirks", {})
        for key, spec in QUIRKS.items():
            if category not in spec["categories"]:
                continue
            row = saved.get(key) if isinstance(saved.get(key), dict) else {}
            if row.get("disabled"):
                continue
            progress = min(spec["need"], int(row.get("progress") or 0) + 1)
            active = bool(row.get("active"))
            just = False
            if progress >= spec["need"] and not active:
                active = True
                just = True
            reason = (f"{progress} of {spec['need']} matching observations "
                      f"({category.replace('_', ' ')}).")
            saved[key] = {
                "progress": progress,
                "active": active,
                "disabled": False,
                "reason": reason,
                "updated": utc_iso(now),
            }
            self.dirty = True
            if just:
                activated = {"id": key, "label": spec["label"], "reason": reason}
        return activated

    def set_disabled(self, quirk_id: str, disabled: bool) -> bool:
        if quirk_id not in QUIRKS:
            return False
        saved = self.data.setdefault("quirks", {})
        row = saved.get(quirk_id) if isinstance(saved.get(quirk_id), dict) else {}
        row["disabled"] = bool(disabled)
        row["active"] = bool(row.get("active")) and not row["disabled"]
        row.setdefault("progress", 0)
        row.setdefault("reason", "Disabled by you." if disabled else row.get("reason", ""))
        if disabled:
            row["reason"] = "Turned off by you. Progress is kept."
        saved[quirk_id] = row
        self.dirty = True
        self.flush()
        return True

    def reset(self) -> None:
        self.data = {"schema": 1, "quirks": {}}
        self.dirty = True
        self.flush()

    def flush(self) -> None:
        if self.path and self.dirty:
            atomic_json(self.path, self.data)
            self.dirty = False


class Journal:
    MAX_ENTRIES = 400

    def __init__(self, path: str | None):
        self.path = path
        loaded = _load(path) if path else {}
        entries = loaded.get("entries") if isinstance(loaded, dict) else None
        self.entries = [row for row in entries or [] if isinstance(row, dict) and row.get("id")]
        self.dirty = False

    def add(self, entry: dict, *, now: float, retention_days: int) -> dict:
        row = {
            "id": uuid.uuid4().hex[:12],
            "created": utc_iso(now),
            "category": str(entry.get("category") or "")[:40],
            "observation": str(entry.get("observation") or "")[:800],
            "what_changed": str(entry.get("what_changed") or "")[:800],
            "confidence": str(entry.get("confidence") or "")[:16],
            "commentary": str(entry.get("commentary") or "")[:800],
            "action": str(entry.get("action") or "")[:24],
            "source": str(entry.get("source") or "")[:40],
            "kind": str(entry.get("kind") or "")[:24],
            "evidence": entry.get("evidence") if isinstance(entry.get("evidence"), dict) else {},
        }
        self.entries.append(row)
        self._trim(now, retention_days)
        self.dirty = True
        self.flush()
        return row

    def _trim(self, now: float, retention_days: int) -> None:
        parsed = []
        as_of = now
        for row in self.entries:
            created = row.get("created")
            try:
                stamp = datetime.fromisoformat(created).timestamp()
            except (TypeError, ValueError):
                stamp = now
            parsed.append(stamp)
            as_of = max(as_of, stamp)
        cutoff = as_of - max(1, int(retention_days)) * 86400
        self.entries = [row for row, stamp in zip(self.entries, parsed) if stamp >= cutoff]
        self.entries = self.entries[-self.MAX_ENTRIES:]

    def list(self, *, category: str = "", query: str = "", limit: int = 80) -> list[dict]:
        rows = list(self.entries)
        if category:
            rows = [row for row in rows if row.get("category") == category]
        if query:
            needle = query.lower()
            rows = [row for row in rows if needle in json.dumps(row, ensure_ascii=False).lower()]
        return list(reversed(rows[-max(1, min(400, limit)):]))

    def delete(self, entry_id: str) -> bool:
        before = len(self.entries)
        self.entries = [row for row in self.entries if row.get("id") != entry_id]
        if len(self.entries) == before:
            return False
        self.dirty = True
        self.flush()
        return True

    def clear(self) -> None:
        self.entries = []
        self.dirty = True
        self.flush()

    def export_markdown(self) -> str:
        lines = ["# Dïffy journal", "", "Observed facts are separate from commentary.", ""]
        for row in self.entries:
            lines.append(f"## {row.get('created', '')} · {row.get('category', '')}")
            lines.append(f"- Observation: {row.get('observation', '')}")
            lines.append(f"- What changed: {row.get('what_changed', '')}")
            lines.append(f"- Confidence: {row.get('confidence', '')}")
            lines.append(f"- Kind: {row.get('kind', '')}")
            lines.append(f"- Commentary: {row.get('commentary', '')}")
            lines.append(f"- Action: {row.get('action', '')}")
            lines.append(f"- Source: {row.get('source', '')}")
            lines.append("")
        return "\n".join(lines)

    def export_json(self) -> str:
        return json.dumps({"schema": 1, "entries": self.entries}, indent=2, ensure_ascii=False)

    def flush(self) -> None:
        if self.path and self.dirty:
            atomic_json(self.path, {"schema": 1, "entries": self.entries[-self.MAX_ENTRIES:]})
            self.dirty = False
