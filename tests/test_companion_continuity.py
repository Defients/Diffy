"""Defster is a private name for the original dot. Reload after each decision."""
from __future__ import annotations

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

from diffy.config import Config
from diffy.creature.identity import CreatureIdentity
from diffy.creature.profile import life_snapshot, local_answer, recollection
from diffy.experience.store import ExperienceBook


class Life(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = Config(str(self.root / "config.json"))
        self.cr = CreatureIdentity(str(self.root / "creature.json"))
        self.xp = ExperienceBook(str(self.root / "experience.json"))

    def reload(self):
        return CreatureIdentity(self.cr.path)

    def test_existing_dot_keeps_age_and_history(self):
        self.cr.born -= 6 * 86400
        initial = self.cr.cid, self.cr.seed, self.cr.born
        self.xp.note("duet")
        self.xp.flush()
        for change in (lambda c: c.rename("First"), lambda c: c.adopt("piv"),
                       lambda c: c.rename("  Defster  ")):
            self.assertTrue(self.cr.commit(change))
            self.cr = self.reload()
            self.assertEqual(initial, (self.cr.cid, self.cr.seed, self.cr.born))
        self.assertFalse(self.cr.commit(lambda c: c.adopt("glim")))
        self.assertFalse(self.cr.commit(lambda c: c.rename("\u202eBAD")))
        profile = life_snapshot(self.cr, ExperienceBook(self.xp.path), {}, self.cfg)
        self.assertEqual(local_answer("Who are you?", profile), "I’m Defster, a Piv.")
        self.assertEqual(profile["days_together"], 6)
        self.assertIn("duet", local_answer("Hey Defster, what do you remember about us?", profile))
        self.assertNotIn(self.cr.cid, str(profile))

    def test_foreign_and_malformed_forms_cannot_confer_consent(self):
        self.cr.adopt("que")
        for key in ("piv.lumen", "que.unknown", "que_legacy", ["que.edge"], None):
            with self.subTest(key=key):
                row = self.cr.to_dict()
                row["evolution"].update(branch=key, attained=[key], pending=key)
                Path(self.cr.path).write_text(json.dumps(row))
                obj = self.reload()
                self.assertFalse(obj.evolution.get("pending"))
                if key != "que_legacy":
                    self.assertFalse(obj.evolution.get("branch"))
                    self.assertFalse(obj.evolution["attained"])
                self.assertFalse(obj.complete_evolution("piv.lumen"))

    def test_permitted_profile_uses_counts_without_raw_references(self):
        self.xp.set_permissions({"curiosity.enabled": True, "learning.enabled": True})
        self.xp.note("discovery")
        self.xp.note("dream_woven")
        self.xp.note("duet", refs={"motif": "SHAPE_SECRET"})
        self.xp.note("keepsake")
        self.cfg.set("curiosity.enabled", False)
        self.cfg.set("den.enabled", True)
        den = {"keepsakes": [{"kind": "duet"}, {"kind": "discovery"}]}
        life = life_snapshot(self.cr, self.xp, den, self.cfg)
        self.assertNotIn("discovery", life["shared"])
        self.assertNotIn("dream_woven", life["shared"])
        self.assertNotIn("SHAPE_SECRET", str(life))
        self.assertIn("keepsake", local_answer("Do you remember our first duet?", life))
        self.assertEqual(life["kept_moments"], ["duet"])
        self.assertIn("expressiveness", life["tendencies"])
        self.xp.reset_drift()
        self.assertEqual(life_snapshot(self.cr, self.xp, den, self.cfg)["tendencies"], {})
        self.cfg.set("experience.enabled", False)
        self.assertNotIn("duet", recollection(life_snapshot(self.cr, self.xp, den, self.cfg)))

    def test_missing_first_invention_never_replaced_with_a_newer_one(self):
        self.cfg.set("den.enabled", True)
        self.xp.note("invention")
        self.xp.note("invention")
        den = {"inventions": [{"made": True, "blueprint": "weather_machine"}]}
        profile = life_snapshot(self.cr, self.xp, den, self.cfg)
        self.assertIn("don’t have a record", local_answer("What did you make first?", profile))
        self.assertIn("weather machine", local_answer("What did you make last?", profile))
        self.assertNotIn("Zi", local_answer("Who helped you?", profile))
        self.xp.forget()
        self.assertNotIn("latest_creation", life_snapshot(self.cr, self.xp, den, self.cfg))


@unittest.skipUnless(sys.platform == "win32", "Windows application")
class OwnerChoices(unittest.TestCase):
    def setUp(self):
        from diffy.app import DiffyApp
        from diffy.ui.settings_bridge import SettingsBridge
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = Config(str(self.root / "config.json"))
        self.app = DiffyApp(self.cfg, use_tray=False)
        self.app.bridge = SettingsBridge(self.app)
        self.app.creature = self.cr = CreatureIdentity(str(self.root / "creature.json"))
        self.app.experience = self.xp = ExperienceBook(str(self.root / "experience.json"))
        self.bridge = self.app.bridge
        self.assertTrue(self.bridge.rename_companion("Defster"))

    def saved(self):
        return CreatureIdentity(self.cr.path)

    def fault(self):
        return patch("diffy.creature.identity.atomic_json", side_effect=OSError("write failed"))

    def test_failed_rename_and_adoption_leave_no_false_milestone(self):
        self.cfg.set("den.form", "glim")
        with self.fault():
            self.assertFalse(self.bridge.rename_companion("Wrong"))
            self.assertFalse(self.app.adopt_species("piv"))
        self.assertFalse(self.app.rename_companion(" "))
        self.assertFalse(self.app.rename_companion("x" * 25))
        self.assertFalse(self.cr.adopted)
        self.assertFalse(self.saved().adopted)
        self.assertEqual(self.cr.name, "Defster")
        self.assertEqual(self.cfg.get("den.form"), "glim")
        self.assertEqual(self.xp.count("adopted"), 0)
        self.assertTrue(self.app.adopt_species("piv"))
        self.assertFalse(self.app.adopt_species("piv"))
        self.assertEqual(self.saved().cid, self.cr.cid)
        self.assertEqual(self.saved().species, "piv")
        self.assertIsNone(self.cfg.get("den.form"))
        self.assertEqual(ExperienceBook(self.xp.path).count("adopted"), 1)

    def test_immediate_growth_decisions_and_retries_through_the_nest_bridge(self):
        self.assertTrue(self.app.adopt_species("piv"))
        form = "piv.lumen"
        self.app._evolution_assessment = lambda: {"ripe": True, "branch": form}
        with self.fault():
            self.assertFalse(self.bridge.consent_evolution(form))
        self.assertIsNone(self.saved().evolution.get("pending"))
        self.assertTrue(self.bridge.consent_evolution(form))
        self.assertEqual(self.saved().evolution["pending"], form)
        with self.fault():
            self.assertFalse(self.bridge.decline_evolution())
        self.assertTrue(self.app._identity_error)
        rt = Mock(state="home", ceremony=None)
        self.app._owner_present = lambda: True
        self.app._maybe_ceremony(rt)
        rt.begin_ceremony.assert_not_called()
        self.assertFalse(self.app._evolution_reform(form))
        self.assertTrue(self.bridge.decline_evolution())
        self.assertIsNone(self.saved().evolution.get("pending"))
        self.assertFalse(self.app._evolution_reform(form))
        self.assertTrue(self.bridge.consent_evolution(form))
        with self.fault():
            self.assertFalse(self.app._evolution_reform(form))
        self.assertFalse(self.saved().evolution["attained"])
        self.assertEqual(self.xp.count("evolution"), 0)
        self.assertTrue(self.bridge.decline_evolution())
        self.assertTrue(self.bridge.consent_evolution(form))
        self.assertTrue(self.app._evolution_reform(form))
        self.assertEqual(self.saved().evolution["branch"], form)
        self.assertEqual(self.app.companion_profile()["form"], "Pyrel")
        self.assertFalse(self.app.evolution_state()["ripe"])
        with self.fault():
            self.assertFalse(self.bridge.express_form(None))
        self.assertEqual(self.cr.evolution["branch"], form)
        self.assertTrue(self.bridge.express_form(None))
        self.assertIsNone(self.saved().evolution.get("branch"))
        self.assertEqual(self.saved().evolution["attained"], [form])
        self.assertTrue(self.bridge.express_form(form))
        self.assertEqual(self.saved().cid, self.cr.cid)
        self.assertEqual(ExperienceBook(self.xp.path).count("evolution"), 1)

    def den(self):
        from diffy.den.runtime import DenRuntime
        from diffy.den.store import DenStore
        from diffy.sim.region import Rect, Region
        self.cfg.set("den.enabled", True)
        self.cfg.set("den.expeditions", True)
        self.app.region = Region([Rect(0, 0, 1920, 1080)])
        self.app.den = rt = DenRuntime(DenStore(str(self.root / "den.json")))
        rt.enabled = True
        rt.set_species_provider(lambda: self.cr.species)
        self.app._expedition_last = self.app._expedition_eval_next = 0
        return rt

    def test_stale_invitation_cannot_choose_or_postpone_a_later_meeting(self):
        from diffy.ui.den_chooser import DenChooser
        rt = self.den()
        rt.open(None, self.app.region, self.app.region.rects)
        rt.chooser_requested = True
        old = DenChooser(None, self.bridge)
        old._invitation = self.bridge.meeting_token()
        self.assertTrue(old._current())
        rt.replay_meet()
        rt.chooser_requested = True
        self.assertFalse(old._current())
        old._not_yet()
        self.assertTrue(rt.chooser_requested)
        self.app.set_den_enabled(False)
        self.assertFalse(self.bridge.adopt_species("glim"))

    def test_disable_from_closed_meeting_or_recall_guards_even_idle_restart(self):
        for state in ("closed", "meet", "recall", "home"):
            with self.subTest(state=state):
                rt = self.den()
                if state != "closed":
                    rt.open(None, self.app.region, self.app.region.rects)
                    rt.state = state
                self.cfg.set("den.open", True)
                self.app.set_den_enabled(False)
                self.assertFalse(rt.enabled)
                self.assertEqual(rt.state, "closed")
                self.assertFalse(Config(self.cfg.path).get("den.open"))
                self.assertFalse(Config(self.cfg.path).get("den.enabled"))
                self.cr.adopt("piv")
                self.xp.note("duet")
                with patch("diffy.app.idle_seconds", return_value=1000), patch.object(rt, "expedition") as trip:
                    self.app._maybe_expedition(999, rt)
                    trip.assert_not_called()

    def test_reload_uses_saved_inspiration_empty_bench_restock_and_cooldown(self):
        self.app.adopt_species("piv")
        rt = self.den()
        rt.open(None, self.app.region, self.app.region.rects)
        for _ in range(4):
            self.xp.note("duet")
        key = self.xp.note_motif([(x/10, .5) for x in range(10)])
        self.assertEqual(self.app._motif_points_for(key), self.xp.motif(key))
        made = rt.toy.assemble("weather_machine", motif={"type": "traded", "key": key},
                               created={"species": "piv", "t": time.time(), "assisted_by": "zi",
                                        "inspiration": dict(self.xp.counts)})
        self.assertIsNotNone(made)
        self.xp.note("invention")
        rt.close(None)
        for stocked in (True, False):
            rt = self.den()
            self.assertIsNone(rt.toy)
            if stocked:
                rt.world["toy"]["pieces"] = [{}, {}, {}]
            rt.world["toy"]["inventions"][0]["created"]["t"] -= 6000
            with patch("diffy.app.idle_seconds", return_value=960):
                self.app._maybe_expedition(100, rt)
            self.assertEqual(rt.state, "closed")
        for _ in range(4):
            self.xp.note("duet")
        rt = self.den()
        with patch("diffy.app.idle_seconds", return_value=960):
            self.app._maybe_expedition(150, rt)
            self.assertEqual(rt.state, "closed")
            rt.world["toy"]["inventions"][0]["created"]["t"] -= 6000
            self.app._maybe_expedition(160, rt)
        self.assertEqual(rt.state, "recall")
        self.assertGreaterEqual(len(rt.toy.pieces), 3)
        self.assertEqual(self.app.companion_profile()["first_creation"]["helper"], "Zi")
        self.assertTrue(self.app._creation_plan(rt.toy))
        self.app.set_den_enabled(False)
        self.assertNotIn("first_creation", self.app.companion_profile())
        self.app.set_den_enabled(True)
        self.assertTrue(self.app.companion_profile()["first_creation"]["traded_line"])
        self.app.forget_experience()
        self.assertNotIn("first_creation", self.app.companion_profile())
        self.assertIsNone(self.app._motif_points_for(key))

