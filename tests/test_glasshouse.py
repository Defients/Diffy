"""Synthetic, offline evidence and policy acceptance tests for Glasshouse."""
import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np

from diffy.config import Config
from diffy.learning.core import LearningCore
from diffy.learning.model import LearningObservation, graph_nodes
from diffy.learning.runtime import LearningRuntime
from diffy.learning.settings import normalize_learning
from diffy.mind.behavior_bridge import DiffyBehaviorBridge
from diffy.mind.contracts import AnimationIntent
from diffy.mind.memory import DiffyMemoryStore
from diffy.sim.region import Rect, Region
from diffy.sim.world import Sim


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000000.0
        self.policy = normalize_learning(dict(enabled=True, sources=dict(interaction=True, app_activity=True, idle_state=True)))
        self.store = DiffyMemoryStore()
        self.addCleanup(self.store.close)
        self.core = LearningCore(self.store, lambda: self.policy, lambda: self.now)

    def observe(self, key="gesture_pet", eid=None, scope="interaction", origin="user"):
        return self.core.observe(LearningObservation(eid or str(self.now), self.now,
            "synthetic fixture", key, "A permitted synthetic interaction occurred.", scope, origin))

    def recurrent(self):
        for _ in range(3):
            ident = self.observe()
            self.now += 60
        return ident

    def test_one_ambiguous_event_is_only_episode(self):
        ident = self.observe()
        row = self.core.records[ident]
        self.assertEqual((row["category"], row["status"]), ("episodic", "observed"))
        self.assertLess(row["confidence"], 0.5)
        self.assertIsNone(self.core.curiosity())

    def test_recurrence_creates_suspicion_never_confirmed_fact(self):
        row = self.core.records[self.recurrent()]
        self.assertEqual((row["category"], row["status"]), ("hypothesis", "suspected"))
        self.assertEqual(len(row["evidence"]), 3)
        self.assertLessEqual(row["confidence"], 0.7)
        self.assertIsNotNone(self.core.curiosity())

    def test_duplicate_and_correlated_observations_do_not_inflate(self):
        ident = self.observe(eid="same")
        self.now += 80
        self.observe(eid="same")
        self.assertEqual(len(self.core.records[ident]["evidence"]), 1)
        self.observe(eid="independent")
        self.now += 1
        self.observe(eid="correlated")
        self.assertEqual(len(self.core.records[ident]["evidence"]), 2)

    def test_support_increases_rule_score(self):
        ident = self.observe()
        before = self.core.records[ident]["confidence"]
        self.now += 60
        self.observe()
        self.assertGreater(self.core.records[ident]["confidence"], before)

    def test_teaching_is_labeled_and_deduplicated(self):
        ident = self.core.teach("This project is called DU3L.")
        self.assertEqual(ident, self.core.teach("This project is called DU3L."))
        row = self.core.records[ident]
        self.assertEqual((row["category"], row["source"], row["origin"]), ("semantic", "explicit teaching", "user"))
        self.assertEqual(row["status"], "confirmed")
        self.assertTrue(row["evidence"])

    def test_correction_replaces_retrieval_and_records_contradiction(self):
        ident = self.core.teach("Project name is oldername.")
        self.core.feedback(ident, "correct", "Project name is newername.")
        self.assertFalse(self.core.retrieve("oldername"))
        self.assertEqual(self.core.retrieve("newername")[0]["status"], "corrected")
        self.assertIn("oldername", self.core.records[ident]["contradictions"][0]["summary"])

    def test_rejection_is_not_retrieved_or_resurrected(self):
        ident = self.recurrent()
        self.core.feedback(ident, "reject")
        self.assertFalse(self.core.retrieve())
        self.assertEqual(self.core.records[ident]["confidence"], 0)
        self.now += 60
        self.observe()
        self.assertEqual(self.core.records[ident]["status"], "rejected")

    def test_own_actions_and_imagination_never_become_evidence(self):
        self.assertIsNone(self.observe(origin="creature"))
        self.assertIsNone(self.observe(origin="imagination"))
        self.assertFalse(self.core.records)

    def test_each_source_is_gated_and_revoke_is_immediate(self):
        for scope in ("interaction", "app_activity", "idle_state"):
            self.policy["sources"][scope] = False
            self.assertIsNone(self.observe("gesture_pet" if scope == "interaction" else "pattern", eid=scope, scope=scope))
        self.assertFalse(self.core.records)

    def test_pause_and_disable_stop_passive_learning(self):
        self.policy["paused"] = True
        self.assertIsNone(self.observe())
        self.policy["paused"] = False
        self.policy["enabled"] = False
        self.assertIsNone(self.observe())
        # Teaching is a deliberate action, still explicitly labeled.
        self.assertIn(self.core.teach("A deliberate lesson."), self.core.records)

    def test_suppression_purges_and_prevents_future_learning(self):
        ident = self.recurrent()
        self.policy["suppressed"] = ["gesture_pet"]
        self.core.consolidate()
        self.assertNotIn(ident, self.core.records)
        self.now += 100
        self.assertIsNone(self.observe())

    def test_context_retrieval_is_relevant_bounded_and_deterministic(self):
        for i in range(10):
            self.core.teach(f"The amber project lesson {i}.")
        self.core.teach("The blue project.")
        rows = self.core.retrieve("amber", limit=3)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all("amber" in r["content"] for r in rows))
        self.assertEqual(rows, self.core.retrieve("amber", limit=3))

    def test_dream_is_separate_and_cannot_be_confirmed(self):
        self.policy["dreams"] = True
        self.core.teach("A little amber star.")
        self.core.teach("A blue ring.")
        ident = self.core.dream()
        self.assertEqual(self.core.records[ident]["status"], "imagined")
        self.assertFalse(any(r["category"] == "dream" for r in self.core.retrieve()))
        with self.assertRaises(ValueError):
            self.core.feedback(ident, "confirm")

    def test_forget_purges_dream_derivatives_and_links(self):
        self.policy["dreams"] = True
        a = self.core.teach("A star.")
        b = self.core.teach("A ring.")
        self.core.relate(a, b)
        dream = self.core.dream()
        self.core.forget(a)
        self.assertNotIn(a, self.core.records)
        self.assertNotIn(dream, self.core.records)
        self.assertEqual(self.core.records[b]["related"], [])

    def test_behavior_feedback_is_bounded_explainable_and_resettable(self):
        ident = self.core.teach("I like your wiggle.", behavior="WIGGLE")
        self.core.feedback(ident, "positive")
        self.assertAlmostEqual(self.core.weights()["WIGGLE"], 1.05)
        self.core.undo_feedback(ident)
        self.assertAlmostEqual(self.core.weights()["WIGGLE"], 1.0)
        for _ in range(30):
            self.core.feedback(ident, "negative")
        self.assertEqual(self.core.weights()["WIGGLE"], 0.5)
        self.policy["behavior_overrides"]["WIGGLE"] = 1.25
        self.assertEqual(self.core.weights()["WIGGLE"], 1.25)
        self.policy["behavior_overrides"] = {}
        self.core.reset_behavior()
        self.assertEqual(self.core.weights()["WIGGLE"], 1.0)

    def test_corrected_and_rejected_preferences_stop_influencing_body(self):
        ident = self.core.teach("A happy hop preference.", behavior="HAPPY_HOP")
        self.core.feedback(ident, "positive")
        self.core.feedback(ident, "correct", "Please ask before hopping.")
        self.assertEqual(self.core.weights()["HAPPY_HOP"], 1.0)
        self.core.feedback(ident, "reject")
        self.assertEqual(self.core.weights()["HAPPY_HOP"], 1.0)

    def test_curiosity_focus_cooldown_budget_and_answers(self):
        ident = self.recurrent()
        self.assertIsNone(self.core.curiosity(blocked=True))
        self.assertIsNotNone(self.core.curiosity())
        self.core.question_response(ident, "shown")
        self.assertIsNone(self.core.curiosity())
        self.core.question_response(ident, "confirm")
        self.assertEqual(self.core.records[ident]["status"], "confirmed")

    def test_repeated_dismissals_suppress_question(self):
        ident = self.recurrent()
        for _ in range(2):
            self.core.question_response(ident, "dismiss")
        self.now += 90000
        self.assertIsNone(self.core.curiosity())

    def test_report_counts_stored_changes_and_links(self):
        self.assertEqual(self.core.report()["total"], 0)
        ident = self.core.teach("A taught lesson.")
        self.assertIn(ident, self.core.report()["groups"]["Confirmed knowledge"])
        self.core.forget(ident)
        self.assertEqual(self.core.report()["total"], 0)

    def test_retention_and_capacity_remove_links(self):
        self.policy["max_records"] = 20
        for i in range(40):
            self.core.teach(f"A lesson number {i}.")
            self.now += 1
        self.assertEqual(len(self.core.records), 20)
        self.now += 366*86400
        self.core.consolidate()
        self.assertFalse(self.core.records)

    def test_graph_small_and_large_collections_have_fixed_render_cap(self):
        for i in range(10):
            self.core.teach(f"Fragment {i}.")
        records = list(self.core.records.values())
        shown, positions, hidden = graph_nodes(records)
        self.assertEqual((len(shown), hidden), (10, 0))
        self.assertEqual(len(set(positions.values())), 10)
        synthetic = [dict(records[0], id=str(i)) for i in range(10000)]
        shown, _, hidden = graph_nodes(synthetic)
        self.assertEqual((len(shown), hidden), (80, 9920))

    def test_invalid_observation_and_unvalidated_behavior_rejected(self):
        with self.assertRaises(ValueError):
            self.core.teach("A command.", behavior="RUN_SHELL")
        with self.assertRaises(ValueError):
            self.observe(key="clipboard")
        with self.assertRaises(ValueError):
            self.core.observe(LearningObservation("nan", float("nan"), "fixture", "x", "test", "interaction"))

    def test_persistence_only_retains_durable_scopes_and_deletes_transactionally(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mind.sqlite3"
            store = DiffyMemoryStore(path)
            core = LearningCore(store, lambda: self.policy, lambda: self.now)
            ident = core.teach("Durable explicit lesson.")
            core.observe(LearningObservation("app", self.now, "Difference Engine", "pattern", "An app changed.", "app_activity"))
            core.save()
            store.close()
            store = DiffyMemoryStore(path)
            try:
                core = LearningCore(store, lambda: self.policy, lambda: self.now)
                self.assertEqual(list(core.records), [ident])
                core.forget(ident)
                core.save()
                self.assertFalse(store.load_learning())
            finally:
                store.close()

    def test_v1_schema_migrates_without_losing_old_memories(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mind.sqlite3"
            store = DiffyMemoryStore(path)
            old_id = store.remember("Existing approved knowledge.")
            store.db.executescript("DROP TABLE learning_records; DROP TABLE learning_state; PRAGMA user_version=1;")
            store.close()
            store = DiffyMemoryStore(path)
            try:
                self.assertEqual(store.memories()[0].id, old_id)
                self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], 2)
                self.assertEqual(store.load_learning(), [])
            finally:
                store.close()

    def test_corrupt_and_future_database_are_preserved_with_session_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mind.sqlite3"
            original = b"not a sqlite database"
            path.write_bytes(original)
            store = DiffyMemoryStore(path)
            self.assertFalse(store.persistent)
            self.assertTrue(store.warning)
            store.close()
            self.assertEqual(path.read_bytes(), original)
            path.unlink()
            db = sqlite3.connect(path)
            db.execute("PRAGMA user_version=999")
            db.close()
            store = DiffyMemoryStore(path)
            self.assertFalse(store.persistent)
            store.close()
            db = sqlite3.connect(path)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 999)
            db.close()

    def test_malformed_learning_rows_are_skipped(self):
        self.store.db.execute("INSERT INTO learning_records VALUES('broken',?)", (json.dumps({"id":"broken"}),))
        core = LearningCore(self.store, lambda: self.policy, lambda: self.now)
        self.assertFalse(core.records)


