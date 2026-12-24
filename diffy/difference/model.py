"""Pure difference pipeline: normalize, compare, score, decide, phrase.

Nothing here reads the desktop. Missing history is not filled in.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re

from ..mind.contracts import AnimationIntent


OBSERVED = "observed"
HEURISTIC = "heuristic"

STATE_GESTURE = {
    "neutral": None,
    "curious": AnimationIntent.CURIOUS_HOVER,
    "amused": AnimationIntent.BOUNCE,
    "playful": AnimationIntent.WIGGLE,
    "thoughtful": AnimationIntent.THOUGHTFUL_IDLE,
    "focused": AnimationIntent.THOUGHTFUL_IDLE,
    "surprised": AnimationIntent.STARTLED_REACT,
    "triumphant": AnimationIntent.HAPPY_HOP,
    "sleepy": AnimationIntent.SLEEPY_DRIFT,
    "quiet": None,
}

FAMILY = {
    "rapid_switching": "switching",
    "alternation": "switching",
    "long_dwell": "dwell",
    "return_visit": "return",
    "familiar_absent": "absence",
    "idle_after_burst": "idle",
    "extended_idle": "idle",
}


def sanitize_app_id(value):
    """Executable basename only. Paths and free text are rejected."""
    if not isinstance(value, str):
        return None
    name = value.replace("\\", "/").split("/")[-1].strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9 ._\-]{0,70}", name):
        return None
    if ".." in name:
        return None
    return name


def app_label(app_id: str) -> str:
    if not app_id:
        return "an application"
    text = app_id[:-4] if app_id.lower().endswith(".exe") else app_id
    text = text.replace("_", " ").replace(".", " ").strip()
    return text[:40] or "an application"


@dataclass(frozen=True)
class Observation:
    event_type: str
    timestamp: float
    source: str
    application_id: str | None
    previous_application_id: str | None
    confidence: float
    permission_scope: str
    detail: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "source": self.source,
            "application_id": self.application_id,
            "previous_application_id": self.previous_application_id,
            "confidence": self.confidence,
            "permission_scope": self.permission_scope,
            "detail": dict(self.detail),
        }


@dataclass(frozen=True)
class Candidate:
    category: str
    fact: str
    comparison: str
    confidence: float
    novelty: float
    recency: float
    helpfulness: float
    interruption_cost: float
    evidence: dict
    apps: tuple
    state: str
    kind: str
    source: str


@dataclass(frozen=True)
class Decision:
    action: str
    score: float
    state: str
    text: str
    category: str
    signature: str
    gesture: str | None
    priority: int
    journal: bool
    fact: str
    comparison: str
    confidence: float
    evidence: dict
    source: str
    kind: str


def signature_for(category: str, apps) -> str:
    clean = [a for a in apps if a]
    return category + "|" + "|".join(sorted(clean))


def in_quiet_hours(start: int, end: int, hour: int) -> bool:
    start = int(start) % 24
    end = int(end) % 24
    hour = int(hour) % 24
    if start < end:
        return start <= hour < end
    if start > end:
        return hour >= start or hour < end
    return True


def _count_switches(times, now, window) -> int:
    return sum(1 for t in times if now - window <= t <= now)


def detect_differences(session: dict, baseline: dict, now: float) -> list[Candidate]:
    """Return evidence-backed candidates. `baseline` may be empty."""
    apps = baseline.get("apps") if isinstance(baseline.get("apps"), dict) else {}
    samples = baseline.get("switch_samples") if isinstance(baseline.get("switch_samples"), list) else []
    samples = [s for s in samples if isinstance(s, (int, float))]
    found: list[Candidate] = []
    switches = [t for t in session.get("switches", []) if isinstance(t, (int, float))]
    current = session.get("current_app")
    current_since = float(session.get("current_since") or now)
    seen = set(session.get("seen") or [])

    recent = _count_switches(switches, now, 120)
    if recent >= 6:
        pair = _dominant_pair(session.get("switch_apps") or [])
        mean = sum(samples) / len(samples) if len(samples) >= 3 else None
        evidence = {
            "switches": recent,
            "window_s": 120,
            "application_ids": list(pair),
            "baseline_samples": len(samples) if mean is not None else 0,
        }
        if mean is not None and recent >= max(6, mean * 1.8):
            evidence["baseline_mean"] = round(mean, 2)
            found.append(Candidate(
                category="rapid_switching",
                fact=(f"{recent} foreground changes in 120 seconds. "
                      f"The recent average for a similar window is {mean:.1f}, from {len(samples)} recorded windows."),
                comparison="above_recent_baseline",
                confidence=0.86,
                novelty=0.8,
                recency=1.0,
                helpfulness=0.62,
                interruption_cost=0.45,
                evidence=evidence,
                apps=pair,
                state="curious",
                kind=HEURISTIC,
                source="app_activity",
            ))
        elif mean is None and recent >= 8:
            found.append(Candidate(
                category="rapid_switching",
                fact=(f"{recent} foreground changes in 120 seconds during this session. "
                      "No earlier windows are recorded, so this is only a session count."),
                comparison="",
                confidence=0.6,
                novelty=0.55,
                recency=1.0,
                helpfulness=0.4,
                interruption_cost=0.5,
                evidence=evidence,
                apps=pair,
                state="curious",
                kind=OBSERVED,
                source="app_activity",
            ))
        if len(pair) == 2 and recent >= 6:
            sequence = list(session.get("switch_apps") or [])[-8:]
            if sequence and sum(1 for item in sequence if item in pair) >= 6:
                found.append(Candidate(
                    category="alternation",
                    fact=(f"The last {len(sequence)} foreground changes stayed with "
                          f"{pair[0]} and {pair[1]}."),
                    comparison="",
                    confidence=0.9,
                    novelty=0.7,
                    recency=1.0,
                    helpfulness=0.58,
                    interruption_cost=0.4,
                    evidence={"application_ids": list(pair), "switches": recent, "window_s": 120},
                    apps=pair,
                    state="amused",
                    kind=OBSERVED,
                    source="app_activity",
                ))

    if current and (now - current_since) >= 20 * 60:
        dwell = now - current_since
        info = apps.get(current) if isinstance(apps.get(current), dict) else {}
        samples_n = int(info.get("dwell_samples") or 0)
        total = float(info.get("total_seconds") or 0)
        evidence = {
            "application_id": current,
            "dwell_seconds": int(dwell),
            "dwell_samples": samples_n,
        }
        if samples_n >= 3 and total > 0 and dwell > 2 * (total / samples_n):
            average = total / samples_n
            evidence["average_seconds"] = int(average)
            found.append(Candidate(
                category="long_dwell",
                fact=(f"{current} has been in front for {int(dwell // 60)} minutes. "
                      f"Its recent recorded stays average {int(average // 60)} minutes "
                      f"across {samples_n} stays."),
                comparison="longer_than_recent_average",
                confidence=0.8,
                novelty=0.66,
                recency=0.7,
                helpfulness=0.7,
                interruption_cost=0.55,
                evidence=evidence,
                apps=(current,),
                state="thoughtful",
                kind=HEURISTIC,
                source="app_activity",
            ))
        elif dwell >= 45 * 60:
            found.append(Candidate(
                category="long_dwell",
                fact=(f"{current} has been in front for {int(dwell // 60)} minutes this session. "
                      "No earlier stays are on record for it."),
                comparison="",
                confidence=0.75,
                novelty=0.4,
                recency=0.6,
                helpfulness=0.55,
                interruption_cost=0.6,
                evidence=evidence,
                apps=(current,),
                state="sleepy",
                kind=OBSERVED,
                source="app_activity",
            ))

    if session.get("just_foreground") and current:
        last = session.get("previous_last_seen")
        if isinstance(last, (int, float)) and last > 0 and (now - last) >= 86400:
            gap_days = int((now - last) // 86400)
            found.append(Candidate(
                category="return_visit",
                fact=(f"{current} is in front. The last recorded time it was in front was "
                      f"{gap_days} day{'s' if gap_days != 1 else ''} earlier."),
                comparison="returned_after_recorded_gap",
                confidence=0.9,
                novelty=0.75,
                recency=1.0,
                helpfulness=0.35,
                interruption_cost=0.25,
                evidence={"application_id": current, "absence_days": gap_days, "last_seen": last},
                apps=(current,),
                state="triumphant",
                kind=HEURISTIC,
                source="app_activity",
            ))

    active = float(session.get("active_seconds") or 0)
    if active >= 30 * 60 and apps:
        missing = []
        started = float(session.get("started") or now)
        for app_id, info in apps.items():
            if app_id in seen or not isinstance(info, dict):
                continue
            visits = int(info.get("visits") or 0)
            last = info.get("last_seen")
            if visits >= 3 and isinstance(last, (int, float)) and last < started:
                missing.append((visits, app_id, last))
        if missing:
            visits, app_id, last = max(missing)
            found.append(Candidate(
                category="familiar_absent",
                fact=(f"{app_id} has not been in front during this session. "
                      f"It was recorded in {visits} earlier sessions, last at timestamp {int(last)}."),
                comparison="absent_this_session",
                confidence=0.7,
                novelty=0.5,
                recency=0.4,
                helpfulness=0.3,
                interruption_cost=0.7,
                evidence={"application_id": app_id, "visits": visits, "last_seen": last},
                apps=(app_id,),
                state="thoughtful",
                kind=HEURISTIC,
                source="app_activity",
            ))

    if session.get("just_idle") and session.get("last_burst_at"):
        burst_at = float(session["last_burst_at"])
        burst_n = int(session.get("last_burst_count") or 0)
        if 0 <= now - burst_at <= 90 and burst_n >= 6:
            found.append(Candidate(
                category="idle_after_burst",
                fact=(f"Idle began within 90 seconds of {burst_n} foreground changes."),
                comparison="",
                confidence=0.8,
                novelty=0.6,
                recency=1.0,
                helpfulness=0.45,
                interruption_cost=0.2,
                evidence={"switches": burst_n, "seconds_after": int(now - burst_at)},
                apps=tuple(session.get("last_burst_apps") or ()),
                state="quiet",
                kind=OBSERVED,
                source="idle_state",
            ))

    idle_for = session.get("idle_for")
    if session.get("idle") and isinstance(idle_for, (int, float)) and idle_for >= 15 * 60:
        found.append(Candidate(
            category="extended_idle",
            fact=f"No input has been observed for {int(idle_for // 60)} minutes.",
            comparison="",
            confidence=0.95,
            novelty=0.25,
            recency=0.5,
            helpfulness=0.2,
            interruption_cost=0.15,
            evidence={"idle_seconds": int(idle_for)},
            apps=(),
            state="sleepy",
            kind=OBSERVED,
            source="idle_state",
        ))
    return found


def _dominant_pair(sequence) -> tuple:
    recent = [item for item in list(sequence)[-8:] if item]
    if not recent:
        return ()
    counts: dict[str, int] = {}
    for item in recent:
        counts[item] = counts.get(item, 0) + 1
    ordered = sorted(counts, key=lambda name: (-counts[name], name))
    if len(ordered) >= 2 and counts[ordered[0]] + counts[ordered[1]] >= 6:
        return (ordered[0], ordered[1])
    return (ordered[0],)


def score_candidate(candidate: Candidate, *, traits: dict, dismissals: dict,
                    remarks_in_window: int, repetition: float, commentary: str) -> float:
    dismissal = min(0.45, 0.08 * int(dismissals.get(candidate.category, 0) or 0))
    fatigue = min(0.35, 0.07 * max(0, int(remarks_in_window)))
    raw = (
        0.24 * candidate.novelty
        + 0.22 * candidate.confidence
        + 0.12 * candidate.recency
        + 0.16 * candidate.helpfulness
        + 0.10 * (1.0 - candidate.interruption_cost)
        + 0.08 * (1.0 - max(0.0, min(1.0, repetition)))
        + 0.08 * (1.0 - fatigue)
    )
    raw += (float(traits.get("curiosity", 95)) - 50.0) / 500.0
    raw -= dismissal
    if commentary == "rare":
        raw -= 0.05
    elif commentary == "often":
        raw += 0.04
    if float(traits.get("caution", 75)) >= 80:
        raw -= 0.03
    return round(max(0.0, min(1.0, raw)), 4)


def thresholds(commentary: str, traits: dict, intrusion: str) -> tuple[float, float, float]:
    table = {
        "rare": (0.84, 0.58, 0.48),
        "occasional": (0.70, 0.45, 0.36),
        "often": (0.56, 0.32, 0.26),
    }
    remark, express, journal = table.get(commentary, table["occasional"])
    chat = float(traits.get("chattiness", 40))
    remark += (40.0 - chat) / 400.0
    if intrusion == "quiet":
        remark += 0.08
        express += 0.10
    elif intrusion == "lively":
        remark -= 0.04
    return remark, express, journal


def phrase(candidate: Candidate, traits: dict, *, offer: bool) -> str:
    evidence = candidate.evidence
    apps = list(candidate.apps)
    primary = app_label(evidence.get("application_id") or (apps[0] if apps else ""))
    other = app_label(evidence.get("other_application_id") or (apps[1] if len(apps) > 1 else ""))
    mischief = float(traits.get("mischief", 72))
    play = float(traits.get("playfulness", 85))
    caution = float(traits.get("caution", 75))
    helpful = float(traits.get("helpfulness", 85))
    idx = int(mischief + play) % 3
    if candidate.category == "rapid_switching":
        count = evidence.get("switches", 0)
        if evidence.get("baseline_samples"):
            options = (
                f"{count} switches in two minutes, over a recent mean of {evidence.get('baseline_mean')}. Ambitious hopping.",
                f"The foreground is changing faster than the recent record. {count} times, two minutes.",
                f"That switching rate is above the recent baseline. I counted {count}.",
            )
        else:
            options = (
                f"I counted {count} application changes in two minutes. No older baseline yet, so I am only reporting the count.",
                f"{count} foreground changes, two minutes, this session. I will not call it unusual without a history.",
                f"Busy switching. {count} changes in two minutes, and that is all I actually saw.",
            )
        text = options[idx]
    elif candidate.category == "alternation":
        options = (
            f"{primary} and {other} are taking turns. Should I leave the two of you alone?",
            f"Back and forth between {primary} and {other}. A very committed loop.",
            f"{primary}, then {other}, then apparently the same idea again.",
        )
        text = options[idx]
    elif candidate.category == "long_dwell":
        minutes = int(evidence.get("dwell_seconds", 0) // 60)
        if evidence.get("average_seconds"):
            avg = int(evidence["average_seconds"] // 60)
            options = (
                f"{primary} has had the foreground for {minutes} minutes. Recent stays averaged about {avg}.",
                f"This visit to {primary} is running longer than the recent average of {avg} minutes.",
                f"{minutes} minutes in {primary}, against a recorded average near {avg}.",
            )
        else:
            options = (
                f"{primary} has been in front for {minutes} minutes. I don't have an average for it yet.",
                f"A long stay in {primary}: {minutes} minutes this session, nothing older on record.",
                f"{minutes} minutes with {primary}. That is the whole observation.",
            )
        text = options[idx]
    elif candidate.category == "return_visit":
        days = int(evidence.get("absence_days", 0))
        options = (
            f"{primary} is back. The last recorded visit was {days} day{'s' if days != 1 else ''} ago.",
            f"An earlier acquaintance returns: {primary}, after {days} recorded day{'s' if days != 1 else ''}.",
            f"{primary} again. I last logged it {days} day{'s' if days != 1 else ''} ago, and no earlier than that.",
        )
        text = options[idx]
    elif candidate.category == "familiar_absent":
        visits = evidence.get("visits", 0)
        text = (f"I have not seen {primary} in front this session. "
                f"It appears in {visits} earlier recorded sessions.")
    elif candidate.category == "idle_after_burst":
        text = (f"Idle started just after {evidence.get('switches', 0)} switches. "
                "I will hover and not invent a reason.")
    elif candidate.category == "extended_idle":
        text = f"No input for {int(evidence.get('idle_seconds', 0) // 60)} minutes. I have not looked at the screen."
    else:
        text = candidate.fact
    if caution >= 70:
        text += " App activity only."
    if offer and helpful >= 70 and candidate.category in ("rapid_switching", "alternation", "long_dwell"):
        text += " Want a hand, or should I stay quiet?"
    return text[:500]


def arbitrate(candidate: Candidate, score: float, *, settings: dict, traits: dict,
              speech_blocked: bool, reduced_motion: bool, duplicate: bool,
              remark_cooled: bool) -> Decision:
    commentary = settings.get("commentary", "occasional")
    intrusion = settings.get("intrusion", "normal")
    remark_t, express_t, journal_t = thresholds(commentary, traits, intrusion)
    sig = signature_for(candidate.category, candidate.apps)
    gesture_name = None
    priority = 0
    journal = False
    action = "ignore"
    text = ""
    if duplicate or score < 0.15:
        action = "ignore"
    elif score < journal_t:
        action = "record"
    else:
        journal = bool(settings.get("journal_enabled"))
        action = "journal" if journal else "record"
        if score >= express_t and not reduced_motion and float(settings.get("reaction", 0.65)) >= 0.2:
            if intrusion != "quiet" or score >= express_t + 0.12:
                gesture = STATE_GESTURE.get(candidate.state)
                if gesture is not None:
                    gesture_name = gesture.value
                    priority = 1 if candidate.state in ("surprised", "triumphant", "playful") else 0
                    if action == "record":
                        action = "express"
        speak = (
            score >= remark_t
            and settings.get("speech")
            and not speech_blocked
            and not remark_cooled
            and not duplicate
        )
        if speak:
            offer = candidate.helpfulness >= 0.55 and float(traits.get("helpfulness", 85)) >= 70
            action = "offer" if offer else "remark"
            text = phrase(candidate, traits, offer=offer)
            journal = bool(settings.get("journal_enabled"))
    return Decision(
        action=action, score=score, state=candidate.state, text=text,
        category=candidate.category, signature=sig, gesture=gesture_name,
        priority=priority, journal=journal, fact=candidate.fact,
        comparison=candidate.comparison, confidence=candidate.confidence,
        evidence=dict(candidate.evidence), source=candidate.source,
        kind=candidate.kind,
    )
