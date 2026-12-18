#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Command-line interface for AsusFanControl (FX608LMG verified)."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Optional

from asusfan import AtkAcpi, AtkAcpiError
from asusfan.app import (
    GUARD_CPU_TEMP,
    GUARD_GPU_TEMP,
    ApplyResult,
    FanService,
    FanServiceError,
    FanWriteError,
    HardwareUnavailableError,
    NoBaselineError,
    RestoreError,
    WriteBlockedError,
)
from asusfan.curves import FanCurve, parse_curve_spec
from asusfan.presets import PRESETS, PRESET_ORDER, get_preset
from asusfan.sysinfo import read_machine_info

__version__ = "1.1.0"


def _safe_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if not stream.isatty():
                # Captured/redirected output (including DSH and CI logs) is UTF-8.
                stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
            else:
                stream.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def _fmt_temp(value: Optional[int]) -> str:
    return "—" if value is None else f"{value}°C"


def _fmt_gpu_temp(value: Optional[int]) -> str:
    if value is None:
        return "—"
    if value == 0:
        return "— (独显休眠)"
    return f"{value}°C"


def _fmt_rpm(value: Optional[int]) -> str:
    return "—" if value is None else f"{value} RPM"


def _fmt_mode(live: dict) -> str:
    mode = live.get("perf_mode")
    return "—" if mode is None else f"{mode}（{live.get('perf_mode_label', '')}）"


def _print_live(live: dict) -> None:
    gpu_temp = live.get("gpu_temp")
    if gpu_temp is not None and gpu_temp > 0 and live.get("gpu_temp_source") == "nvml":
        gpu_text = f"{gpu_temp}°C (NVML)"
    else:
        gpu_text = _fmt_gpu_temp(gpu_temp)
    gpu_fan_rpm = live.get("gpu_fan_rpm")
    if gpu_fan_rpm is None:
        gpu_fan_text = "—"
    elif gpu_fan_rpm == 0:
        gpu_fan_text = "0 RPM（空闲停转）"
    else:
        gpu_fan_text = f"{gpu_fan_rpm} RPM"
    print(
        f"CPU {_fmt_temp(live.get('cpu_temp'))}  "
        f"GPU {gpu_text}  "
        f"CPU 风扇 {_fmt_rpm(live.get('cpu_fan_rpm'))}  "
        f"GPU 风扇 {gpu_fan_text}  "
        f"固件模式 {_fmt_mode(live)}"
    )


def _open_service(args) -> FanService:
    atk = AtkAcpi()
    return FanService(
        atk,
        data_dir=getattr(args, "data_dir", None),
        allow_untested=getattr(args, "allow_untested", False),
    )


def _close_service(service: FanService) -> None:
    try:
        service.close()
    except Exception:
        pass


def _err(message: str) -> None:
    print(f"错误：{message}", file=sys.stderr)


# --------------------------------------------------------------------- commands
def cmd_status(args) -> int:
    service = _open_service(args)
    try:
        if args.json:
            payload = service.live_status()
            payload["machine"] = service.machine.to_dict()
            payload["data_dir"] = str(service.data_dir)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        m = service.machine
        print(f"机型：{m.manufacturer} {m.model}  |  BIOS {m.bios_version} ({m.bios_date})")
        print(f"数据目录：{service.data_dir}")
        print(f"写入权限：{'允许' if service.writes_allowed else '仅只读'}")
        if service.write_block_reason:
            print(f"只读原因：{service.write_block_reason}")
        print("-" * 72)
        _print_live(service.read_live())
        active = service.active_info()
        baseline = service.baseline_path.exists()
        print("-" * 72)
        if active:
            print(f"当前状态：本工具曲线“{active.get('label', '?')}”已提交（{active.get('applied_at', '?')}）")
            print("            退出程序不会撤销；运行 `fanctl.py restore` 可恢复应用前的固件曲线。")
        elif baseline:
            print("当前状态：存在基线快照但没有活动记录（上次写入可能未完成）；可用 restore 恢复。")
        else:
            print("当前状态：固件自动（本工具未应用自定义曲线）")
        print(
            f"热保护阈值：CPU ≥ {GUARD_CPU_TEMP}°C 或 GPU ≥ {GUARD_GPU_TEMP}°C 时，"
            "监控/GUI 会自动切到 100% 全速曲线。"
        )
        return 0
    finally:
        _close_service(service)


