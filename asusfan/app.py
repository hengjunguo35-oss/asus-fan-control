"""High-level fan-profile service: snapshot, apply, restore and thermal guard."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from .atk import (
    AtkAcpi,
    CURVE_SLOTS,
    ENDPOINT_CPU_FAN_CURVE,
    ENDPOINT_CPU_FAN_FLOOR,
    ENDPOINT_FAN_HYSTERESIS,
    ENDPOINT_GPU_FAN_CURVE,
    ENDPOINT_GPU_FAN_FLOOR,
    decode_mode,
)
from .curves import FanCurve, is_blank_curve
from .nvidia import NvmlReader
from .presets import PRESETS, get_preset
from .sysinfo import VERIFIED_MODELS, MachineInfo, is_verified_model, read_machine_info

GUARD_CPU_TEMP = 95  # °C, switch to 100 % curve when active custom profile is loaded
GUARD_GPU_TEMP = 87  # °C
RESTORE_VERIFY_ATTEMPTS = 3

# Curve readback slot used by the active firmware mode. Mode 1 (Turbo) maps to
# slot 2 and mode 2 (Silent) to slot 1, matching G-Helper's GetFanCurve() swap;
# mode 3 was observed to use slot 2 on this FX608LMG BIOS.
_CURVE_SLOT_BY_MODE = {0: 0, 1: 2, 2: 1, 3: 2}


def _curve_slot_for_mode(mode: Optional[int]) -> int:
    if mode is None:
        return 2
    return _CURVE_SLOT_BY_MODE.get(mode, 2)


class FanServiceError(RuntimeError):
    """Base class for user-presentable service errors."""


class WriteBlockedError(FanServiceError):
    """Writing is refused for this model or configuration."""


class HardwareUnavailableError(FanServiceError):
    """The ATKACPI endpoints needed for fan curves are unavailable."""


class FanWriteError(FanServiceError):
    """Firmware rejected a fan-curve or mode write."""


class NoBaselineError(FanServiceError):
    """No baseline snapshot exists to restore."""


class RestoreError(FanServiceError):
    """Restore was sent but readback verification failed."""


class ModeMismatchError(FanServiceError):
    """The active firmware mode differs from the mode captured in the baseline."""


@dataclass
class ApplyResult:
    label: str
    source: str
    cpu_code: Optional[int]
    gpu_code: Optional[int]
    baseline_created: bool
    active: dict

    @property
    def accepted(self) -> bool:
        return self.cpu_code == 1 and self.gpu_code == 1

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "source": self.source,
            "cpu_code": self.cpu_code,
            "gpu_code": self.gpu_code,
            "baseline_created": self.baseline_created,
            "accepted": self.accepted,
            "active": self.active,
        }


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _timestamp_slug() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")


def default_data_dir() -> Path:
    """Resolve a writable data directory.

    Priority:
    1. ``ASUS_FAN_CONTROL_DATA`` environment variable (strict: no fallback);
    2. the portable ``data`` directory shared by the GUI/CLI/source tree;
    3. ``%LOCALAPPDATA%\\AsusFanControl``;
    4. ``%TEMP%\\AsusFanControl``.

    Some launchers/sandboxes deny writes to AppData; in that case the program
    must still be able to start, so candidates are probed with a real write.
    """
    override = os.environ.get("ASUS_FAN_CONTROL_DATA")
    if override:
        return Path(override).expanduser().resolve()
    candidates = _data_dir_candidates()
    for candidate in candidates:
        if _writable_dir(candidate):
            return candidate
    return candidates[0]


def _data_dir_candidates() -> list[Path]:
    candidates: list[Path] = []

    def add(path: Path) -> None:
        if path not in candidates:
            candidates.append(path)

    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        # <project>/dist/AsusFanControl/AsusFanControl.exe and
        # <project>/dist/AsusFanCtl/AsusFanCtl.exe must share <project>/data.
        if exe_dir.parent.name == "dist" and exe_dir.name in {"AsusFanControl", "AsusFanCtl"}:
            add(exe_dir.parent.parent / "data")
        add(exe_dir / "data")
    else:
        add(Path(__file__).resolve().parents[1] / "data")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        add(Path(local) / "AsusFanControl")
    temp = os.environ.get("TEMP") or tempfile.gettempdir()
    if temp:
        add(Path(temp) / "AsusFanControl")
    if not candidates:
        add(Path.home() / ".asus_fan_control")
    return candidates


def _writable_dir(path: Path) -> bool:
    """Create ``path`` if needed and verify that a file can be written there."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".write_probe.", dir=str(path))
        os.close(fd)
        os.unlink(probe)
        return True
    except OSError:
        return False


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _decode_mode_label(value: Optional[int]) -> str:
    try:
        return decode_mode(value)
    except Exception:
        return "不可用" if value is None else str(value)


