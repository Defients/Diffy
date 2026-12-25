"""Versioned schema migrations for the bounded local stores.

Every persisted store already loads defensively (malformed rows dropped,
corrupt files quarantined). What they never had was a way forward: a
`schema` field with no chain behind it. This module is the chain.

Contract:
  * a store declares `MIGRATIONS = {1: fn, 2: fn, ...}` where the fn at
    key N rewrites a version-N payload into version N+1 — pure, in-memory
  * `migrate_payload` walks the chain in order; a missing link or a
    raising step aborts the migration and the original payload is used,
    so a half-migrated file never exists
  * write-back happens once, atomically, and only after the original
    file has been copied to `<file>.v<N>.backup` — the backup of a
    given source version is never overwritten by a later migration
  * files newer than the running schema (a downgrade) pass through
    untouched: normalization drops what it doesn't know, and the file
    keeps its newer version stamp so a later upgrade can still migrate
    it properly

Pragmatics (VITATRIX amendment 5): the framework is adopted by new
stores from birth and by existing stores only when a real schema change
arrives — registration without need is churn.
"""

from __future__ import annotations

import os
import shutil

from .difference.store import _load, atomic_json


def schema_of(data, default=1):
    """Defensive schema-version read — a missing/malformed field means
    the store's baseline version, because pre-versioned files are by
    definition the first schema."""
    try:
        v = int((data or {}).get("schema", default))
    except (TypeError, ValueError):
        return default
    return v if v > 0 else default


def migrate_payload(data, current_schema, migrations):
    """Walk a payload up the migration chain. Pure — no I/O.

    Returns (payload, info). info["ok"] is False when the chain broke;
    the payload in that case is the ORIGINAL, unmigrated data — the
    caller's defensive normalize pass decides what survives, exactly as
    it does for hand-edited files today. A payload already at or beyond
    `current_schema` passes through unmodified with steps=0.
    """
    info = {"from": schema_of(data), "to": schema_of(data),
            "steps": 0, "ok": True, "error": None}
    if not isinstance(data, dict):
        info["ok"] = False
        info["error"] = "payload_not_a_dict"
        return data, info
    version = info["from"]
    if version >= current_schema:
        return data, info
    out = data
    while version < current_schema:
        step = (migrations or {}).get(version)
        if step is None:
            info["ok"] = False
            info["error"] = "missing_migration_%d" % version
            return data, info
        try:
            nxt = step(out)
        except Exception as exc:
            info["ok"] = False
            info["error"] = "migration_%d_raised: %s" % (version, exc)
            return data, info
        if not isinstance(nxt, dict):
            info["ok"] = False
            info["error"] = "migration_%d_returned_non_dict" % version
            return data, info
        version += 1
        nxt["schema"] = version
        out = nxt
    info["to"] = version
    info["steps"] = version - info["from"]
    return out, info


def backup_path(path, from_schema):
    return "%s.v%d.backup" % (path, from_schema)


def load_migrated(path, current_schema, migrations):
    """Load a store file, migrating in memory and persisting the result.

    Returns (data, info) with the same shape as `migrate_payload` plus
    info["written"] / info["backup"]. Never raises: a corrupt file is
    quarantined by `_load` exactly as un-migrated stores do today; a
    failed write-back leaves the original file in place so the migration
    is retried next launch instead of being lost.
    """
    data = _load(path)
    if not isinstance(data, dict) or not data:
        return (data if isinstance(data, dict) else {}), {
            "from": current_schema, "to": current_schema, "steps": 0,
            "ok": True, "error": None, "written": False, "backup": None}
    payload, info = migrate_payload(data, current_schema, migrations)
    info["written"] = False
    info["backup"] = None
    if not info["ok"] or info["steps"] == 0 or not path:
        return payload, info
    # Migration succeeded in memory — preserve the original, then write
    # atomically. The backup for this source version is written once and
    # never replaced: it is the only copy of the pre-migration world.
    try:
        bpath = backup_path(path, info["from"])
        if not os.path.exists(bpath):
            shutil.copy2(path, bpath)
        info["backup"] = bpath
    except OSError:
        # no backup, no write — better to retry next launch than to be
        # the reason someone's only copy of schema N disappears
        info["ok"] = False
        info["error"] = "backup_failed"
        return data, info
    try:
        atomic_json(path, payload)
        info["written"] = True
    except Exception:
        info["written"] = False
    return payload, info
