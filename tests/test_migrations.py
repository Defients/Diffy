"""VITATRIX Phase 0 — the versioned migration framework.

The framework is proven here against synthetic stores; real stores
adopt it only when an actual schema change arrives (amendment 5).
Invariants under test: ordered chain walking, atomic once-only
write-back, backup preservation, abort-on-break with the original
payload untouched, downgrade pass-through, and never raising.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffy.migrations import (
    backup_path, load_migrated, migrate_payload, schema_of)


def _migrations():
    """A synthetic 1 -> 2 -> 3 chain with observable effects."""
    def one_to_two(data):
        out = dict(data)
        out["renamed"] = out.pop("old_field", None)
        return out

    def two_to_three(data):
        out = dict(data)
        out["entries"] = [str(e) for e in out.get("entries", [])]
        out["three"] = True
        return out

    return {1: one_to_two, 2: two_to_three}


class TestSchemaOf(unittest.TestCase):
    def test_missing_and_malformed_mean_baseline(self):
        self.assertEqual(schema_of({}), 1)
        self.assertEqual(schema_of({"schema": "junk"}), 1)
        self.assertEqual(schema_of({"schema": 0}), 1)
        self.assertEqual(schema_of({"schema": -4}), 1)
        self.assertEqual(schema_of(None), 1)

    def test_valid_reads(self):
        self.assertEqual(schema_of({"schema": 3}), 3)


class TestMigratePayload(unittest.TestCase):
    def test_walks_chain_in_order(self):
        data = {"schema": 1, "old_field": "x", "entries": [1, 2]}
        out, info = migrate_payload(data, 3, _migrations())
        self.assertTrue(info["ok"])
        self.assertEqual(info["steps"], 2)
        self.assertEqual(info["from"], 1)
        self.assertEqual(info["to"], 3)
        self.assertEqual(out["schema"], 3)
        self.assertEqual(out["renamed"], "x")
        self.assertNotIn("old_field", out)
        self.assertEqual(out["entries"], ["1", "2"])
        self.assertTrue(out["three"])

    def test_current_version_passes_through(self):
        data = {"schema": 3, "entries": []}
        out, info = migrate_payload(data, 3, _migrations())
        self.assertIs(out, data)
        self.assertEqual(info["steps"], 0)

    def test_newer_version_passes_through_untouched(self):
        # a downgrade: the file knows things this build doesn't. Leave
        # it alone entirely — normalization copes, and the newer stamp
        # survives so a later upgrade can migrate it properly.
        data = {"schema": 9, "future": {"deep": True}}
        out, info = migrate_payload(data, 3, _migrations())
        self.assertIs(out, data)
        self.assertEqual(info["steps"], 0)
        self.assertEqual(out["schema"], 9)

    def test_missing_link_aborts_with_original(self):
        data = {"schema": 1, "old_field": "x"}
        out, info = migrate_payload(data, 3, {2: lambda d: dict(d)})
        self.assertFalse(info["ok"])
        self.assertEqual(info["error"], "missing_migration_1")
        self.assertIs(out, data)  # the ORIGINAL — never half-migrated

    def test_raising_step_aborts_with_original(self):
        def bad(data):
            raise RuntimeError("boom")
        data = {"schema": 1, "old_field": "x"}
        out, info = migrate_payload(data, 2, {1: bad})
        self.assertFalse(info["ok"])
        self.assertIn("migration_1_raised", info["error"])
        self.assertIs(out, data)

    def test_non_dict_step_aborts(self):
        data = {"schema": 1}
        out, info = migrate_payload(data, 2, {1: lambda d: ["not", "a", "dict"]})
        self.assertFalse(info["ok"])
        self.assertIs(out, data)

    def test_step_may_mutate_schema_but_framework_restamps(self):
        # a sloppy migrator writing the wrong schema version is
        # corrected — the framework owns the stamp
        out, info = migrate_payload({"schema": 1}, 2,
                                    {1: lambda d: dict(d, schema=99)})
        self.assertTrue(info["ok"])
        self.assertEqual(out["schema"], 2)


class TestLoadMigrated(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="diffy_mig_test_")
        self.path = os.path.join(self.dir, "store.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _write(self, payload):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)

    def test_missing_file_is_empty_not_error(self):
        data, info = load_migrated(self.path, 3, _migrations())
        self.assertEqual(data, {})
        self.assertTrue(info["ok"])
        self.assertFalse(info["written"])

    def test_migration_writes_back_once_with_backup(self):
        self._write({"schema": 1, "old_field": "kept", "entries": [7]})
        data, info = load_migrated(self.path, 3, _migrations())
        self.assertTrue(info["ok"])
        self.assertTrue(info["written"])
        self.assertEqual(data["renamed"], "kept")
        self.assertEqual(data["entries"], ["7"])
        # on disk: the migrated payload at schema 3
        with open(self.path, encoding="utf-8") as fh:
            on_disk = json.load(fh)
        self.assertEqual(on_disk["schema"], 3)
        self.assertEqual(on_disk["renamed"], "kept")
        # and the original survives beside it
        bpath = backup_path(self.path, 1)
        self.assertTrue(os.path.exists(bpath))
        with open(bpath, encoding="utf-8") as fh:
            backup = json.load(fh)
        self.assertEqual(backup["schema"], 1)
        self.assertEqual(backup["old_field"], "kept")

    def test_second_load_is_a_noop(self):
        self._write({"schema": 1, "old_field": "x"})
        load_migrated(self.path, 3, _migrations())
        data, info = load_migrated(self.path, 3, _migrations())
        self.assertEqual(info["steps"], 0)
        self.assertFalse(info["written"])

    def test_backup_never_overwritten(self):
        # an older backup from a previous migration survives a later one
        self._write({"schema": 1, "old_field": "original"})
        load_migrated(self.path, 2, {1: lambda d: dict(d, stepped=True)})
        bpath = backup_path(self.path, 1)
        with open(bpath, encoding="utf-8") as fh:
            first_backup = json.load(fh)
        self.assertEqual(first_backup["old_field"], "original")
        # simulate the file somehow back at v1 content again, then a
        # second migration attempt — the v1 backup must not be replaced
        self._write({"schema": 1, "old_field": "rewritten"})
        load_migrated(self.path, 2, {1: lambda d: dict(d, stepped=True)})
        with open(bpath, encoding="utf-8") as fh:
            still = json.load(fh)
        self.assertEqual(still["old_field"], "original")

    def test_corrupt_file_quarantined_not_migrated(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("{not json at all")
        data, info = load_migrated(self.path, 3, _migrations())
        self.assertEqual(data, {})
        self.assertFalse(info["written"])
        self.assertTrue(os.path.exists(self.path + ".unreadable"))

    def test_broken_chain_leaves_file_untouched(self):
        self._write({"schema": 1, "old_field": "safe"})
        data, info = load_migrated(self.path, 3, {})
        self.assertFalse(info["ok"])
        self.assertFalse(info["written"])
        with open(self.path, encoding="utf-8") as fh:
            on_disk = json.load(fh)
        self.assertEqual(on_disk, {"schema": 1, "old_field": "safe"})


if __name__ == "__main__":
    unittest.main()
