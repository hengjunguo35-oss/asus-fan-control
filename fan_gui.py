#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tkinter desktop UI for AsusFanControl (ASUS FX608LMG verified)."""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Callable, Optional

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from asusfan import AtkAcpi, AtkAcpiError
from asusfan.app import (
    GUARD_CPU_TEMP,
    GUARD_GPU_TEMP,
    ApplyResult,
    FanService,
    FanServiceError,
    FanWriteError,
    NoBaselineError,
    RestoreError,
    WriteBlockedError,
)
from asusfan.curves import FanCurve
from asusfan.custom_presets import (
    MAX_CUSTOM_PRESETS,
    MAX_NAME_LENGTH,
    CustomPresetError,
    CustomPresetStore,
)
from asusfan.presets import PRESETS, PRESET_ORDER, Preset
from asusfan.sysinfo import is_verified_model

APP_TITLE = "天选风扇控制"
APP_VERSION = "1.1.0"

FONT = "Microsoft YaHei UI"

BG = "#0a1120"
PANEL = "#111b2e"
CARD = "#17233a"
CARD_HOVER = "#1f2f4c"
CARD_SELECTED = "#1d3152"
CARD_SELECTED_HOVER = "#243d65"
BORDER = "#263754"
CHART_BG = "#0d1830"
GRID = "#1e2f4a"
TEXT = "#e9f0ff"
SUBTEXT = "#9db0d0"
MUTED = "#7c90b1"
ACCENT = "#38bdf8"
SUCCESS = "#22c55e"
WARN = "#f59e0b"
DANGER = "#ef4444"
CPU_COLOR = "#38bdf8"
CPU_FILL = "#0c2c47"
GPU_COLOR = "#34d399"
GPU_FILL = "#0b302a"
CUSTOM_COLOR = "#a78bfa"

TEMP_MIN_AXIS, TEMP_MAX_AXIS = 30, 100


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _resource_path(relative: str) -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative
    return Path(__file__).resolve().parent / relative


def _log_startup_failure(message: str) -> None:
    """Best-effort persistent log for failures before the window is visible."""
    text = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}\n"
    paths: list[Path] = []
    try:
        base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
        paths.append(base / "startup_error.log")
    except Exception:
        pass
    try:
        paths.append(Path(tempfile.gettempdir()) / "AsusFanControl_startup_error.log")
    except Exception:
        pass
    for path in paths:
        try:
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(text)
            return
        except Exception:
            continue


def _short_model(model: str) -> str:
    text = (model or "").strip()
    if not text:
        return "Unknown"
    token = text.split()[-1]
    return token if is_verified_model(token) else text


def _fmt_iso_time(iso: str) -> str:
    try:
        return iso[11:16]
    except Exception:
        return ""


