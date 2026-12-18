"""Safe built-in fan presets for the verified FX608LMG.

Every curve:
* covers 8 strictly increasing temperatures between 30 and 100 °C,
* never commands less than 20 % duty,
* never decreases duty as temperature rises,
* commands 100 % at the final point, which is <= 90 °C.
"""

from __future__ import annotations

from dataclasses import dataclass

from .curves import FanCurve


@dataclass(frozen=True)
class Preset:
    key: str
    name: str
    tagline: str
    description: str
    cpu: FanCurve
    gpu: FanCurve
    color: str


def _c(temps, speeds) -> FanCurve:
    curve = FanCurve(tuple(temps), tuple(speeds))
    curve.validate_or_raise()
    return curve


_QUIET_TEMPS = (50, 55, 60, 65, 70, 75, 82, 90)
_BALANCED_TEMPS = (45, 50, 55, 60, 65, 70, 78, 90)
_PERFORMANCE_TEMPS = (40, 45, 50, 55, 60, 65, 70, 80)
_MAX_TEMPS = (30, 35, 40, 45, 50, 55, 60, 65)

PRESETS: dict[str, Preset] = {
    "quiet": Preset(
        key="quiet",
        name="安静",
        tagline="低负载更安静 · 90°C 全速保护",
        description="最低 20% 起步，80°C 后逐步拉升，90°C 进入 100% 保护。",
        cpu=_c(_QUIET_TEMPS, (20, 21, 22, 24, 28, 36, 60, 100)),
        gpu=_c(_QUIET_TEMPS, (20, 22, 24, 26, 30, 38, 62, 100)),
        color="#38bdf8",
    ),
    "balanced": Preset(
        key="balanced",
        name="均衡",
        tagline="推荐日常使用 · 兼顾噪音与温度",
        description="在噪音与散热之间折中，适合办公、网页与轻度游戏。",
        cpu=_c(_BALANCED_TEMPS, (24, 28, 32, 36, 44, 54, 74, 100)),
        gpu=_c(_BALANCED_TEMPS, (26, 30, 34, 40, 48, 58, 76, 100)),
        color="#22c55e",
    ),
    "performance": Preset(
        key="performance",
        name="性能",
        tagline="更积极散热 · 80°C 即达到 100%",
        description="50°C 起明显提速，80°C 达到 100%；适合游戏与渲染。",
        cpu=_c(_PERFORMANCE_TEMPS, (35, 42, 50, 58, 66, 76, 88, 100)),
        gpu=_c(_PERFORMANCE_TEMPS, (38, 45, 54, 62, 72, 82, 92, 100)),
        color="#f59e0b",
    ),
    "max": Preset(
        key="max",
        name="最大",
        tagline="持续 100% · 散热最强、噪音最大",
        description="全程 100% 占空比，噪音最大；华硕官方说明手动 100% 不等于物理极限转速。",
        cpu=_c(_MAX_TEMPS, (100, 100, 100, 100, 100, 100, 100, 100)),
        gpu=_c(_MAX_TEMPS, (100, 100, 100, 100, 100, 100, 100, 100)),
        color="#ef4444",
    ),
}

PRESET_ORDER = ("quiet", "balanced", "performance", "max")


def get_preset(key: str) -> Preset:
    try:
        return PRESETS[key]
    except KeyError as exc:
        raise ValueError(f"未知预设：{key}；可选：{', '.join(PRESET_ORDER)}") from exc