class FanService:
    """Fan profile service built strictly on the vendor ATKACPI interface.

    Invariant: before this instance writes any fan curve for the first time it
    saves a baseline snapshot containing every readable curve slot and the
    current performance mode. Restore reloads those bytes and verifies them by
    readback. No other firmware setting (power limits, GPU mode, etc.) is
    touched.
    """

    def __init__(
        self,
        atk: AtkAcpi,
        data_dir: str | Path | None = None,
        machine: MachineInfo | None = None,
        allow_untested: bool = False,
        restore_wait: float = 0.8,
        use_nvml: bool = True,
        nvml_reader=None,
    ) -> None:
        self.atk = atk
        self.machine = machine or read_machine_info()
        self.allow_untested = bool(allow_untested)
        self.data_dir = Path(data_dir) if data_dir else default_data_dir()
        self.restore_wait = float(restore_wait)
        self._nvml = (
            nvml_reader if nvml_reader is not None else (NvmlReader() if use_nvml else None)
        )
        self.history_dir = self.data_dir / "history"
        self.baseline_path = self.data_dir / "baseline.json"
        self.active_path = self.data_dir / "active.json"
        self.log_path = self.data_dir / "events.log"
        self._lock = threading.RLock()
        self._memory_active: Optional[dict] = None
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise FanServiceError(f"无法创建数据目录 {self.data_dir}：{exc}") from exc

    # ------------------------------------------------------------------ logging
    def _log(self, level: str, message: str) -> None:
        line = f"{_now_iso()} [{level}] {message}\n"
        try:
            with self._lock:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.log_path.open("a", encoding="utf-8") as handle:
                    handle.write(line)
        except OSError:
            pass

    @contextmanager
    def _data_lock(self, timeout: float = 8.0):
        """Cross-process exclusive lock for mutating operations.

        Only one AsusFanControl process (GUI, CLI, monitor --guard) may write
        curves/baseline/active files at a time. Read-only monitoring is never
        locked. Uses msvcrt byte-range locking on Windows.
        """
        lock_path = self.data_dir / "operation.lock"
        try:
            handle = open(lock_path, "a+b")
        except OSError as exc:
            raise FanServiceError(f"无法打开操作锁文件 {lock_path}：{exc}") from exc
        if os.name != "nt":
            try:
                yield
            finally:
                handle.close()
            return
        import msvcrt

        locked = False
        try:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            deadline = time.monotonic() + timeout
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise FanServiceError(
                            "另一个 AsusFanControl 实例正在写入风扇设置；请等待其完成后重试。"
                        )
                    time.sleep(0.15)
            yield
        finally:
            if locked:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            handle.close()

    def close(self) -> None:
        try:
            self.atk.close()
        except Exception:
            pass
        if self._nvml is not None:
            try:
                self._nvml.close()
            except Exception:
                pass

    # ------------------------------------------------------------------ policy
    @property
    def model(self) -> str:
        return self.machine.model

    @property
    def model_verified(self) -> bool:
        return is_verified_model(self.machine.model)

    @property
    def writes_allowed(self) -> bool:
        return bool(self.model_verified or self.allow_untested)

    @property
    def write_block_reason(self) -> Optional[str]:
        if self.writes_allowed:
            return None
        return (
            f"机型 {self.model or '未知'} 不在实机验证列表 {sorted(VERIFIED_MODELS)} 中。"
            "为防止不兼容固件导致风扇异常，本程序只允许在该机型上读取；"
            "如确认兼容，可在命令行使用 --allow-untested，风险自负。"
        )

    def _ensure_writable(self) -> None:
        if not self.writes_allowed:
            raise WriteBlockedError(self.write_block_reason or "写入被安全策略阻止")
        if not self.atk.connected:
            raise HardwareUnavailableError("ATKACPI 设备未连接")
        if not self.curves_available():
            raise HardwareUnavailableError(
                "未能读取 CPU/GPU 风扇曲线端点，当前固件或驱动可能不支持自定义风扇曲线。"
            )

    # ---------------------------------------------------------------- live data
    def read_live(self) -> dict:
        cpu_units = self.atk.read_fan_units("cpu")
        gpu_units = self.atk.read_fan_units("gpu")
        mode = self.atk.read_performance_mode()
        acpi_gpu = self.atk.read_gpu_temp()
        nvml_gpu = None
        if self._nvml is not None:
            try:
                nvml_gpu = self._nvml.temperature()
            except Exception:
                nvml_gpu = None
        if acpi_gpu is not None and acpi_gpu > 0:
            gpu_temp, gpu_source = acpi_gpu, "acpi"
        elif nvml_gpu is not None:
            gpu_temp, gpu_source = nvml_gpu, "nvml"
        else:
            gpu_temp, gpu_source = acpi_gpu, ("acpi" if acpi_gpu is not None else "none")
        return {
            "cpu_temp": self.atk.read_cpu_temp(),
            "gpu_temp": gpu_temp,
            "gpu_temp_source": gpu_source,
            "cpu_fan_units": cpu_units,
            "gpu_fan_units": gpu_units,
            "cpu_fan_rpm": None if cpu_units is None else cpu_units * 100,
            "gpu_fan_rpm": None if gpu_units is None else gpu_units * 100,
            "perf_mode": mode,
            "perf_mode_label": _decode_mode_label(mode),
        }

    def curves_available(self) -> bool:
        cpu = self.atk.read_curve(ENDPOINT_CPU_FAN_CURVE, 0)
        gpu = self.atk.read_curve(ENDPOINT_GPU_FAN_CURVE, 0)
        return not is_blank_curve(cpu) and not is_blank_curve(gpu)

    def mux_fan_supported(self) -> bool:
        return self.atk.read_curve(0x00110032, 0) is not None and self.atk.read_fan_units("mid") is not None

    # --------------------------------------------------------------- snapshots
    def snapshot_now(self) -> dict:
        """Read current firmware mode + all known curve slots (read-only)."""
        cpu_curves: dict[str, list[int]] = {}
        gpu_curves: dict[str, list[int]] = {}
        for slot in CURVE_SLOTS:
            cpu = self.atk.read_curve(ENDPOINT_CPU_FAN_CURVE, slot)
            gpu = self.atk.read_curve(ENDPOINT_GPU_FAN_CURVE, slot)
            if cpu is not None and not is_blank_curve(cpu):
                cpu_curves[str(slot)] = list(cpu[:16])
            if gpu is not None and not is_blank_curve(gpu):
                gpu_curves[str(slot)] = list(gpu[:16])
        cpu_floor = self.atk.device_get(ENDPOINT_CPU_FAN_FLOOR)
        gpu_floor = self.atk.device_get(ENDPOINT_GPU_FAN_FLOOR)
        return {
            "captured_at": _now_iso(),
            "machine": self.machine.to_dict(),
            "perf_mode": self.atk.read_performance_mode(),
            "hysteresis_raw": self.atk.read_hysteresis_raw(),
            "cpu_floor": cpu_floor,
            "gpu_floor": gpu_floor,
            "cpu_curves": cpu_curves,
            "gpu_curves": gpu_curves,
        }

    @staticmethod
    def _baseline_is_valid(baseline: dict | None) -> bool:
        if not isinstance(baseline, dict):
            return False
        machine = baseline.get("machine")
        if not isinstance(machine, dict) or not isinstance(machine.get("model"), str):
            return False
        mode = baseline.get("perf_mode")
        if mode is not None and not isinstance(mode, int):
            return False
        slot_key = str(_curve_slot_for_mode(mode))
        for kind in ("cpu", "gpu"):
            curves = baseline.get(f"{kind}_curves")
            if not isinstance(curves, dict):
                return False
            for key, raw in curves.items():
                if not isinstance(key, str) or not key.isdigit():
                    return False
                if not isinstance(raw, list) or len(raw) != 16:
                    return False
                if any(not isinstance(v, int) or not 0 <= v <= 255 for v in raw):
                    return False
            # The slot used by the mode captured in the baseline must exist;
            # otherwise we cannot safely restore the active mode's curve.
            raw = curves.get(slot_key)
            if not isinstance(raw, list) or len(raw) != 16 or is_blank_curve(raw):
                return False
        return True

    @staticmethod
    def _baseline_slot_key(baseline: dict) -> str:
        return str(_curve_slot_for_mode(baseline.get("perf_mode")))

    def _load_baseline(self) -> Optional[dict]:
        if not self.baseline_path.exists():
            return None
        try:
            data = json.loads(self.baseline_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise FanServiceError(
                f"基线快照 {self.baseline_path} 无法读取或已损坏：{exc}。"
                "为避免覆盖原始风扇设置，已停止写入；请先手动恢复或删除该文件。"
            ) from exc
        if not isinstance(data, dict):
            raise FanServiceError("基线快照格式错误，已停止写入")
        return data

    def _save_baseline(self, baseline: dict) -> None:
        try:
            _atomic_write_json(self.baseline_path, baseline)
        except Exception as exc:
            raise FanServiceError(
                f"无法写入基线快照 {self.baseline_path}：{exc}。未修改硬件，已中止。"
            ) from exc
        self._log(
            "INFO",
            f"Baseline captured: mode={baseline.get('perf_mode')} "
            f"cpu_slots={sorted(baseline.get('cpu_curves', {}))} "
            f"gpu_slots={sorted(baseline.get('gpu_curves', {}))}",
        )

    def _read_active_file(self) -> Optional[dict]:
        if not self.active_path.exists():
            return None
        try:
            data = json.loads(self.active_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("active.json 不是 JSON 对象")
            return data
        except Exception as exc:
            self._log("WARNING", f"active.json unreadable: {exc}")
            # Never treat an unreadable active record as "no active profile":
            # that would silently disable the guard and the close confirmation.
            return {
                "label": "状态记录损坏",
                "source": "corrupt",
                "applied_at": "",
                "corrupt": True,
                "error": str(exc),
            }

    def _load_active(self) -> Optional[dict]:
        if self._memory_active is not None:
            return self._memory_active
        return self._read_active_file()

    def _save_active(self, active: dict) -> None:
        _atomic_write_json(self.active_path, active)

    def _remove_active_quietly(self) -> None:
        try:
            self.active_path.unlink(missing_ok=True)
        except OSError:
            pass
        self._memory_active = None

    def active_info(self) -> Optional[dict]:
        return self._load_active()

    def baseline_info(self) -> Optional[dict]:
        try:
            return self._load_baseline()
        except FanServiceError:
            return None

    def _assert_mode_aligned(self, baseline: dict, action: str) -> Optional[int]:
        """Refuse to touch curve slots if the active firmware mode changed.

        Writes to the curve endpoint target whichever mode is currently active.
        Restoring a baseline captured in another mode would overwrite that
        mode's curve and make readback verification meaningless, so we stop.
        The tool itself never switches modes; a mismatch can only come from
        external changes (Armoury Crate, Fn+F5, AC/battery policy, ...).
        """
        expected = baseline.get("perf_mode")
        current = self.atk.read_performance_mode()
        if expected is None:
            return current
        if current is None:
            raise ModeMismatchError(
                f"无法读取当前性能模式，无法确认曲线槽位；已中止{action}，未修改曲线。"
            )
        if current != expected:
            raise ModeMismatchError(
                f"当前固件性能模式为 {current}，与基线记录的 {expected} 不一致。"
                f"不同模式使用不同的曲线槽位；为避免覆盖错误槽位，已中止{action}。"
                f"请先切回模式 {expected}（例如插电并恢复 Armoury Crate / Fn+F5 模式）后再试。"
            )
        return current

    # --------------------------------------------------------------- apply path
    def apply_curves(
        self,
        cpu: FanCurve,
        gpu: FanCurve,
        *,
        label: str,
        source: str,
    ) -> ApplyResult:
        """Write CPU+GPU curves after ensuring a baseline snapshot exists.

        Safety properties:
        * the active firmware mode must match the baseline's mode, otherwise we
          could overwrite the wrong mode's curve slot;
        * if a baseline or an active record was lost, refuse to snapshot what
          may be a live custom curve as the new "factory" baseline;
        * the active record is persisted as ``pending`` before any hardware
          write, so guard/close/restore always know a write may be in effect.
        """
        cpu.validate_or_raise()
        gpu.validate_or_raise()
        with self._lock, self._data_lock():
            self._ensure_writable()
            baseline = self._load_baseline()
            baseline_created = False
            if baseline is None:
                if self.active_path.exists() or self._memory_active is not None:
                    raise FanServiceError(
                        "检测到活动曲线记录但缺少基线快照（baseline.json）。"
                        "为避免把正在生效的自定义曲线误存为“原厂基线”，已拒绝写入。"
                        "请先在 Armoury Crate 中切换一次风扇模式或重启以恢复固件默认曲线，"
                        "再删除数据目录中的 active.json 后重新应用。"
                    )
                baseline = self.snapshot_now()
                if not self._baseline_is_valid(baseline):
                    raise HardwareUnavailableError(
                        "无法建立完整的风扇基线快照（未读到 CPU/GPU 曲线槽位），已中止写入。"
                    )
                self._save_baseline(baseline)
                baseline_created = True
            else:
                if not self._baseline_is_valid(baseline):
                    raise FanServiceError(
                        "已保存的基线快照不完整或格式错误，已中止写入；"
                        "请在固件恢复默认后清空数据目录再试。"
                    )
                baseline_model = baseline.get("machine", {}).get("model")
                if baseline_model != self.machine.model:
                    raise WriteBlockedError(
                        "已保存的基线快照来自其他机型，已中止写入；请使用对应机型的数据目录。"
                    )

            self._assert_mode_aligned(baseline, "应用新曲线")
            previous_active = self._load_active()
            pending = {
                "applied_at": _now_iso(),
                "label": label,
                "source": source,
                "status": "pending",
                "perf_mode": baseline.get("perf_mode"),
                "cpu": list(cpu.encode()),
                "gpu": list(gpu.encode()),
                "cpu_curve_text": cpu.pretty(),
                "gpu_curve_text": gpu.pretty(),
                "model": self.model,
                "readback_note": "固件接受后本机实测回读可能暂时仍显示旧曲线，EC 按新曲线执行。",
            }
            try:
                self._save_active(pending)
            except Exception as exc:
                if baseline_created:
                    self._discard_baseline_quietly()
                raise FanServiceError(
                    f"无法写入状态文件 {self.active_path}：{exc}。未修改硬件，已中止。"
                ) from exc
            self._memory_active = pending

            cpu_res = self.atk.write_curve(ENDPOINT_CPU_FAN_CURVE, cpu.encode())
            if not cpu_res.accepted:
                # No hardware change happened. Restore the previous active
                # record (if any) instead of leaving the pending one behind.
                if isinstance(previous_active, dict) and not previous_active.get("corrupt"):
                    try:
                        self._save_active(previous_active)
                        self._memory_active = previous_active
                    except Exception:
                        self._remove_active_quietly()
                else:
                    self._remove_active_quietly()
                if baseline_created:
                    self._discard_baseline_quietly()
                self._log(
                    "ERROR",
                    f"CPU curve write rejected: code={cpu_res.code} winerr={cpu_res.win_error}",
                )
                raise FanWriteError(
                    "CPU 风扇曲线写入被固件拒绝"
                    f"（返回码 {cpu_res.code!r}，Windows 错误码 {cpu_res.win_error}）。"
                    "未修改任何设置。"
                )

            gpu_res = self.atk.write_curve(ENDPOINT_GPU_FAN_CURVE, gpu.encode())
            if not gpu_res.accepted:
                self._log(
                    "ERROR",
                    f"GPU curve write rejected after CPU succeeded: code={gpu_res.code} "
                    f"winerr={gpu_res.win_error}; rolling back",
                )
                rollback_ok = False
                try:
                    rollback = self._restore_from_baseline(baseline, attempts=1, wait=0.5)
                    rollback_ok = bool(rollback.get("verified"))
                except Exception as exc:  # never mask the original failure
                    self._log("ERROR", f"Rollback after GPU failure raised: {exc}")
                if rollback_ok:
                    # Hardware is back on the baseline; pending and any older
                    # active records are no longer accurate.
                    self._remove_active_quietly()
                    if baseline_created:
                        self._discard_baseline_quietly()
                detail = "已回滚到基线曲线" if rollback_ok else "回滚校验未通过，请执行恢复或重启"
                raise FanWriteError(
                    "GPU 风扇曲线写入被固件拒绝"
                    f"（返回码 {gpu_res.code!r}，Windows 错误码 {gpu_res.win_error}）；{detail}。"
                )

            active = dict(pending)
            active["status"] = "applied"
            active["write_codes"] = {"cpu": cpu_res.code, "gpu": gpu_res.code}
            try:
                self._save_active(active)
            except Exception as exc:
                # Hardware already changed; the pending record written before
                # the writes remains on disk, so guard/close/restore stay valid.
                self._log(
                    "WARNING",
                    f"Active state final save failed (pending record kept): {exc}",
                )
            self._memory_active = active
            self._log(
                "INFO",
                f"Applied fan profile label={label!r} source={source} "
                f"cpu_code={cpu_res.code} gpu_code={gpu_res.code} "
                f"baseline_created={baseline_created}",
            )
            return ApplyResult(
                label=label,
                source=source,
                cpu_code=cpu_res.code,
                gpu_code=gpu_res.code,
                baseline_created=baseline_created,
                active=active,
            )

    def apply_preset(self, key: str) -> ApplyResult:
        preset = get_preset(key)
        return self.apply_curves(preset.cpu, preset.gpu, label=preset.name, source=f"preset:{preset.key}")

    def _discard_baseline_quietly(self) -> None:
        try:
            self.baseline_path.unlink(missing_ok=True)
        except OSError:
            pass

    # ------------------------------------------------------------- restore path
    def _restore_from_baseline(
        self, baseline: dict, attempts: int | None = None, wait: float | None = None
    ) -> dict:
        attempts = attempts or RESTORE_VERIFY_ATTEMPTS
        wait = self.restore_wait if wait is None else float(wait)
        if not self._baseline_is_valid(baseline):
            raise RestoreError("基线快照结构不完整或已损坏，无法安全恢复。")
        slot_key = self._baseline_slot_key(baseline)
        slot = int(slot_key)
        targets = {
            "cpu": list(baseline["cpu_curves"][slot_key]),
            "gpu": list(baseline["gpu_curves"][slot_key]),
        }
        mode = baseline.get("perf_mode")
        last: dict = {}
        for attempt in range(1, attempts + 1):
            # Writes target the currently active mode's curve slot. Refuse to
            # proceed if the mode changed since the baseline was captured.
            self._assert_mode_aligned(baseline, "恢复固件曲线")
            commands: list[dict] = []
            for kind, endpoint in (
                ("cpu", ENDPOINT_CPU_FAN_CURVE),
                ("gpu", ENDPOINT_GPU_FAN_CURVE),
            ):
                res = self.atk.write_curve(endpoint, bytes(targets[kind]))
                commands.append(
                    {
                        "kind": kind,
                        "slot": slot,
                        "accepted": res.accepted,
                        "code": res.code,
                        "win_error": res.win_error,
                    }
                )
            time.sleep(wait)
            mismatches: list[str] = []
            readback: dict[str, dict] = {"cpu": {}, "gpu": {}}
            for kind, endpoint in (
                ("cpu", ENDPOINT_CPU_FAN_CURVE),
                ("gpu", ENDPOINT_GPU_FAN_CURVE),
            ):
                now = self.atk.read_curve(endpoint, slot)
                readback[kind][slot_key] = now
                if now is None or list(now[:16]) != targets[kind]:
                    mismatches.append(f"{kind.upper()} slot {slot}")
            mode_after = self.atk.read_performance_mode()
            if mode is not None and mode_after != mode:
                mismatches.append(f"MODE {mode_after!r} != {mode!r}")
            all_accepted = all(bool(cmd.get("accepted")) for cmd in commands)
            verified = bool(all_accepted and not mismatches)
            last = {
                "verified": verified,
                "attempts": attempt,
                "commands": commands,
                "readback": readback,
                "mode_readback": mode_after,
                "mode_expected": mode,
                "mismatches": mismatches,
                "all_commands_accepted": all_accepted,
                "slot": slot,
            }
            if verified:
                return last
            self._log(
                "WARNING",
                f"Restore verification failed (attempt {attempt}/{attempts}): "
                f"all_accepted={all_accepted} mismatches={mismatches}",
            )
        return last

    def restore(self) -> dict:
        """Restore the baseline curve for the active mode and verify readback.

        Only the baseline slot belonging to the captured mode is written; the
        firmware applies curve writes to the currently active mode. No mode,
        power-limit or other firmware setting is changed.
        """
        with self._lock, self._data_lock():
            self._ensure_writable()
            baseline = self._load_baseline()
            if baseline is None:
                raise NoBaselineError(
                    "没有找到基线快照（baseline.json），当前没有可由本工具恢复的曲线。"
                    "如果曾应用过曲线且数据目录被清空，请在 Armoury Crate 中切换一次风扇模式，"
                    "或执行一次 EC Reset / 重启以恢复固件默认曲线。"
                )
            if not self._baseline_is_valid(baseline):
                raise RestoreError(
                    "基线快照不完整或格式错误，无法安全恢复；请保留数据目录并重启电脑，"
                    "或在 Armoury Crate 中切换模式恢复默认曲线。"
                )
            baseline_model = baseline.get("machine", {}).get("model")
            if baseline_model != self.machine.model:
                raise RestoreError(
                    f"基线快照来自机型 {baseline_model}，当前机型为 {self.machine.model}；"
                    "已拒绝恢复，未修改曲线。"
                )
            try:
                result = self._restore_from_baseline(baseline)
            except ModeMismatchError as exc:
                raise RestoreError(str(exc)) from exc
            active = self._load_active()
            archive = {
                "restored_at": _now_iso(),
                "restore_result": result,
                "baseline": baseline,
                "active_before_restore": active,
            }
            try:
                _atomic_write_json(self.history_dir / f"restore_{_timestamp_slug()}.json", archive)
            except Exception as exc:
                # Hardware state is what matters most; do not fail a verified
                # restore just because the audit archive could not be written.
                self._log("WARNING", f"Restore archive write failed: {exc}")
            if not result.get("verified"):
                reasons: list[str] = []
                if result.get("mismatches"):
                    reasons.append("回读不一致：" + ", ".join(result["mismatches"]))
                if not result.get("all_commands_accepted"):
                    reasons.append("至少一条写入命令未被固件接受")
                raise RestoreError(
                    "已发送恢复命令，但校验未通过（" + "；".join(reasons or ["未知原因"]) + "）"
                    + "。请重试恢复；若仍失败，请重启电脑或执行 EC Reset。"
                )
            cleanup_errors: list[str] = []
            for path in (self.baseline_path, self.active_path):
                try:
                    path.unlink(missing_ok=True)
                except OSError as exc:
                    cleanup_errors.append(f"{path.name}: {exc}")
            if cleanup_errors:
                raise FanServiceError(
                    "硬件曲线已恢复并通过校验，但状态文件清理失败："
                    + "；".join(cleanup_errors)
                    + "。请重试 restore。"
                )
            self._memory_active = None
            self._log(
                "INFO",
                f"Restore verified: attempts={result.get('attempts')} "
                f"mode_readback={result.get('mode_readback')} slot={result.get('slot')}",
            )
            result = dict(result)
            result["restored"] = True
            return result

    # ------------------------------------------------------------- guard path
    def _active_is_max(self, active: Optional[dict]) -> bool:
        if not active:
            return False
        max_preset = PRESETS["max"]
        return (
            list(active.get("cpu", [])) == list(max_preset.cpu.encode())
            and list(active.get("gpu", [])) == list(max_preset.gpu.encode())
        )

    def guard_reason(self, live: Optional[dict] = None) -> Optional[str]:
        live = live or self.read_live()
        cpu = live.get("cpu_temp")
        gpu = live.get("gpu_temp")
        if cpu is not None and cpu >= GUARD_CPU_TEMP:
            return f"CPU {cpu}°C ≥ {GUARD_CPU_TEMP}°C"
        if gpu is not None and gpu > 0 and gpu >= GUARD_GPU_TEMP:
            return f"GPU {gpu}°C ≥ {GUARD_GPU_TEMP}°C"
        return None

    def trigger_guard(self, reason: str) -> Optional[ApplyResult]:
        """Switch an active custom profile to 100 % if a guard threshold is hit.

        Emergency path: cooling must not depend on baseline/state files being
        writable. It writes the two 100 % curves directly, never creates a
        baseline, and leaves any existing baseline untouched for later restore.
        """
        with self._lock, self._data_lock():
            active = self._load_active()
            if not active or self._active_is_max(active):
                return None
            if not self.writes_allowed:
                raise WriteBlockedError(self.write_block_reason or "写入被安全策略阻止")
            if not self.atk.connected:
                raise HardwareUnavailableError("ATKACPI 设备未连接")
            preset = PRESETS["max"]
            cpu_curve = preset.cpu.encode()
            gpu_curve = preset.gpu.encode()
            cpu_res = self.atk.write_curve(ENDPOINT_CPU_FAN_CURVE, cpu_curve)
            if not cpu_res.accepted:
                self._log(
                    "ERROR",
                    f"Guard CPU write rejected: code={cpu_res.code} winerr={cpu_res.win_error}",
                )
                raise FanWriteError(
                    "热保护切换 100% 曲线失败：CPU 曲线写入被固件拒绝"
                    f"（返回码 {cpu_res.code!r}，Windows 错误码 {cpu_res.win_error}）。"
                )
            gpu_res = self.atk.write_curve(ENDPOINT_GPU_FAN_CURVE, gpu_curve)
            if not gpu_res.accepted:
                self._log(
                    "ERROR",
                    f"Guard GPU write rejected after CPU succeeded: code={gpu_res.code} "
                    f"winerr={gpu_res.win_error}",
                )
                rollback_ok = False
                baseline = None
                try:
                    baseline = self._load_baseline()
                except Exception:
                    baseline = None
                if isinstance(baseline, dict) and self._baseline_is_valid(baseline):
                    slot_key = self._baseline_slot_key(baseline)
                    base_mode = baseline.get("perf_mode")
                    if base_mode is None or self.atk.read_performance_mode() == base_mode:
                        rb_cpu = self.atk.write_curve(
                            ENDPOINT_CPU_FAN_CURVE, bytes(baseline["cpu_curves"][slot_key])
                        )
                        rb_gpu = self.atk.write_curve(
                            ENDPOINT_GPU_FAN_CURVE, bytes(baseline["gpu_curves"][slot_key])
                        )
                        rollback_ok = bool(rb_cpu.accepted and rb_gpu.accepted)
                        self._log(
                            "WARNING", f"Guard fallback rollback attempted: ok={rollback_ok}"
                        )
                if rollback_ok:
                    self._remove_active_quietly()
                detail = (
                    "已回滚到基线曲线"
                    if rollback_ok
                    else "CPU 的 100% 曲线仍可能生效，GPU 全速曲线未写入"
                )
                raise FanWriteError(
                    "热保护切换 100% 曲线时 GPU 曲线写入被固件拒绝"
                    f"（返回码 {gpu_res.code!r}，Windows 错误码 {gpu_res.win_error}）；{detail}。"
                    "请立即检查散热并执行 restore 或重启。"
                )
            guard_active = {
                "applied_at": _now_iso(),
                "label": "热保护 · 全速",
                "source": "thermal_guard",
                "status": "applied",
                "perf_mode": self.atk.read_performance_mode(),
                "cpu": list(cpu_curve),
                "gpu": list(gpu_curve),
                "cpu_curve_text": preset.cpu.pretty(),
                "gpu_curve_text": preset.gpu.pretty(),
                "model": self.model,
                "write_codes": {"cpu": cpu_res.code, "gpu": gpu_res.code},
                "readback_note": "热保护直接写入 100% 曲线；不创建基线，回读可能滞后。",
            }
            self._memory_active = guard_active
            try:
                self._save_active(guard_active)
            except Exception as exc:
                self._log("ERROR", f"Guard state save failed (curves applied): {exc}")
            self._log("WARNING", f"Thermal guard triggered ({reason}); wrote 100% curves")
            return ApplyResult(
                label=guard_active["label"],
                source="thermal_guard",
                cpu_code=cpu_res.code,
                gpu_code=gpu_res.code,
                baseline_created=False,
                active=guard_active,
            )

    def check_and_trigger_guard(self, live: Optional[dict] = None) -> Optional[ApplyResult]:
        """Return the guard ApplyResult if it fired, otherwise None."""
        active = self._load_active()
        if not active or self._active_is_max(active):
            return None
        reason = self.guard_reason(live)
        if not reason:
            return None
        return self.trigger_guard(reason)

    # ------------------------------------------------------------- status paths
    def live_status(self) -> dict:
        """Lightweight data for frequent GUI polling (no curve reads)."""
        live = self.read_live()
        active = self._load_active()
        baseline = self.baseline_path.exists()
        guard_hit = None
        if active:
            try:
                guard_hit = self.guard_reason(live)
            except Exception:
                guard_hit = None
        return {
            "live": live,
            "active": active,
            "baseline_present": baseline,
            "writes_allowed": self.writes_allowed,
            "write_block_reason": self.write_block_reason,
            "guard_hit": guard_hit,
        }

    def probe(self) -> dict:
        """Read-only capability report used by CLI ``probe`` and docs."""
        info: dict = {
            "machine": self.machine.to_dict(),
            "backend": r"\\.\ATKACPI via AsusWmiAcpi.sys, IOCTL 0x0022240C",
            "atkacpi_connected": self.atk.connected,
            "writes_allowed": self.writes_allowed,
            "write_block_reason": self.write_block_reason,
            "live": self.read_live(),
            "curves": {"cpu": {}, "gpu": {}},
            "mid_fan_supported": False,
            "hysteresis_raw": self.atk.read_hysteresis_raw(),
            "capabilities": {},
        }
        for kind, endpoint in (("cpu", ENDPOINT_CPU_FAN_CURVE), ("gpu", ENDPOINT_GPU_FAN_CURVE)):
            for slot in CURVE_SLOTS:
                raw = self.atk.read_curve(endpoint, slot)
                info["curves"][kind][str(slot)] = raw
        mid_curve = self.atk.read_curve(0x00110032, 0)
        info["mid_fan_supported"] = bool(
            mid_curve is not None and self.atk.read_fan_units("mid") is not None
        )
        info["capabilities"] = {
            "cpu_fan_read": info["live"]["cpu_fan_units"] is not None,
            "gpu_fan_read": info["live"]["gpu_fan_units"] is not None,
            "cpu_temp_read": info["live"]["cpu_temp"] is not None,
            "gpu_temp_read": info["live"]["gpu_temp"] is not None,
            "cpu_curve_read": any(v is not None for v in info["curves"]["cpu"].values()),
            "gpu_curve_read": any(v is not None for v in info["curves"]["gpu"].values()),
            "hysteresis_read": info["hysteresis_raw"] is not None,
            "mid_fan": info["mid_fan_supported"],
            "model_verified": self.model_verified,
        }
        return info