class FanControlApp:
    """Main window. ``service`` is injected so tests can use a fake ATK back end."""

    def __init__(self, root: tk.Tk, service: FanService, auto_refresh: bool = True) -> None:
        self.root = root
        self.service = service
        self.auto_refresh = auto_refresh
        self._closing = False
        self._refresh_job = None
        self._flash_job = None
        self._suspend_editor = False
        self._custom_valid = True
        self._can_write = service.writes_allowed
        self._banner_sig = None
        self._conn_ok = True
        self._active_sig: object = object()
        self._last_guard_popup: Optional[str] = None
        self._status_default = "就绪 · 仅通过华硕 ATKACPI 接口写入风扇曲线"
        self.vars_by_fan: dict[str, dict[str, list[tk.StringVar]]] = {}
        self.chart_state: dict[str, dict] = {}
        self.custom_store = CustomPresetStore(self.service.data_dir / "custom_presets.json")
        self.selected_custom_id: Optional[str] = None
        self._custom_dirty = False
        self._editor_curves: dict[str, FanCurve] = {}
        self._drag_state: Optional[dict] = None

        self.root.title(f"{APP_TITLE} · {_short_model(service.model)}")
        self.root.configure(bg=BG)
        self._set_geometry()
        self._apply_window_icon()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._build_header()
        self._build_banner()
        self._build_metrics()
        self._build_footer()
        self._build_body()
        initial_cpu = PRESETS["balanced"].cpu
        initial_gpu = PRESETS["balanced"].gpu
        try:
            active = self.service.active_info()
        except Exception:
            active = None
        if isinstance(active, dict) and not active.get("corrupt"):
            try:
                raw_cpu = active.get("cpu")
                raw_gpu = active.get("gpu")
                if (
                    isinstance(raw_cpu, list)
                    and isinstance(raw_gpu, list)
                    and len(raw_cpu) == 16
                    and len(raw_gpu) == 16
                ):
                    initial_cpu = FanCurve.decode(raw_cpu)
                    initial_gpu = FanCurve.decode(raw_gpu)
                    source = str(active.get("source") or "")
                    if source.startswith("custom:"):
                        preset_id = source.split(":", 1)[1]
                        if self.custom_store.get(preset_id) is not None:
                            self.selected_custom_id = preset_id
            except Exception:
                initial_cpu = PRESETS["balanced"].cpu
                initial_gpu = PRESETS["balanced"].gpu
                self.selected_custom_id = None
        self._prefill_editor(initial_cpu, initial_gpu)
        self._update_editor()
        if self.selected_custom_id:
            self._rebuild_preset_list()
        self.refresh_now(allow_guard=False)
        if self.custom_store.load_error:
            self._flash_status(self.custom_store.load_error, WARN, timeout_ms=12000)
        if self.auto_refresh:
            self._schedule_refresh()

    # ------------------------------------------------------------------ window
    def _set_geometry(self) -> None:
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(1400, max(1120, screen_w - 80))
        height = min(920, max(760, screen_h - 100))
        self.root.geometry(f"{width}x{height}+{max(0, (screen_w - width) // 2)}+{max(0, (screen_h - height) // 2 - 20)}")
        self.root.minsize(1160, 780)

    def _apply_window_icon(self) -> None:
        icon = _resource_path("assets/app.ico")
        if icon.exists():
            try:
                self.root.iconbitmap(default=str(icon))
            except Exception:
                pass

    # ------------------------------------------------------------------ header
    def _build_header(self) -> None:
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=24, pady=(16, 8))

        left = tk.Frame(header, bg=BG)
        left.pack(side="left", anchor="w")
        tk.Label(
            left,
            text=APP_TITLE,
            font=(FONT, 21, "bold"),
            fg=TEXT,
            bg=BG,
        ).pack(anchor="w")
        tk.Label(
            left,
            text="通过华硕 ATKACPI 设置 8 点风扇曲线 · 由 EC / BIOS 实时执行",
            font=(FONT, 9),
            fg=SUBTEXT,
            bg=BG,
        ).pack(anchor="w", pady=(2, 0))

        right = tk.Frame(header, bg=BG)
        right.pack(side="right", anchor="e")
        self.conn_pill = tk.Frame(
            right, bg="#0c2f22", highlightbackground="#14513a", highlightthickness=1
        )
        self.conn_pill.pack(anchor="e")
        self.conn_label = tk.Label(
            self.conn_pill,
            text="●  ATKACPI 已连接",
            font=(FONT, 9, "bold"),
            bg="#0c2f22",
            fg="#4ade80",
        )
        self.conn_label.pack(padx=10, pady=4)
        model = _short_model(self.service.model)
        bios = self.service.machine.bios_version or "未知"
        self.model_label = tk.Label(
            right,
            text=f"{model} · BIOS {bios}",
            font=(FONT, 9),
            fg=MUTED,
            bg=BG,
        )
        self.model_label.pack(anchor="e", pady=(6, 0))

    def _build_banner(self) -> None:
        self.banner = tk.Frame(
            self.root, bg="#3b2c0b", highlightbackground="#5a4310", highlightthickness=1
        )
        self.banner_label = tk.Label(
            self.banner,
            text="",
            font=(FONT, 9),
            bg="#3b2c0b",
            fg="#fcd34d",
            justify="left",
            anchor="w",
            wraplength=1280,
        )
        self.banner_label.pack(fill="x", padx=12, pady=7)

    def _show_banner(self, text: str, level: str) -> None:
        palette = {
            "info": ("#0c2d42", "#bae6fd", "#134059"),
            "warn": ("#3b2c0b", "#fde68a", "#5a4310"),
            "danger": ("#431418", "#fecaca", "#6b1e24"),
            "success": ("#0c2f22", "#bbf7d0", "#14513a"),
        }[level]
        bg, fg, border = palette
        self.banner.configure(bg=bg, highlightbackground=border)
        self.banner_label.configure(text=text, bg=bg, fg=fg)
        if not self.banner.winfo_manager():
            self.banner.pack(fill="x", padx=24, pady=(0, 8), before=self.metrics_frame)

    def _hide_banner(self) -> None:
        if self.banner.winfo_manager():
            self.banner.pack_forget()

    # ----------------------------------------------------------------- metrics
    def _build_metrics(self) -> None:
        self.metrics_frame = tk.Frame(self.root, bg=BG)
        self.metrics_frame.pack(fill="x", padx=24, pady=(2, 8))
        for col in range(4):
            self.metrics_frame.grid_columnconfigure(col, weight=1, uniform="metric")
        specs = [
            ("cpu_temp", "CPU 温度", CPU_COLOR, "处理器封装温度"),
            ("gpu_temp", "GPU 温度", GPU_COLOR, "独立显卡温度"),
            ("cpu_fan", "CPU 风扇", "#fbbf24", "EC 实时转速"),
            ("gpu_fan", "GPU 风扇", "#c084fc", "EC 实时转速"),
        ]
        self.metrics: dict[str, dict] = {}
        for col, (key, title, accent, subtitle) in enumerate(specs):
            card = tk.Frame(
                self.metrics_frame,
                bg=PANEL,
                highlightbackground=BORDER,
                highlightthickness=1,
                height=108,
            )
            card.grid(
                row=0,
                column=col,
                sticky="nsew",
                padx=(0 if col == 0 else 7, 0 if col == 3 else 7),
            )
            card.grid_propagate(False)
            tk.Frame(card, bg=accent, height=2).pack(fill="x")
            inner = tk.Frame(card, bg=PANEL)
            inner.pack(fill="both", expand=True, padx=16, pady=(9, 8))
            tk.Label(
                inner, text=title, font=(FONT, 9), fg=SUBTEXT, bg=PANEL
            ).pack(anchor="w")
            value = tk.Label(
                inner, text="—", font=(FONT, 25, "bold"), fg=accent, bg=PANEL
            )
            value.pack(anchor="w", pady=(0, 0))
            sub = tk.Label(
                inner, text=subtitle, font=(FONT, 8), fg=MUTED, bg=PANEL
            )
            sub.pack(anchor="w")
            self.metrics[key] = {"value": value, "sub": sub, "subtitle": subtitle, "accent": accent}

    # ------------------------------------------------------------------ footer
    def _build_footer(self) -> None:
        footer = tk.Frame(self.root, bg=BG)
        footer.pack(side="bottom", fill="x", padx=24, pady=(2, 10))
        self.status_label = tk.Label(
            footer, text=self._status_default, font=(FONT, 8), fg=MUTED, bg=BG, anchor="w"
        )
        self.status_label.pack(side="left")
        tk.Label(
            footer,
            text=f"v{APP_VERSION} · 非 ASUS 官方工具 · 仅写风扇曲线",
            font=(FONT, 8),
            fg="#5f7595",
            bg=BG,
        ).pack(side="right")

    def _flash_status(self, text: str, color: str = TEXT, timeout_ms: Optional[int] = 9000) -> None:
        if self._flash_job is not None:
            try:
                self.root.after_cancel(self._flash_job)
            except Exception:
                pass
            self._flash_job = None
        self.status_label.configure(text=text, fg=color)
        if timeout_ms is not None and not self._closing:
            self._flash_job = self.root.after(
                timeout_ms, lambda: self.status_label.configure(text=self._status_default, fg=MUTED)
            )

    # -------------------------------------------------------------------- body
    def _build_body(self) -> None:
        self.body = tk.Frame(self.root, bg=BG)
        self.body.pack(fill="both", expand=True, padx=24, pady=(4, 4))
        self.body.grid_columnconfigure(0, weight=0, minsize=350)
        self.body.grid_columnconfigure(1, weight=1)
        self.body.grid_rowconfigure(0, weight=1)

        self._build_left_panel()
        self._build_right_panel()

    def _build_left_panel(self) -> None:
        left = tk.Frame(
            self.body, bg=PANEL, highlightbackground=BORDER, highlightthickness=1
        )
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        inner = tk.Frame(left, bg=PANEL)
        inner.pack(fill="both", expand=True, padx=16, pady=14)
        inner.grid_columnconfigure(0, weight=1)
        inner.grid_rowconfigure(2, weight=1)

        head = tk.Frame(inner, bg=PANEL)
        head.grid(row=0, column=0, sticky="ew")
        tk.Label(head, text="预设", font=(FONT, 13, "bold"), fg=TEXT, bg=PANEL).pack(side="left")
        tk.Label(head, text="点击卡片即应用", font=(FONT, 8), fg=MUTED, bg=PANEL).pack(side="right")
        self.current_label = tk.Label(
            inner,
            text="当前：读取中…",
            font=(FONT, 9),
            fg=ACCENT,
            bg=PANEL,
            anchor="w",
            justify="left",
        )
        self.current_label.grid(row=1, column=0, sticky="ew", pady=(4, 8))

        # Scrollable preset list: built-in presets + user-defined presets.
        scroll_wrap = tk.Frame(inner, bg=PANEL)
        scroll_wrap.grid(row=2, column=0, sticky="nsew")
        scroll_wrap.grid_rowconfigure(0, weight=1)
        scroll_wrap.grid_columnconfigure(0, weight=1)
        self.preset_canvas = tk.Canvas(
            scroll_wrap,
            bg=PANEL,
            highlightthickness=0,
            bd=0,
            yscrollincrement=20,
        )
        self.preset_canvas.grid(row=0, column=0, sticky="nsew")
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Preset.Vertical.TScrollbar",
            background="#2a3f60",
            troughcolor=PANEL,
            bordercolor=PANEL,
            darkcolor="#2a3f60",
            lightcolor="#2a3f60",
            arrowcolor=MUTED,
            relief="flat",
            borderwidth=0,
            arrowsize=10,
        )
        style.map(
            "Preset.Vertical.TScrollbar",
            background=[("active", "#3b557f")],
            arrowcolor=[("active", TEXT)],
        )
        self.preset_scrollbar = ttk.Scrollbar(
            scroll_wrap,
            orient="vertical",
            command=self.preset_canvas.yview,
            style="Preset.Vertical.TScrollbar",
        )
        self.preset_scrollbar.grid(row=0, column=1, sticky="ns", padx=(4, 0))
        self.preset_canvas.configure(yscrollcommand=self.preset_scrollbar.set)
        self.preset_list_frame = tk.Frame(self.preset_canvas, bg=PANEL)
        self._preset_window_id = self.preset_canvas.create_window(
            (0, 0), window=self.preset_list_frame, anchor="nw"
        )
        self.preset_list_frame.bind("<Configure>", self._on_preset_content_configure)
        self.preset_canvas.bind("<Configure>", self._on_preset_canvas_configure)
        self.preset_canvas.bind("<MouseWheel>", self._on_preset_mousewheel)
        self._rebuild_preset_list()

        self.restore_btn = tk.Button(
            inner,
            text="恢复固件自动曲线",
            command=self.on_restore,
            font=(FONT, 10, "bold"),
            bg="#33161b",
            fg="#fecaca",
            activebackground="#4c1d24",
            activeforeground="#fee2e2",
            disabledforeground="#66758f",
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground="#5b252c",
            highlightcolor="#7f1d1d",
            cursor="hand2",
            pady=8,
        )
        self.restore_btn.grid(row=3, column=0, sticky="ew", pady=(4, 4))
        tk.Label(
            inner,
            text="恢复后 EC 降速需要 30–60 秒，请以稍后转速为准",
            font=(FONT, 8),
            fg=MUTED,
            bg=PANEL,
            anchor="w",
        ).grid(row=4, column=0, sticky="ew", pady=(0, 8))

        safety = tk.Frame(inner, bg="#0d1830", highlightbackground=BORDER, highlightthickness=1)
        safety.grid(row=5, column=0, sticky="ew", pady=(0, 0))
        tk.Label(
            safety,
            text="安全机制",
            font=(FONT, 9, "bold"),
            fg=TEXT,
            bg="#0d1830",
            anchor="w",
        ).pack(fill="x", padx=12, pady=(9, 3))
        tk.Label(
            safety,
            text=(
                "• 首次应用前自动保存原始曲线基线\n"
                "• 恢复时回写并做回读校验\n"
                f"• 热保护：CPU ≥ {GUARD_CPU_TEMP}°C 或 GPU ≥ {GUARD_GPU_TEMP}°C → 100% 全速\n"
                "• 只写风扇曲线，不改功耗、性能模式或 EC 寄存器"
            ),
            font=(FONT, 8),
            fg=SUBTEXT,
            bg="#0d1830",
            justify="left",
            anchor="w",
            wraplength=300,
        ).pack(fill="x", padx=12, pady=(0, 9))

    # -------------------------------------------------------- preset list / cards
    def _rebuild_preset_list(self) -> None:
        """Rebuild the scrollable list of built-in and user-defined presets."""
        frame = self.preset_list_frame
        try:
            pos = self.preset_canvas.yview()[0]
        except Exception:
            pos = 0.0
        for child in frame.winfo_children():
            child.destroy()
        if self.selected_custom_id and self.custom_store.get(self.selected_custom_id) is None:
            self.selected_custom_id = None

        tk.Label(
            frame,
            text="内置预设",
            font=(FONT, 8, "bold"),
            fg=MUTED,
            bg=PANEL,
            anchor="w",
        ).pack(fill="x", pady=(0, 3))
        for key in PRESET_ORDER:
            preset = PRESETS[key]
            self._make_preset_card(
                frame,
                name=preset.name,
                tagline=preset.tagline,
                color=preset.color,
                on_click=lambda k=key: self.on_preset(k),
            )

        header = tk.Frame(frame, bg=PANEL)
        header.pack(fill="x", pady=(6, 3))
        tk.Label(
            header,
            text=f"我的预设（{len(self.custom_store.presets)}/{MAX_CUSTOM_PRESETS}）",
            font=(FONT, 8, "bold"),
            fg=MUTED,
            bg=PANEL,
            anchor="w",
        ).pack(side="left")
        tk.Button(
            header,
            text="＋ 新建",
            command=self.on_save_as_new,
            font=(FONT, 8, "bold"),
            bg=CARD,
            fg=ACCENT,
            activebackground=CARD_HOVER,
            activeforeground="#e0f2fe",
            disabledforeground="#5b6f8f",
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            cursor="hand2",
            padx=7,
            pady=0,
            state=tk.NORMAL if self._can_write else tk.DISABLED,
        ).pack(side="right")
        if self.custom_store.presets:
            for entry in self.custom_store.presets:
                self._make_preset_card(
                    frame,
                    name=entry.name,
                    tagline="自定义预设 · 点击加载，编辑后保存修改",
                    color=CUSTOM_COLOR,
                    on_click=lambda eid=entry.id: self.on_custom_preset(eid),
                    on_delete=lambda eid=entry.id: self.on_delete_custom(eid),
                    selected=(entry.id == self.selected_custom_id),
                )
        tk.Frame(frame, bg=PANEL, height=2).pack(fill="x")
        self._bind_mousewheel_tree(frame)
        try:
            self.root.after_idle(lambda p=pos: self._sync_preset_scroll(p))
        except Exception:
            pass

    def _make_preset_card(
        self,
        parent: tk.Frame,
        *,
        name: str,
        tagline: str,
        color: str,
        on_click: Callable[[], object],
        on_delete: Optional[Callable[[], object]] = None,
        selected: bool = False,
    ) -> tk.Frame:
        normal_bg = CARD_SELECTED if selected else CARD
        hover_bg = CARD_SELECTED_HOVER if selected else CARD_HOVER
        card = tk.Frame(
            parent,
            bg=normal_bg,
            highlightbackground=color if selected else BORDER,
            highlightthickness=1,
            cursor="hand2",
        )
        card.pack(fill="x", pady=(0, 5))
        stripe = tk.Frame(card, bg=color, width=4)
        stripe.pack(side="left", fill="y")
        body = tk.Frame(card, bg=normal_bg)
        body.pack(side="left", fill="both", expand=True, padx=11, pady=5)
        top = tk.Frame(body, bg=normal_bg)
        top.pack(fill="x")
        name_label = tk.Label(
            top,
            text=name,
            font=(FONT, 10, "bold"),
            fg=TEXT if not selected else "#ffffff",
            bg=normal_bg,
            anchor="w",
            justify="left",
            wraplength=220,
        )
        name_label.pack(side="left", anchor="w")
        delete_label: Optional[tk.Label] = None
        if on_delete is not None:
            delete_label = tk.Label(
                top,
                text="×",
                font=(FONT, 12, "bold"),
                fg="#8fa3c4",
                bg=normal_bg,
                cursor="hand2",
                padx=4,
            )
            delete_label.pack(side="right", anchor="e")
        tagline_label = tk.Label(
            body,
            text=tagline,
            font=(FONT, 8),
            fg=color,
            bg=normal_bg,
            anchor="w",
            justify="left",
            wraplength=260,
        )
        tagline_label.pack(anchor="w")

        clickable = [card, body, top, name_label, tagline_label]
        paint_widgets: list[tk.Widget] = list(clickable)
        if delete_label is not None:
            paint_widgets.append(delete_label)

        def paint(bg_color: str) -> None:
            for widget in paint_widgets:
                try:
                    widget.configure(bg=bg_color)
                except tk.TclError:
                    pass

        for widget in clickable:
            widget.bind("<Button-1>", lambda _e, cb=on_click: cb())
            widget.bind("<Enter>", lambda _e: paint(hover_bg))
            widget.bind("<Leave>", lambda _e: paint(normal_bg))
        if delete_label is not None and on_delete is not None:
            def handle_delete(_event, cb=on_delete) -> str:
                cb()
                return "break"

            def delete_enter(_event, lbl=delete_label) -> None:
                paint(hover_bg)
                lbl.configure(fg="#f87171")

            def delete_leave(_event, lbl=delete_label) -> None:
                paint(normal_bg)
                lbl.configure(fg="#8fa3c4")

            delete_label.bind("<Button-1>", handle_delete)
            delete_label.bind("<Enter>", delete_enter)
            delete_label.bind("<Leave>", delete_leave)
        return card

    def _bind_mousewheel_tree(self, widget: tk.Widget) -> None:
        widget.bind("<MouseWheel>", self._on_preset_mousewheel, add="+")
        for child in widget.winfo_children():
            self._bind_mousewheel_tree(child)

    def _on_preset_mousewheel(self, event):
        try:
            if not self.preset_scrollbar.winfo_ismapped():
                return None
            delta = getattr(event, "delta", 0)
            if delta:
                self.preset_canvas.yview_scroll(-1 if delta > 0 else 1, "units")
                return "break"
        except tk.TclError:
            pass
        return None

    def _on_preset_content_configure(self, _event=None) -> None:
        try:
            self.preset_canvas.configure(scrollregion=self.preset_canvas.bbox("all"))
        except tk.TclError:
            pass
        self._update_preset_scrollbar()

    def _on_preset_canvas_configure(self, event) -> None:
        try:
            self.preset_canvas.itemconfigure(self._preset_window_id, width=event.width)
        except tk.TclError:
            pass
        self._update_preset_scrollbar()

    def _update_preset_scrollbar(self) -> None:
        try:
            content_h = self.preset_list_frame.winfo_reqheight()
            view_h = self.preset_canvas.winfo_height()
            if view_h > 1 and content_h > view_h + 2:
                self.preset_scrollbar.grid()
            else:
                self.preset_scrollbar.grid_remove()
                if view_h > 1:
                    self.preset_canvas.yview_moveto(0.0)
        except tk.TclError:
            pass

    def _sync_preset_scroll(self, pos: float = 0.0) -> None:
        try:
            width = self.preset_canvas.winfo_width()
            if width > 1:
                self.preset_canvas.itemconfigure(self._preset_window_id, width=width)
            self.preset_canvas.configure(scrollregion=self.preset_canvas.bbox("all"))
            self._update_preset_scrollbar()
            self.preset_canvas.yview_moveto(pos)
        except tk.TclError:
            pass

    # -------------------------------------------------------------- right panel
    def _build_right_panel(self) -> None:
        right = tk.Frame(
            self.body, bg=PANEL, highlightbackground=BORDER, highlightthickness=1
        )
        right.grid(row=0, column=1, sticky="nsew")
        inner = tk.Frame(right, bg=PANEL)
        inner.pack(fill="both", expand=True, padx=18, pady=13)

        head = tk.Frame(inner, bg=PANEL)
        head.pack(fill="x")
        tk.Label(head, text="自定义 8 点曲线", font=(FONT, 13, "bold"), fg=TEXT, bg=PANEL).pack(
            side="left"
        )
        self.validity_label = tk.Label(
            head,
            text="",
            font=(FONT, 9),
            fg=SUCCESS,
            bg=PANEL,
            anchor="e",
        )
        self.validity_label.pack(side="right")

        self._build_editor_block(
            inner, "cpu", "CPU 风扇", CPU_COLOR, CPU_FILL, PRESETS["balanced"].cpu
        )
        self._build_editor_block(
            inner, "gpu", "GPU 风扇", GPU_COLOR, GPU_FILL, PRESETS["balanced"].gpu
        )

        button_row = tk.Frame(inner, bg=PANEL)
        button_row.pack(fill="x", pady=(10, 4))
        button_row.grid_columnconfigure(0, weight=1, uniform="editor_actions")
        button_row.grid_columnconfigure(1, weight=1, uniform="editor_actions")
        self.apply_custom_btn = tk.Button(
            button_row,
            text="应用当前曲线",
            command=self.on_apply_custom,
            font=(FONT, 10, "bold"),
            bg=ACCENT,
            fg="#052033",
            activebackground="#7dd3fc",
            activeforeground="#052033",
            disabledforeground="#6b8197",
            relief="flat",
            bd=0,
            cursor="hand2",
            pady=8,
            justify="center",
            wraplength=330,
        )
        self.apply_custom_btn.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        self.save_preset_btn = tk.Button(
            button_row,
            text="存为新预设并应用…",
            command=self.on_save_or_new,
            font=(FONT, 10, "bold"),
            bg="#1d3557",
            fg="#dbeafe",
            activebackground="#274a73",
            activeforeground="#ffffff",
            disabledforeground="#6b8197",
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground="#2b4b79",
            highlightcolor="#3b82f6",
            cursor="hand2",
            pady=8,
            justify="center",
            wraplength=330,
        )
        self.save_preset_btn.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        tk.Label(
            inner,
            text=(
                "EC 可能按温度区间分段、回差或最低转速 floor 执行，实际转速以监控为准；"
                "固件即时回读可能仍显示旧曲线。自定义预设保存在数据目录，重启后仍可使用。"
            ),
            font=(FONT, 8),
            fg=MUTED,
            bg=PANEL,
            justify="left",
            anchor="w",
            wraplength=880,
        ).pack(fill="x")

    def _build_editor_block(
        self,
        parent: tk.Frame,
        fan: str,
        title: str,
        color: str,
        fill: str,
        initial: FanCurve,
    ) -> None:
        header = tk.Frame(parent, bg=PANEL)
        header.pack(fill="x", pady=(9, 4))
        tk.Label(header, text="●", font=(FONT, 9), fg=color, bg=PANEL).pack(side="left")
        tk.Label(
            header, text=title, font=(FONT, 10, "bold"), fg=TEXT, bg=PANEL
        ).pack(side="left", padx=(4, 0))
        tk.Label(
            header,
            text="可拖动圆点 · 最高点必须 100%",
            font=(FONT, 8),
            fg=MUTED,
            bg=PANEL,
        ).pack(side="right")

        canvas = tk.Canvas(
            parent,
            height=132,
            bg=CHART_BG,
            highlightthickness=1,
            highlightbackground=BORDER,
            bd=0,
        )
        canvas.pack(fill="x")
        canvas.bind("<Configure>", lambda _e, f=fan: self._draw_chart(f))
        canvas.bind("<ButtonPress-1>", lambda e, f=fan: self._on_chart_press(f, e))
        canvas.bind("<B1-Motion>", lambda e, f=fan: self._on_chart_drag(f, e))
        canvas.bind("<ButtonRelease-1>", lambda e, f=fan: self._on_chart_release(f, e))
        canvas.bind("<Motion>", lambda e, f=fan: self._on_chart_motion(f, e))
        canvas.bind("<Leave>", lambda e, f=fan: self._on_chart_leave(f, e))
        self.chart_state[fan] = {
            "canvas": canvas,
            "curve": initial,
            "color": color,
            "fill": fill,
            "title": title,
        }

        grid = tk.Frame(parent, bg=PANEL)
        grid.pack(fill="x", pady=(5, 0))
        tk.Label(grid, text="温度 °C", font=(FONT, 8), fg=SUBTEXT, bg=PANEL).grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=2
        )
        tk.Label(grid, text="转速 %", font=(FONT, 8), fg=SUBTEXT, bg=PANEL).grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=2
        )
        temp_vars: list[tk.StringVar] = []
        speed_vars: list[tk.StringVar] = []
        for col in range(8):
            tvar = tk.StringVar(value=str(initial.temps[col]))
            svar = tk.StringVar(value=str(initial.speeds[col]))
            temp_vars.append(tvar)
            speed_vars.append(svar)
            tk.Spinbox(
                grid,
                from_=30,
                to=100,
                increment=1,
                textvariable=tvar,
                width=4,
                justify="center",
                font=(FONT, 10),
                bg=CARD,
                fg=TEXT,
                buttonbackground=CARD_HOVER,
                insertbackground=TEXT,
                relief="flat",
                bd=0,
                highlightthickness=1,
                highlightbackground=BORDER,
                highlightcolor=color,
                disabledbackground=PANEL,
                disabledforeground=MUTED,
            ).grid(row=0, column=col + 1, sticky="ew", padx=2, pady=2)
            tk.Spinbox(
                grid,
                from_=20,
                to=100,
                increment=1,
                textvariable=svar,
                width=4,
                justify="center",
                font=(FONT, 10),
                bg=CARD,
                fg=TEXT,
                buttonbackground=CARD_HOVER,
                insertbackground=TEXT,
                relief="flat",
                bd=0,
                highlightthickness=1,
                highlightbackground=BORDER,
                highlightcolor=color,
                disabledbackground=PANEL,
                disabledforeground=MUTED,
            ).grid(row=1, column=col + 1, sticky="ew", padx=2, pady=2)
        for col in range(1, 9):
            grid.grid_columnconfigure(col, weight=1, uniform=f"{fan}_point")
        self.vars_by_fan[fan] = {"t": temp_vars, "s": speed_vars}

    # ------------------------------------------------------------------ drawing
    def _chart_geometry(self, fan: str) -> tuple[int, int, int, int, int, int, int]:
        canvas: tk.Canvas = self.chart_state[fan]["canvas"]
        width = max(canvas.winfo_width(), 260)
        height = max(canvas.winfo_height(), 80)
        left, right, top, bottom = 42, 14, 10, 22
        return width, height, left, top, width - left - right, height - top - bottom, bottom

    def _curve_pixels(self, fan: str, curve: FanCurve):
        width, height, left, top, plot_w, plot_h, bottom = self._chart_geometry(fan)
        points: list[tuple[float, float]] = []
        for temp, speed in curve.pairs:
            t = min(max(temp, TEMP_MIN_AXIS), TEMP_MAX_AXIS)
            s = min(max(speed, 0), 100)
            x = left + (t - TEMP_MIN_AXIS) / (TEMP_MAX_AXIS - TEMP_MIN_AXIS) * plot_w
            y = top + (1 - s / 100.0) * plot_h
            points.append((x, y))
        return points, (width, height, left, top, plot_w, plot_h, bottom)

    def _draw_chart(self, fan: str) -> None:
        state = self.chart_state[fan]
        canvas: tk.Canvas = state["canvas"]
        curve: FanCurve = state["curve"]
        color = state["color"]
        fill = state["fill"]
        width, height, left, top, plot_w, plot_h, bottom = self._chart_geometry(fan)
        right = width - left - plot_w
        canvas.delete("all")

        for pct in (0, 25, 50, 75, 100):
            y = top + (1 - pct / 100.0) * plot_h
            canvas.create_line(
                left, y, width - right, y, fill=GRID, dash=(2, 4) if 0 < pct < 100 else ()
            )
            canvas.create_text(
                left - 7, y, text=str(pct), anchor="e", fill=MUTED, font=(FONT, 8)
            )
        for temp in (30, 40, 50, 60, 70, 80, 90, 100):
            x = left + (temp - TEMP_MIN_AXIS) / (TEMP_MAX_AXIS - TEMP_MIN_AXIS) * plot_w
            canvas.create_line(x, top, x, height - bottom, fill=GRID, dash=(2, 4))
            canvas.create_text(
                x, height - bottom + 11, text=str(temp), anchor="center", fill=MUTED, font=(FONT, 8)
            )
        canvas.create_text(
            left - 7, 8, text="%", anchor="e", fill=MUTED, font=(FONT, 8)
        )
        canvas.create_text(
            width - right, 8, text="°C", anchor="e", fill=MUTED, font=(FONT, 8)
        )

        points, geom = self._curve_pixels(fan, curve)
        state["geom"] = geom
        state["points"] = points
        active_idx = None
        if self._drag_state and self._drag_state.get("fan") == fan:
            active_idx = self._drag_state.get("index")
        if points:
            polygon = [(points[0][0], height - bottom)] + points + [(points[-1][0], height - bottom)]
            canvas.create_polygon(polygon, fill=fill, outline="")
            flat: list[float] = []
            for x, y in points:
                flat.extend((x, y))
            canvas.create_line(flat, fill=color, width=2)
            for index, (x, y) in enumerate(points):
                if index == active_idx:
                    canvas.create_oval(
                        x - 8, y - 8, x + 8, y + 8, fill="", outline="#ffffff", width=2
                    )
                canvas.create_oval(
                    x - 4.5, y - 4.5, x + 4.5, y + 4.5, fill=color, outline=CHART_BG, width=1
                )

    # ------------------------------------------------------------- drag editing
    def _chart_hit(self, fan: str, x: float, y: float) -> Optional[int]:
        state = self.chart_state[fan]
        points = state.get("points")
        if not points:
            points = self._curve_pixels(fan, state["curve"])[0]
        best_index: Optional[int] = None
        best_dist = 14.0
        for index, (px, py) in enumerate(points):
            dist = ((px - x) ** 2 + (py - y) ** 2) ** 0.5
            if dist <= best_dist:
                best_dist = dist
                best_index = index
        return best_index

    def _on_chart_press(self, fan: str, event) -> None:
        index = self._chart_hit(fan, event.x, event.y)
        if index is None:
            self._drag_state = None
            return
        self._drag_state = {"fan": fan, "index": index}
        try:
            self.chart_state[fan]["canvas"].configure(cursor="fleur")
        except tk.TclError:
            pass
        self._draw_chart(fan)

    def _on_chart_drag(self, fan: str, event) -> None:
        drag = self._drag_state
        if not drag or drag.get("fan") != fan:
            return
        self._drag_point_to(fan, int(drag["index"]), event.x, event.y)

    def _on_chart_release(self, fan: str, event) -> None:
        if self._drag_state and self._drag_state.get("fan") == fan:
            self._drag_state = None
            try:
                self.chart_state[fan]["canvas"].configure(cursor="")
            except tk.TclError:
                pass
            self._draw_chart(fan)

    def _on_chart_motion(self, fan: str, event) -> None:
        if self._drag_state:
            return
        index = self._chart_hit(fan, event.x, event.y)
        try:
            self.chart_state[fan]["canvas"].configure(cursor="hand2" if index is not None else "")
        except tk.TclError:
            pass

    def _on_chart_leave(self, fan: str, event) -> None:
        if self._drag_state:
            return
        try:
            self.chart_state[fan]["canvas"].configure(cursor="")
        except tk.TclError:
            pass

    def _drag_point_to(self, fan: str, index: int, px: float, py: float) -> None:
        """Move one curve point to canvas coordinates, keeping the curve safe."""
        state = self.chart_state[fan]
        if not state.get("geom"):
            self._draw_chart(fan)
        geom = state.get("geom")
        if not geom:
            return
        _width, _height, left, top, plot_w, plot_h, _bottom = geom
        curve, _error = self._parse_editor_curve(fan)
        if curve is None or len(curve.temps) != 8 or len(curve.speeds) != 8:
            curve = state["curve"]
        temps = list(curve.temps)
        speeds = list(curve.speeds)
        x = min(max(px, left), left + plot_w)
        y = min(max(py, top), top + plot_h)
        raw_temp = TEMP_MIN_AXIS + (x - left) / plot_w * (TEMP_MAX_AXIS - TEMP_MIN_AXIS)
        raw_speed = (1 - (y - top) / plot_h) * 100.0

        # Keep temperature strictly increasing and the final point at <= 90 C.
        low_t, high_t = 30, 100
        if index > 0:
            low_t = max(low_t, temps[index - 1] + 1)
        if index < 7:
            high_t = min(high_t, temps[index + 1] - 1)
        else:
            high_t = min(high_t, 90)
        if low_t > high_t:
            low_t, high_t = 30, (90 if index == 7 else 100)
        temp = min(max(int(round(raw_temp)), low_t), high_t)

        if index == 7:
            # The hottest point must always be 100 % duty; drag it only horizontally.
            speed = 100
        else:
            min_speed = 20
            if index > 0:
                min_speed = max(min_speed, speeds[index - 1])
            if temp >= 85:
                min_speed = max(min_speed, 80)
            elif temp >= 80:
                min_speed = max(min_speed, 50)
            max_speed = speeds[index + 1] if index < 7 else 100
            if max_speed < min_speed:
                max_speed = 100
            speed = min(max(int(round(raw_speed)), min_speed), max_speed)

        self._suspend_editor = True
        self.vars_by_fan[fan]["t"][index].set(str(temp))
        self.vars_by_fan[fan]["s"][index].set(str(speed))
        self._suspend_editor = False
        self._update_editor()

    # -------------------------------------------------------------------- editor
    def _prefill_editor(self, cpu: FanCurve, gpu: FanCurve) -> None:
        self._load_editor_curves(cpu, gpu)
        self._suspend_editor = True
        for fan, curve in (("cpu", cpu), ("gpu", gpu)):
            for i in range(8):
                self.vars_by_fan[fan]["t"][i].set(str(curve.temps[i]))
                self.vars_by_fan[fan]["s"][i].set(str(curve.speeds[i]))
        self._suspend_editor = False
        self._attach_editor_traces()

    def _attach_editor_traces(self) -> None:
        for fan in ("cpu", "gpu"):
            for var in self.vars_by_fan[fan]["t"] + self.vars_by_fan[fan]["s"]:
                if not getattr(var, "_fan_traced", False):
                    var.trace_add("write", lambda *_a: self._on_editor_changed())
                    setattr(var, "_fan_traced", True)

    def _load_editor_curves(self, cpu: FanCurve, gpu: FanCurve) -> None:
        for fan, curve in (("cpu", cpu), ("gpu", gpu)):
            self.chart_state[fan]["curve"] = curve

    def load_editor(self, cpu: FanCurve, gpu: FanCurve) -> None:
        self._drag_state = None
        self._suspend_editor = True
        for fan, curve in (("cpu", cpu), ("gpu", gpu)):
            for i in range(8):
                self.vars_by_fan[fan]["t"][i].set(str(curve.temps[i]))
                self.vars_by_fan[fan]["s"][i].set(str(curve.speeds[i]))
        self._suspend_editor = False
        self._update_editor()

    def _parse_editor_curve(self, fan: str) -> tuple[Optional[FanCurve], Optional[str]]:
        try:
            temps = tuple(int(v.get().strip()) for v in self.vars_by_fan[fan]["t"])
            speeds = tuple(int(v.get().strip()) for v in self.vars_by_fan[fan]["s"])
        except (ValueError, tk.TclError):
            return None, "请填写整数"
        curve = FanCurve(temps, speeds)
        errors = curve.validate()
        if errors:
            return curve, errors[0]
        return curve, None

    def _on_editor_changed(self) -> None:
        if self._suspend_editor:
            return
        self._update_editor()

    def _update_editor(self) -> None:
        curves: dict[str, FanCurve] = {}
        errors: list[str] = []
        for fan in ("cpu", "gpu"):
            curve, error = self._parse_editor_curve(fan)
            if curve is not None:
                curves[fan] = curve
                self.chart_state[fan]["curve"] = curve
                self._draw_chart(fan)
            if error:
                errors.append(f"{fan.upper()}：{error}")
        self._custom_valid = not errors and len(curves) == 2
        self._editor_curves = curves if len(curves) == 2 else {}
        self._custom_dirty = False
        selected_entry = (
            self.custom_store.get(self.selected_custom_id) if self.selected_custom_id else None
        )
        if self._custom_valid and selected_entry is not None:
            self._custom_dirty = (
                selected_entry.cpu != curves["cpu"] or selected_entry.gpu != curves["gpu"]
            )
        if self._custom_valid:
            if selected_entry is not None and self._custom_dirty:
                self.validity_label.configure(text="✓ 曲线有效 · 有未保存修改", fg=WARN)
            else:
                self.validity_label.configure(text="✓ 两条曲线均通过安全校验", fg="#4ade80")
        else:
            msg = errors[0] if errors else "请检查输入"
            if len(msg) > 52:
                msg = msg[:50] + "…"
            self.validity_label.configure(text="✗ " + msg, fg="#f87171")
        self._update_editor_buttons()

    def _update_editor_buttons(self) -> None:
        can_apply = bool(self._custom_valid and self._can_write)
        state = tk.NORMAL if can_apply else tk.DISABLED
        entry = self.custom_store.get(self.selected_custom_id) if self.selected_custom_id else None
        try:
            self.apply_custom_btn.configure(
                state=state,
                text="应用当前曲线（不保存）" if entry is not None else "应用当前曲线",
            )
            self.save_preset_btn.configure(
                state=state,
                text=(
                    f"保存并应用修改到“{entry.name}”"
                    if entry is not None
                    else "存为新预设并应用…"
                ),
            )
        except Exception:
            pass

    # Backwards-compatible alias for older callers/tests.
    def _update_custom_button(self) -> None:
        self._update_editor_buttons()

    # ------------------------------------------------------------------ actions
    def _run_action(self, action: Callable[[], object], success_text: str, popup_title: str) -> object:
        try:
            result = action()
        except (WriteBlockedError, FanWriteError, NoBaselineError, RestoreError, FanServiceError) as exc:
            self._refresh_read_error(None)
            self._flash_status("操作失败：" + str(exc), "#fca5a5", timeout_ms=None)
            messagebox.showerror(APP_TITLE, str(exc))
            return None
        except Exception as exc:
            self._refresh_read_error(None)
            self._flash_status("操作失败：" + str(exc), "#fca5a5", timeout_ms=None)
            messagebox.showerror(APP_TITLE, f"{popup_title} 失败：\n{exc}")
            return None
        self._banner_sig = None
        self._flash_status(success_text, "#4ade80")
        self.refresh_now(allow_guard=False)
        return result

    def on_preset(self, key: str) -> None:
        preset = PRESETS[key]
        if not self._can_write:
            messagebox.showwarning(APP_TITLE, self.service.write_block_reason or "当前为只读模式，无法应用曲线。")
            return
        self.selected_custom_id = None
        self.load_editor(preset.cpu, preset.gpu)
        self._rebuild_preset_list()
        result = self._run_action(
            lambda: self.service.apply_preset(key),
            f"已提交“{preset.name}”曲线（CPU / GPU 返回码均为 1）",
            "应用预设",
        )
        if isinstance(result, ApplyResult):
            self._last_guard_popup = None

    def _read_valid_editor(self) -> Optional[tuple[FanCurve, FanCurve]]:
        if not self._custom_valid:
            messagebox.showerror(APP_TITLE, "当前曲线未通过安全校验，请先修正红色提示。")
            return None
        cpu, cpu_err = self._parse_editor_curve("cpu")
        gpu, gpu_err = self._parse_editor_curve("gpu")
        if cpu_err or gpu_err or cpu is None or gpu is None:
            messagebox.showerror(APP_TITLE, "曲线无效：" + (cpu_err or gpu_err or "输入不完整"))
            return None
        return cpu, gpu

    def on_apply_custom(self) -> None:
        if not self._can_write:
            messagebox.showwarning(APP_TITLE, self.service.write_block_reason or "当前为只读模式，无法应用曲线。")
            return
        curves = self._read_valid_editor()
        if curves is None:
            return
        cpu, gpu = curves
        result = self._run_action(
            lambda: self.service.apply_curves(cpu, gpu, label="自定义曲线", source="custom"),
            "已提交自定义曲线（CPU / GPU 返回码均为 1）",
            "应用自定义曲线",
        )
        if isinstance(result, ApplyResult):
            self._last_guard_popup = None

    # ------------------------------------------------------- custom presets
    def on_custom_preset(self, preset_id: str) -> None:
        entry = self.custom_store.get(preset_id)
        if entry is None:
            messagebox.showwarning(APP_TITLE, "这个自定义预设已不存在。")
            if self.selected_custom_id == preset_id:
                self.selected_custom_id = None
            self._rebuild_preset_list()
            self._update_editor()
            return
        if not self._can_write:
            messagebox.showwarning(APP_TITLE, self.service.write_block_reason or "当前为只读模式，无法应用曲线。")
            return
        self.selected_custom_id = entry.id
        self.load_editor(entry.cpu, entry.gpu)
        self._rebuild_preset_list()
        result = self._run_action(
            lambda: self.service.apply_curves(
                entry.cpu, entry.gpu, label=entry.name, source=f"custom:{entry.id}"
            ),
            f"已提交自定义预设“{entry.name}”曲线（CPU / GPU 返回码均为 1）",
            "应用自定义预设",
        )
        if isinstance(result, ApplyResult):
            self._last_guard_popup = None

    def on_save_as_new(self) -> None:
        if not self._can_write:
            messagebox.showwarning(APP_TITLE, self.service.write_block_reason or "当前为只读模式，无法保存并应用预设。")
            return
        curves = self._read_valid_editor()
        if curves is None:
            return
        name = simpledialog.askstring(
            "新建自定义预设",
            f"给这个预设起个名字（1–{MAX_NAME_LENGTH} 个字符）：",
            parent=self.root,
        )
        if name is None:
            return
        cpu, gpu = curves
        try:
            entry = self.custom_store.add(name, cpu, gpu)
        except CustomPresetError as exc:
            messagebox.showerror("无法保存预设", str(exc))
            return
        except Exception as exc:
            messagebox.showerror("无法保存预设", f"保存自定义预设失败：{exc}")
            return
        self.selected_custom_id = entry.id
        self._update_editor()
        self._rebuild_preset_list()
        result = self._run_action(
            lambda: self.service.apply_curves(
                entry.cpu, entry.gpu, label=entry.name, source=f"custom:{entry.id}"
            ),
            f"已保存并应用新预设“{entry.name}”（CPU / GPU 返回码均为 1）",
            "保存并应用新预设",
        )
        if isinstance(result, ApplyResult):
            self._last_guard_popup = None

    def on_save_selected(self) -> None:
        if not self._can_write:
            messagebox.showwarning(APP_TITLE, self.service.write_block_reason or "当前为只读模式，无法保存预设修改。")
            return
        if not self.selected_custom_id:
            return
        entry = self.custom_store.get(self.selected_custom_id)
        if entry is None:
            self.selected_custom_id = None
            self._rebuild_preset_list()
            self._update_editor()
            messagebox.showwarning(APP_TITLE, "所选的自定义预设已不存在。")
            return
        curves = self._read_valid_editor()
        if curves is None:
            return
        cpu, gpu = curves
        try:
            updated = self.custom_store.update(entry.id, cpu, gpu)
        except CustomPresetError as exc:
            messagebox.showerror("无法保存预设修改", str(exc))
            return
        except Exception as exc:
            messagebox.showerror("无法保存预设修改", f"保存自定义预设失败：{exc}")
            return
        self._update_editor()
        self._rebuild_preset_list()
        result = self._run_action(
            lambda: self.service.apply_curves(
                updated.cpu, updated.gpu, label=updated.name, source=f"custom:{updated.id}"
            ),
            f"已更新并应用自定义预设“{updated.name}”（CPU / GPU 返回码均为 1）",
            "保存修改",
        )
        if isinstance(result, ApplyResult):
            self._last_guard_popup = None

    def on_save_or_new(self) -> None:
        if self.selected_custom_id:
            self.on_save_selected()
        else:
            self.on_save_as_new()

    def on_delete_custom(self, preset_id: str) -> None:
        entry = self.custom_store.get(preset_id)
        if entry is None:
            self._rebuild_preset_list()
            return
        confirmed = messagebox.askyesno(
            "删除自定义预设",
            f"确定删除自定义预设“{entry.name}”吗？\n这不会改变当前正在生效的风扇曲线。",
            parent=self.root,
        )
        if not confirmed:
            return
        try:
            self.custom_store.delete(preset_id)
        except CustomPresetError as exc:
            messagebox.showerror("无法删除预设", str(exc))
            return
        except Exception as exc:
            messagebox.showerror("无法删除预设", f"删除自定义预设失败：{exc}")
            return
        if self.selected_custom_id == preset_id:
            self.selected_custom_id = None
        self._rebuild_preset_list()
        self._update_editor()
        self._flash_status(f"已删除自定义预设“{entry.name}”", MUTED, timeout_ms=7000)

    def on_restore(self) -> None:
        if not self._can_write:
            messagebox.showwarning(
                APP_TITLE,
                self.service.write_block_reason or "当前为只读模式，无法恢复曲线。",
            )
            return
        active = self.service.active_info()
        if not self.service.baseline_path.exists() and not active:
            messagebox.showinfo(
                APP_TITLE,
                "当前没有由本工具保存的基线快照或正在生效的自定义曲线。\n固件由 BIOS 自动控制风扇。",
            )
            return
        result = self._run_action(
            self.service.restore,
            "已恢复固件自动曲线并通过回读校验；EC 降速需 30–60 秒",
            "恢复固件自动曲线",
        )
        if result:
            self._last_guard_popup = None

    # ------------------------------------------------------------------ refresh
    def _schedule_refresh(self) -> None:
        if self._closing:
            return
        self._refresh_job = self.root.after(1000, self._tick)

    def _tick(self) -> None:
        if self._closing:
            return
        try:
            self.refresh_now(allow_guard=True)
        finally:
            self._schedule_refresh()

    def _refresh_read_error(self, exc: Optional[BaseException]) -> None:
        if exc is None:
            if not self._conn_ok:
                self._conn_ok = True
                self._set_conn_pill(True)
                self._banner_sig = None
            return
        if self._conn_ok:
            self._conn_ok = False
            self._set_conn_pill(False)
        self._show_banner(f"实时读取失败：{exc}。请检查 ATKACPI 驱动/服务是否正常。", "danger")

    def _set_conn_pill(self, ok: bool, text: Optional[str] = None) -> None:
        if ok:
            self.conn_pill.configure(bg="#0c2f22", highlightbackground="#14513a")
            self.conn_label.configure(
                text="●  ATKACPI 已连接", bg="#0c2f22", fg="#4ade80"
            )
        else:
            self.conn_pill.configure(bg="#431418", highlightbackground="#6b1e24")
            self.conn_label.configure(
                text="●  " + (text or "ATKACPI 读取失败"), bg="#431418", fg="#fca5a5"
            )

    def _update_live(self, live: dict) -> None:
        cpu_t = live.get("cpu_temp")
        gpu_t = live.get("gpu_temp")
        cpu_rpm = live.get("cpu_fan_rpm")
        gpu_rpm = live.get("gpu_fan_rpm")

        ct = self.metrics["cpu_temp"]
        if cpu_t is None:
            ct["value"].configure(text="—", fg=ct["accent"])
            ct["sub"].configure(text="读取不可用")
        else:
            color = DANGER if cpu_t >= GUARD_CPU_TEMP else (WARN if cpu_t >= 85 else ct["accent"])
            ct["value"].configure(text=f"{cpu_t}°C", fg=color)
            ct["sub"].configure(text="处理器封装温度")

        gt = self.metrics["gpu_temp"]
        gpu_source = live.get("gpu_temp_source", "acpi")
        if gpu_t is None:
            gt["value"].configure(text="—", fg=gt["accent"])
            gt["sub"].configure(text="读取不可用")
        elif gpu_t == 0:
            gt["value"].configure(text="—", fg=gt["accent"])
            gt["sub"].configure(text="独显休眠 / 未读数")
        else:
            color = DANGER if gpu_t >= GUARD_GPU_TEMP else (WARN if gpu_t >= 82 else gt["accent"])
            gt["value"].configure(text=f"{gpu_t}°C", fg=color)
            gt["sub"].configure(text="NVIDIA 独显温度" if gpu_source == "nvml" else "独立显卡温度")

        cf = self.metrics["cpu_fan"]
        if cpu_rpm is None:
            cf["value"].configure(text="—", fg=cf["accent"])
            cf["sub"].configure(text="读取不可用")
        else:
            cf["value"].configure(text=f"{cpu_rpm} RPM", fg=cf["accent"])
            cf["sub"].configure(text="EC 实时转速")

        gf = self.metrics["gpu_fan"]
        if gpu_rpm is None:
            gf["value"].configure(text="—", fg=gf["accent"])
            gf["sub"].configure(text="读取不可用")
        elif gpu_rpm == 0:
            gf["value"].configure(text="0 RPM", fg=gf["accent"])
            gf["sub"].configure(text="空闲停转（负载时恢复）")
        else:
            gf["value"].configure(text=f"{gpu_rpm} RPM", fg=gf["accent"])
            gf["sub"].configure(text="EC 实时转速")

    def _apply_state_banner(self, status: dict) -> None:
        active = status.get("active")
        baseline = bool(status.get("baseline_present"))
        writes_allowed = bool(status.get("writes_allowed"))
        if active:
            sig = (
                "active",
                active.get("label"),
                active.get("applied_at"),
                active.get("source"),
                baseline,
                writes_allowed,
            )
        else:
            sig = ("none", baseline, writes_allowed)
        if sig == self._banner_sig:
            return
        self._banner_sig = sig
        if not writes_allowed:
            self._show_banner(self.service.write_block_reason or "未验证机型，当前为只读模式。", "danger")
        elif active:
            label = active.get("label", "自定义曲线")
            if active.get("corrupt"):
                self._show_banner(
                    "检测到活动状态文件 active.json 损坏，无法确认当前是否仍有自定义曲线；"
                    "基线快照仍在，建议点击“恢复固件自动曲线”或重启后恢复默认。",
                    "warn",
                )
            elif active.get("source") == "thermal_guard":
                self._show_banner(
                    f"热保护已触发：已切换到“{label}”曲线。请检查散热与通风；"
                    + (
                        "可点击“恢复固件自动曲线”或重新选择预设。"
                        if baseline
                        else "但基线快照缺失，无法自动恢复；请在 Armoury Crate 中切换模式或重启恢复默认。"
                    ),
                    "danger",
                )
            elif not baseline:
                self._show_banner(
                    f"风扇曲线“{label}”正在生效，但基线快照缺失，无法自动恢复原厂曲线。"
                    "请先在 Armoury Crate 中切换一次风扇模式或重启以恢复默认，再重新开始。",
                    "danger",
                )
            else:
                self._show_banner(
                    f"风扇曲线“{label}”正在生效（{active.get('applied_at', '')}）。"
                    "退出程序不会自动恢复；关闭窗口时会询问，或可随时点击“恢复固件自动曲线”。",
                    "warn",
                )
        elif baseline:
            self._show_banner(
                "检测到基线快照但未找到活动记录（上次写入可能未完成）。可用“恢复固件自动曲线”还原。",
                "info",
            )
        else:
            self._hide_banner()

    def _update_active_ui(self, status: dict) -> None:
        active = status.get("active")
        baseline = bool(status.get("baseline_present"))
        sig = (
            active.get("label") if active else None,
            active.get("applied_at") if active else None,
            baseline,
        )
        if sig != self._active_sig:
            self._active_sig = sig
            if active:
                if active.get("corrupt"):
                    self.current_label.configure(text="当前：活动状态记录损坏 · 建议恢复", fg=WARN)
                else:
                    label = active.get("label", "自定义曲线")
                    when = _fmt_iso_time(active.get("applied_at", ""))
                    suffix = f" · {when}" if when else ""
                    self.current_label.configure(text=f"当前：{label}{suffix}", fg=ACCENT)
            elif baseline:
                self.current_label.configure(text="当前：存在基线快照（无活动记录）", fg=WARN)
            else:
                self.current_label.configure(text="当前：固件自动 · 未应用自定义曲线", fg=SUBTEXT)
        can_restore = bool(self._can_write and (active or baseline))
        self.restore_btn.configure(
            state=tk.NORMAL if can_restore else tk.DISABLED,
            cursor="hand2" if can_restore else "arrow",
        )
        self._apply_state_banner(status)

    def _guard_triggered(self, reason: str, result: ApplyResult) -> None:
        self._banner_sig = None
        self._active_sig = object()
        self._flash_status(f"热保护触发（{reason}）：已切换到 100% 全速曲线", "#fca5a5", timeout_ms=None)
        popup_key = f"{reason}|{result.active.get('applied_at')}"
        if self._last_guard_popup != popup_key:
            self._last_guard_popup = popup_key
            messagebox.showwarning(
                APP_TITLE,
                f"检测到高温：{reason}\n\n已切换到“{result.label}”风扇曲线并保持。\n"
                "请检查通风环境、散热器或负载，稍后可点击“恢复固件自动曲线”。",
            )

    def refresh_now(self, allow_guard: bool = True) -> None:
        if self._closing:
            return
        try:
            status = self.service.live_status()
        except Exception as exc:
            self._refresh_read_error(exc)
            return
        self._refresh_read_error(None)
        self._update_live(status["live"])
        if status.get("guard_hit") and allow_guard and status.get("active") and self._can_write:
            reason = status["guard_hit"]
            try:
                guard_result = self.service.check_and_trigger_guard(status["live"])
            except Exception as exc:
                self._show_banner(f"热保护触发（{reason}），但切换 100% 曲线失败：{exc}", "danger")
                self._banner_sig = None
                return
            if guard_result is not None:
                self._guard_triggered(reason, guard_result)
                status = {**status, "active": guard_result.active}
        self._update_active_ui(status)

    # --------------------------------------------------------------------- close
    def on_close(self) -> None:
        active = self.service.active_info()
        has_baseline = self.service.baseline_path.exists()
        if active or has_baseline:
            label = active.get("label", "自定义曲线") if active else "未知状态"
            if active:
                situation = (
                    f"风扇曲线“{label}”仍由本工具提交在固件中。\n\n"
                )
                no_text = "否（N）：直接退出，保留当前曲线（之后可运行 fanctl.py restore 恢复）\n"
            else:
                situation = (
                    "检测到尚未清理的基线快照（上次写入可能未完成，或回滚未通过校验）。\n\n"
                )
                no_text = "否（N）：直接退出，不恢复（之后可运行 fanctl.py restore 恢复）\n"
            prompt = (
                situation
                + "是（Y）：先恢复固件自动曲线，再退出\n"
                + no_text
                + "取消：返回程序"
            )
            choice = messagebox.askyesnocancel(APP_TITLE, prompt)
            if choice is None:
                return
            if choice:
                try:
                    self.service.restore()
                except Exception as exc:
                    keep_going = messagebox.askyesno(
                        APP_TITLE,
                        f"恢复失败：\n{exc}\n\n仍要退出吗？退出后当前风扇状态可能继续生效，"
                        "可稍后使用 fanctl.py restore 重试，或重启/在 Armoury Crate 切换模式恢复。",
                    )
                    if not keep_going:
                        return
        self._closing = True
        if self._refresh_job is not None:
            try:
                self.root.after_cancel(self._refresh_job)
            except Exception:
                pass
        self.root.destroy()


