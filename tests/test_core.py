# -*- coding: utf-8 -*-
"""Unit tests for the core logic. These tests never touch real hardware."""

from __future__ import annotations

import json
import os
import shutil
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from asusfan.atk import (  # noqa: E402
    ENDPOINT_CPU_FAN_CURVE,
    ENDPOINT_GPU_FAN_CURVE,
    ENDPOINT_PERFORMANCE_MODE,
    AtkAcpiError,
    SetCommandResult,
)
from asusfan.app import (  # noqa: E402
    FanService,
    FanServiceError,
    FanWriteError,
    ModeMismatchError,
    NoBaselineError,
    RestoreError,
    WriteBlockedError,
)
from asusfan.curves import FanCurve, parse_curve_spec  # noqa: E402
from asusfan.presets import PRESETS, PRESET_ORDER, get_preset  # noqa: E402
from asusfan.sysinfo import MachineInfo  # noqa: E402
import fanctl  # noqa: E402
import asusfan.app as app_module  # noqa: E402
from fanctl import _resolve_curves, build_parser  # noqa: E402

CPU_BASE = {
    0: [60, 65, 69, 73, 75, 77, 78, 97, 20, 22, 24, 28, 32, 40, 46, 100],
    1: [60, 64, 65, 65, 65, 65, 65, 97, 15, 20, 24, 32, 40, 40, 40, 100],
    2: [40, 58, 64, 68, 72, 75, 78, 95, 24, 32, 40, 46, 55, 67, 77, 100],
}
GPU_BASE = {
    0: [60, 65, 69, 73, 75, 77, 78, 97, 18, 22, 30, 34, 38, 44, 55, 100],
    1: [60, 64, 65, 65, 65, 65, 65, 97, 15, 18, 30, 38, 44, 44, 44, 100],
    2: [40, 58, 64, 68, 72, 75, 78, 95, 30, 38, 44, 55, 59, 73, 81, 100],
}


class FakeAtk:
    """In-memory stand-in that mirrors the AtkAcpi public surface.

    Like the real firmware, curve writes target the slot of the currently
    active performance mode; changing ``perf_mode`` externally changes which
    slot is affected.
    """

    SLOT_BY_MODE = {0: 0, 1: 2, 2: 1, 3: 2}

    def __init__(self, cpu_temp=55, gpu_temp=0, fail_gpu=False, perf_mode=3):
        self.connected = True
        self.perf_mode = perf_mode
        self.cpu_curves = {k: list(v) for k, v in CPU_BASE.items()}
        self.gpu_curves = {k: list(v) for k, v in GPU_BASE.items()}
        self.cpu_temp = cpu_temp
        self.gpu_temp = gpu_temp
        self.fan_units = {"cpu": 27, "gpu": 30}
        self.hysteresis_raw = 0x00010303
        self.fail_gpu = fail_gpu
        self.reject_next: set[int] = set()
        self.reject_always: set[int] = set()
        self.writes: list[tuple[int, bytes]] = []
        self.mode_writes: list[int] = []
        self.closed = False

    def close(self):
        self.closed = True
        self.connected = False

    def read_curve(self, endpoint, slot=0):
        if endpoint == ENDPOINT_CPU_FAN_CURVE:
            return list(self.cpu_curves.get(slot, [])) or None
        if endpoint == ENDPOINT_GPU_FAN_CURVE:
            return list(self.gpu_curves.get(slot, [])) or None
        return None

    def write_curve(self, endpoint, curve):
        payload = bytes(curve)
        self.writes.append((endpoint, payload))
        if (
            (endpoint == ENDPOINT_GPU_FAN_CURVE and self.fail_gpu)
            or endpoint in self.reject_next
            or endpoint in self.reject_always
        ):
            self.reject_next.discard(endpoint)
            if endpoint == ENDPOINT_GPU_FAN_CURVE:
                self.fail_gpu = False
            return SetCommandResult(ok=True, accepted=False, code=0, win_error=0)
        target = self.cpu_curves if endpoint == ENDPOINT_CPU_FAN_CURVE else self.gpu_curves
        target[self.SLOT_BY_MODE.get(self.perf_mode, 2)] = list(payload)
        return SetCommandResult(ok=True, accepted=True, code=1, win_error=0)

    def device_set(self, endpoint, payload):
        if endpoint == ENDPOINT_PERFORMANCE_MODE:
            value = int.from_bytes(payload[:4], "little")
            self.mode_writes.append(value)
            self.perf_mode = value
            return SetCommandResult(ok=True, accepted=True, code=1, win_error=0)
        return SetCommandResult(ok=True, accepted=False, code=0, win_error=0)

    def device_get(self, endpoint):
        return None

    def device_get_raw(self, endpoint):
        return self.hysteresis_raw

    def read_fan_units(self, device):
        return self.fan_units.get(device)

    def read_fan_rpm(self, device):
        units = self.fan_units.get(device)
        return None if units is None else units * 100

    def read_cpu_temp(self):
        return self.cpu_temp

    def read_gpu_temp(self):
        return self.gpu_temp

    def read_performance_mode(self):
        return self.perf_mode

    def read_hysteresis_raw(self):
        return self.hysteresis_raw