def cmd_probe(args) -> int:
    service = _open_service(args)
    try:
        info = service.probe()
        if args.json:
            info["data_dir"] = str(service.data_dir)
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0
        m = service.machine
        print("== 只读能力探测（不写入任何寄存器）==")
        print(f"机型：{m.manufacturer} {m.model} | BIOS {m.bios_version} ({m.bios_date})")
        print(f"接口：{info['backend']}")
        print(f"机型验证：{'已实机验证' if service.model_verified else '未验证'}；写入：{'允许' if service.writes_allowed else '阻止'}")
        print(f"CPU 温度：{_fmt_temp(info['live']['cpu_temp'])}；GPU 温度：{_fmt_gpu_temp(info['live']['gpu_temp'])}")
        print(f"CPU 风扇：{_fmt_rpm(info['live']['cpu_fan_rpm'])}；GPU 风扇：{_fmt_rpm(info['live']['gpu_fan_rpm'])}")
        print(f"固件模式：{_fmt_mode(info['live'])}")
        print(f"中置风扇：{'支持' if info['mid_fan_supported'] else '不支持（本机为双风扇）'}")
        print(f"回差原始值：{info['hysteresis_raw']}")
        print("曲线槽位回读：")
        for kind in ("cpu", "gpu"):
            for slot, raw in info["curves"][kind].items():
                if raw is None:
                    print(f"  {kind.upper()} slot {slot}: 不可用")
                else:
                    print(f"  {kind.upper()} slot {slot}: {FanCurve.decode(raw).pretty()}")
        print("能力摘要：")
        for key, value in info["capabilities"].items():
            print(f"  {key}: {'是' if value else '否'}")
        return 0
    finally:
        _close_service(service)


def cmd_presets(args) -> int:
    print("内置预设（全部经过安全规则校验）：")
    for key in PRESET_ORDER:
        p = PRESETS[key]
        print(f"\n[{key}] {p.name} — {p.tagline}")
        print(f"  说明：{p.description}")
        print(f"  CPU：{p.cpu.pretty()}")
        print(f"  GPU：{p.gpu.pretty()}")
    print(
        "\n安全规则：8 个点；温度严格递增；20% ≤ 转速 ≤ 100%；转速不随温度下降；"
        "80°C 起 ≥50%、85°C 起 ≥80%；最高温度点 ≤90°C 且必须 100%。"
    )
    return 0


def _print_apply_result(result: ApplyResult) -> None:
    print(
        f"已提交风扇曲线：“{result.label}”（CPU 返回码 {result.cpu_code}，GPU 返回码 {result.gpu_code}）。"
    )
    print("说明：固件接受后由 EC 实时执行；本机实测曲线回读可能暂时仍显示旧曲线，属正常现象。")
    if result.baseline_created:
        print("已自动保存应用前的曲线基线快照；可使用 `fanctl.py restore` 恢复。")
    else:
        print("沿用已有基线快照；可使用 `fanctl.py restore` 恢复。")


def _resolve_curves(args) -> tuple[Optional[str], Optional[FanCurve], Optional[FanCurve]]:
    has_preset = args.preset is not None
    has_curves = args.cpu is not None or args.gpu is not None
    if has_preset and has_curves:
        raise ValueError("--preset 与 --cpu/--gpu 不能同时使用")
    if has_preset:
        p = get_preset(args.preset)
        return p.key, p.cpu, p.gpu
    if not args.cpu or not args.gpu:
        raise ValueError("自定义曲线必须同时提供 --cpu 和 --gpu（各 8 个“温度:转速”点）")
    cpu = parse_curve_spec(args.cpu)
    gpu = parse_curve_spec(args.gpu)
    return None, cpu, gpu


