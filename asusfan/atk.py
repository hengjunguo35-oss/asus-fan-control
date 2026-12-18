"""Minimal, well-tested wrapper around the ASUS ATKACPI user-mode interface.

Protocol (reverse-engineered by the G-Helper project and re-verified on this
FX608LMG):

* Open ``\\\\.\\ATKACPI`` (provided by ASUS' signed ``AsusWmiAcpi.sys``).
* ``DeviceIoControl`` with control code ``0x0022240C``.
* Input buffer: ``uint32 method_id``, ``uint32 args_length``, then the args.
* ``DSTS`` (0x53545344) reads; for scalar values the first uint32 of the
  16-byte reply is ``value + 0x10000``.
* ``DEVS`` (0x53564544) writes; first uint32 of the reply is 1 on success.

Only fan curves are written by this tool. No EC registers or undocumented
low-level drivers are used.
"""

from __future__ import annotations

import ctypes
import struct
import threading
from ctypes import wintypes
from dataclasses import dataclass
from typing import Optional

FILE_NAME = r"\\.\ATKACPI"
IOCTL_ATK_ACPI_FUNCTION = 0x0022240C

METHOD_DSTS = 0x53545344  # "DSTS"
METHOD_DEVS = 0x53564544  # "DEVS"

ENDPOINT_CPU_FAN = 0x00110013
ENDPOINT_GPU_FAN = 0x00110014
ENDPOINT_MID_FAN = 0x00110031
ENDPOINT_CPU_FAN_CURVE = 0x00110024
ENDPOINT_GPU_FAN_CURVE = 0x00110025
ENDPOINT_MID_FAN_CURVE = 0x00110032
ENDPOINT_CPU_FAN_FLOOR = 0x00110026
ENDPOINT_GPU_FAN_FLOOR = 0x00110027
ENDPOINT_FAN_HYSTERESIS = 0x00110034
ENDPOINT_PERFORMANCE_MODE = 0x00120075
ENDPOINT_CPU_TEMP = 0x00120094
ENDPOINT_GPU_TEMP = 0x00120097

# Curves are selected by the second DSTS argument (0 balanced, 1 silent-ish,
# 2 performance-ish on this machine; 3+ alias slot 2). G-Helper calls these
# fan modes and swaps 1/2 for the public Armoury Crate mode numbering.
CURVE_SLOTS = (0, 1, 2)

FAN_UNITS_LIMIT = 120  # G-Helper sanity bound; units are 100 RPM each.


class AtkAcpiError(RuntimeError):
    """Raised when the vendor ATKACPI device cannot be used."""


@dataclass(frozen=True)
class SetCommandResult:
    """Result of a DEVS write command."""

    ok: bool
    accepted: bool
    code: Optional[int]
    win_error: int = 0