class FakeNvml:
    def __init__(self, temp=61):
        self.temp = temp
        self.closed = False

    def temperature(self):
        return self.temp

    def close(self):
        self.closed = True


MACHINE = MachineInfo(
    model="FX608LMG",
    manufacturer="ASUS",
    bios_version="FX608LMG.302",
    bios_date="05/08/2026",
    os="Windows",
)
TEST_TMP_ROOT = ROOT / ".test_tmp"
TEST_TMP_ROOT.mkdir(exist_ok=True)


class CurveTests(unittest.TestCase):
    def test_presets_are_all_valid(self):
        self.assertEqual(tuple(PRESETS), PRESET_ORDER)
        for key in PRESET_ORDER:
            preset = get_preset(key)
            self.assertEqual(preset.cpu.validate(), [], key)
            self.assertEqual(preset.gpu.validate(), [], key)
            self.assertEqual(len(preset.cpu.encode()), 16)

    def test_encode_decode_roundtrip(self):
        curve = FanCurve((40, 45, 50, 55, 60, 65, 70, 80), (50, 55, 60, 65, 70, 80, 90, 100))
        raw = curve.encode()
        self.assertEqual(len(raw), 16)
        self.assertEqual(list(raw[:8]), list(curve.temps))
        self.assertEqual(list(raw[8:]), list(curve.speeds))
        self.assertEqual(FanCurve.decode(raw), curve)

    def test_validation_rejects_unsafe_curves(self):
        base = dict(temps=(50, 55, 60, 65, 70, 75, 82, 90),
                    speeds=(20, 21, 22, 24, 28, 36, 60, 100))
        self.assertEqual(FanCurve(**base).validate(), [])

        self.assertTrue(FanCurve((50, 50, 60, 65, 70, 75, 82, 90), base["speeds"]).validate())
        self.assertTrue(FanCurve((50, 55, 60, 65, 70, 75, 82, 95), base["speeds"]).validate())
        self.assertTrue(FanCurve(base["temps"], (20, 21, 22, 24, 28, 36, 60, 90)).validate())
        self.assertTrue(FanCurve(base["temps"], (20, 21, 22, 24, 28, 36, 60, 20)).validate())
        self.assertTrue(FanCurve(base["temps"], (20, 21, 22, 24, 28, 36, 40, 100)).validate())
        self.assertEqual(FanCurve(base["temps"], (20, 21, 22, 24, 28, 36, 70, 100)).validate(), [])
        self.assertTrue(FanCurve((50, 55, 60, 65, 70, 75, 85, 90),
                                 (20, 21, 22, 24, 28, 36, 70, 100)).validate())
        self.assertTrue(FanCurve(base["temps"], (20, 21, 22, 24, 28, 36, 60, 88)).validate())
        self.assertTrue(FanCurve((20, 55, 60, 65, 70, 75, 82, 90), base["speeds"]).validate())
        self.assertTrue(FanCurve((50, 55, 60, 65, 70, 75, 82), base["speeds"][:7]).validate())

    def test_parse_curve_spec(self):
        parsed = parse_curve_spec(
            "50:20, 55:21, 60:22, 65:24, 70:28, 75:36, 82:60, 90:100"
        )
        self.assertEqual(parsed.temps, (50, 55, 60, 65, 70, 75, 82, 90))
        self.assertEqual(parsed.speeds, (20, 21, 22, 24, 28, 36, 60, 100))
        with self.assertRaises(ValueError):
            parse_curve_spec("50:20,55:21")
        with self.assertRaises(ValueError):
            parse_curve_spec("50-20,55:21,60:22,65:24,70:28,75:36,82:60,90:100")
        with self.assertRaises(ValueError):
            parse_curve_spec("50:20,55:21,60:22,65:24,70:28,75:36,82:60,90:80")

    def test_interpolation(self):
        curve = PRESETS["balanced"].cpu
        self.assertEqual(curve.interpolate_speed(0), 24)
        self.assertEqual(curve.interpolate_speed(45), 24)
        self.assertEqual(curve.interpolate_speed(90), 100)
        self.assertAlmostEqual(curve.interpolate_speed(47.5), 26.0)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        # NOTE: TemporaryDirectory's cleanup chmod can be denied by the DSH
        # workspace sandbox on Windows, so manage our own folder instead.
        self.tmp_dir = TEST_TMP_ROOT / ("case_" + uuid.uuid4().hex[:12])
        self.tmp_dir.mkdir(parents=True, exist_ok=False)
        self.data_dir = self.tmp_dir / "data"
        self.atk = FakeAtk()
        self.service = FanService(
            self.atk, data_dir=self.data_dir, machine=MACHINE, restore_wait=0.01, use_nvml=False
        )

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_apply_writes_only_curve_endpoints(self):
        result = self.service.apply_preset("quiet")
        self.assertTrue(result.accepted)
        self.assertEqual(result.cpu_code, 1)
        self.assertEqual(result.gpu_code, 1)
        self.assertTrue(result.baseline_created)
        endpoints = [endpoint for endpoint, _ in self.atk.writes]
        self.assertEqual(endpoints, [ENDPOINT_CPU_FAN_CURVE, ENDPOINT_GPU_FAN_CURVE])
        self.assertEqual(self.atk.mode_writes, [])  # never touch performance mode
        self.assertEqual(self.atk.writes[0][1], PRESETS["quiet"].cpu.encode())
        self.assertEqual(self.atk.writes[1][1], PRESETS["quiet"].gpu.encode())
        self.assertEqual(self.service.active_info()["label"], "安静")
        self.assertTrue(self.service.baseline_path.exists())
        baseline = json.loads(self.service.baseline_path.read_text(encoding="utf-8"))
        self.assertEqual(baseline["perf_mode"], 3)
        self.assertEqual(baseline["cpu_curves"]["2"], CPU_BASE[2])
        self.assertEqual(baseline["gpu_curves"]["2"], GPU_BASE[2])
        self.assertEqual(self.service.read_live()["cpu_fan_rpm"], 2700)

    def test_second_apply_keeps_original_baseline(self):
        self.service.apply_preset("quiet")
        self.atk.cpu_curves[2] = list(CPU_BASE[0])  # pretend reading changed; baseline must persist
        result = self.service.apply_preset("performance")
        self.assertFalse(result.baseline_created)
        baseline = json.loads(self.service.baseline_path.read_text(encoding="utf-8"))
        self.assertEqual(baseline["cpu_curves"]["2"], CPU_BASE[2])
        self.assertEqual(self.service.active_info()["label"], "性能")

    def test_restore_writes_only_baseline_active_slot_and_verifies(self):
        self.service.apply_preset("performance")
        self.assertNotEqual(self.atk.cpu_curves[2], CPU_BASE[2])
        self.assertNotEqual(self.atk.gpu_curves[2], GPU_BASE[2])
        writes_before = len(self.atk.writes)
        result = self.service.restore()
        self.assertTrue(result["restored"])
        self.assertTrue(result["verified"])
        self.assertTrue(result["all_commands_accepted"])
        self.assertEqual(result["slot"], 2)
        self.assertEqual(result["mode_readback"], 3)
        self.assertEqual(self.atk.cpu_curves, CPU_BASE)
        self.assertEqual(self.atk.gpu_curves, GPU_BASE)
        self.assertFalse(self.service.baseline_path.exists())
        self.assertFalse(self.service.active_path.exists())
        self.assertTrue(any((self.data_dir / "history").glob("restore_*.json")))
        self.assertEqual(self.atk.mode_writes, [])
        new_writes = self.atk.writes[writes_before:]
        self.assertEqual(
            [endpoint for endpoint, _ in new_writes],
            [ENDPOINT_CPU_FAN_CURVE, ENDPOINT_GPU_FAN_CURVE],
        )
        self.assertEqual(new_writes[0][1], bytes(CPU_BASE[2]))
        self.assertEqual(new_writes[1][1], bytes(GPU_BASE[2]))
        # restore never writes any endpoint other than the two curve endpoints
        allowed = {ENDPOINT_CPU_FAN_CURVE, ENDPOINT_GPU_FAN_CURVE}
        self.assertTrue(all(ep in allowed for ep, _ in self.atk.writes))

    def test_restore_without_baseline_raises(self):
        with self.assertRaises(NoBaselineError):
            self.service.restore()

    def test_unsupported_model_blocks_writes(self):
        service = FanService(
            self.atk,
            data_dir=self.data_dir,
            machine=MachineInfo(model="FA507NV", manufacturer="ASUS"),
            restore_wait=0.01,
            use_nvml=False,
        )
        self.assertFalse(service.writes_allowed)
        with self.assertRaises(WriteBlockedError):
            service.apply_preset("quiet")
        self.assertEqual(self.atk.writes, [])
        self.assertFalse(service.baseline_path.exists())
        self.assertEqual(service.read_live()["cpu_temp"], 55)  # read-only still works

    def test_allow_untested_explicitly_allows_writes(self):
        service = FanService(
            self.atk,
            data_dir=self.data_dir,
            machine=MachineInfo(model="FA507NV", manufacturer="ASUS"),
            allow_untested=True,
            restore_wait=0.01,
            use_nvml=False,
        )
        self.assertTrue(service.writes_allowed)
        self.assertTrue(service.apply_preset("quiet").accepted)

    def test_gpu_failure_rolls_back_and_leaves_no_active_state(self):
        self.atk.fail_gpu = True
        with self.assertRaises(FanWriteError) as ctx:
            self.service.apply_preset("quiet")
        self.assertIn("回滚到基线曲线", str(ctx.exception))
        self.assertEqual(self.atk.cpu_curves, CPU_BASE)
        self.assertEqual(self.atk.gpu_curves, GPU_BASE)
        self.assertFalse(self.service.active_path.exists())
        self.assertFalse(self.service.baseline_path.exists())

    def test_invalid_curve_never_writes(self):
        bad = FanCurve((50, 55, 60, 65, 70, 75, 82, 95), (20, 21, 22, 24, 28, 36, 60, 100))
        with self.assertRaises(ValueError):
            self.service.apply_curves(bad, PRESETS["quiet"].gpu, label="bad", source="test")
        self.assertEqual(self.atk.writes, [])
        self.assertFalse(self.service.baseline_path.exists())

    def test_guard_triggers_max_curve_once(self):
        self.service.apply_preset("quiet")
        self.atk.cpu_temp = 96
        result = self.service.check_and_trigger_guard()
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.source, "thermal_guard")
        self.assertEqual(self.service.active_info()["cpu"], list(PRESETS["max"].cpu.encode()))
        self.assertEqual(self.service.active_info()["gpu"], list(PRESETS["max"].gpu.encode()))
        writes_after_guard = len(self.atk.writes)
        self.assertIsNone(self.service.check_and_trigger_guard())
        self.assertEqual(len(self.atk.writes), writes_after_guard)
        self.assertTrue(self.service.restore()["verified"])

    def test_guard_does_not_trigger_without_active_profile(self):
        self.atk.cpu_temp = 99
        self.assertIsNone(self.service.check_and_trigger_guard())
        self.assertEqual(self.atk.writes, [])

    def test_guard_respects_gpu_threshold_and_ignores_zero_gpu(self):
        self.assertIsNone(self.service.guard_reason({"cpu_temp": 94, "gpu_temp": 0}))
        self.assertIsNotNone(self.service.guard_reason({"cpu_temp": 94, "gpu_temp": 87}))
        self.assertEqual(self.service.guard_reason({"cpu_temp": 95, "gpu_temp": 0}), "CPU 95°C ≥ 95°C")

    def test_restore_readback_mismatch_keeps_state_and_raises(self):
        self.service.apply_preset("quiet")
        self.atk.cpu_curves[2] = [1] * 16  # readback after restore will not match
        # Make FakeAtk ignore all further slot-2 writes by wrapping write_curve.
        original_write = self.atk.write_curve

        def write_but_keep(endpoint, curve):
            payload = bytes(curve)
            self.atk.writes.append((endpoint, payload))
            if endpoint == ENDPOINT_CPU_FAN_CURVE:
                return SetCommandResult(ok=True, accepted=True, code=1, win_error=0)
            return original_write(endpoint, curve)

        self.atk.write_curve = write_but_keep  # type: ignore[method-assign]
        with self.assertRaises(RestoreError):
            self.service.restore()
        self.assertTrue(self.service.baseline_path.exists())
        self.assertTrue(self.service.active_path.exists())

    def test_live_status_guard_hit_is_reported(self):
        self.service.apply_preset("quiet")
        self.atk.cpu_temp = 97
        status = self.service.live_status()
        self.assertTrue(status["active"])
        self.assertEqual(status["guard_hit"], "CPU 97°C ≥ 95°C")
        self.assertFalse(status["live"]["perf_mode"] != 3)

    def test_probe_report(self):
        info = self.service.probe()
        self.assertTrue(info["atkacpi_connected"])
        self.assertTrue(info["capabilities"]["cpu_fan_read"])
        self.assertTrue(info["capabilities"]["model_verified"])
        self.assertFalse(info["capabilities"]["mid_fan"])
        self.assertEqual(info["machine"]["model"], "FX608LMG")
        self.assertEqual(info["curves"]["cpu"]["0"], CPU_BASE[0])

    def test_events_log_is_written(self):
        self.service.apply_preset("quiet")
        self.service.restore()
        text = self.service.log_path.read_text(encoding="utf-8")
        self.assertIn("Baseline captured", text)
        self.assertIn("Applied fan profile", text)
        self.assertIn("Restore verified", text)

    def test_gpu_temp_uses_nvml_fallback_and_acpi_priority(self):
        nvml = FakeNvml(61)
        service = FanService(
            self.atk,
            data_dir=self.tmp_dir / "nvml_data",
            machine=MACHINE,
            restore_wait=0.01,
            use_nvml=True,
            nvml_reader=nvml,
        )
        self.atk.gpu_temp = 0
        live = service.read_live()
        self.assertEqual(live["gpu_temp"], 61)
        self.assertEqual(live["gpu_temp_source"], "nvml")
        self.atk.gpu_temp = 57
        live = service.read_live()
        self.assertEqual(live["gpu_temp"], 57)
        self.assertEqual(live["gpu_temp_source"], "acpi")
        service.close()
        self.assertTrue(nvml.closed)
        self.assertTrue(self.atk.closed)

    def test_nvml_gpu_temperature_can_trigger_guard(self):
        nvml = FakeNvml(88)
        self.atk.gpu_temp = 0
        service = FanService(
            self.atk,
            data_dir=self.tmp_dir / "nvml_guard",
            machine=MACHINE,
            restore_wait=0.01,
            use_nvml=True,
            nvml_reader=nvml,
        )
        service.apply_preset("quiet")
        result = service.check_and_trigger_guard()
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.source, "thermal_guard")

    def test_mode_change_blocks_apply_and_restore(self):
        self.service.apply_preset("quiet")
        writes_before = len(self.atk.writes)
        self.atk.perf_mode = 0  # external change, e.g. Armoury Crate / Fn+F5
        with self.assertRaises(ModeMismatchError):
            self.service.apply_preset("performance")
        with self.assertRaises(RestoreError):
            self.service.restore()
        self.assertEqual(len(self.atk.writes), writes_before)
        self.assertTrue(self.service.baseline_path.exists())
        self.assertTrue(self.service.active_path.exists())
        self.assertEqual(
            json.loads(self.service.active_path.read_text(encoding="utf-8"))["label"], "安静"
        )
        self.atk.perf_mode = 3
        result = self.service.restore()
        self.assertTrue(result["verified"])
        self.assertEqual(result["slot"], 2)

    def test_restore_rejects_baseline_from_another_model(self):
        self.service.apply_preset("quiet")
        data = json.loads(self.service.baseline_path.read_text(encoding="utf-8"))
        data["machine"]["model"] = "FA507NV"
        self.service.baseline_path.write_text(json.dumps(data), encoding="utf-8")
        writes_before = len(self.atk.writes)
        with self.assertRaises(RestoreError) as ctx:
            self.service.restore()
        self.assertIn("来自机型", str(ctx.exception))
        self.assertEqual(len(self.atk.writes), writes_before)
        self.assertTrue(self.service.baseline_path.exists())

    def test_restore_requires_model_allowlist_but_allows_explicit_untested(self):
        unverified = MachineInfo(model="FA507NV", manufacturer="ASUS")
        data_dir = self.tmp_dir / "unverified_data"
        writer = FanService(
            self.atk, data_dir=data_dir, machine=unverified,
            allow_untested=True, restore_wait=0.01, use_nvml=False,
        )
        self.assertTrue(writer.apply_preset("quiet").accepted)
        locked = FanService(
            self.atk, data_dir=data_dir, machine=unverified,
            allow_untested=False, restore_wait=0.01, use_nvml=False,
        )
        writes_before = len(self.atk.writes)
        with self.assertRaises(WriteBlockedError):
            locked.restore()
        self.assertEqual(len(self.atk.writes), writes_before)
        unlocked = FanService(
            self.atk, data_dir=data_dir, machine=unverified,
            allow_untested=True, restore_wait=0.01, use_nvml=False,
        )
        self.assertTrue(unlocked.restore()["verified"])

    def test_missing_baseline_with_active_blocks_apply_but_guard_still_cools(self):
        self.service.apply_preset("quiet")
        self.service.baseline_path.unlink()
        writes_before = len(self.atk.writes)
        with self.assertRaises(FanServiceError) as ctx:
            self.service.apply_preset("performance")
        self.assertIn("基线", str(ctx.exception))
        self.assertEqual(len(self.atk.writes), writes_before)
        self.assertTrue(self.service.active_path.exists())
        self.atk.cpu_temp = 96
        guard = self.service.check_and_trigger_guard()
        self.assertIsNotNone(guard)
        assert guard is not None
        self.assertEqual(guard.source, "thermal_guard")
        self.assertFalse(self.service.baseline_path.exists())  # guard never snapshots
        self.assertEqual(self.atk.cpu_curves[2], list(PRESETS["max"].cpu.encode()))
        self.assertEqual(self.atk.gpu_curves[2], list(PRESETS["max"].gpu.encode()))
        with self.assertRaises(NoBaselineError):
            self.service.restore()

    def test_corrupt_active_is_treated_as_active_and_guard_still_fires(self):
        self.service.apply_preset("quiet")
        self.service.active_path.write_text("{not valid json", encoding="utf-8")
        self.service._memory_active = None  # simulate a fresh process reading the file
        info = self.service.active_info()
        self.assertIsNotNone(info)
        assert info is not None
        self.assertTrue(info.get("corrupt"))
        self.assertEqual(info["source"], "corrupt")
        self.atk.cpu_temp = 96
        guard = self.service.check_and_trigger_guard()
        self.assertIsNotNone(guard)
        self.assertTrue(self.service.restore()["verified"])

    def test_bad_baseline_schema_blocks_apply_and_restore(self):
        self.service.apply_preset("quiet")
        self.service.baseline_path.write_text(
            json.dumps({"cpu_curves": {"x": []}, "gpu_curves": "x", "machine": "x"}),
            encoding="utf-8",
        )
        writes_before = len(self.atk.writes)
        with self.assertRaises(FanServiceError):
            self.service.apply_preset("performance")
        with self.assertRaises(RestoreError):
            self.service.restore()
        self.assertEqual(len(self.atk.writes), writes_before)

    def test_pending_state_write_failure_aborts_before_hardware_write(self):
        def boom(_active):
            raise OSError("disk full (simulated)")

        self.service._save_active = boom  # type: ignore[method-assign]
        with self.assertRaises(FanServiceError) as ctx:
            self.service.apply_preset("quiet")
        self.assertIn("未修改硬件", str(ctx.exception))
        self.assertEqual(self.atk.writes, [])
        self.assertFalse(self.service.baseline_path.exists())
        self.assertFalse(self.service.active_path.exists())

    def test_final_active_save_failure_keeps_pending_record_and_guard_works(self):
        original_save = self.service._save_active
        calls = {"count": 0}

        def flaky_save(active):
            calls["count"] += 1
            if calls["count"] >= 2:
                raise OSError("final save failed (simulated)")
            return original_save(active)

        self.service._save_active = flaky_save  # type: ignore[method-assign]
        result = self.service.apply_preset("quiet")
        self.assertTrue(result.accepted)
        self.assertEqual(len(self.atk.writes), 2)
        on_disk = json.loads(self.service.active_path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["status"], "pending")
        self.assertEqual(on_disk["label"], "安静")
        self.assertEqual(self.service.active_info()["label"], "安静")  # in-memory record
        self.atk.cpu_temp = 96
        guard = self.service.check_and_trigger_guard()
        self.assertIsNotNone(guard)
        assert guard is not None
        self.assertEqual(guard.source, "thermal_guard")
        self.assertEqual(guard.cpu_code, 1)
        self.assertEqual(guard.gpu_code, 1)

    def test_restore_command_rejection_fails_even_if_readback_matches(self):
        self.service.apply_preset("quiet")
        # Hardware happens to be back on baseline already, but firmware keeps
        # rejecting one restore command: verification must still fail.
        self.atk.cpu_curves[2] = list(CPU_BASE[2])
        self.atk.gpu_curves[2] = list(GPU_BASE[2])
        self.atk.reject_always.add(ENDPOINT_GPU_FAN_CURVE)
        with self.assertRaises(RestoreError) as ctx:
            self.service.restore()
        self.assertIn("未被固件接受", str(ctx.exception))
        self.assertTrue(self.service.baseline_path.exists())
        self.assertTrue(self.service.active_path.exists())

    def test_restore_mode_mapping_for_all_modes(self):
        for mode, slot in ((0, 0), (1, 2), (2, 1), (3, 2)):
            with self.subTest(mode=mode, slot=slot):
                atk = FakeAtk(perf_mode=mode)
                data_dir = self.tmp_dir / f"mode_{mode}_data"
                service = FanService(
                    atk, data_dir=data_dir, machine=MACHINE,
                    restore_wait=0.01, use_nvml=False,
                )
                service.apply_preset("quiet")
                self.assertEqual(atk.cpu_curves[slot], list(PRESETS["quiet"].cpu.encode()))
                self.assertEqual(atk.gpu_curves[slot], list(PRESETS["quiet"].gpu.encode()))
                result = service.restore()
                self.assertTrue(result["verified"])
                self.assertEqual(result["slot"], slot)
                self.assertEqual(result["mode_readback"], mode)
                self.assertEqual(atk.mode_writes, [])
                self.assertEqual(atk.cpu_curves, CPU_BASE)
                self.assertEqual(atk.gpu_curves, GPU_BASE)

    def test_is_verified_model_requires_token_boundary(self):
        from asusfan.sysinfo import is_verified_model

        self.assertTrue(is_verified_model("TX Gaming FX608LMG"))
        self.assertTrue(is_verified_model("FX608LMG"))
        self.assertTrue(is_verified_model("ASUS TUF FX608LMG"))
        self.assertFalse(is_verified_model("XXXFX608LMG"))
        self.assertFalse(is_verified_model("FX608LMG2"))
        self.assertFalse(is_verified_model("FA507NV"))


