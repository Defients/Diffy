"""V1.3 P0 — adversarial preset-store security tests.

Preset IDs are the only externally-controlled value that reaches filesystem
paths (``<user_dir>/<id>.json``). These tests prove that hostile IDs —
traversal, absolute paths, NTFS streams, reserved device names, encoding
tricks — can never write, read, or delete outside the preset store, and that
deeply nested or oversized payloads are rejected before doing real work.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from zwoop.trails import (
    BUNDLED_PRESETS,
    PresetStore,
    is_valid_preset_id,
    normalize_preset_id,
    validate_preset_dict,
    validate_trails_config,
)
from zwoop.trails.schema import MAX_JSON_DEPTH, MAX_PAYLOAD_BYTES, ValidationError, ensure_json_depth


# Representative hostile IDs: traversal, separators, drive paths, NTFS
# alternate-data-stream syntax, Windows device names, dotfiles, trailing
# punctuation that Windows strips silently, and Unicode tricks.
HOSTILE_IDS = [
    "..\\..\\..\\evil",
    "../../etc/passwd",
    "..\\",
    "..",
    ".",
    "a/b",
    "a\\b",
    "C:\\Windows\\evil",
    "C:/Windows/evil",
    "\\\\server\\share\\evil",
    "x:stream",          # NTFS ADS syntax
    "preset.json:evil",
    "con", "CON", "Con",
    "aux", "nul", "prn",
    "com1", "COM9", "lpt1", "lpt9",
    ".hidden",
    "trail.",
    "a<b>c",
    'a"b',
    "a|b",
    "a?b",
    "a*b",
    "évil",              # non-ASCII
    "日本語",
    "x" * 200,           # over-length
]

# IDs that are not charset-valid but are *made safe* by stripping/normalizing
# before validation — the store accepts these under a different slug.
NORMALIZED_OK_IDS = ["trail ", "", "My Cool Preset", "Ünïcode ✦ Trail"]


def _valid_preset(pid: str, name: str = "Hostile") -> dict:
    p = json.loads(json.dumps(BUNDLED_PRESETS["nebula_silk"]))
    p["id"] = pid
    p["name"] = name
    return p


def _all_files(root: str) -> set[str]:
    out = set()
    for base, _dirs, files in os.walk(root):
        for f in files:
            out.add(os.path.join(base, f))
    return out


class TestPresetIdValidation(unittest.TestCase):
    """ID grammar: strict rejection vs deterministic normalization."""

    def test_hostile_ids_rejected_in_strict_mode(self):
        for bad in HOSTILE_IDS:
            with self.subTest(pid=bad):
                self.assertFalse(is_valid_preset_id(bad), f"{bad!r} considered valid")
                with self.assertRaises(ValidationError):
                    validate_preset_dict(_valid_preset(bad), strict=True)

    def test_bundled_ids_are_all_valid(self):
        for pid in BUNDLED_PRESETS:
            self.assertTrue(is_valid_preset_id(pid), f"bundled id {pid!r} invalid")

    def test_normalize_is_safe_deterministic_idempotent(self):
        for raw in HOSTILE_IDS + NORMALIZED_OK_IDS + ["nebula_silk", "a-b_c1"]:
            with self.subTest(raw=raw):
                s = normalize_preset_id(raw)
                self.assertTrue(is_valid_preset_id(s), f"{raw!r} -> unsafe {s!r}")
                self.assertEqual(s, normalize_preset_id(raw))
                self.assertEqual(s, normalize_preset_id(s))

    def test_normalize_reserved_names(self):
        self.assertEqual(normalize_preset_id("con"), "z_con")
        self.assertEqual(normalize_preset_id("AUX"), "z_aux")
        self.assertEqual(normalize_preset_id("lpt3"), "z_lpt3")

    def test_normalize_typical_names(self):
        self.assertEqual(normalize_preset_id("My Cool Preset"), "my_cool_preset")
        self.assertEqual(normalize_preset_id("Nebula Silk!!"), "nebula_silk")
        self.assertEqual(normalize_preset_id(""), "custom_preset")

    def test_nonstrict_validation_normalizes_id(self):
        p = validate_preset_dict(_valid_preset("..\\sneaky"), strict=False)
        self.assertTrue(is_valid_preset_id(p["id"]))
        self.assertNotIn("..", p["id"])


class TestStorePathContainment(unittest.TestCase):
    """Store-level: no ID can produce a path outside user_dir."""

    def test_preset_path_rejects_hostile_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = PresetStore(user_dir=tmp)
            for bad in HOSTILE_IDS:
                with self.subTest(pid=bad):
                    with self.assertRaises(ValidationError):
                        store._preset_path(bad)

    def test_save_custom_with_hostile_id_stays_inside(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = tempfile.mkdtemp()
            try:
                store = PresetStore(user_dir=tmp)
                before = _all_files(parent)
                for bad in HOSTILE_IDS + NORMALIZED_OK_IDS:
                    try:
                        saved = store.save_custom(_valid_preset(bad))
                    except ValidationError:
                        # Empty-name-style failures are acceptable too — the
                        # invariant is that nothing was written outside tmp.
                        continue
                    self.assertTrue(is_valid_preset_id(saved["id"]))
                    path = store._preset_path(saved["id"])
                    self.assertTrue(
                        os.path.realpath(path).startswith(os.path.realpath(tmp)))
                    self.assertTrue(os.path.isfile(path), f"missing {path}")
                self.assertEqual(before, _all_files(parent),
                                 "write escaped the preset store")
            finally:
                import shutil
                shutil.rmtree(parent, ignore_errors=True)

    def test_import_file_rejects_hostile_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = PresetStore(user_dir=tmp)
            evil_path = os.path.join(tmp, "..", "evil.json")
            with open(os.path.abspath(evil_path), "w", encoding="utf-8") as f:
                json.dump(_valid_preset("..\\..\\payload"), f)
            with self.assertRaises(ValidationError):
                store.import_file(os.path.abspath(evil_path))
            # and nothing persisted
            self.assertEqual(len(store._user_presets), 0)

    def test_delete_custom_cannot_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = PresetStore(user_dir=tmp)
            victim = os.path.join(os.path.dirname(tmp), "victim.json")
            with open(victim, "w", encoding="utf-8") as f:
                f.write("{}")
            try:
                for bad in ("..\\victim", "..\\..\\victim", "..\\victim.json"):
                    with self.assertRaises(ValidationError):
                        store.delete_custom(bad)
                self.assertTrue(os.path.isfile(victim), "victim file deleted!")
            finally:
                os.remove(victim)

    def test_hostile_file_on_disk_loads_under_normalized_id(self):
        """A hand-planted preset file with a hostile JSON id cannot escape."""
        with tempfile.TemporaryDirectory() as tmp:
            outside_dir = tempfile.mkdtemp()
            try:
                hostile = _valid_preset("..\\..\\outside_marker")
                with open(os.path.join(tmp, "planted.json"), "w", encoding="utf-8") as f:
                    json.dump(hostile, f)
                before = _all_files(outside_dir)
                store = PresetStore(user_dir=tmp)
                store.reload_user_presets()
                for pid in store._user_presets:
                    self.assertTrue(is_valid_preset_id(pid))
                self.assertEqual(before, _all_files(outside_dir))
            finally:
                import shutil
                shutil.rmtree(outside_dir, ignore_errors=True)

    def test_unique_id_always_produces_safe_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = PresetStore(user_dir=tmp)
            for raw in ("..\\evil", "My Preset!", "con", "", "Ünïcode ✦ Trail"):
                uid = store.unique_id(raw)
                self.assertTrue(is_valid_preset_id(uid), f"{raw!r} -> {uid!r}")


class TestPayloadBounds(unittest.TestCase):
    """Size and nesting depth limits — the parser must not do unbounded work."""

    def test_oversized_file_rejected_by_bounded_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = PresetStore(user_dir=tmp)
            big = os.path.join(tmp, "big.json")
            with open(big, "wb") as f:
                f.write(b'{"id": "x", ' + b" " * (MAX_PAYLOAD_BYTES + 1))
            with self.assertRaises(ValidationError):
                store.import_file(big)

    def test_deeply_nested_json_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = PresetStore(user_dir=tmp)
            depth = MAX_JSON_DEPTH + 40
            obj = json.loads("[" * depth + "1" + "]" * depth)
            with self.assertRaises(ValidationError):
                ensure_json_depth(obj)
            deep = os.path.join(tmp, "deep.json")
            with open(deep, "w", encoding="utf-8") as f:
                json.dump({"id": "deep", "name": "Deep", "layers": obj}, f)
            with self.assertRaises(ValidationError):
                store.import_file(deep)

    def test_legitimate_depth_accepted(self):
        ensure_json_depth(BUNDLED_PRESETS["nebula_silk"])  # must not raise

    def test_symlinked_preset_files_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            secret_dir = tempfile.mkdtemp()
            try:
                secret = os.path.join(secret_dir, "secret.json")
                with open(secret, "w", encoding="utf-8") as f:
                    json.dump(_valid_preset("leaked"), f)
                link = os.path.join(tmp, "leaked.json")
                try:
                    os.symlink(secret, link)
                except (OSError, NotImplementedError):
                    self.skipTest("symlinks unavailable in this environment")
                store = PresetStore(user_dir=tmp)
                self.assertNotIn("leaked", store._user_presets)
            finally:
                import shutil
                shutil.rmtree(secret_dir, ignore_errors=True)


class TestConfigSideNormalization(unittest.TestCase):
    """Hand-edited config values normalize to the same slug the store uses."""

    def test_active_preset_favorites_and_recents_normalized(self):
        cfg = validate_trails_config({
            "enabled": True,
            "active_preset": "..\\evil",
            "favorites": ["nebula_silk", "CON", "My Trail"],
            "recent_presets": ["../../x", "stardust"],
        })
        self.assertTrue(is_valid_preset_id(cfg["active_preset"]))
        self.assertNotIn("..", cfg["active_preset"])
        for fid in cfg["favorites"] + cfg["recent_presets"]:
            self.assertTrue(is_valid_preset_id(fid), fid)
        self.assertIn("z_con", cfg["favorites"])
        self.assertIn("my_trail", cfg["favorites"])

    def test_custom_working_id_normalized_consistently(self):
        raw = _valid_preset("My Fancy Trail")
        cfg = validate_trails_config({"enabled": True, "custom_working": raw})
        self.assertEqual(cfg["custom_working"]["id"], "my_fancy_trail")


if __name__ == "__main__":
    unittest.main()
