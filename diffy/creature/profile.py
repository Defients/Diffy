"""A private, read-only account of one life, rebuilt from its owners.

Only display names, registered kinds, counts and bounded descriptions cross
this boundary. Never copy raw references, coordinates, UUIDs or screen text.
"""
from __future__ import annotations

import re

from ..den.actors.registry import APPRENTICES
from ..den.craft import BLUEPRINT_KEYS
from ..evolution.forms import branch_spec
from ..experience.model import KINDS
from .species import species_spec


def permitted_kind(kind, cfg) -> bool:
    spec = KINDS.get(kind)
    if not spec or not cfg.get("experience.enabled", True):
        return False
    if kind == "dream_woven" and (not cfg.get("learning.dreams", False)
                                   or cfg.get("learning.paused", False)
                                   or cfg.get("diffy.paused", False)):
        return False
    return all(cfg.get(key, False) for key in spec[2])


def life_snapshot(creature, book, den, cfg) -> dict:
    """Compute on the app thread at request time, never from a cached prompt."""
    identity = creature.describe()
    species = species_spec(identity["species"])
    form = branch_spec(identity["evolution"]["branch"])
    profile = {
        "name": identity["name"],
        "species": species["name"] if species else None,
        "form": form["name"] if form else None,
        "days_together": int(identity["age"] // 86400),
        "temperament": species["blurb"] if species else None,
        "personality": cfg.get("personality", "playful"),
        "mode": cfg.get("nest.quick_mode", "roam"),
    }
    profile["attained"] = [spec["name"] for key in identity["evolution"]["attained"]
                           if (spec := branch_spec(key))]
    if not book or not book.enabled or not cfg.get("experience.enabled", True):
        return profile

    den_on = bool(cfg.get("den.enabled", False))
    counts = {k: book.count(k) for k in KINDS
              if book.count(k) and permitted_kind(k, cfg)}
    if not den_on:
        for kind in ("invention", "den_build", "keepsake", "apprentice_arrived", "build_assisted", "taught_zi"):
            counts.pop(kind, None)
    profile["shared"] = counts
    profile["milestones"] = [KINDS[r["kind"]][3] for r in book.milestones()
                             if r["kind"] in counts][-4:]
    # Growth comes from the same resettable evidence that shapes movement.
    profile["tendencies"] = {
        k: round(row["mult"], 3) for k, row in book.drift_rows().items()
        if abs(row["mult"] - 1) > .001
        and all(kind in counts or not book.count(kind) for kind in row["kinds"])}
    if den_on:
        helper = APPRENTICES.get((den.get("apprentice") or {}).get("key"))
        if helper:
            profile["apprentice"] = helper["name"]
            from ..den.lessons import GESTURES
            lessons = den["apprentice"].get("lessons", {})
            taught = {r["refs"].get("gesture") for r in book.milestones()
                      if r["kind"] == "taught_zi"}
            profile["taught"] = [name.lower() for key, name in GESTURES.items() if key in taught]
            profile["learned"] = [name.lower() for key, name in GESTURES.items() if key in lessons]
            profile["practiced"] = [name.lower() for key, name in GESTURES.items()
                                    if lessons.get(key, {}).get("practice")]
            profile["harvests"] = den["apprentice"].get("harvests", 0)
        if counts.get("invention"):
            made = [i for i in den.get("inventions", []) if i.get("made")
                    and i.get("blueprint") in BLUEPRINT_KEYS]
            if made:
                def describe(item):
                    return {"object": item["blueprint"].replace("_", " "),
                            "helper": item.get("helper"),
                            "sources": [k for k in item.get("sources", ()) if k in counts],
                            "woven": item.get("woven") if "dream_woven" in counts else None,
                            "traded_line": bool(item.get("traded") and counts.get("duet"))}
                if counts["invention"] == len(made):
                    profile["first_creation"] = describe(made[0])
                profile["latest_creation"] = describe(made[-1])
        if counts.get("keepsake"):
            profile["kept_moments"] = [k["kind"] for k in den.get("keepsakes", [])
                                      if k.get("kind") in counts][-4:]
    return profile


def introduction(profile: dict) -> str:
    name = profile["name"]
    species = profile.get("species")
    form = profile.get("form")
    if not species:
        return f"I’m {name}. We haven’t chosen my species yet."
    line = f"I’m {name}, a {species}."
    return line + (f" I’m wearing my {form} form." if form else "")


def inspiration_line(creation: dict) -> str:
    """Use only recorded causes of this design, never its maker's entire life."""
    sources = creation.get("sources", ())
    parts = []
    if "dream_woven" in sources:
        if creation.get("woven") == "constellation":
            parts.append("An imagined constellation drew me to the lights in this vessel.")
        elif creation.get("woven") == "lattice":
            parts.append("I wove a lattice after dreaming of a constellation.")
        else:
            parts.append("A dream was one of the moments that got me making things.")
    if creation.get("traded_line"):
        parts.append("It carries a line we drew together.")
    if not parts:
        phrases = {"discovery": "a discovery", "echo": "a call I answered",
                   "keepsake": "a moment I kept", "duet": "a duet we shared",
                   "homecoming": "the day you came back", "bond_deepened": "growing closer",
                   "game_session": "time alongside your game"}
        for key in sources:
            if key in phrases:
                parts.append(f"I started thinking about it after {phrases[key]}.")
                break
    return " ".join(parts)


def creation_line(creation: dict, *, first=False) -> str:
    line = ("My first invention was a " if first else "I made a ") + creation["object"] + "."
    if creation.get("traded_line"):
        line += " I used a line we drew together." if first else " It carries a line we drew together."
    if creation.get("helper"):
        line += f" {creation['helper']} helped me."
    return line


def _list_moves(items):
    return ", ".join(items[:-1]) + " and " + items[-1] if len(items) > 1 else items[0]


def growing_up(profile):
    forms = profile.get("attained", ())
    moves = profile.get("taught", ())
    words = []
    if forms:
        words.append(f"I grew from {profile['species']} into {forms[-1]}.")
        if not profile.get("form"):
            words.append("I’m wearing my first shape again.")
    if moves:
        words.append(f"I taught Zi the {_list_moves(moves)}. I leave a little more time for him to watch each turn now.")
    if not words and profile.get("tendencies"):
        habits = profile["tendencies"]
        if habits.get("curiosity", 1) > 1:
            words.append("I’ve become more curious about things we find together.")
        if habits.get("expressiveness", 1) > 1:
            words.append("Trading gestures with you has made me more expressive.")
        if habits.get("shyness", 1) < 1:
            words.append("I’m a little less shy around you now.")
    return " ".join(words) or "I’m still growing into my first shape."


def recollection(profile: dict) -> str:
    memories = profile.get("shared")
    if memories is None:
        return "I can tell you about myself, but my shared memories aren’t available right now."
    lines = []
    made = profile.get("latest_creation")
    n = memories.get("duet", 0)
    if "duet" in profile.get("kept_moments", ()):
        lines.append("I kept a little piece of our duet in the Den.")
    elif n > 1:
        lines.append(f"We’ve shared {n} duets.")
    elif n and not (made and made.get("traded_line")):
        lines.append("I remember our first duet.")
    if made:
        lines.append(creation_line(made))
    elif memories.get("homecoming"):
        lines.append("I remember you coming back after some time away.")
    if memories.get("dream_woven"):
        lines.append("I imagined a little constellation in a dream.")
    if profile.get("taught"):
        lines.append("I taught Zi the " + _list_moves(profile["taught"]) + ".")
    if not lines and memories.get("apprentice_arrived") and profile.get("apprentice"):
        lines.append(f"{profile['apprentice']} came to live with me in the Den.")
    if not lines and memories.get("adopted") and profile.get("species"):
        lines.append(f"You chose me as a {profile['species']}.")
    if not lines and memories.get("pet"):
        lines.append("I remember a gentle stroke from you.")
    return " ".join(lines) or "I don’t have a shared moment to tell you about yet."


def local_answer(text: str, profile: dict) -> str | None:
    """A few exact personal questions work with no model or network."""
    if not profile:
        return None
    q = " ".join(text.casefold().replace("’", "'").split()).strip(" .!?")
    name = re.escape(profile["name"].casefold().replace("’", "'"))
    q = re.sub(r"^(?:hey[, ]+)?" + name + r"[, ]+", "", q)
    q = re.sub(r"[, ]+" + name + r"$", "", q)
    if q in ("who are you", "what's your name", "what is your name", "what species are you",
             "what form are you", "tell me about yourself"):
        return introduction(profile)
    if q in ("what do you remember", "what do you remember about us", "what have we done together",
             "tell me a memory", "tell me about us"):
        return recollection(profile)
    if q in ("do you remember our first duet", "do you remember our duet", "what was our first duet"):
        if not profile.get("shared", {}).get("duet"):
            return "I don’t have a duet on record."
        if "duet" in profile.get("kept_moments", ()):
            return "I remember our duet. There’s a keepsake of a line we shared in the Den."
        return "I remember sharing a duet with you."
    if q in ("what did you dream", "what did you dream about", "did you dream",
             "do you remember your dreams", "tell me about your dream"):
        if not profile.get("shared", {}).get("dream_woven"):
            return "I don’t have a dream on record that I can share."
        line = "I imagined a little constellation. It was a dream, not something I saw."
        item = profile.get("latest_creation") or {}
        if "dream_woven" in item.get("sources", ()):
            line += f" It helped inspire my {item['object']}."
        return line
    if q in ("why did you make that", "why did you build it", "why did you make it",
             "what inspired you", "what inspired it", "what inspired your last invention",
             "what inspired your invention", "what inspired that"):
        item = profile.get("latest_creation") or {}
        reason = inspiration_line(item)
        if not reason:
            return "I don’t have an inspiration recorded for that."
        line = f"My {item['object']}? {reason}"
        if item.get("helper"):
            line += f" {item['helper']} helped me."
        return line
    if q in ("what did you make", "what did you build", "what have you made",
             "what did you make last", "what was your last invention"):
        item = profile.get("latest_creation")
        return creation_line(item) if item else "I don’t have a record of making something yet."
    if q in ("what did you make first", "what did you build first", "what was your first invention",
             "what was the first thing you made", "what was the first thing you made for me",
             "what was the first thing you ever made", "what was the first thing you ever made for me",
             "do you remember the first thing you made", "do you remember your first invention",
             "do you remember the first thing you ever made for me"):
        item = profile.get("first_creation")
        return creation_line(item, first=True) if item else "I don’t have a record of my first invention."
    if q in ("who helped you", "who helped you build it", "who helped you make it"):
        helper = (profile.get("latest_creation") or {}).get("helper")
        return f"{helper} helped me." if helper else "I don’t have a helper recorded for that."
    if q in ("how have you grown", "how did you grow", "how have you changed",
             "what have you learned", "do you remember growing up"):
        return growing_up(profile)
    if q in ("what did you teach zi", "what have you taught zi", "what are you teaching zi"):
        moves = profile.get("taught")
        if not moves:
            return "I don’t have a lesson with Zi on record."
        return "I showed Zi the " + _list_moves(moves) + ". He watched me, then tried it himself."
    if q in ("what did zi learn", "what has zi learned", "what does zi remember",
             "what can zi do", "what has zi learnt"):
        if not profile.get("apprentice"):
            return "I don’t have an apprentice on record."
        moves = profile.get("learned")
        reply = "Zi remembers the " + _list_moves(moves) + "." if moves else "I haven’t seen Zi finish a gesture yet."
        if profile.get("practiced"):
            reply += " He’s done the " + _list_moves(profile["practiced"]) + " on his own."
        if profile.get("harvests"):
            reply += " He’s also gathered ore in the Den."
        return reply
    if q in ("who is zi", "who is your apprentice", "who's your apprentice"):
        helper = profile.get("apprentice")
        return f"My apprentice is {helper}." if helper else "I don’t have an apprentice on record."
    if q in ("how long have we been together", "how old are you"):
        days = profile["days_together"]
        if not days:
            return "It’s our first day together."
        return f"We’ve been together for {days} day{'s' if days != 1 else ''}."
    return None

