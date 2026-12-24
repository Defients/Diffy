"""Riot Data Dragon — official static game facts for commentary.

Data Dragon is Riot's public CDN for game data — the files every
third-party tool is meant to use: versioned, unauthenticated, and free
of the terms friction the stats sites put on their private APIs. This
is the sanctioned analytics source: what a champion is, how the client
itself says to play against it, and what an item does once it lands.

The book is lazy and fail-soft: the disk cache serves first, the CDN is
only asked when the cache is missing or a week stale, every fetch runs
on the League feed's daemon thread, and a dead network simply means
older facts — or none at all, which leaves commentary unchanged.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.request
from dataclasses import dataclass

log = logging.getLogger("diffy.games.datadragon")

BASE = "https://ddragon.leagueoflegends.com"
CACHE_FILE = "league_intel.json"
CACHE_TTL_S = 7 * 86400           # champ facts barely shift mid-patch;
                                  # a week-stale book still beats none
_RETRY_BACKOFF_S = 900.0          # dead CDN or offline: don't hammer


def _norm(text) -> str:
    """Champion/item names to lookup keys — 'FiddleSticks', 'Fiddlesticks'
    and 'fiddle sticks' are the same fact."""
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def _get_json(url, timeout: float = 3.0):
    """One GET -> parsed JSON, or None. Plain urllib; ddragon is a CDN."""
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Diffy-Companion/1.0"})
        with urllib.request.urlopen(
                req, timeout=max(0.5, min(8.0, float(timeout)))) as resp:
            if getattr(resp, "status", 200) != 200:
                resp.read()
                return None
            return json.loads(resp.read(12_000_000).decode(
                "utf-8", "replace"))
    except Exception:
        return None


def _clean(text) -> str:
    return " ".join(str(text or "").split())[:160]


@dataclass(frozen=True)
class ChampFact:
    id: str
    name: str
    title: str
    tags: tuple               # role tags, e.g. ("Mage", "Assassin")
    partype: str              # resource bar: Mana, Energy, ...
    tips_ally: tuple          # play-as tips, client-authored
    tips_enemy: tuple         # play-against tips — the scout's value
    key: int = 0              # numeric champion id (LCU speaks in these)

    def tagline(self) -> str:
        tags = "/".join(self.tags[:2]).lower()
        tail = ", ".join(t for t in (self.title, tags) if t)
        return f"{self.name} — {tail}." if tail else f"{self.name}."


class DataDragon:
    """Lazy fact book: disk cache first, CDN refresh when stale."""

    def __init__(self, directory=None, fetch_json=None):
        self._fetch = fetch_json or _get_json
        self._path = (os.path.join(directory, CACHE_FILE)
                      if directory else None)
        self._champs = {}
        self._by_key = {}
        self._items = {}
        self.version = ""
        self._tried_at = 0.0

    # ------------------------------------------------------- loading
    def ensure(self) -> bool:
        """True when facts are loaded; fetch at most once per backoff."""
        if self._champs:
            return True
        now = time.time()
        if self._tried_at and now - self._tried_at < _RETRY_BACKOFF_S:
            return False
        self._tried_at = now
        cached = self._load_cache()
        if cached and now - cached < CACHE_TTL_S:
            return True
        try:
            if self._refresh():
                return True
        except Exception:
            log.exception("data dragon refresh failed")
        return bool(self._champs)       # a stale book still serves

    def _load_cache(self) -> float:
        """Epoch the cache was written; 0 when absent or unusable."""
        if not self._path:
            return 0.0
        try:
            with open(self._path, "r", encoding="utf-8") as fh:
                blob = json.load(fh)
        except (OSError, ValueError):
            return 0.0
        champs = blob.get("champs")
        if not isinstance(champs, dict) or not champs:
            return 0.0
        self._champs = {k: _fact_from(v) for k, v in champs.items()
                        if isinstance(v, dict)}
        self._reindex()
        items = blob.get("items")
        self._items = ({str(k): str(v) for k, v in items.items()}
                       if isinstance(items, dict) else {})
        self.version = str(blob.get("version") or "")
        try:
            return float(blob.get("fetched") or 0.0)
        except (TypeError, ValueError):
            return 0.0

    def _refresh(self) -> bool:
        versions = self._fetch(f"{BASE}/api/versions.json")
        if not isinstance(versions, list) or not versions:
            return False
        version = str(versions[0])
        champs = self._fetch(
            f"{BASE}/cdn/{version}/data/en_US/championFull.json")
        data = champs.get("data") if isinstance(champs, dict) else None
        if not isinstance(data, dict) or not data:
            return False
        self._champs = {}
        for raw in data.values():
            fact = _champ_fact(raw)
            if fact is not None:
                self._champs[_norm(fact.id)] = fact
                # Display names diverge for a few ids (MonkeyKing ↔
                # Wukong) — index the spoken name too.
                self._champs.setdefault(_norm(fact.name), fact)
        self._reindex()
        if not self._champs:
            return False
        self._items = {}
        items = self._fetch(
            f"{BASE}/cdn/{version}/data/en_US/item.json")
        if isinstance(items, dict):
            for raw in (items.get("data") or {}).values():
                if not isinstance(raw, dict):
                    continue
                name = str(raw.get("name") or "")
                blurb = _clean(raw.get("plaintext"))
                if name and blurb:
                    self._items[_norm(name)] = blurb
        self.version = version
        self._store()
        return True

    def _store(self):
        if not self._path:
            return
        blob = {
            "version": self.version,
            "fetched": time.time(),
            "champs": {k: _fact_blob(v) for k, v in self._champs.items()},
            "items": self._items,
        }
        try:
            tmp = self._path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(blob, fh, separators=(",", ":"))
            os.replace(tmp, self._path)
        except OSError:
            pass

    def _reindex(self):
        self._by_key = {f.key: f for f in self._champs.values() if f.key}

    # ------------------------------------------------------- queries
    def fact(self, name) -> ChampFact | None:
        if not name:
            return None
        return self._champs.get(_norm(name))

    def fact_key(self, cid) -> ChampFact | None:
        """Lookup by numeric champion id — the id the LCU speaks in."""
        try:
            return self._by_key.get(int(cid))
        except (TypeError, ValueError):
            return None

    def tip(self, name, *, enemy=True) -> str:
        fact = self.fact(name)
        if fact is None:
            return ""
        tips = fact.tips_enemy if enemy else fact.tips_ally
        return tips[0] if tips else ""

    def item_blurb(self, name) -> str:
        return self._items.get(_norm(name), "")


def _champ_fact(raw) -> ChampFact | None:
    if not isinstance(raw, dict):
        return None
    cid = str(raw.get("id") or "").strip()
    if not cid:
        return None
    try:
        key = int(raw.get("key") or 0)
    except (TypeError, ValueError):
        key = 0
    return ChampFact(
        id=cid,
        name=str(raw.get("name") or cid),
        title=str(raw.get("title") or "").strip(),
        tags=tuple(str(t) for t in (raw.get("tags") or ())[:3]),
        partype=str(raw.get("partype") or ""),
        tips_ally=tuple(_clean(t) for t in (raw.get("allytips") or ())[:3]
                        if str(t or "").strip()),
        tips_enemy=tuple(_clean(t) for t in (raw.get("enemytips") or ())[:3]
                         if str(t or "").strip()),
        key=key,
    )


def _fact_blob(f: ChampFact) -> dict:
    return {"id": f.id, "name": f.name, "title": f.title,
            "tags": list(f.tags), "partype": f.partype,
            "ally": list(f.tips_ally), "enemy": list(f.tips_enemy),
            "key": f.key}


def _fact_from(v) -> ChampFact:
    try:
        key = int(v.get("key") or 0)
    except (TypeError, ValueError):
        key = 0
    return ChampFact(
        id=str(v.get("id") or ""), name=str(v.get("name") or ""),
        title=str(v.get("title") or ""),
        tags=tuple(str(t) for t in (v.get("tags") or ())),
        partype=str(v.get("partype") or ""),
        tips_ally=tuple(str(t) for t in (v.get("ally") or ())),
        tips_enemy=tuple(str(t) for t in (v.get("enemy") or ())),
        key=key,
    )
