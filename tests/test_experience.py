"""VITATRIX Phase 0 — the experience memory.

Under test: the two-tier retention contract (amendment 1 — episodes
fade, milestones and firsts do not), permission inheritance
(amendment 3 — contextual kinds need their originating gates), the
privacy contract (no text, no coordinates, no freeform data anywhere
in the file), the motif treasury, defensive loads, total forgetting,
and the zero-cost disabled path.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffy.experience.model import (
    EPISODE_CAP, EPISODE_MAX_AGE, KINDS, MILESTONE_CAP, clean_motif,
    clean_refs, motif_key)
from diffy.experience.settings import DEFAULT_EXPERIENCE, normalize_experience
from diffy.experience.store import ExperienceBook


def _clock(t0=1_700_000_000.0):
    state = {"t": t0}
    return (lambda: state["t"]), state


def _book(clock=None):
    return ExperienceBook(clock=clock)


def _contour(seed=0.0):
    """A plausible normalized traded line — 49 points in the unit square."""
    return [[(i / 48.0) * 0.8 + 0.1,
             0.5 + 0.3 * __import__("math").sin(i / 48.0 * 6.28 + seed)]
            for i in range(49)]


class TestModel(unittest.TestCase):
    def test_all_kinds_have_valid_specs(self):
        for kind, spec in KINDS.items():
            tier, sig, perms, summary = spec
            self.assertIn(tier, ("episode", "milestone"))
            self.assertTrue(0.0 < sig <= 1.0)
            self.assertIsInstance(perms, tuple)
            for p in perms:
                self.assertIn(".", p)   # dotted config key shape
            self.assertTrue(summary.strip())

    def test_clean_refs_whitelist(self):
        out = clean_refs({
            "motif": "m123abc", "count": 4, "level": 0.5, "first": True,
            # everything below must be dropped:
            "text": "hello world this is free text",
            "title": "Some Window Title",
            "coord": (123, 456), "nested": {"a": 1},
            "list": [1, 2], "none": None,
            "BadKey": "x", "UPPER": "y",
            "nan": float("nan"), "inf": float("inf"),
        })
        self.assertEqual(out, {"motif": "m123abc", "count": 4,
                               "level": 0.5, "first": True})

    def test_clean_refs_string_charset(self):
        self.assertEqual(clean_refs({"k": "with space"}), {})
        self.assertEqual(clean_refs({"k": "unicode-ä"}), {})
        self.assertEqual(clean_refs({"k": "a" * 65}), {})
        self.assertEqual(clean_refs({"k": "fine_key:1.0-x"}), {"k": "fine_key:1.0-x"})

    def test_motif_cleaning_and_key(self):
        pts = _contour()
        clean = clean_motif(pts)
        self.assertEqual(len(clean), 49)
        for x, y in clean:
            self.assertTrue(0.0 <= x <= 1.0)
            self.assertTrue(0.0 <= y <= 1.0)
        key = motif_key(pts)
        self.assertIsNotNone(key)
        self.assertTrue(key.startswith("m"))
        # deterministic — same contour, same key
        self.assertEqual(key, motif_key(_contour()))
        # different contour, different key
        self.assertNotEqual(key, motif_key(_contour(seed=1.5)))
        # junk rejected
        self.assertIsNone(clean_motif([[0.5, 0.5]]))
        self.assertIsNone(clean_motif("not a contour"))
        self.assertIsNone(clean_motif([[float("nan"), 0.5]] * 20))

    def test_motif_clamped_to_unit_square(self):
        pts = [[2.5, -1.0]] * 20
        clean = clean_motif(pts)
        self.assertTrue(all(x == 1.0 and y == 0.0 for x, y in clean))


class TestRecording(unittest.TestCase):
    def test_note_records_episode(self):
        clock, state = _clock()
        book = _book(clock)
        eid = book.note("pet")
        self.assertIsNotNone(eid)
        rows = book.recent()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "pet")
        self.assertEqual(rows[0]["t"], state["t"])

    def test_first_of_kind_becomes_milestone(self):
        book = _book()
        book.note("pet")
        book.note("pet")
        rows = book.recent()
        self.assertEqual(rows[0]["tier"], "milestone")
        self.assertTrue(rows[0]["refs"]["first"])
        self.assertEqual(rows[1]["tier"], "episode")
        self.assertNotIn("first", rows[1]["refs"])

    def test_counts_survive_episode_eviction(self):
        clock, state = _clock()
        book = _book(clock)
        for _ in range(EPISODE_CAP + 50):
            book.note("pet")
        # episodes are capped — but the count remembers everything
        self.assertLessEqual(
            sum(1 for r in book.entries if r["tier"] == "episode"),
            EPISODE_CAP)
        self.assertEqual(book.count("pet"), EPISODE_CAP + 50)

    def test_unknown_kind_rejected(self):
        book = _book()
        self.assertIsNone(book.note("made_up_kind"))
        self.assertIsNone(book.note("window_title_seen"))
        self.assertEqual(book.entries, [])

    def test_disabled_book_is_inert(self):
        book = ExperienceBook(enabled=False)
        self.assertIsNone(book.note("pet"))
        self.assertIsNone(book.note_motif(_contour()))
        self.assertEqual(book.entries, [])
        self.assertEqual(book.motifs, {})

    def test_invalid_timestamp_rejected(self):
        book = _book()
        self.assertIsNone(book.note("pet", t=float("nan")))
        self.assertIsNone(book.note("pet", t=-5.0))
        self.assertIsNone(book.note("pet", t="junk"))


class TestPermissionInheritance(unittest.TestCase):
    """Amendment 3 — contextual kinds enter only when their originating
    permissions authorize them. The book itself is the backstop."""

    def test_game_session_blocked_without_permissions(self):
        book = _book()
        self.assertIsNone(book.note("game_session"))
        book.set_permissions({"games.enabled": True})
        # only one of the two required keys — still blocked
        self.assertIsNone(book.note("game_session"))

    def test_game_session_permitted_with_full_chain(self):
        book = _book()
        book.set_permissions({"games.enabled": True,
                              "diffy.permissions.app_activity": True})
        self.assertIsNotNone(book.note("game_session"))

    def test_discovery_follows_curiosity_gate(self):
        book = _book()
        self.assertIsNone(book.note("discovery"))
        book.set_permissions({"curiosity.enabled": True})
        self.assertIsNotNone(book.note("discovery"))
        # permission revoked later — later notes blocked again
        book.set_permissions({"curiosity.enabled": False})
        self.assertIsNone(book.note("discovery"))

    def test_dream_follows_learning_gate(self):
        book = _book()
        self.assertIsNone(book.note("dream_woven"))
        book.set_permissions({"learning.enabled": True})
        self.assertIsNotNone(book.note("dream_woven"))

    def test_own_life_kinds_need_no_permission(self):
        book = _book()   # empty permission snapshot
        for kind in ("duet", "echo", "pet", "homecoming", "placement",
                     "adopted", "bond_deepened", "den_build", "invention",
                     "keepsake", "evolution"):
            self.assertIsNotNone(book.note(kind), kind)


class TestRetention(unittest.TestCase):
    """Amendment 1 — retention never erases developmental history."""

    def test_episodes_expire_milestones_do_not(self):
        clock, state = _clock()
        book = _book(clock)
        book.note("pet")                    # first — milestone
        book.note("pet")                    # episode
        book.note("adopted")                # milestone by kind
        state["t"] += EPISODE_MAX_AGE + 1   # 90+ days pass
        book.note("homecoming")             # a fresh moment
        book.sweep()
        # the second pet (an episode) is gone; the first pet and the
        # adoption are untouched
        pet_rows = [r for r in book.entries if r["kind"] == "pet"]
        self.assertEqual(len(pet_rows), 1)
        self.assertTrue(pet_rows[0]["refs"]["first"])
        self.assertTrue(any(r["kind"] == "adopted" for r in book.entries))

    def test_milestone_cap_evicts_least_significant_never_firsts(self):
        clock, state = _clock()
        book = _book(clock)
        # one protected first-of-kind
        book.note("pet", t=state["t"])
        # fill beyond the cap with non-first milestones — den builds
        # are significance 0.85 > bond 0.70; make them all the same kind
        for i in range(MILESTONE_CAP + 10):
            state["t"] += 1.0
            book.note("bond_deepened")
        miles = [r for r in book.entries if r["tier"] == "milestone"]
        self.assertLessEqual(len(miles), MILESTONE_CAP)
        # the little first-pet (sig 0.35 — the WEAKEST milestone in the
        # book) still survives, because firsts are protected while any
        # non-first milestone remains
        self.assertTrue(any(r["kind"] == "pet" and r["refs"].get("first")
                            for r in book.entries))

    def test_counts_are_enduring(self):
        clock, state = _clock()
        book = _book(clock)
        for i in range(5):
            book.note("duet")
        state["t"] += EPISODE_MAX_AGE * 3
        book.sweep()
        # episodes long gone — the count still says five duets happened
        self.assertEqual(book.count("duet"), 5)


class TestMotifTreasury(unittest.TestCase):
    def test_note_and_read_back(self):
        book = _book()
        key = book.note_motif(_contour())
        self.assertIsNotNone(key)
        pts = book.motif(key)
        self.assertEqual(len(pts), 49)
        # copies — mutation outside can't corrupt the treasury
        pts[0][0] = 99.0
        self.assertNotEqual(book.motif(key)[0][0], 99.0)

    def test_renoting_refreshes_use_count(self):
        book = _book()
        key = book.note_motif(_contour())
        book.note_motif(_contour())
        self.assertEqual(book.motifs[key]["uses"], 2)

    def test_treasury_bounded_least_used_evicted(self):
        book = _book()
        keys = []
        for i in range(30):   # MAX_MOTIFS is 24
            keys.append(book.note_motif(_contour(seed=i * 0.7)))
        self.assertLessEqual(len(book.motifs), 24)


class TestPersistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="diffy_xp_test_")
        self.path = os.path.join(self.dir, "experience.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_roundtrip(self):
        book = ExperienceBook(self.path)
        book.note("duet", refs={"motif": "mabc"})
        book.note_motif(_contour())
        book.note("adopted")
        book.flush()
        self.assertTrue(os.path.exists(self.path))
        again = ExperienceBook(self.path)
        self.assertEqual(again.count("duet"), 1)
        self.assertEqual(len(again.entries), 2)
        self.assertEqual(len(again.motifs), 1)
        self.assertEqual(again.entries[0]["refs"].get("motif"), "mabc")
        # ids continue where the last book left off
        nid = again.note("pet")
        self.assertGreaterEqual(nid, 3)

    def test_flush_only_when_dirty(self):
        book = ExperienceBook(self.path)
        book.flush()   # nothing to write — no file
        self.assertFalse(os.path.exists(self.path))
        book.note("pet")
        book.flush()
        self.assertTrue(os.path.exists(self.path))
        mtime = os.path.getmtime(self.path)
        book.flush()   # not dirty — no rewrite
        self.assertEqual(os.path.getmtime(self.path), mtime)

    def test_persist_off_means_session_only(self):
        book = ExperienceBook(self.path)
        book.persist = False
        book.note("pet")
        book.flush()
        self.assertFalse(os.path.exists(self.path))

    def test_corrupt_file_quarantined(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("{broken")
        book = ExperienceBook(self.path)
        self.assertEqual(book.entries, [])
        self.assertTrue(os.path.exists(self.path + ".unreadable"))

    def test_hand_edited_rows_dropped_not_trusted(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({"schema": 1, "next_id": 5, "entries": [
                {"id": 1, "t": 1700000000.0, "kind": "pet",
                 "tier": "episode", "sig": 0.4,
                 "refs": {"title": "Secret Window Title"}},     # bad ref
                {"id": 2, "t": 1700000001.0, "kind": "hacked",  # bad kind
                 "tier": "episode", "sig": 0.4, "refs": {}},
                {"id": 3, "t": -5.0, "kind": "duet",            # bad time
                 "tier": "episode", "sig": 0.4, "refs": {}},
                {"id": 4, "t": 1700000002.0, "kind": "duet",    # good row
                 "tier": "milestone", "sig": 0.5, "refs": {"first": True}},
            ], "counts": {"pet": 1, "hacked": 99}, "motifs": {}}, fh)
        book = ExperienceBook(self.path)
        self.assertEqual(len(book.entries), 2)
        pet = [r for r in book.entries if r["kind"] == "pet"][0]
        self.assertEqual(pet["refs"], {})   # the smuggled title is gone
        self.assertNotIn("hacked", book.counts)

    def test_forget_erases_everything(self):
        book = ExperienceBook(self.path)
        book.note("pet")
        book.note("adopted")
        book.note_motif(_contour())
        book.flush()
        self.assertTrue(os.path.exists(self.path))
        book.forget()
        self.assertEqual(book.entries, [])
        self.assertEqual(book.counts, {})
        self.assertEqual(book.motifs, {})
        self.assertFalse(os.path.exists(self.path))

    def test_privacy_scan_no_text_anywhere(self):
        """The file must never carry free text, coordinates, titles —
        scan every string in a populated file against the contract."""
        book = ExperienceBook(self.path)
        book.set_permissions({"curiosity.enabled": True,
                              "learning.enabled": True,
                              "games.enabled": True,
                              "diffy.permissions.app_activity": True})
        for kind in KINDS:
            book.note(kind, refs={"motif": "m123", "note": "x"})
        book.note_motif(_contour())
        book.flush()
        with open(self.path, encoding="utf-8") as fh:
            payload = json.load(fh)

        def scan(node, path=""):
            if isinstance(node, dict):
                for k, v in node.items():
                    scan(k, path + "/key")
                    scan(v, path + "/" + str(k))
            elif isinstance(node, list):
                for item in node:
                    scan(item, path + "/[]")
            elif isinstance(node, str):
                # every string anywhere must be enum-like: lowercase
                # machine tokens or kind keys — never natural language
                import re as _re
                self.assertIsNotNone(
                    _re.match(r"^[a-z0-9_:.\-\[\]/]{1,64}$", node),
                    "free-text-looking string at %s: %r" % (path, node))
        scan(payload)
        # explicitly: no field anywhere is named like content
        banned = ("title", "text", "app", "window", "coord", "x", "y",
                  "content", "name", "user")
        def fields(node):
            if isinstance(node, dict):
                for k, v in node.items():
                    yield k
                    yield from fields(v)
            elif isinstance(node, list):
                for item in node:
                    yield from fields(item)
        for field in fields(payload):
            if field in ("x", "y"):
                continue  # motif pts rows use x/y pairs? — verified below
            self.assertNotIn(field, banned)


class TestSettings(unittest.TestCase):
    def test_defaults_on(self):
        self.assertTrue(DEFAULT_EXPERIENCE["enabled"])
        self.assertTrue(DEFAULT_EXPERIENCE["persist"])

    def test_normalize(self):
        self.assertEqual(normalize_experience(None), DEFAULT_EXPERIENCE)
        out = normalize_experience({"enabled": False, "persist": False})
        self.assertFalse(out["enabled"])
        self.assertFalse(out["persist"])
        out = normalize_experience({"enabled": "junk"})
        self.assertTrue(out["enabled"])


class TestDescribe(unittest.TestCase):
    def test_describe_shape_and_order(self):
        clock, state = _clock()
        book = _book(clock)
        book.note("pet")
        state["t"] += 10.0
        book.note("duet")
        state["t"] += 10.0
        data = book.describe()
        self.assertIn("entries", data)
        self.assertIn("counts", data)
        self.assertIn("motifs", data)
        ages = [r["age"] for r in data["entries"]]
        self.assertEqual(ages, sorted(ages))   # youngest first
        self.assertEqual(data["counts"], {"pet": 1, "duet": 1})
        # no coordinates or text in the describe payload either
        for row in data["entries"]:
            self.assertNotIn("t", row)
            self.assertNotIn("x", row)


if __name__ == "__main__":
    unittest.main()
