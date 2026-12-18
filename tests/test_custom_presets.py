# -*- coding: utf-8 -*-
"""Unit tests for user-defined preset storage (no hardware, no Tk)."""

from __future__ import annotations

import json
import shutil
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from asusfan.curves import FanCurve  # noqa: E402
from asusfan.custom_presets import (  # noqa: E402
    MAX_CUSTOM_PRESETS,
    MAX_NAME_LENGTH,
    CustomPresetError,
    CustomPresetStore,
)
from asusfan.presets import PRESETS  # noqa: E402

TEST_TMP_ROOT = ROOT / ".test_tmp"
TEST_TMP_ROOT.mkdir(exist_ok=True)

CPU_A = PRESETS["quiet"].cpu
GPU_A = PRESETS["quiet"].gpu
CPU_B = PRESETS["balanced"].cpu
GPU_B = PRESETS["balanced"].gpu


class CustomPresetStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = TEST_TMP_ROOT / ("presets_" + uuid.uuid4().hex[:12])
        self.tmp_dir.mkdir(parents=True, exist_ok=False)
        self.path = self.tmp_dir / "custom_presets.json"
        self.store = CustomPresetStore(self.path)

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_add_reload_update_delete(self):
        added = self.store.add("我的游戏", CPU_A, GPU_A)
        self.assertEqual(added.name, "我的游戏")
        self.assertTrue(self.path.exists())
        reloaded = CustomPresetStore(self.path)
        self.assertIsNone(reloaded.load_error)
        self.assertEqual(len(reloaded.presets), 1)
        loaded = reloaded.get(added.id)
        self.assertIsNotNone(loaded)
        assert loaded is not None
        self.assertEqual(loaded.cpu, CPU_A)
        self.assertEqual(loaded.gpu, GPU_A)

        updated = reloaded.update(added.id, CPU_B, GPU_B)
        self.assertEqual(updated.id, added.id)
        self.assertEqual(updated.name, "我的游戏")
        self.assertEqual(updated.cpu, CPU_B)
        reloaded_again = CustomPresetStore(self.path)
        self.assertEqual(reloaded_again.get(added.id).cpu, CPU_B)

        self.assertTrue(reloaded_again.delete(added.id))
        self.assertFalse(reloaded_again.delete(added.id))
        self.assertEqual(CustomPresetStore(self.path).presets, [])

    def test_names_are_normalized_and_controlled(self):
        preset = self.store.add("  夜  间\t模式  ", CPU_A, GPU_A)
        self.assertEqual(preset.name, "夜 间 模式")
        with self.assertRaises(CustomPresetError):
            self.store.add("夜 间 模式", CPU_B, GPU_B)  # duplicate (normalized)
        with self.assertRaises(CustomPresetError):
            self.store.add("   ", CPU_B, GPU_B)
        with self.assertRaises(CustomPresetError):
            self.store.add(None, CPU_B, GPU_B)  # type: ignore[arg-type]
        with self.assertRaises(CustomPresetError):
            self.store.add("x" * (MAX_NAME_LENGTH + 1), CPU_B, GPU_B)
        for reserved in ("安静", "均衡", "性能", "最大", "quiet", "BALANCED"):
            with self.assertRaises(CustomPresetError):
                self.store.add(reserved, CPU_B, GPU_B)
        # Same name with different case is rejected for custom presets too.
        self.store.add("Night Mode", CPU_B, GPU_B)
        with self.assertRaises(CustomPresetError):
            self.store.add("night mode", CPU_A, GPU_A)

    def test_invalid_curves_are_rejected_and_nothing_is_saved(self):
        bad = FanCurve((50, 55, 60, 65, 70, 75, 82, 95), (20, 21, 22, 24, 28, 36, 60, 100))
        for cpu, gpu in ((bad, GPU_A), (CPU_A, bad)):
            with self.assertRaises(CustomPresetError):
                self.store.add("坏曲线", cpu, gpu)
        self.assertEqual(self.store.presets, [])
        self.assertFalse(self.path.exists())

    def test_maximum_number_of_presets(self):
        for i in range(MAX_CUSTOM_PRESETS):
            self.store.add(f"P{i}", CPU_A, GPU_A)
        self.assertEqual(len(self.store.presets), MAX_CUSTOM_PRESETS)
        with self.assertRaises(CustomPresetError):
            self.store.add("one too many", CPU_A, GPU_A)
        self.assertEqual(len(self.store.presets), MAX_CUSTOM_PRESETS)

    def test_corrupt_file_reports_error_and_can_recover(self):
        self.path.write_text("{not valid json", encoding="utf-8")
        store = CustomPresetStore(self.path)
        self.assertEqual(store.presets, [])
        self.assertIsNotNone(store.load_error)
        self.assertIn("无法读取", store.load_error or "")
        preset = store.add("恢复后", CPU_A, GPU_A)
        self.assertEqual(CustomPresetStore(self.path).get(preset.id).name, "恢复后")

    def test_invalid_entries_are_skipped_on_load(self):
        valid = {
            "id": "abc",
            "name": "有效预设",
            "cpu": CPU_A.to_dict(),
            "gpu": GPU_A.to_dict(),
        }
        bad_curves = dict(valid)
        bad_curves["id"] = "bad"
        bad_curves["name"] = "坏曲线"
        bad_curves["cpu"] = {"temps": [50] * 8, "speeds": [100] * 8}
        reserved = dict(valid)
        reserved["id"] = "reserved"
        reserved["name"] = "安静"
        duplicate = dict(valid)
        duplicate["id"] = "dup"
        duplicate["name"] = "有效预设"
        self.path.write_text(
            json.dumps({"version": 1, "presets": [valid, bad_curves, reserved, duplicate, "junk"]}),
            encoding="utf-8",
        )
        store = CustomPresetStore(self.path)
        self.assertEqual([p.name for p in store.presets], ["有效预设"])
        self.assertIsNotNone(store.load_error)
        self.assertIn("4 个无效条目", store.load_error or "")

    def test_update_unknown_id_and_failed_save_are_reported(self):
        with self.assertRaises(CustomPresetError):
            self.store.update("missing", CPU_A, GPU_A)
        preset = self.store.add("可更新", CPU_A, GPU_A)
        # Make the target path a directory so the atomic replace fails.
        self.path.unlink()
        self.path.mkdir()
        with self.assertRaises(CustomPresetError):
            self.store.update(preset.id, CPU_B, GPU_B)
        # In-memory state rolled back after the failed write.
        self.assertEqual(self.store.get(preset.id).cpu, CPU_A)


if __name__ == "__main__":
    unittest.main(verbosity=2)
