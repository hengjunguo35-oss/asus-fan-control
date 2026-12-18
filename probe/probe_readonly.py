# -*- coding: utf-8 -*-
"""Read-only probe for ASUS ATKACPI (AsusWmiAcpi.sys) on this machine.

Protocol derived from G-Helper's AsusACPI.cs (GPL-3.0):
  CreateFile("\\\\.\\ATKACPI"), DeviceIoControl(0x0022240C, in, out)
  in  = uint32 method_id + uint32 args_len + args
  out = 16 bytes; for DSTS the first uint32 is (status + 0x10000).
No write methods are called here.
"""
import ctypes
import struct
import sys
from ctypes import wintypes

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 1
FILE_SHARE_WRITE = 2
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
IOCTL_ATK_ACPI_FUNCTION = 0x0022240C

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                 wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                     wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
kernel32.DeviceIoControl.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

DSTS = 0x53545344  # "DSTS"
DEVS = 0x53564544  # "DEVS"
INIT = 0x54494E49  # "INIT"

ENDPOINTS = {
    "CPU_FAN (0x00110013)": 0x00110013,
    "GPU_FAN (0x00110014)": 0x00110014,
    "MID_FAN (0x00110031)": 0x00110031,
    "PERFORMANCE_MODE (0x00120075)": 0x00120075,
    "CPU_TEMP (0x00120094)": 0x00120094,
    "GPU_TEMP (0x00120097)": 0x00120097,
    "DEVS_CPU_FAN (0x00110022)": 0x00110022,
    "DEVS_GPU_FAN (0x00110023)": 0x00110023,
    "FAN_HYSTERESIS (0x00110034)": 0x00110034,
}


class AtkAcpi:
    def __init__(self):
        self.handle = None
        self.last_error = None
        try:
            self.handle = kernel32.CreateFileW(r"\\.\ATKACPI", GENERIC_READ | GENERIC_WRITE,
                                               FILE_SHARE_READ | FILE_SHARE_WRITE, None,
                                               OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None)
        except Exception as exc:  # pragma: no cover
            self.last_error = repr(exc)
        if self.handle in (None, 0, INVALID_HANDLE_VALUE):
            self.last_error = ctypes.get_last_error()
            self.handle = None

    def close(self):
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = None

    def control(self, in_buffer: bytes, out_size: int = 16):
        out = ctypes.create_string_buffer(out_size)
        returned = wintypes.DWORD(0)
        ok = kernel32.DeviceIoControl(self.handle, IOCTL_ATK_ACPI_FUNCTION,
                                      in_buffer, len(in_buffer), out, out_size,
                                      ctypes.byref(returned), None)
        err = ctypes.get_last_error()
        return ok, out.raw, returned.value, err

    def call(self, method: int, args: bytes = b""):
        buf = struct.pack("<II", method, len(args)) + args
        return self.control(buf)

    def device_get(self, endpoint: int):
        ok, out, returned, err = self.call(DSTS, struct.pack("<II", endpoint, 0))
        raw = out[:4]
        if not ok:
            return {"ok": False, "winerr": err, "returned": returned, "out_hex": out.hex()}
        val = struct.unpack("<I", raw)[0]
        signed = struct.unpack("<i", raw)[0]
        return {"ok": True, "raw_u32": val, "raw_hex": raw.hex(), "minus_0x10000": signed - 65536,
                "returned": returned, "out_hex": out.hex()}


def main():
    dev = AtkAcpi()
    print("ATKACPI handle:", "OPEN" if dev.handle else f"FAILED err={dev.last_error}")
    if not dev.handle:
        return 1

    print("\n== DSTS endpoint reads (read-only) ==")
    for name, ep in ENDPOINTS.items():
        r = dev.device_get(ep)
        if r["ok"]:
            print(f"{name}: raw_u32=0x{r['raw_u32']:08X}  minus_0x10000={r['minus_0x10000']}  out={r['out_hex']}")
        else:
            print(f"{name}: FAILED winerr={r.get('winerr')} out={r.get('out_hex')}")

    print("\n== Fan curve read (DSTS + mode) ==")
    for name, ep in (("CPU_CURVE", 0x00110024), ("GPU_CURVE", 0x00110025), ("MID_CURVE", 0x00110032)):
        for mode in (0, 1, 2):
            ok, out, returned, err = dev.call(DSTS, struct.pack("<III", ep, 0, mode))
            temps = list(out[4:12])
            speeds = list(out[12:16])
            print(f"{name} mode={mode}: ok={ok} err={err} returned={returned} out={out.hex()}")
            if len(out) >= 20:
                pass
        # Also try the 8+args style? DSTS normally only supports 8-byte args; print anyway.

    # Try reading fan curve the way G-Helper DeviceGetBuffer does with 20-byte out buffer
    print("\n== Fan curve read, 64-byte output buffers ==")
    for name, ep in (("CPU_CURVE", 0x00110024), ("GPU_CURVE", 0x00110025), ("MID_CURVE", 0x00110032)):
        for mode in (0, 1, 2):
            buf = struct.pack("<III", ep, 0, mode)
            ok, out, returned, err = dev.control(buf, 64)
            vals = list(out[:16])
            print(f"{name} mode={mode}: ok={ok} err={err} returned={returned} out16={vals} full={out.hex()}")

    dev.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