def settle(runtime, predicate=lambda s: True, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        snapshot = runtime.snapshot()
        if predicate(snapshot):
            return snapshot
        time.sleep(0.01)
    raise AssertionError("Learning worker did not reach expected state: " + runtime.notice)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cfg = Config(str(Path(directory.name) / "config.json"))
        self.cfg.set("learning.enabled", True)
        self.cfg.set("learning.sources.interaction", True)
        self.runtime = LearningRuntime(self.cfg)
        self.addCleanup(self.runtime.close)
        settle(self.runtime, lambda s: "Starting" not in s["warning"])

    def test_worker_teach_correct_forget_and_export_without_llm(self):
        self.runtime.submit("teach", content="A special amber lesson.")
        snapshot = settle(self.runtime, lambda s: len(s["records"]) == 1)
        ident = snapshot["records"][0]["id"]
        self.assertIn("amber", self.runtime.prompt_block("amber"))
        self.runtime.submit("feedback", ident=ident, action="correct", content="A special violet lesson.")
        self.assertNotIn("amber", self.runtime.prompt_block("amber"))
        settle(self.runtime, lambda s: bool(s["records"]) and "violet" in s["records"][0]["content"])
        self.runtime.submit("export")
        export = Path(self.cfg.path).parent / "learning-export.json"
        settle(self.runtime, lambda s: export.exists())
        self.assertEqual(len(json.loads(export.read_text(encoding="utf-8"))["records"]), 1)
        self.runtime.submit("forget", ident=ident)
        self.assertNotIn("violet", self.runtime.prompt_block("violet"))
        settle(self.runtime, lambda s: not s["records"])

    def test_environment_requires_both_existing_and_learning_permissions(self):
        self.cfg.set("learning.sources.app_activity", True)
        decision = dict(source="app_activity", signature="return|app", category="return_visit", fact="An app returned.", action="journal")
        self.assertFalse(self.runtime.difference(decision, time.time()))
        self.cfg.set("diffy.permissions.app_activity", True)
        self.assertTrue(self.runtime.difference(decision, time.time()))
        settle(self.runtime, lambda s: bool(s["records"]))
        self.cfg.set("diffy.permissions.app_activity", False)
        self.runtime.sync_policy()
        self.assertFalse(self.runtime.snapshot()["records"])
        self.assertEqual(self.runtime.prompt_block(), "")

    def test_rejection_immediately_removes_behavior_influence(self):
        self.runtime.submit("teach", content="Wiggle preference.", behavior="WIGGLE")
        row = settle(self.runtime, lambda s: bool(s["records"]))["records"][0]
        self.runtime.submit("feedback", ident=row["id"], action="positive")
        settle(self.runtime, lambda s: self.runtime.weight("WIGGLE") > 1)
        self.runtime.submit("feedback", ident=row["id"], action="reject")
        self.assertEqual(self.runtime.weight("WIGGLE"), 1)

    def test_reduced_or_blocked_events_are_discarded_not_replayed(self):
        self.runtime.submit("teach", content="A lesson to celebrate.")
        settle(self.runtime, lambda s: bool(s["records"]))
        self.assertIsNone(self.runtime.take_event(blocked=True))
        self.assertIsNone(self.runtime.take_event(blocked=False))

    def test_queue_is_bounded_and_does_not_use_database_on_producer(self):
        with patch.object(DiffyMemoryStore, "save_learning", side_effect=lambda records: time.sleep(0.1)):
            t = time.perf_counter()
            for i in range(200):
                self.runtime.interaction("gesture_pet", i, time.time())
            self.assertLess(time.perf_counter() - t, 1)
            self.assertLessEqual(self.runtime._jobs.qsize(), 96)
            self.assertGreater(self.runtime.dropped, 0)

    def test_close_drains_teaching_and_restart_preserves_atomic_store(self):
        self.cfg.set("learning.persist", True)
        self.runtime.sync_policy()
        settle(self.runtime, lambda s: self.runtime._epoch > 0)
        self.runtime.submit("teach", content="Durable shutdown lesson.")
        self.runtime.close()
        reopened = LearningRuntime(self.cfg)
        try:
            snapshot = settle(reopened, lambda s: bool(s["records"]))
            self.assertEqual(snapshot["records"][0]["content"], "Durable shutdown lesson.")
        finally:
            reopened.close()

    def test_streaming_safe_default_and_settings_are_normalized(self):
        self.assertTrue(self.runtime.settings()["streaming_safe"])
        settings = normalize_learning(dict(max_records=10000, cooldown_minutes=-1,
            sources=dict(clipboard=True), behavior_overrides=dict(RUN_SHELL=1, WIGGLE=float("nan"))))
        self.assertEqual(settings["max_records"], 1000)
        self.assertEqual(settings["cooldown_minutes"], 1)
        self.assertNotIn("clipboard", settings["sources"])
        self.assertFalse(settings["behavior_overrides"])


class EmbodimentTests(unittest.TestCase):
    def test_learning_tap_does_not_consume_randomness_or_change_physics(self):
        region = Region([Rect(0, 0, 1920, 1080)])
        a, b = Sim(region, seed=7), Sim(region, seed=7)
        b.brain.learning_capture = True
        for sim in (a, b):
            sim.brain.events.post("gesture_pet", sim.t, source="user")
            for _ in range(60):
                sim.feed_cursor((1100, 700))
                sim.step(1/120)
        np.testing.assert_array_equal(a.body.pos, b.body.pos)
        self.assertEqual(a.rng.bit_generator.state, b.rng.bit_generator.state)
        self.assertFalse(a.brain.learning_events)
        self.assertEqual(b.brain.learning_events[0][1], "gesture_pet")

    def test_behavior_intents_are_finite_bounded_and_cancellable(self):
        bridge = DiffyBehaviorBridge()
        bridge.gain = 0.65
        bridge.preference_provider = lambda intent: 1.5
        self.assertFalse(bridge.request("RUN_SHELL", 0))
        self.assertTrue(bridge.request(AnimationIntent.HAPPY_HOP, 0))
        for t in np.linspace(0, 2, 50):
            self.assertLessEqual(max(abs(v) for v in bridge.drive(t)), 190)
        self.assertEqual(bridge.drive(2), (0, 0))
        bridge.request(AnimationIntent.WIGGLE, 4)
        bridge.cancel()
        self.assertEqual(bridge.drive(4.2), (0, 0))
        bridge.reduced_motion = True
        self.assertFalse(bridge.request(AnimationIntent.WIGGLE, 8))


if __name__ == "__main__":
    unittest.main()
