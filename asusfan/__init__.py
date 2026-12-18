"""AsusFanControl core package.

Only uses the vendor-provided ATKACPI device exposed by AsusWmiAcpi.sys.
No kernel driver, no EC register writes and no Armoury Crate files are modified.
"""

from .atk import (
    AtkAcpi,
    AtkAcpiError,
    SetCommandResult,
    ENDPOINT_CPU_FAN,
    ENDPOINT_CPU_FAN_CURVE,
    ENDPOINT_CPU_TEMP,
    ENDPOINT_GPU_FAN,
    ENDPOINT_GPU_FAN_CURVE,
    ENDPOINT_GPU_TEMP,
    ENDPOINT_MID_FAN,
    ENDPOINT_PERFORMANCE_MODE,
)

__all__ = [
    "AtkAcpi",
    "AtkAcpiError",
    "SetCommandResult",
    "ENDPOINT_CPU_FAN",
    "ENDPOINT_CPU_FAN_CURVE",
    "ENDPOINT_CPU_TEMP",
    "ENDPOINT_GPU_FAN",
    "ENDPOINT_GPU_FAN_CURVE",
    "ENDPOINT_GPU_TEMP",
    "ENDPOINT_MID_FAN",
    "ENDPOINT_PERFORMANCE_MODE",
]

__version__ = "1.1.0"
