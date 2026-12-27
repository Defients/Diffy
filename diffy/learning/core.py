"""Deterministic observation → evidence → revision → retrieval → policy.

Owned by the learning worker. Wall-clock time is injected for repeatable tests.
No inference service, desktop reader, or model-generated claim enters this core.
"""
from __future__ import annotations

from collections import deque
import copy
import json
import re
import uuid

from ..mind.memory import safe_memory
from .model import CATEGORIES, GESTURES, INTERACTIONS, LearningObservation


class LearningCore:
    def __init__(self, store, settings, clock):
        self.store, self.settings, self.clock = store, settings, clock
        self.records = {}
        self.events = deque(maxlen=16)
        self.seen = deque(maxlen=2048)
        self.questions = {}  # session pacing is never a claim of evidence
        self.last_question = -1e12
        self.question_count = 0
        for row in store.load_learning():
            try:
                self._validate_record(row)
                self.records[row["id"]] = row
                if isinstance(row.get("curiosity"), dict):
                    self.questions[row["id"]] = dict(row["curiosity"])
            except (ValueError, KeyError, TypeError):
                continue
        self.consolidate()

    @staticmethod
    def _validate_record(row):
        if (not isinstance(row.get("id"), str) or len(row["id"]) > 40
                or row.get("category") not in CATEGORIES
                or row.get("scope") not in ("teaching", "interaction")
                or row.get("status") not in ("observed", "suspected", "confirmed", "corrected", "rejected", "imagined")
                or not isinstance(row.get("content"), str) or len(row["content"]) > 1000
                or not isinstance(row.get("evidence"), list) or len(row["evidence"]) > 24
                or not isinstance(row.get("contradictions"), list)
                or not isinstance(row.get("history"), list) or not isinstance(row.get("related"), list)):
            raise ValueError("Malformed learning record")
        import math
        for k in ("created", "updated", "event_at", "confidence", "salience"):
            if not isinstance(row.get(k), (int, float)) or not math.isfinite(row[k]):
                raise ValueError("Malformed learning number")
        for k in ("subject", "source", "summary", "origin"):
            if not isinstance(row.get(k), str) or len(row[k]) > 1000:
                raise ValueError("Malformed learning field")
        if row.get("behavior", "") not in GESTURES | {""}:
            raise ValueError("Unknown saved behavior")
        row.setdefault("behavior", "")
        row.setdefault("effect", "No behavior change.")
        for e in row["evidence"]:
            if (not isinstance(e, dict) or not isinstance(e.get("at"), (int, float))
                    or not math.isfinite(e["at"]) or any(not isinstance(e.get(k), str)
                    for k in ("id", "source", "scope", "summary", "origin"))):
                raise ValueError("Malformed saved evidence")
        if (any(not isinstance(k, str) for k in row["related"])
                or any(not isinstance(e, dict) or not isinstance(e.get("summary"), str) for e in row["contradictions"])
                or any(not isinstance(h, dict) or not isinstance(h.get("action"), str)
                       or not isinstance(h.get("detail"), str) for h in row["history"])):
            raise ValueError("Malformed saved relationships or history")

    def allowed(self, scope, subject=""):
        s = self.settings()
        if subject in s["suppressed"] or scope in s["suppressed"]:
            return False
        if scope == "teaching":
            return True  # a deliberate Teach action, never conversation extraction
        return s["enabled"] and not s["paused"] and s["sources"].get(scope, False)

    def _new(self, category, content, subject, scope, source, origin, *, status="observed"):
        now = self.clock()
        row = dict(id=uuid.uuid4().hex, category=category, content=content,
            summary=content[:180], subject=subject, scope=scope, source=source,
            origin=origin, status=status, confidence=0.25, created=now, updated=now,
            event_at=now, salience=0.5, evidence=[], contradictions=[], related=[],
            history=[], behavior="", effect="No behavior change.")
        self.records[row["id"]] = row
        return row

    def _emit(self, kind, row):
        self.events.append(dict(kind=kind, id=row["id"], scope=row["scope"],
                                subject=row["subject"], at=self.clock()))

    def observe(self, obs: LearningObservation):
        obs.validate()
        if not self.allowed(obs.scope, obs.subject) or obs.origin in ("creature", "imagination"):
            return None
        if obs.scope == "teaching":
            raise ValueError("Teaching requires a deliberate teach command")
        if obs.scope == "interaction" and obs.subject not in INTERACTIONS:
            raise ValueError("Unknown creature interaction")
        if obs.id in self.seen or any(e.get("id") == obs.id for r in self.records.values() for e in r["evidence"]):
            return None
        self.seen.append(obs.id)
        rows = [r for r in self.records.values() if r["subject"] == obs.subject
                and r["scope"] == obs.scope and r["category"] in ("episodic", "hypothesis")]
        row = max(rows, key=lambda r: r["updated"]) if rows else None
        if row and row["status"] in ("rejected", "corrected"):
            return row["id"]  # feedback wins; do not resurrect a discarded interpretation
        if row and any(abs(e["at"] - obs.timestamp) < 30 for e in row["evidence"]):
            return row["id"]  # debounce correlated samples, not independent corroboration
        if not row:
            interpretation = obs.interpretation or (
                f"The interaction {obs.subject.replace('gesture_', '').replace('_', ' ')} may be recurring."
                if obs.scope == "interaction" else "This permitted difference may recur.")
            row = self._new("episodic", obs.summary, obs.subject, obs.scope,
                            obs.source, obs.origin)
            row["hypothesis"] = interpretation
        row["evidence"] = (row["evidence"] + [dict(id=obs.id, at=obs.timestamp,
            source=obs.source, scope=obs.scope, summary=obs.summary, origin=obs.origin)])[-24:]
        n = len(row["evidence"])
        if n >= 3:
            row["category"] = "hypothesis"
            row["content"] = row.get("hypothesis", obs.interpretation or row["content"])
            row["summary"] = row["content"][:180]
        row["event_at"] = obs.timestamp
        row["updated"] = self.clock()
        if row["status"] != "confirmed":
            row["status"] = "suspected" if n >= 3 else "observed"
            row["confidence"] = min(0.7, 0.2 + n * 0.1)
        if n == 1 or n == 3:
            self._emit("discovery_created", row)
        self.consolidate()
        return row["id"]

    def teach(self, content, subject="lesson", behavior=""):
        content = safe_memory(content)
        subject = str(subject).strip()[:100] or "lesson"
        if not self.allowed("teaching", subject):
            raise ValueError("Learning about this subject is suppressed")
        if behavior and behavior not in GESTURES:
            raise ValueError("Choose a supported gesture")
        for r in self.records.values():
            if r["scope"] == "teaching" and r["content"].casefold() == content.casefold() and r["status"] == "confirmed":
                return r["id"]
        row = self._new("behavioral" if behavior else "semantic", content, subject,
                        "teaching", "explicit teaching", "user", status="confirmed")
        row["confidence"] = 1.0
        row["behavior"] = behavior
        row["effect"] = f"Feedback may adjust {behavior}; explicit overrides take priority." if behavior else "Available for relevant local recall."
        row["evidence"] = [dict(id=uuid.uuid4().hex, at=self.clock(), source="explicit teaching",
            scope="teaching", summary=content, origin="user")]
        row["history"].append(dict(at=self.clock(), action="taught", detail="User statement, not independently verified."))
        self._emit("hypothesis_confirmed", row)
        self.consolidate()
        return row["id"]

    def feedback(self, ident, action, content=""):
        row = self.records.get(ident)
        if not row:
            raise ValueError("Memory no longer exists")
        if row["category"] == "dream":
            raise ValueError("Dream fragments cannot become factual evidence")
        if action not in ("confirm", "correct", "reject", "positive", "negative"):
            raise ValueError("Unknown feedback")
        if action in ("positive", "negative") and row["behavior"] not in GESTURES:
            raise ValueError("Select a gesture preference for behavior feedback")
        if action == "correct":
            content = safe_memory(content)
        if action in ("correct", "reject"):
            # Older dreams include a copy of the old summary. Retire the derivative
            # before publishing the correction, even if its sources still exist.
            for dream in list(self.records.values()):
                if dream["category"] == "dream" and ident in dream["related"]:
                    self.forget(dream["id"])
            self.questions.pop(ident, None)
        now = self.clock()
        if action == "confirm":
            row["status"], row["confidence"] = "confirmed", 1.0
        elif action == "reject":
            row["status"], row["confidence"] = "rejected", 0.0
            row["contradictions"] = (row["contradictions"] + [dict(at=now, source="user feedback", summary="Interpretation rejected")])[-24:]
        elif action == "correct":
            row["contradictions"] = (row["contradictions"] + [dict(at=now, source="user correction", summary=row["content"])])[-24:]
            row["content"] = content
            row["summary"] = content[:180]
            row["status"], row["confidence"] = "corrected", 1.0
            # A correction needs fresh confirmation before it can drive a gesture.
        elif action in ("positive", "negative"):
            # Last eight deliberate responses; bounded gradual adjustment.
            row["status"] = "confirmed"
        row["history"] = (row["history"] + [dict(at=now, action=action,
            detail=content[:800] if action == "correct" else "Explicit user feedback")])[-24:]
        row["updated"] = now
        self._emit("belief_corrected" if action in ("correct", "reject", "negative") else "hypothesis_confirmed", row)
        return row["id"]

    def relate(self, first, second):
        if first == second or first not in self.records or second not in self.records:
            raise ValueError("Select two different existing memories")
        if any(self.records[k]["category"] == "dream" for k in (first, second)):
            raise ValueError("A dream keeps its two original sources.")
        for a, b in ((first, second), (second, first)):
            row = self.records[a]
            row["related"] = sorted(set(row["related"] + [b]))[:24]
            row["updated"] = self.clock()

    def forget(self, ident):
        if ident not in self.records:
            return False
        removed = {ident}
        # Imagined derivatives carry source motifs, so purge them too.
        removed.update(r["id"] for r in self.records.values()
                       if r["category"] == "dream" and ident in r["related"])
        for key in removed:
            self.records.pop(key, None)
            self.questions.pop(key, None)
        for row in self.records.values():
            row["related"] = [k for k in row["related"] if k not in removed]
        self.events = deque((e for e in self.events if e["id"] not in removed), maxlen=16)
        return True

    def consolidate(self):
        now, s = self.clock(), self.settings()
        cutoff = now - s["retention_days"] * 86400
        expired = [r["id"] for r in self.records.values() if r["updated"] < cutoff
                   or r["subject"] in s["suppressed"] or r["scope"] in s["suppressed"]]
        for ident in expired:
            self.forget(ident)
        ordered = sorted(self.records.values(), key=lambda r: (r["updated"], r["id"]))
        for row in ordered[:max(0, len(ordered) - s["max_records"])]:
            self.forget(row["id"])

    def retrieve(self, query="", scope=None, limit=4):
        terms = set(re.findall(r"\w+", query.casefold())) - {"the", "a", "i", "my", "is"}
        ranked = []
        for row in self.records.values():
            if (row["category"] == "dream" or row["status"] in ("rejected", "observed")
                    or (scope and row["scope"] != scope)
                    or not self.allowed(row["scope"], row["subject"])):
                continue
            text = (row["content"] + " " + row["subject"]).casefold()
            overlap = sum(t in text for t in terms)
            if terms and not overlap:
                continue
            recency = max(0, 1 - max(0, self.clock() - row["updated"]) / (30 * 86400))
            score = overlap * 3 + row["confidence"] + recency * 0.3 + row["salience"] * 0.2
            ranked.append((score, row["id"], row))
        ranked.sort(key=lambda r: (-r[0], r[1]))
        return copy.deepcopy([r[2] for r in ranked[:max(1, min(8, limit))]])

    def weights(self):
        result = {key: 1.0 for key in GESTURES}
        s = self.settings()
        if s["enabled"] and not s["paused"] and s["adaptation"]:
            for row in sorted(self.records.values(), key=lambda r: r["updated"]):
                if row["status"] != "confirmed" or row["behavior"] not in GESTURES or not self.allowed(row["scope"], row["subject"]):
                    continue
                feedback = [h["action"] for h in row["history"] if h["action"] in ("positive", "negative")][-8:]
                delta = sum(0.05 if a == "positive" else -0.1 for a in feedback)
                key = row["behavior"]
                result[key] = max(0.5, min(1.5, result[key] + delta))
        result.update(s["behavior_overrides"])
        return result

    def reset_behavior(self):
        for row in self.records.values():
            if row["behavior"]:
                row["history"] = [h for h in row["history"] if h["action"] not in ("positive", "negative")]
                row["updated"] = self.clock()
        self.events.clear()

    def undo_feedback(self, ident):
        row = self.records.get(ident)
        if not row:
            raise ValueError("Memory no longer exists")
        for i in range(len(row["history"]) - 1, -1, -1):
            if row["history"][i]["action"] in ("positive", "negative"):
                row["history"].pop(i)
                row["updated"] = self.clock()
                return

    def curiosity(self, blocked=False):
        s, now = self.settings(), self.clock()
        budget = {"off": 0, "minimal": 1, "balanced": 2, "curious": 4}[s["curiosity"]]
        cooldown = s["cooldown_minutes"] * 60 * (2 if s["curiosity"] == "minimal" else 1)
        if (blocked or not s["enabled"] or s["paused"] or self.question_count >= min(budget, s["session_questions"])
                or now - self.last_question < cooldown):
            return None
        for row in sorted(self.records.values(), key=lambda r: (-r["updated"], r["id"])):
            q = self.questions.get(row["id"], {})
            if (row["category"] != "hypothesis" or row["status"] != "suspected" or len(row["evidence"]) < 3
                    or q.get("dismissals", 0) >= 2 or q.get("answered") or now < q.get("until", 0)
                    or not self.allowed(row["scope"], row["subject"])):
                continue
            return dict(id=row["id"], text="I have a theory: " + row["summary"] + " Is that right?",
                        evidence_count=len(row["evidence"]))
        return None

    def question_response(self, ident, action):
        if ident not in self.records:
            raise ValueError("That question has expired")
        q = self.questions.setdefault(ident, {})
        if action == "shown":
            self.last_question = self.clock()
            self.question_count += 1
            q["until"] = self.clock() + 86400
        elif action in ("dismiss", "postpone"):
            q["until"] = self.clock() + (86400 if action == "dismiss" else 3600)
            if action == "dismiss":
                q["dismissals"] = q.get("dismissals", 0) + 1
        elif action in ("confirm", "reject"):
            self.feedback(ident, action)
            q["answered"] = True
        else:
            raise ValueError("Unknown curiosity response")
        self.records[ident]["curiosity"] = dict(q)

    def dream(self):
        if not self.settings()["enabled"] or not self.settings()["dreams"] or self.settings()["paused"]:
            return None
        if not self.allowed("teaching", "dream constellation"):
            return None
        sources = [r for r in self.retrieve(limit=8) if r["scope"] in ("teaching", "interaction")][:2]
        if len(sources) < 2:
            return None
        ids = sorted(r["id"] for r in sources)
        if any(r["category"] == "dream" and sorted(r["related"]) == ids for r in self.records.values()):
            return None
        # Resolve the words only from permitted, current sources in the journal.
        row = self._new("dream", "I imagined a constellation from two memories.", "dream constellation",
                        "teaching", "local motif weaving", "imagination", status="imagined")
        row["related"], row["confidence"] = ids, 0.0
        row["effect"] = "An imagined pattern can inspire a design in the Den."
        self._emit("dream_motif_ready", row)
        self.consolidate()
        return row["id"]

    def report(self, days=7):
        cutoff = self.clock() - max(1, min(365, days)) * 86400
        rows = [r for r in self.records.values() if r["updated"] >= cutoff]
        groups = {
            "Confirmed knowledge": [r["id"] for r in rows if r["status"] == "confirmed" and r["category"] != "behavioral"],
            "Developing hypotheses": [r["id"] for r in rows if r["status"] == "suspected"],
            "Reconsidered": [r["id"] for r in rows if r["status"] in ("corrected", "rejected")],
            "Gesture preferences": [r["id"] for r in rows if r["category"] == "behavioral" and r["status"] == "confirmed"],
            "Dream fragments (imagined)": [r["id"] for r in rows if r["category"] == "dream"],
        }
        return dict(days=days, groups=groups, total=len(rows),
                    text="No retained learning changes in this period." if not rows else
                    f"{len(rows)} retained memories changed in the last {days} days. Counts describe stored records, not unobserved activity.")

    def save(self):
        self.consolidate()
        self.store.save_learning(self.records.values())

    def snapshot(self):
        return copy.deepcopy(dict(records=list(self.records.values()), weights=self.weights(),
            question=self.curiosity(), report=self.report(), warning=self.store.warning))
