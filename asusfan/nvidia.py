"""Optional NVIDIA GPU temperature reader via NVML (read-only, no subprocess).

On this FX608LMG the ASUS ACPI GPU temperature endpoint (0x00120097) returns 0
while the RTX 5060 Laptop GPU is active, but NVML reports the real temperature.
The service therefore uses ACPI first and falls back to NVML only when ACPI has
no positive reading.
"""

from __future__ import annotations

import ctypes
from typing import Optional

NVML_SUCCESS = 0
NVML_TEMPERATURE_GPU = 0


class NvmlReader:
    """Tiny NVML wrapper. Never raises from temperature(); returns None instead."""

    def __init__(self) -> None:
        self._lib = None
        self._handle = None
        self._name: Optional[str] = None
        self._available = False
        lib = None
        initialized = False
        try:
            if not hasattr(ctypes, "WinDLL"):
                return
            lib = ctypes.WinDLL("nvml.dll")
            lib.nvmlInit_v2.restype = ctypes.c_int
            if lib.nvmlInit_v2() != NVML_SUCCESS:
                return
            initialized = True
            lib.nvmlDeviceGetCount_v2.argtypes = [ctypes.POINTER(ctypes.c_uint)]
            lib.nvmlDeviceGetCount_v2.restype = ctypes.c_int
            count = ctypes.c_uint(0)
            if lib.nvmlDeviceGetCount_v2(ctypes.byref(count)) != NVML_SUCCESS or count.value < 1:
                try:
                    lib.nvmlShutdown()
                except Exception:
                    pass
                return
            lib.nvmlDeviceGetHandleByIndex_v2.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)]
            lib.nvmlDeviceGetHandleByIndex_v2.restype = ctypes.c_int
            handle = ctypes.c_void_p()
            if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)) != NVML_SUCCESS:
                try:
                    lib.nvmlShutdown()
                except Exception:
                    pass
                return
            lib.nvmlDeviceGetTemperature.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
            lib.nvmlDeviceGetTemperature.restype = ctypes.c_int
            lib.nvmlDeviceGetName.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint]
            lib.nvmlDeviceGetName.restype = ctypes.c_int
            lib.nvmlShutdown.restype = ctypes.c_int
            self._lib = lib
            self._handle = handle
            self._available = True
            buffer = ctypes.create_string_buffer(96)
            if lib.nvmlDeviceGetName(handle, buffer, 96) == NVML_SUCCESS:
                self._name = buffer.value.decode("utf-8", "replace")
        except Exception:
            if initialized and lib is not None:
                try:
                    lib.nvmlShutdown()
                except Exception:
                    pass
            self._lib = None
            self._handle = None
            self._available = False

    @property
    def available(self) -> bool:
        return self._available

    @property
    def name(self) -> Optional[str]:
        return self._name

    def temperature(self) -> Optional[int]:
        if not self._available or self._lib is None:
            return None
        try:
            value = ctypes.c_uint(0)
            rc = self._lib.nvmlDeviceGetTemperature(
                self._handle, NVML_TEMPERATURE_GPU, ctypes.byref(value)
            )
            if rc != NVML_SUCCESS:
                return None
            temp = int(value.value)
            return temp if 0 <= temp <= 130 else None
        except Exception:
            return None

    def close(self) -> None:
        if self._lib is not None:
            try:
                self._lib.nvmlShutdown()
            except Exception:
                pass
        self._lib = None
        self._handle = None
        self._available = False