def create_service() -> FanService:
    atk = AtkAcpi()
    return FanService(atk)


def main() -> int:
    enable_dpi_awareness()
    try:
        root = tk.Tk()
    except Exception as exc:
        try:
            messagebox.showerror(APP_TITLE, f"无法创建图形界面：{exc}")
        except Exception:
            pass
        return 1
    root.withdraw()
    try:
        # Deterministic pixel layout: fonts are sized for a 96-DPI baseline.
        root.tk.call("tk", "scaling", 1.3333333)
    except Exception:
        pass
    try:
        service = create_service()
    except Exception as exc:
        _log_startup_failure(
            f"create_service failed: {exc!r}\n{traceback.format_exc()}"
        )
        root.deiconify()
        root.withdraw()
        messagebox.showerror(
            APP_TITLE,
            f"程序启动失败：\n{exc}\n\n"
            "请确认：\n"
            "1. 这是已安装 ASUS System Control Interface v3 的华硕笔记本；\n"
            "2. 启动器所在目录完整（dist\\AsusFanControl 下需要 _internal 文件夹）；\n"
            "3. 若提示权限问题，可尝试以管理员身份运行。",
        )
        root.destroy()
        return 1
    root.deiconify()
    app = FanControlApp(root, service)
    # Automated GUI smoke-test hook (inactive unless the environment variables
    # below are explicitly set; used by docs/VERIFICATION.md).
    auto_preset = os.environ.get("ASUS_FAN_CONTROL_GUI_AUTO_PRESET")
    if auto_preset:
        root.after(1500, lambda: app.on_preset(auto_preset))
    auto_restore = os.environ.get("ASUS_FAN_CONTROL_GUI_AUTO_RESTORE")
    if auto_restore:
        try:
            root.after(max(2000, int(float(auto_restore) * 1000)), app.on_restore)
        except ValueError:
            pass
    try:
        root.mainloop()
    finally:
        try:
            service.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        _log_startup_failure(traceback.format_exc())
        try:
            import tkinter.messagebox as _mb

            _mb.showerror(APP_TITLE, "程序发生未处理错误：\n" + traceback.format_exc(limit=4))
        except Exception:
            pass
        sys.exit(1)