def cmd_apply(args) -> int:
    try:
        preset_key, cpu, gpu = _resolve_curves(args)
    except ValueError as exc:
        _err(str(exc))
        return 2
    if args.guard and not args.duration:
        _err("--guard 需要与 --duration 一起使用；若要让应用常驻监控，请使用 GUI 或 `fanctl.py monitor --guard`")
        return 2

    service = _open_service(args)
    applied = False
    try:
        if preset_key:
            preset = get_preset(preset_key)
            result = service.apply_preset(preset_key)
        else:
            assert cpu is not None and gpu is not None
            result = service.apply_curves(cpu, gpu, label="自定义曲线", source="custom")
        applied = True
        _print_apply_result(result)

        if not args.duration:
            return 0

        duration = max(1.0, float(args.duration))
        print(f"\n进入 {duration:.0f} 秒观察期" + ("（开启热保护）" if args.guard else "") + "；结束后自动恢复。按 Ctrl+C 可提前恢复。")
        deadline = time.monotonic() + duration
        guard_reported = False
        try:
            while True:
                live = service.read_live()
                stamp = time.strftime("%H:%M:%S")
                print(f"[{stamp}] ", end="")
                _print_live(live)
                if args.guard:
                    guard_result = service.check_and_trigger_guard(live)
                    if guard_result and not guard_reported:
                        guard_reported = True
                        print(f"  [热保护] 已切换到“{guard_result.label}”并保持到恢复阶段。")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(1.0, remaining))
        finally:
            print("\n正在恢复应用前的曲线…")
            try:
                restored = service.restore()
                print(
                    f"恢复命令已被固件接受，回读校验通过（第 {restored.get('attempts')} 次尝试）。"
                )
                print("EC 降速可能需要 30–60 秒，请以稍后转速回落为准。")
            except Exception as exc:  # keep original exception visible if inside finally
                _err(f"自动恢复失败：{exc}")
                raise
        return 0
    finally:
        _close_service(service)


def cmd_restore(args) -> int:
    service = _open_service(args)
    try:
        result = service.restore()
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
            return 0
        print(f"已恢复应用前的曲线并完成回读校验（尝试 {result.get('attempts')} 次）。")
        print(
            f"曲线槽位回读：CPU {sorted(result['readback']['cpu'])}，GPU {sorted(result['readback']['gpu'])}；"
            f"固件模式回读：{result.get('mode_readback')}。"
        )
        print("EC 风扇降速是渐进的，通常需要 30–60 秒；温度/转速应逐步回落。")
        return 0
    finally:
        _close_service(service)


def cmd_monitor(args) -> int:
    service = _open_service(args)
    active = service.active_info()
    if args.guard and not active:
        print("提示：当前没有由本工具应用的曲线，热保护不会触发（固件自行控制）。")
    print("实时监控（只读；按 Ctrl+C 退出）" + ("，热保护已开启" if args.guard else ""))
    deadline = None if not args.duration else time.monotonic() + max(1.0, float(args.duration))
    try:
        while True:
            live = service.read_live()
            stamp = time.strftime("%H:%M:%S")
            print(f"[{stamp}] ", end="")
            _print_live(live)
            if args.guard:
                guard_result = service.check_and_trigger_guard(live)
                if guard_result:
                    print(f"  [热保护] 已切换到“{guard_result.label}”。")
            if deadline is not None and time.monotonic() >= deadline:
                break
            time.sleep(max(0.2, float(args.interval)))
        return 0
    except KeyboardInterrupt:
        print("\n已退出监控。")
        return 0
    finally:
        _close_service(service)