class CliParserTests(unittest.TestCase):
    def test_apply_preset_parser(self):
        args = build_parser().parse_args(["apply", "--preset", "quiet"])
        key, cpu, gpu = _resolve_curves(args)
        self.assertEqual(key, "quiet")
        self.assertEqual(cpu, PRESETS["quiet"].cpu)
        self.assertEqual(gpu, PRESETS["quiet"].gpu)

    def test_apply_custom_parser(self):
        spec = "50:20,55:21,60:22,65:24,70:28,75:36,82:60,90:100"
        args = build_parser().parse_args(["apply", "--cpu", spec, "--gpu", spec])
        key, cpu, gpu = _resolve_curves(args)
        self.assertIsNone(key)
        self.assertEqual(cpu, gpu)
        self.assertEqual(cpu.temps[-1], 90)

    def test_conflicting_arguments(self):
        args = build_parser().parse_args(
            ["apply", "--preset", "quiet", "--cpu",
             "50:20,55:21,60:22,65:24,70:28,75:36,82:60,90:100", "--gpu",
             "50:20,55:21,60:22,65:24,70:28,75:36,82:60,90:100"]
        )
        with self.assertRaises(ValueError):
            _resolve_curves(args)

    def test_custom_requires_both_fans(self):
        args = build_parser().parse_args(
            ["apply", "--cpu", "50:20,55:21,60:22,65:24,70:28,75:36,82:60,90:100"]
        )
        with self.assertRaises(ValueError):
            _resolve_curves(args)

    def test_main_maps_write_blocked_to_exit_2(self):
        with mock.patch.object(fanctl, "_open_service", side_effect=WriteBlockedError("blocked")):
            self.assertEqual(fanctl.main(["status"]), 2)

    def test_main_maps_unexpected_oserror_to_exit_3(self):
        with mock.patch.object(fanctl, "_open_service", side_effect=OSError("disk error")):
            self.assertEqual(fanctl.main(["status"]), 3)

    def test_main_maps_atk_error_to_exit_4(self):
        with mock.patch.object(fanctl, "_open_service", side_effect=AtkAcpiError("no device")):
            self.assertEqual(fanctl.main(["status"]), 4)


