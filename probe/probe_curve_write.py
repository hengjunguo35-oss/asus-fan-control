# -*- coding: utf-8 -*-
"""Controlled, reversible fan-curve write test on ASUS FX608LMG.

Sequence:
  1. Read and save the original mode + fan curves (CPU/GPU) for all readable slots.
  2. Write a deliberately higher but safe custom curve to the active performance mode
     (no mode change, no power-limit change, no hysteresis change).
  3. Verify readback and observe fan RPM for ~12 s.
  4. Always restore the original curves and original mode, then verify.

Only the documented ASUS ATKACPI user-mode interface is used (no EC registers).
"""
import ctypes
import json
import struct
import sys
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

STATE_DIR = Path(__file__).resolve().parent.parent / "data"
STATE_DIR.mkdir(parents=True, exist_ok=True)

IOCTL = 0x0022240C
DSTS = 0x53545344
DEVS = 0x53564544
MODE = 0x00120075
CPU_FAN, GPU_FAN, CPU_TEMP, GPU_TEMP = 0x00110013, 0x00110014, 0x00120094, 0x00120097
CPU_CURVE, GPU_CURVE = 0x00110024, 0x00110025

TEST_CPU = [40, 45, 50, 55, 60, 65, 70, 80, 60, 70, 75, 80, 85, 90, 95, 100]
TEST_GPU = [40, 45, 50, 55, 60, 65, 70, 80, 60, 70, 75, 80, 85, 90, 95, 100]

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                 wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                     wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
kernel32.DeviceIoControl.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


class Atk:
    def __init__(self):
        self.h = kernel32.CreateFileW(r"\\.\ATKACPI", 0xC0000000, 3, None, 3, 0x80, None)
        if self.h in (None, 0, ctypes.c_void_p(-1).value):
            raise OSError(f"cannot open ATKACPI: winerr={ctypes.get_last_error()}")

    def close(self):
        if self.h:
            kernel32.CloseHandle(self.h)
            self.h = None

    def call(self, method, args, out_size=64):
        buf = struct.pack("<II", method, len(args)) + args
        out = ctypes.create_string_buffer(out_size)
        ret = wintypes.DWORD(0)
        ok = kernel32.DeviceIoControl(self.h, IOCTL, buf, len(buf), out, out_size, ctypes.byref(ret), None)
        return ok, out.raw, ret.value, ctypes.get_last_error()

    def get(self, ep):
        ok, out, ret, err = self.call(DSTS, struct.pack("<II", ep, 0), 64)
        if not ok:
            return None
        return struct.unpack("<I", out[:4])[0]

    def get_minus(self, ep):
        v = self.get(ep)
        return None if v is None else v - 0x10000

    def set(self, ep, payload: bytes):
        ok, out, ret, err = self.call(DEVS, struct.pack("<I", ep) + payload, 16)
        code = struct.unpack("<I", out[:4])[0] if ok else None
        return {"ok": ok, "ret": ret, "err": err, "code": code}

    def curve_read(self, ep, arg2):
        ok, out, ret, err = self.call(DSTS, struct.pack("<II", ep, arg2), 64)
        return list(out[:16]) if ok else None

    def curve_write(self, ep, curve):
        return self.set(ep, bytes(curve))


def read_state(a: Atk):
    st = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "perf_mode": a.get_minus(MODE),
        "cpu_fan_units": a.get_minus(CPU_FAN),
        "gpu_fan_units": a.get_minus(GPU_FAN),
        "cpu_temp": a.get_minus(CPU_TEMP),
        "gpu_temp": a.get_minus(GPU_TEMP),
        "hysteresis_raw": a.get(0x00110034),
        "cpu_curves": {str(m): a.curve_read(CPU_CURVE, m) for m in (0, 1, 2)},
        "gpu_curves": {str(m): a.curve_read(GPU_CURVE, m) for m in (0, 1, 2)},
    }
    return st


def fmt_curve(c):
    return f"T={c[:8]} S={c[8:]}" if c else "None"


def main():
    a = Atk()
    baseline = read_state(a)
    saved = STATE_DIR / "baseline_state.json"
    if not saved.exists():
        saved.write_text(json.dumps(baseline, ensure_ascii=False, indent=2), encoding="utf-8")
        print("saved new baseline ->", saved)
    else:
        print("baseline file already exists (keeping original)", saved)
    print("BASELINE:", json.dumps(baseline, ensure_ascii=False))
    print("active CPU curve (arg2=2):", fmt_curve(baseline["cpu_curves"]["2"]))
    print("active GPU curve (arg2=2):", fmt_curve(baseline["gpu_curves"]["2"]))
    original_cpu = baseline["cpu_curves"]["2"]
    original_gpu = baseline["gpu_curves"]["2"]

    log = {"started": datetime.now().isoformat(timespec="seconds"), "baseline": baseline, "samples": []}
    rc = 1
    try:
        print("\n== writing test CPU curve ==")
        r = a.curve_write(CPU_CURVE, TEST_CPU)
        print("CPU DEVS result:", r)
        print("CPU readback arg2=2:", fmt_curve(a.curve_read(CPU_CURVE, 2)))
        print("== writing test GPU curve ==")
        r = a.curve_write(GPU_CURVE, TEST_GPU)
        print("GPU DEVS result:", r)
        print("GPU readback arg2=2:", fmt_curve(a.curve_read(GPU_CURVE, 2)))
        log["write_results"] = {"cpu": r}
        log["cpu_readback"] = a.curve_read(CPU_CURVE, 2)
        log["gpu_readback"] = a.curve_read(GPU_CURVE, 2)

        print("\n== observing for 12 seconds ==")
        for i in range(13):
            s = read_state(a)
            s.pop("cpu_curves", None); s.pop("gpu_curves", None)
            log["samples"].append(s)
            print(f"t={i:2d}s cpu={s['cpu_fan_units']}x100rpm gpu={s['gpu_fan_units']}x100rpm "
                  f"cpuT={s['cpu_temp']}C gpuT={s['gpu_temp']}C mode={s['perf_mode']}")
            if i < 12:
                time.sleep(1)
        rc = 0
    except Exception as exc:
        print("TEST ERROR:", repr(exc))
    finally:
        print("\n== RESTORING ==")
        # Restore all three known curve slots to be safe, then the original mode.
        ok_all = True
        for m, c in baseline["cpu_curves"].items():
            if c:
                r = a.curve_write(CPU_CURVE, c)
                print(f"restore CPU slot {m}: {r}")
                ok_all = ok_all and (r.get("code") == 1)
        for m, c in baseline["gpu_curves"].items():
            if c:
                r = a.curve_write(GPU_CURVE, c)
                print(f"restore GPU slot {m}: {r}")
                ok_all = ok_all and (r.get("code") == 1)
        if baseline["perf_mode"] is not None:
            print("restore mode", baseline["perf_mode"], ":", a.set(MODE, struct.pack("<I", baseline["perf_mode"])))
        time.sleep(1)
        after = read_state(a)
        print("AFTER RESTORE:", json.dumps(after, ensure_ascii=False))
        cpu_ok = after["cpu_curves"]["2"] == original_cpu
        gpu_ok = after["gpu_curves"]["2"] == original_gpu
        print(f"readback verification: cpu_restored={cpu_ok} gpu_restored={gpu_ok} mode={after['perf_mode']}")
        log["restore"] = {"after": after, "cpu_restored": cpu_ok, "gpu_restored": gpu_ok, "all_commands_ok": ok_all}
        log["finished"] = datetime.now().isoformat(timespec="seconds")
        out = STATE_DIR / f"write_test_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        out.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
        print("test log ->", out)
        a.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