def cmd_snapshot(args) -> int:
    service = _open_service(args)
    try:
        snap = service.snapshot_now()
        if args.output:
            path = Path(args.output)
            path.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"快照已保存到 {path}")
        else:
            print(json.dumps(snap, ensure_ascii=False, indent=2))
        return 0
    finally:
        _close_service(service)


# ----------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fanctl.py",
        description="天选风扇控制（ASUS FX608LMG 实机验证）— 基于官方 ATKACPI 接口的风扇曲线工具",
        epilog="安全提示：本工具只写风扇曲线，不改功耗/模式/EC 寄存器；第一次应用前自动保存基线；"
        "恢复前请勿删除数据目录。",
    )
    parser.add_argument("--version", action="version", version=f"AsusFanControl {__version__}")
    parser.add_argument("--data-dir", default=None, help="状态/日志目录（默认 %%LOCALAPPDATA%%\\AsusFanControl）")
    parser.add_argument(
        "--allow-untested",
        action="store_true",
        help="允许在未验证机型上写入（仅限确认兼容的高级用户，风险自负）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="显示温度、风扇转速、模式与当前应用状态")
    p_status.add_argument("--json", action="store_true")
    p_status.set_defaults(func=cmd_status)

    p_probe = sub.add_parser("probe", help="只读能力探测：端点、曲线槽位、机型验证")
    p_probe.add_argument("--json", action="store_true")
    p_probe.set_defaults(func=cmd_probe)

    p_presets = sub.add_parser("presets", help="列出内置预设曲线")
    p_presets.set_defaults(func=cmd_presets, needs_no_service=True)

    p_apply = sub.add_parser("apply", help="应用预设或自定义风扇曲线")
    p_apply.add_argument("--preset", choices=PRESET_ORDER, help="内置预设：quiet/balanced/performance/max")
    p_apply.add_argument("--cpu", help='CPU 自定义曲线："45:24,50:28,...,90:100"')
    p_apply.add_argument("--gpu", help='GPU 自定义曲线："45:24,50:28,...,90:100"')
    p_apply.add_argument("--duration", type=float, default=None, help="观察 N 秒后自动恢复（默认不自动恢复）")
    p_apply.add_argument("--guard", action="store_true", help="观察期内开启热保护（需配合 --duration）")
    p_apply.set_defaults(func=cmd_apply)

    p_restore = sub.add_parser("restore", help="恢复首次应用前保存的曲线并回读校验")
    p_restore.add_argument("--json", action="store_true")
    p_restore.set_defaults(func=cmd_restore)

    p_monitor = sub.add_parser("monitor", help="实时只读监控；可选热保护")
    p_monitor.add_argument("--interval", type=float, default=1.0, help="刷新间隔秒数（默认 1）")
    p_monitor.add_argument("--duration", type=float, default=None, help="监控 N 秒后退出")
    p_monitor.add_argument("--guard", action="store_true", help="达到阈值时切换到 100%% 曲线（存在活动曲线时生效）")
    p_monitor.set_defaults(func=cmd_monitor)

    p_snap = sub.add_parser("snapshot", help="打印/保存当前固件模式与曲线槽位（只读）")
    p_snap.add_argument("--output", help="保存为 JSON 文件")
    p_snap.set_defaults(func=cmd_snapshot)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    _safe_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except (WriteBlockedError, HardwareUnavailableError, NoBaselineError) as exc:
        _err(str(exc))
        return 2
    except (FanWriteError, RestoreError, FanServiceError) as exc:
        _err(str(exc))
        return 3
    except AtkAcpiError as exc:
        _err(str(exc))
        return 4
    except KeyboardInterrupt:
        print("\n已中断。")
        return 130
    except Exception as exc:
        if os.environ.get("ASUS_FAN_CONTROL_DEBUG"):
            raise
        _err(f"未预期的错误：{exc}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
