"""User-defined fan presets (stored as JSON in the service data directory)."""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from .curves import FanCurve
from .presets import PRESETS

MAX_CUSTOM_PRESETS = 20
MAX_NAME_LENGTH = 20


class CustomPresetError(ValueError):
    """Raised for invalid names/curves/storage operations."""


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _normalize_name(raw: object) -> str:
    if raw is None:
        raise CustomPresetError("预设名称不能为空。")
    name = " ".join(str(raw).split())
    if not name:
        raise CustomPresetError("预设名称不能为空。")
    if any(ord(ch) < 32 for ch in name):
        raise CustomPresetError("预设名称不能包含控制字符。")
    if len(name) > MAX_NAME_LENGTH:
        raise CustomPresetError(f"预设名称最多 {MAX_NAME_LENGTH} 个字符。")
    folded = name.casefold()
    for preset in PRESETS.values():
        if folded in {preset.name.casefold(), preset.key.casefold()}:
            raise CustomPresetError(f"“{preset.name}”是内置预设名称，请换一个名称。")
    return name


@dataclass(frozen=True)
class CustomPreset:
    id: str
    name: str
    cpu: FanCurve
    gpu: FanCurve
    created_at: str
    updated_at: str

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "cpu": self.cpu.to_dict(),
            "gpu": self.gpu.to_dict(),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: object) -> "CustomPreset":
        if not isinstance(data, dict):
            raise ValueError("预设条目必须是 JSON 对象")
        preset_id = data.get("id")
        name = data.get("name")
        if not isinstance(preset_id, str) or not preset_id.strip():
            raise ValueError("预设 id 无效")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("预设 name 无效")
        name = " ".join(name.split())
        if len(name) > MAX_NAME_LENGTH:
            raise ValueError(f"预设 name 超过 {MAX_NAME_LENGTH} 个字符")
        cpu = FanCurve.from_dict(data["cpu"])
        gpu = FanCurve.from_dict(data["gpu"])
        cpu.validate_or_raise()
        gpu.validate_or_raise()
        created = data.get("created_at") if isinstance(data.get("created_at"), str) else ""
        updated = data.get("updated_at") if isinstance(data.get("updated_at"), str) else ""
        return cls(
            id=preset_id.strip(),
            name=name,
            cpu=cpu,
            gpu=gpu,
            created_at=created,
            updated_at=updated,
        )


class CustomPresetStore:
    """Load/save user presets; rejects names that collide with built-ins."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.presets: list[CustomPreset] = []
        self.load_error: Optional[str] = None
        self.load()

    # ------------------------------------------------------------------ loading
    def load(self) -> None:
        self.presets = []
        self.load_error = None
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as exc:
            self.load_error = f"自定义预设文件无法读取或已损坏：{exc}"
            return
        raw_list = data.get("presets") if isinstance(data, dict) else None
        if not isinstance(raw_list, list):
            self.load_error = "自定义预设文件格式错误（缺少 presets 列表）。"
            return
        reserved = {p.name.casefold() for p in PRESETS.values()} | {
            p.key.casefold() for p in PRESETS.values()
        }
        seen_names: set[str] = set()
        seen_ids: set[str] = set()
        skipped = 0
        for item in raw_list:
            try:
                preset = CustomPreset.from_dict(item)
            except Exception:
                skipped += 1
                continue
            if preset.name.casefold() in reserved:
                skipped += 1
                continue
            if preset.id in seen_ids or preset.name.casefold() in seen_names:
                skipped += 1
                continue
            if len(self.presets) >= MAX_CUSTOM_PRESETS:
                skipped += 1
                continue
            self.presets.append(preset)
            seen_ids.add(preset.id)
            seen_names.add(preset.name.casefold())
        if skipped:
            self.load_error = f"自定义预设文件中有 {skipped} 个无效条目，已忽略。"

    # ------------------------------------------------------------------ saving
    def _save(self) -> None:
        payload = {"version": 1, "presets": [p.to_dict() for p in self.presets]}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=self.path.name + ".", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self.path)
        except Exception as exc:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise CustomPresetError(f"无法保存自定义预设文件：{exc}") from exc

    # ------------------------------------------------------------------ queries
    def get(self, preset_id: str) -> Optional[CustomPreset]:
        for preset in self.presets:
            if preset.id == preset_id:
                return preset
        return None

    def name_exists(self, name: str, exclude_id: Optional[str] = None) -> bool:
        folded = " ".join(name.split()).casefold()
        return any(
            p.name.casefold() == folded and p.id != exclude_id for p in self.presets
        )

    # ---------------------------------------------------------------- mutations
    @staticmethod
    def _validated_curves(cpu: FanCurve, gpu: FanCurve) -> tuple[FanCurve, FanCurve]:
        try:
            cpu = cpu if isinstance(cpu, FanCurve) else FanCurve.from_dict(cpu)  # type: ignore[arg-type]
            gpu = gpu if isinstance(gpu, FanCurve) else FanCurve.from_dict(gpu)  # type: ignore[arg-type]
            cpu.validate_or_raise()
            gpu.validate_or_raise()
        except (ValueError, KeyError, TypeError) as exc:
            raise CustomPresetError(f"曲线无效：{exc}") from exc
        return cpu, gpu

    def add(self, name: object, cpu: FanCurve, gpu: FanCurve) -> CustomPreset:
        clean_name = _normalize_name(name)
        if len(self.presets) >= MAX_CUSTOM_PRESETS:
            raise CustomPresetError(f"最多保存 {MAX_CUSTOM_PRESETS} 个自定义预设。")
        if self.name_exists(clean_name):
            raise CustomPresetError(f"已存在名为“{clean_name}”的自定义预设。")
        cpu, gpu = self._validated_curves(cpu, gpu)
        now = _now_iso()
        preset = CustomPreset(
            id=uuid.uuid4().hex,
            name=clean_name,
            cpu=cpu,
            gpu=gpu,
            created_at=now,
            updated_at=now,
        )
        self.presets.append(preset)
        try:
            self._save()
        except Exception:
            self.presets.pop()
            raise
        return preset

    def update(self, preset_id: str, cpu: FanCurve, gpu: FanCurve) -> CustomPreset:
        index = next((i for i, p in enumerate(self.presets) if p.id == preset_id), -1)
        if index < 0:
            raise CustomPresetError("找不到要更新的自定义预设。")
        cpu, gpu = self._validated_curves(cpu, gpu)
        old = self.presets[index]
        updated = CustomPreset(
            id=old.id,
            name=old.name,
            cpu=cpu,
            gpu=gpu,
            created_at=old.created_at,
            updated_at=_now_iso(),
        )
        self.presets[index] = updated
        try:
            self._save()
        except Exception:
            self.presets[index] = old
            raise
        return updated

    def delete(self, preset_id: str) -> bool:
        index = next((i for i, p in enumerate(self.presets) if p.id == preset_id), -1)
        if index < 0:
            return False
        old = self.presets.pop(index)
        try:
            self._save()
        except Exception:
            self.presets.insert(index, old)
            raise
        return True