class DataDirTests(unittest.TestCase):
    def test_env_override_is_resolved_and_strict(self):
        with mock.patch.dict(os.environ, {"ASUS_FAN_CONTROL_DATA": "relative_dir_test"}, clear=False):
            with mock.patch.object(app_module, "_data_dir_candidates") as candidates:
                result = app_module.default_data_dir()
        self.assertTrue(result.is_absolute())
        self.assertEqual(result.name, "relative_dir_test")
        candidates.assert_not_called()

    def test_falls_back_to_next_writable_candidate(self):
        candidates = [
            Path(r"C:\unwritable\AsusFanControl"),
            Path(r"E:\fallback\data"),
            Path(r"C:\temp\AsusFanControl"),
        ]
        with mock.patch.dict(os.environ, {"ASUS_FAN_CONTROL_DATA": ""}, clear=False):
            with mock.patch.object(app_module, "_data_dir_candidates", return_value=candidates):
                with mock.patch.object(
                    app_module, "_writable_dir", side_effect=lambda p: p == candidates[1]
                ):
                    self.assertEqual(app_module.default_data_dir(), candidates[1])

    def test_returns_first_candidate_if_none_is_writable(self):
        candidates = [Path(r"C:\unwritable\A"), Path(r"C:\unwritable\B")]
        with mock.patch.dict(os.environ, {"ASUS_FAN_CONTROL_DATA": ""}, clear=False):
            with mock.patch.object(app_module, "_data_dir_candidates", return_value=candidates):
                with mock.patch.object(app_module, "_writable_dir", return_value=False):
                    self.assertEqual(app_module.default_data_dir(), candidates[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
