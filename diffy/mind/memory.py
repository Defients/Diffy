"""Versioned local SQLite, owned by the controller thread. No file scanning."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone, timedelta
import json
import math
import re
import sqlite3
from pathlib import Path

from .contracts import MemoryRecord


def utcnow():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_memory(text):
    """Conservative consent gate, never an extractor of speculative facts."""
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1000:
        raise ValueError("Memories must contain 1–1000 characters.")
    if re.search(r"password|passwd|secret|token|api.?key|bearer |private.?key|"
                 r"credit.?card|social.?security|\bssn\b|diagnos|medical|sexual|"
                 r"\b(?:\d[ -]?){13,19}\b|\b\d{3}-\d{2}-\d{4}\b|"
                 r"[A-Za-z0-9_+/=-]{32,}", text, re.I):
        raise ValueError("Please keep credentials, payment details and sensitive personal details out of long-term memory.")
    return text.strip()


class DiffyMemoryStore:
    VERSION = 2
    CATEGORIES = ("user_fact", "shared_experience", "character_development", "summary")

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.warning = ""
        self.persistent = False
        self.db = None
        try:
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(str(self.path) if self.path else ":memory:", timeout=0.15)
            self.db.row_factory = sqlite3.Row
            if self.db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("integrity check failed")
            self._migrate()
            with self.db:
                self.db.execute("UPDATE messages SET status='interrupted' WHERE status='pending'")
            self.persistent = bool(path)
        except (sqlite3.Error, OSError):
            if self.db:
                self.db.close()
            # Preserve the original file for recovery, never replace it silently.
            self.warning = "Saved Mind data could not be opened. Using session-only storage; the original file is untouched."
            self.db = sqlite3.connect(":memory:")
            self.db.row_factory = sqlite3.Row
            self._migrate()

    def _migrate(self):
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version > self.VERSION:
            raise sqlite3.DatabaseError("newer database")
        if version == 0:
            self.db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE messages(id INTEGER PRIMARY KEY, role TEXT NOT NULL,
                    content TEXT NOT NULL, model TEXT NOT NULL, status TEXT NOT NULL,
                    created TEXT NOT NULL);
                CREATE TABLE memories(id INTEGER PRIMARY KEY, category TEXT NOT NULL,
                    content TEXT NOT NULL, normalized TEXT UNIQUE NOT NULL,
                    source TEXT NOT NULL, evidence TEXT NOT NULL, created TEXT NOT NULL);
                CREATE TABLE state(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE trait_changes(id INTEGER PRIMARY KEY, trait TEXT NOT NULL,
                    delta REAL NOT NULL, reason TEXT NOT NULL, evidence TEXT NOT NULL,
                    created TEXT NOT NULL);
                CREATE INDEX messages_created ON messages(created);
                PRAGMA user_version=1;
                COMMIT;
            """)
        if version < 2:
            self.db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS learning_records(
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS learning_state(
                    key TEXT PRIMARY KEY, payload TEXT NOT NULL);
                PRAGMA user_version=2;
                COMMIT;
            """)
        self.db.execute("PRAGMA secure_delete=ON")

    def load_learning(self):
        records = []
        for row in self.db.execute("SELECT payload FROM learning_records LIMIT 1000"):
            try:
                value = json.loads(row[0])
                if isinstance(value, dict):
                    records.append(value)
            except (ValueError, TypeError):
                self.warning = "Some saved learning records could not be read."
        return records

    def save_learning(self, records):
        """Worker-only bounded snapshot transaction; never persists session scopes."""
        with self.db:
            self.db.execute("DELETE FROM learning_records")
            self.db.executemany("INSERT INTO learning_records VALUES(?,?)", [
                (r["id"], json.dumps(r, ensure_ascii=False, allow_nan=False))
                for r in records if r.get("scope") in ("teaching", "interaction")])

    def add_message(self, role, content, model="", status="complete"):
        if role not in ("user", "assistant") or not isinstance(content, str) or len(content) > 24000:
            raise ValueError("Invalid message")
        with self.db:
            cur = self.db.execute("INSERT INTO messages(role,content,model,status,created) VALUES(?,?,?,?,?)",
                                  (role, content, model, status, utcnow()))
        return cur.lastrowid

    def history(self, limit=40, complete_only=False):
        where = "WHERE status='complete'" if complete_only else ""
        rows = self.db.execute(f"SELECT * FROM messages {where} ORDER BY id DESC LIMIT ?",
                               (max(1, min(10000, limit)),)).fetchall()
        result = []
        for row in reversed(rows):
            valid = (row["role"] in ("user", "assistant")
                     and row["status"] in ("complete", "pending", "interrupted", "cancelled")
                     and all(isinstance(row[k], str) for k in ("content", "model", "created"))
                     and len(row["content"]) <= 24000)
            if valid:
                try:
                    row["content"].encode("utf-8")
                except UnicodeError:
                    valid = False
            if valid:
                result.append(dict(row))
            else:
                self.warning = "Some malformed saved records were skipped. Export/review the data folder if needed."
        return result

    def separate_context(self):
        """Keep the visible transcript, stop quoting it after a correction."""
        with self.db:
            latest = self.db.execute("SELECT MAX(id) FROM messages").fetchone()[0] or 0
            self.db.execute("INSERT OR REPLACE INTO state(key, value) VALUES('context_after', ?)",
                            (str(latest),))
            self.db.execute("DELETE FROM state WHERE key='summary'")

    def context_history(self, limit):
        cutoff = self.get_state("context_after", 0)
        return [row for row in self.history(limit, complete_only=True)
                if isinstance(cutoff, int) and row["id"] > cutoff]

    def finish_turn(self, user_id, content, model):
        with self.db:
            self.db.execute("UPDATE messages SET status='complete' WHERE id=? AND role='user'", (user_id,))
            self.db.execute("INSERT INTO messages(role,content,model,status,created) VALUES('assistant',?,?,'complete',?)",
                            (content, model, utcnow()))

    def interrupt_turn(self, user_id, status="interrupted"):
        with self.db:
            self.db.execute("UPDATE messages SET status=? WHERE id=? AND status='pending'", (status, user_id))

    def prune(self, days):
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max(1, int(days)))).isoformat()
        with self.db:
            deleted = self.db.execute("DELETE FROM messages WHERE created < ?", (cutoff,)).rowcount
            # Hard count cap also bounds context/export and disk growth.
            self.db.execute("DELETE FROM messages WHERE id NOT IN (SELECT id FROM messages ORDER BY id DESC LIMIT 10000)")
            if deleted:
                self.db.execute("DELETE FROM state WHERE key='summary'")
                self.db.execute("DELETE FROM state WHERE key='context_after' AND NOT EXISTS (SELECT 1 FROM messages)")

    def clear_history(self):
        with self.db:
            self.db.execute("DELETE FROM messages")
            self.db.execute("DELETE FROM state WHERE key IN ('summary','context_after')")

    def remember(self, content, category="user_fact", evidence="", source="user-approved"):
        content = safe_memory(content)
        if category not in self.CATEGORIES or source != "user-approved":
            raise ValueError("Long-term memories require user approval.")
        normalized = " ".join(content.casefold().split())
        existing = self.db.execute("SELECT id FROM memories WHERE normalized=?", (normalized,)).fetchone()
        if existing:
            return existing[0]
        if self.db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] >= 1000:
            raise ValueError("The 1000-memory limit is reached. Review or export old memories first.")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO memories(category,content,normalized,source,evidence,created) VALUES(?,?,?,?,?,?)",
                            (category, content, normalized, source, evidence[:1000], utcnow()))
        return self.db.execute("SELECT id FROM memories WHERE normalized=?", (normalized,)).fetchone()[0]

    def memories(self, query="", limit=200):
        rows = self.db.execute("SELECT * FROM memories ORDER BY id DESC LIMIT 1000").fetchall()
        terms = set(re.findall(r"\w+", query.casefold())) - {"i", "that", "like", "the", "a", "my", "forget", "remember"}
        result = []
        for row in rows:
            content = row["content"]
            if (row["category"] not in self.CATEGORIES or not isinstance(content, str)
                    or len(content) > 1000 or row["source"] != "user-approved"
                    or not all(isinstance(row[k], str) for k in ("evidence", "created"))):
                continue
            score = sum(t in content.casefold() for t in terms)
            if query and (not terms or not score):
                continue
            result.append((score, MemoryRecord(row["id"], row["category"], content,
                                             row["source"], row["evidence"], row["created"])))
        result.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in result[:limit]]

    def delete_memory(self, ident):
        with self.db:
            return bool(self.db.execute("DELETE FROM memories WHERE id=?", (int(ident),)).rowcount)

    def edit_memory(self, ident, content):
        content = safe_memory(content)
        with self.db:
            return bool(self.db.execute("UPDATE memories SET content=?,normalized=?,source='user-approved',evidence='Edited in memory panel',created=? WHERE id=?",
                                       (content, " ".join(content.casefold().split()), utcnow(), int(ident))).rowcount)

    def forget(self, ident):
        """Forget also removes supporting transcript/summary, avoiding recall there.

        All chat is cleared because a later paraphrase may not contain the original
        words. The UI discloses this before deletion. No false deletion promises.
        """
        with self.db:
            removed = self.db.execute("DELETE FROM memories WHERE id=?", (int(ident),)).rowcount
            if removed:
                self.db.execute("DELETE FROM messages")
                self.db.execute("DELETE FROM state WHERE key IN ('summary','context_after')")
                self.db.execute("DELETE FROM trait_changes")
        return bool(removed)

    def reset_memories(self):
        with self.db:
            self.db.execute("DELETE FROM memories")
            self.db.execute("DELETE FROM messages")
            self.db.execute("DELETE FROM state WHERE key IN ('summary','context_after')")
            self.db.execute("DELETE FROM trait_changes")

    def get_state(self, key, default=None):
        row = self.db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        try:
            return json.loads(row[0]) if row else default
        except (ValueError, TypeError):
            return default

    def set_state(self, key, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO state VALUES(?,?)", (key, json.dumps(value, ensure_ascii=False)))

    def changes(self, limit=30):
        result = []
        for row in self.db.execute("SELECT * FROM trait_changes ORDER BY id DESC LIMIT ?", (limit,)):
            if (not isinstance(row["delta"], (int, float)) or not math.isfinite(row["delta"])
                    or not all(isinstance(row[k], str) for k in ("trait", "reason", "evidence", "created"))):
                continue
            result.append(dict(row))
        return result

    def export(self, path):
        data = {"schema_version": self.VERSION, "exported": utcnow(),
                "history": self.history(10000), "memories": [asdict(m) for m in self.memories(limit=1000)],
                "personality": self.get_state("personality", {}), "character_note": self.get_state("character_note", {}),
                "trait_changes": self.changes(1000000)}
        Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def close(self):
        self.db.close()
