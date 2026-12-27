"""Owner-only playdate favorites, derived from already protected visit summaries."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import re

# A greeting is always a wave, even when the dots add a flourish to it.
# Counting it would make it everyone's favorite and reinforce itself.
TRADITIONS = {"hop": "Twin springs", "loop": "Moon dance",
              "bow": "Ribbon bows", "star": "Shooting stars"}
ACTIONS = {"hop": "doing a double hop", "loop": "making a little orbit",
           "bow": "taking a play bow", "star": "passing the star"}


@dataclass(frozen=True)
class Favorite:
    move: str
    visits: int

    @property
    def title(self):
        return TRADITIONS[self.move]


def favorites(row, *, zi=False) -> tuple[Favorite, ...]:
    """One vote per visit. Ties go to the most recent new game in first-play order."""
    counts: Counter[str] = Counter()
    for moves, joined in row["recent"]:
        if zi and not joined:
            continue
        # Counter preserves insertion order for ties.
        for move in dict.fromkeys(reversed(moves)):
            if move in TRADITIONS:
                counts[move] += 1
    return tuple(Favorite(move, count) for move, count in counts.most_common() if count >= 2)


def question(query: str) -> str | None:
    """A nickname, an empty string for everyone, or None for ordinary Chat."""
    match = re.fullmatch(
        r"(?:(?:what(?:'s| is| are)|tell me about|show me) (?:our|your|zi's|my|the) "
        r"(?:(?:little|playdate|friendship) )?(?:traditions?|favou?rites?"
        r"(?: (?:games?|moves?|activities|activity|things? to (?:do|play)))?)"
        r"|what (?:traditions?|favou?rites?) (?:do (?:we|you)|does zi) have"
        r"|what (?:do (?:we|you)|does zi) (?:like|love|enjoy)(?: to (?:do|play)| doing| playing)?"
        r"|do we have (?:a |any )?(?:little )?traditions?)"
        r"(?: together)?(?: with (?:our |your |my )?([a-z]+))?(?: together)?"
        r"(?: (?:on|during) playdates?)?(?: (?:best|most))?", query)
    if not match:
        return None
    if not match[1] and not any(w in query for w in ("tradition", "playdate", "together")):
        return None
    return "" if match[1] in (None, "friends") else match[1]


def recall(rows, *, zi=False, name=None):
    """No guesses about a visitor's feelings, or about a Zi who wasn't there."""
    friends = [r for r in rows if (not name or r["name"].casefold() == name)
               and (not zi or r["zi_visits"])]
    if not friends:
        return ("I don’t have a playdate with Zi like that on record." if zi else
                "I don’t have a playdate like that on record.")
    replies = []
    for row in friends:
        games = favorites(row, zi=zi)
        if not games:
            continue
        first, *others = games
        friend = row["name"]
        who = f"Zi and {friend}" if zi else f"{friend} and I"
        line = (f"{who} keep coming back to {ACTIONS[first.move]}. "
                f"After {first.visits} visits playing it, "
                f"{'they' if zi else 'we'} call that hello {first.title}.")
        if others:
            line += (" They" if zi else " We") + " also like " + " and ".join(
                ACTIONS[f.move] for f in others) + "."
        replies.append(line)
    if replies:
        return " ".join(replies)
    who = "Zi is" if zi else "I’m"
    target = " with " + friends[0]["name"] if name else ""
    return f"{who} still finding a favorite{target}. Play the same game on two different visits."
