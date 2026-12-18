"""Fan-curve data type, safety validation and text parsing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Sequence

N_POINTS = 8
MIN_TEMP = 30
MAX_TEMP = 100
MIN_SPEED = 20
MAX_SPEED = 100
SAFE_FULL_TEMP = 90

_POINT_RE = re.compile(r"^\s*(\d{1,3})\s*[:@/]\s*(\d{1,3})\s*$")


@dataclass(frozen=True)
class FanCurve:
    """An 8-point ASUS fan curve: temperatures (°C) and duty percentages (%)."""

    temps: tuple[int, ...]
    speeds: tuple[int, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "temps", tuple(int(v) for v in self.temps))
        object.__setattr__(self, "speeds", tuple(int(v) for v in self.speeds))

    @property
    def pairs(self) -> tuple[tuple[int, int], ...]:
        return tuple(zip(self.temps, self.speeds))

    def encode(self) -> bytes:
        if len(self.temps) != N_POINTS or len(self.speeds) != N_POINTS:
            raise ValueError("风扇曲线必须包含 8 个温度点和 8 个转速点")
        data = bytes(self.temps) + bytes(self.speeds)
        if len(data) != 16:
            raise ValueError("风扇曲线必须编码为 16 字节")
        return data

    @classmethod
    def decode(cls, data: Sequence[int]) -> "FanCurve":
        raw = list(data)
        if len(raw) < 16:
            raise ValueError(f"曲线数据不足 16 字节（实际 {len(raw)}）")
        return cls(tuple(raw[:8]), tuple(raw[8:16]))

    @classmethod
    def from_pairs(cls, pairs: Iterable[Sequence[int]]) -> "FanCurve":
        items = [(int(a), int(b)) for a, b in pairs]
        return cls(tuple(a for a, _ in items), tuple(b for _, b in items))

    def to_dict(self) -> dict:
        return {"temps": list(self.temps), "speeds": list(self.speeds)}

    @classmethod
    def from_dict(cls, data: dict) -> "FanCurve":
        return cls(tuple(data["temps"]), tuple(data["speeds"]))

    def validate(self) -> list[str]:
        """Return a list of human-readable safety/format problems (empty = OK)."""
        errors: list[str] = []
        if len(self.temps) != N_POINTS or len(self.speeds) != N_POINTS:
            errors.append(
                f"需要 8 个温度点和 8 个转速点（当前 {len(self.temps)} / {len(self.speeds)}）"
            )
            return errors
        for i, t in enumerate(self.temps, 1):
            if not MIN_TEMP <= t <= MAX_TEMP:
                errors.append(f"第 {i} 点温度 {t}°C 超出允许范围 {MIN_TEMP}–{MAX_TEMP}°C")
        for i in range(1, N_POINTS):
            if self.temps[i] <= self.temps[i - 1]:
                errors.append(
                    f"温度点必须严格递增：第 {i} 点 {self.temps[i - 1]}°C 不小于第 {i + 1} 点 {self.temps[i]}°C"
                )
        if self.temps[-1] > SAFE_FULL_TEMP:
            errors.append(
                f"最高温度点必须不高于 {SAFE_FULL_TEMP}°C（当前 {self.temps[-1]}°C），"
                "以保证高温时进入 100% 保护"
            )
        for i, s in enumerate(self.speeds, 1):
            if not MIN_SPEED <= s <= MAX_SPEED:
                errors.append(f"第 {i} 点转速 {s}% 超出允许范围 {MIN_SPEED}–{MAX_SPEED}%")
        for i in range(1, N_POINTS):
            if self.speeds[i] < self.speeds[i - 1]:
                errors.append(
                    f"转速必须随温度升高而不下降：第 {i} 点 {self.speeds[i - 1]}% 高于第 {i + 1} 点 {self.speeds[i]}%"
                )
        if self.speeds[-1] != MAX_SPEED:
            errors.append("最高温度点必须设为 100% 转速，避免高温散热不足")
        for i, (t, s) in enumerate(self.pairs, 1):
            if t >= 85 and s < 80:
                errors.append(f"第 {i} 点 {t}°C 时转速仅 {s}%：85°C 及以上至少应为 80%")
            elif t >= 80 and s < 50:
                errors.append(f"第 {i} 点 {t}°C 时转速仅 {s}%：80°C 及以上至少应为 50%")
        return errors

    def validate_or_raise(self) -> None:
        errors = self.validate()
        if errors:
            raise ValueError("；".join(errors))

    def interpolate_speed(self, temp: float) -> float:
        """Linear preview between the configured points (firmware may differ)."""
        if temp <= self.temps[0]:
            return float(self.speeds[0])
        if temp >= self.temps[-1]:
            return float(self.speeds[-1])
        for i in range(1, N_POINTS):
            if temp <= self.temps[i]:
                t0, t1 = self.temps[i - 1], self.temps[i]
                s0, s1 = self.speeds[i - 1], self.speeds[i]
                if t1 == t0:
                    return float(max(s0, s1))
                return s0 + (s1 - s0) * (temp - t0) / (t1 - t0)
        return float(self.speeds[-1])

    def format_pairs(self) -> str:
        return ",".join(f"{t}:{s}" for t, s in self.pairs)

    def pretty(self) -> str:
        return " / ".join(f"{t}°C→{s}%" for t, s in self.pairs)


def parse_curve_spec(text: str) -> FanCurve:
    """Parse ``"45:24,50:28,...,90:100"`` into a validated 8-point curve."""
    tokens = [p for p in re.split(r"[,;，；\s]+", text.strip()) if p]
    if len(tokens) != N_POINTS:
        raise ValueError(
            f"自定义曲线需要 8 个“温度:转速”点（当前 {len(tokens)} 个）；"
            "示例：45:24,50:28,55:32,60:36,65:44,70:54,78:74,90:100"
        )
    pairs: list[tuple[int, int]] = []
    for idx, token in enumerate(tokens, 1):
        match = _POINT_RE.match(token)
        if not match:
            raise ValueError(f"第 {idx} 个点格式错误：{token!r}；应为“温度:转速”")
        pairs.append((int(match.group(1)), int(match.group(2))))
    curve = FanCurve.from_pairs(pairs)
    curve.validate_or_raise()
    return curve


def is_blank_curve(raw: Sequence[int] | None) -> bool:
    return raw is None or len(raw) < 16 or all(int(v) == 0 for v in raw[:16])