class AtkAcpi:
    """Thin wrapper around ``\\\\.\\ATKACPI``.

    The class is safe to share between threads (all ioctls are serialized).
    Create one instance per process. Use it as a context manager or call
    :meth:`close` explicitly.
    """

    def __init__(self, path: str = FILE_NAME) -> None:
        self._path = path
        self._handle: Optional[int] = None
        self._lock = threading.RLock()
        self._kernel32 = None
        self._open()

    # ------------------------------------------------------------------ setup
    def _load_kernel32(self):
        if not hasattr(ctypes, "WinDLL"):
            raise AtkAcpiError("AsusFanControl 仅支持 Windows")
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        k.CreateFileW.restype = wintypes.HANDLE
        k.DeviceIoControl.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            wintypes.LPVOID,
        ]
        k.DeviceIoControl.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.CloseHandle.restype = wintypes.BOOL
        return k

    def _open(self) -> None:
        self._kernel32 = self._load_kernel32()
        handle = self._kernel32.CreateFileW(
            self._path,
            0xC0000000,  # GENERIC_READ | GENERIC_WRITE
            3,  # FILE_SHARE_READ | FILE_SHARE_WRITE
            None,
            3,  # OPEN_EXISTING
            0x80,  # FILE_ATTRIBUTE_NORMAL
            None,
        )
        if handle in (None, 0, ctypes.c_void_p(-1).value):
            err = ctypes.get_last_error()
            raise AtkAcpiError(
                "无法打开 ASUS ATKACPI 设备 (\\\\.\\ATKACPI)，"
                f"Windows 错误码 {err}。请确认这是华硕笔记本、已安装 "
                "ASUS System Control Interface v3 / ATKWMIACPI 驱动；"
                "若驱动正常，可尝试以管理员身份运行。"
            )
        self._handle = handle

    # ------------------------------------------------------------- life cycle
    def close(self) -> None:
        with self._lock:
            if self._handle:
                try:
                    self._kernel32.CloseHandle(self._handle)
                finally:
                    self._handle = None

    @property
    def connected(self) -> bool:
        return bool(self._handle)

    def __enter__(self) -> "AtkAcpi":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ---------------------------------------------------------------- raw I/O
    def _ioctl_locked(self, method: int, args: bytes, out_size: int = 64):
        if not self._handle:
            raise AtkAcpiError("ATKACPI 设备已关闭")
        in_buffer = struct.pack("<II", method, len(args)) + args
        out_buffer = ctypes.create_string_buffer(out_size)
        returned = wintypes.DWORD(0)
        ok = self._kernel32.DeviceIoControl(
            self._handle,
            IOCTL_ATK_ACPI_FUNCTION,
            in_buffer,
            len(in_buffer),
            out_buffer,
            out_size,
            ctypes.byref(returned),
            None,
        )
        last_error = ctypes.get_last_error()
        return bool(ok), out_buffer.raw, int(returned.value), last_error

    def _read(self, endpoint: int, arg2: int = 0, out_size: int = 64):
        with self._lock:
            return self._ioctl_locked(
                METHOD_DSTS,
                struct.pack("<II", endpoint & 0xFFFFFFFF, arg2 & 0xFFFFFFFF),
                out_size,
            )

    def _write(self, endpoint: int, payload: bytes) -> SetCommandResult:
        if not 1 <= len(payload) <= 64:
            raise ValueError("payload 长度必须在 1..64 字节之间")
        with self._lock:
            ok, out, returned, err = self._ioctl_locked(
                METHOD_DEVS, struct.pack("<I", endpoint & 0xFFFFFFFF) + payload, 16
            )
        code = struct.unpack_from("<I", out, 0)[0] if ok and returned >= 4 else None
        return SetCommandResult(ok=ok, accepted=bool(ok and code == 1), code=code, win_error=err)

    # ----------------------------------------------------------- high-level API
    def device_get_raw(self, endpoint: int) -> Optional[int]:
        """Return the raw first uint32 of a DSTS read, or None if unsupported."""
        ok, out, returned, _err = self._read(endpoint, 0, 64)
        if not ok or returned < 4:
            return None
        return struct.unpack_from("<I", out, 0)[0]

    def device_get(self, endpoint: int) -> Optional[int]:
        """Return the decoded scalar (raw - 0x10000), or None if unsupported."""
        raw = self.device_get_raw(endpoint)
        if raw is None:
            return None
        return raw - 0x10000

    def device_set(self, endpoint: int, payload: bytes) -> SetCommandResult:
        """Send a DEVS write. ``accepted`` is true only when firmware returns 1."""
        return self._write(endpoint, bytes(payload))

    def read_curve(self, endpoint: int, slot: int = 0) -> Optional[list[int]]:
        """Read a 16-byte fan curve (8 temperatures then 8 duty percentages)."""
        ok, out, returned, _err = self._read(endpoint, slot, 64)
        if not ok or returned < 16:
            return None
        return list(out[:16])

    def read_fan_units(self, device: str) -> Optional[int]:
        """Return fan speed in 100-RPM units (0..120), or None if unavailable."""
        endpoint = {
            "cpu": ENDPOINT_CPU_FAN,
            "gpu": ENDPOINT_GPU_FAN,
            "mid": ENDPOINT_MID_FAN,
        }.get(device)
        if endpoint is None:
            raise ValueError(f"unknown fan device: {device}")
        value = self.device_get(endpoint)
        if value is None or value < 0 or value > FAN_UNITS_LIMIT:
            return None
        return value

    def read_fan_rpm(self, device: str) -> Optional[int]:
        units = self.read_fan_units(device)
        return None if units is None else units * 100

    def read_cpu_temp(self) -> Optional[int]:
        value = self.device_get(ENDPOINT_CPU_TEMP)
        return value if value is not None and 0 <= value <= 130 else None

    def read_gpu_temp(self) -> Optional[int]:
        """Return GPU temperature in °C. 0 usually means the dGPU is powered off."""
        value = self.device_get(ENDPOINT_GPU_TEMP)
        return value if value is not None and 0 <= value <= 130 else None

    def read_performance_mode(self) -> Optional[int]:
        return self.device_get(ENDPOINT_PERFORMANCE_MODE)

    def read_hysteresis_raw(self) -> Optional[int]:
        return self.device_get_raw(ENDPOINT_FAN_HYSTERESIS)

    def write_curve(self, endpoint: int, curve: bytes) -> SetCommandResult:
        if len(curve) != 16:
            raise ValueError("风扇曲线必须正好是 16 字节")
        return self.device_set(endpoint, bytes(curve))


def decode_mode(value: Optional[int]) -> str:
    """Human-readable label for the raw ASUS mode value (best-effort)."""
    labels = {
        0: "平衡",
        1: "增强 (Turbo)",
        2: "静音",
        3: "固件模式 3 (本机当前为增强/极速档)",
        4: "手动",
    }
    if value is None:
        return "不可用"
    return labels.get(value, f"未知 ({value})")
