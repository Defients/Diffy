"""Creation stories — deterministic, honest, never embellished."""

import unittest

from diffy.creature.story import (age_phrase, creation_story,
                                  _inspiration_phrase, _material_phrase,
                                  _motif_phrase)


def _row(**kw):
    base = {"blueprint": "weather_machine",
            "materials": {"shard": 2, "ember": 1},
            "motif": {"type": "arc", "key": None},
            "created": {"t": 1700000100.0, "species": "piv",
                        "bond": 0.4,
                        "inspiration": {"duet": 3, "discovery": 1}}}
    base.update(kw)
    return base


class TestPhrases(unittest.TestCase):
    def test_dominant_inspiration_wins(self):
        self.assertEqual(_inspiration_phrase({"duet": 3, "echo": 1}),
                         "the lines you traded back and forth")

    def test_unknown_kinds_are_silence(self):
        self.assertIsNone(_inspiration_phrase({"placement": 9}))
        self.assertIsNone(_inspiration_phrase({}))

    def test_material_character(self):
        self.assertIn("crystal", _material_phrase({"shard": 3}) or "")
        self.assertIn("warm", _material_phrase({"shard": 1,
                                                "ember": 2}) or "")
        self.assertIn("soft", _material_phrase({"silk": 2,
                                                "shard": 1}) or "")

    def test_traded_motif_is_the_line(self):
        self.assertEqual(_motif_phrase({"type": "traded", "key": "m_x"}),
                         "carrying a line your hand once drew")


class TestStory(unittest.TestCase):
    def test_full_story_composes(self):
        row = _row()
        story = creation_story(row, creature_name="Momo",
                               adoption_t=1700000000.0)
        self.assertIn("Momo the piv", story)
        self.assertIn("first day", story)
        self.assertIn("lines you traded", story)
        self.assertIn("crystal", story)     # shard majority of 2/3

    def test_deterministic(self):
        row = _row()
        a = creation_story(row, creature_name="Momo")
        b = creation_story(row, creature_name="Momo")
        self.assertEqual(a, b)

    def test_no_record_is_silence(self):
        # the pre-VITATRIX machine migrated without a creation record:
        # the honest telling is no story at all
        row = _row(created={})
        self.assertIsNone(creation_story(row, creature_name="Momo"))

    def test_nothing_invented(self):
        # no inspiration record: the why is simply absent, never filled
        row = _row()
        row["created"]["inspiration"] = {}
        story = creation_story(row, creature_name="Momo")
        self.assertNotIn("after", story)
        self.assertIn("Momo", story)

    def test_traded_motif_story(self):
        row = _row(motif={"type": "traded", "key": "m_ab12"})
        story = creation_story(row, creature_name="Momo")
        self.assertIn("line your hand once drew", story)

    def test_no_names_or_content_leak(self):
        # the story must never carry titles, content, or coordinates —
        # kinds only. Even if the record is corrupted with junk keys.
        row = _row()
        row["created"]["inspiration"]["user typed secret"] = 5
        story = creation_story(row, creature_name="Momo")
        self.assertNotIn("secret", story)


class TestAge(unittest.TestCase):
    def test_age_phrases(self):
        t0 = 1700000000.0
        self.assertEqual(age_phrase(t0, t0 + 100), "made today")
        self.assertEqual(age_phrase(t0, t0 + 86400), "a day old")
        self.assertEqual(age_phrase(t0, t0 + 3 * 86400), "3 days old")
        self.assertEqual(age_phrase(t0, t0 + 45 * 86400), "1 month old")

    def test_missing_times_are_none(self):
        self.assertIsNone(age_phrase(None, 100))
        self.assertIsNone(age_phrase(100, 50))


if __name__ == "__main__":
    unittest.main()
