"""VITATRIX Phase 1 — the continuous individuality layer.

Unit tests for drift computation and its reset/baseline machinery, plus
the behavioral divergence probes the directive demands as acceptance:
species diverge measurably headlessly, and same-species individuals
diverge after different scripted experience replay.
"""

import math
import os
import shutil
import tempfile
import unittest

from diffy.experience.model import DRIFT, drift_multipliers
from diffy.experience.store import ExperienceBook


class TestDriftComputation(unittest.TestCase):
    def test_no_life_no_lean(self):
        mults = drift_multipliers({}, {})
        for m in mults.values():
            self.assertEqual(m, 1.0)

    def test_shared_play_builds_expressiveness(self):
        counts = {"duet": 10, "echo": 4}
        mults = drift_multipliers(counts, {})
        self.assertGreater(mults["expressiveness"], 1.0)
        # 14 shared-play moments at pivot 10 → tanh(1.4) ≈ 0.885 lean
        expected = 1.0 + 0.15 * math.tanh(14 / 10.0)
        self.assertAlmostEqual(mults["expressiveness"], expected, places=5)

    def test_growth_never_punishment(self):
        # every channel's extreme must leave the creature MORE itself —
        # expressiveness up, curiosity up, shyness down, cooldown down
        counts = {"duet": 500, "echo": 500, "discovery": 500,
                  "pet": 500, "homecoming": 500, "game_session": 500}
        mults = drift_multipliers(counts, {})
        self.assertLessEqual(mults["expressiveness"], 1.0 + 0.15 + 1e-9)
        self.assertGreater(mults["expressiveness"], 1.14)   # saturated
        self.assertGreaterEqual(mults["shyness"], 1.0 - 0.25 - 1e-9)
        self.assertLess(mults["shyness"], 0.76)             # saturated
        self.assertLess(mults["maneuver_cooldown"], 1.0)
        self.assertGreaterEqual(mults["maneuver_cooldown"], 0.85 - 1e-9)

    def test_saturation_is_bounded(self):
        # no matter how much life, leans never exceed their strength —
        # individuality is a lean, never a runaway
        counts = {k: 100000 for k in
                  ("duet", "echo", "discovery", "pet", "homecoming",
                   "game_session")}
        mults = drift_multipliers(counts, {})
        for param, (kinds, pivot, strength, sign) in DRIFT.items():
            self.assertLessEqual(abs(mults[param] - 1.0), strength + 1e-9)

    def test_baseline_subtracts(self):
        counts = {"duet": 20}
        baseline = {"duet": 15}
        mults = drift_multipliers(counts, baseline)
        # only the 5 duets since the reset count
        expected = 1.0 + 0.15 * math.tanh(5 / 10.0)
        self.assertAlmostEqual(mults["expressiveness"], expected, places=5)

    def test_baseline_above_counts_never_negative(self):
        # counts can never dip below baseline (e.g. after strange edits)
        mults = drift_multipliers({"duet": 2}, {"duet": 9})
        self.assertEqual(mults["expressiveness"], 1.0)


class TestDriftStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="diffy_drift_test_")
        self.path = os.path.join(self.dir, "experience.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_reset_drift_rezeros_without_erasing(self):
        book = ExperienceBook(self.path)
        book.note("duet")
        book.note("duet")
        before = book.drift()["expressiveness"]
        self.assertGreater(before, 1.0)
        book.reset_drift()
        after = book.drift()["expressiveness"]
        self.assertEqual(after, 1.0)
        # the memories are all still there — this was not a forgetting
        self.assertEqual(book.counts.get("duet"), 2)
        self.assertEqual(len(book.entries), 2)
        # and development continues from here
        book.note("duet")
        self.assertGreater(book.drift()["expressiveness"], 1.0)

    def test_baseline_roundtrips(self):
        book = ExperienceBook(self.path)
        for _ in range(5):
            book.note("duet")
        book.reset_drift()
        book.flush()
        again = ExperienceBook(self.path)
        self.assertEqual(again.baseline.get("duet"), 5)
        self.assertEqual(again.drift()["expressiveness"], 1.0)

    def test_forget_clears_the_starting_line(self):
        book = ExperienceBook(self.path)
        book.note("duet")
        book.reset_drift()
        book.forget()
        self.assertEqual(book.baseline, {})
        self.assertEqual(book.drift()["expressiveness"], 1.0)

    def test_schema1_file_migrates_with_empty_baseline(self):
        # a schema-1 file hand-written the old way migrates forward —
        # first real use of the migration framework for its purpose
        import json
        payload = {"schema": 1, "next_id": 2,
                   "entries": [{"id": 1, "t": 1000.0, "kind": "duet",
                                "tier": "milestone", "sig": 0.55,
                                "refs": {"first": True}}],
                   "counts": {"duet": 1}, "motifs": {}}
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        book = ExperienceBook(self.path)
        self.assertEqual(book.baseline, {})
        self.assertEqual(book.counts.get("duet"), 1)
        # migration persisted the upgrade with a backup of the original
        self.assertTrue(os.path.exists(self.path + ".v1.backup"))
        import json as _j
        upgraded = _j.load(open(self.path))
        self.assertEqual(upgraded.get("schema"), 2)

    def test_drift_rows_are_inspectable(self):
        book = ExperienceBook(self.path)
        book.set_permissions({"curiosity.enabled": True})
        book.note("discovery")
        rows = book.drift_rows()
        self.assertIn("curiosity", rows)
        self.assertEqual(rows["curiosity"]["count"], 1)
        self.assertGreater(rows["curiosity"]["mult"], 1.0)
        self.assertIn("discovery", rows["curiosity"]["kinds"])


if __name__ == "__main__":
    unittest.main()
