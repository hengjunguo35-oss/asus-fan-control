# -*- coding: utf-8 -*-
"""Offline GUI smoke tests with a fake ATK backend (no real hardware)."""

from __future__ import annotations

import shutil
import sys
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    import tkinter as tk
except Exception as exc:  # pragma: no cover
    tk = None  # type: ignore[assignment]
    TK_IMPORT_ERROR = exc
else:
    TK_IMPORT_ERROR = None

from test_core import FakeAtk, MACHINE, TEST_TMP_ROOT  # noqa: E402

if tk is not None:
    from asusfan.app import FanService  # noqa: E402
    from asusfan.custom_presets import CustomPresetStore  # noqa: E402
    from asusfan.presets import PRESETS  # noqa: E402
    from fan_gui import FanControlApp, messagebox, simpledialog  # noqa: E402


@unittest.skipIf(tk is None, f"tkinter unavailable: {TK_IMPORT_ERROR}")
class GuiSmokeTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = TEST_TMP_ROOT / ("gui_" + uuid.uuid4().hex[:12])
        self.tmp_dir.mkdir(parents=True, exist_ok=False)
        self.root = None
        self.atk = FakeAtk()
        self.service = FanService(
            self.atk,
            data_dir=self.tmp_dir / "data",
            machine=MACHINE,
            restore_wait=0.01,
            use_nvml=False,
        )
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        self.root.withdraw()
        self.root.tk.call("tk", "scaling", 1.3333333)
        self.app = FanControlApp(self.root, self.service, auto_refresh=False)
        self.root.update_idletasks()
        self.root.update()

    def tearDown(self):
        if self.root is not None:
            try:
                self.root.destroy()
            except Exception:
                pass
        try:
            self.service.close()
        except Exception:
            pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_initial_state_and_apply_restore_flow(self):
        self.assertIn("固件自动", self.app.current_label.cget("text"))
        self.assertEqual(str(self.app.restore_btn.cget("state")), "disabled")
        self.assertTrue(self.app._custom_valid)
        self.assertEqual(str(self.app.apply_custom_btn.cget("state")), "normal")

        self.app.on_preset("quiet")
        self.root.update()
        self.assertIn("安静", self.app.current_label.cget("text"))
        self.assertEqual(self.service.active_info()["label"], "安静")
        self.assertTrue(self.service.baseline_path.exists())
        self.assertIn("安静", self.app.banner_label.cget("text"))
        self.assertIn("正在生效", self.app.banner_label.cget("text"))
        self.assertEqual(str(self.app.restore_btn.cget("state")), "normal")

        self.app.on_restore()
        self.root.update()
        self.assertIn("固件自动", self.app.current_label.cget("text"))
        self.assertFalse(self.service.baseline_path.exists())
        self.assertEqual(str(self.app.restore_btn.cget("state")), "disabled")

    def test_invalid_editor_disables_apply_button(self):
        # Duplicate temperature point -> invalid curve
        self.app.vars_by_fan["cpu"]["t"][1].set(self.app.vars_by_fan["cpu"]["t"][0].get())
        self.root.update()
        self.assertFalse(self.app._custom_valid)
        self.assertTrue(self.app.validity_label.cget("text").startswith("✗"))
        self.assertEqual(str(self.app.apply_custom_btn.cget("state")), "disabled")
        self.app.load_editor(PRESETS["balanced"].cpu, PRESETS["balanced"].gpu)
        self.root.update()
        self.assertTrue(self.app._custom_valid)
        self.assertEqual(str(self.app.apply_custom_btn.cget("state")), "normal")

    def test_guard_triggers_through_gui_refresh(self):
        self.app.on_preset("quiet")
        self.root.update()
        self.atk.cpu_temp = 96
        with mock.patch.object(messagebox, "showwarning") as warn:
            self.app.refresh_now(allow_guard=True)
            self.root.update()
        self.assertEqual(self.service.active_info()["source"], "thermal_guard")
        self.assertTrue(warn.called)
        self.assertIn("热保护", self.app.banner_label.cget("text"))
        self.assertIn("热保护", self.app.current_label.cget("text"))

    def test_close_confirm_prompts_and_restores_active_curve(self):
        self.app.on_preset("quiet")
        self.root.update()
        with mock.patch.object(messagebox, "askyesnocancel", return_value=True) as ask:
            self.app.on_close()
        self.assertEqual(ask.call_count, 1)
        self.assertFalse(self.service.baseline_path.exists())
        self.assertFalse(self.service.active_path.exists())
        self.root = None

    def test_close_prompts_when_only_baseline_remains(self):
        self.app.on_preset("quiet")
        self.root.update()
        # Simulate a stale/partial state: baseline exists, active record is gone.
        self.service._memory_active = None
        self.service.active_path.unlink()
        self.app.refresh_now(allow_guard=False)
        self.root.update()
        self.assertIn("基线快照", self.app.current_label.cget("text"))
        with mock.patch.object(messagebox, "askyesnocancel", return_value=True) as ask:
            self.app.on_close()
        self.assertEqual(ask.call_count, 1)
        self.assertFalse(self.service.baseline_path.exists())
        self.root = None

    def test_close_cancel_keeps_window_open(self):
        self.app.on_preset("quiet")
        self.root.update()
        with mock.patch.object(messagebox, "askyesnocancel", return_value=None) as ask:
            self.app.on_close()
        self.assertEqual(ask.call_count, 1)
        self.assertTrue(self.service.baseline_path.exists())
        self.assertFalse(self.app._closing)
        self.root.update()

    def test_unverified_model_is_read_only_in_gui(self):
        self.root.destroy()
        from asusfan.sysinfo import MachineInfo

        self.atk = FakeAtk()
        self.service = FanService(
            self.atk,
            data_dir=self.tmp_dir / "unverified_data",
            machine=MachineInfo(model="FA507NV", manufacturer="ASUS"),
            restore_wait=0.01,
            use_nvml=False,
        )
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = FanControlApp(self.root, self.service, auto_refresh=False)
        self.root.update_idletasks()
        self.app.refresh_now(allow_guard=False)
        self.root.update()
        self.assertEqual(str(self.app.apply_custom_btn.cget("state")), "disabled")
        self.assertEqual(str(self.app.restore_btn.cget("state")), "disabled")
        banner = self.app.banner_label.cget("text")
        self.assertIn("不在实机验证列表", banner)
        self.assertIn("只允许", banner)
        with mock.patch.object(messagebox, "showwarning") as warn:
            self.app.on_preset("quiet")
        self.assertTrue(warn.called)
        self.assertEqual(self.atk.writes, [])

    def test_chart_drag_updates_values_and_respects_bounds(self):
        self.app._draw_chart("cpu")
        geom = self.app.chart_state["cpu"]["geom"]
        _width, _height, left, top, plot_w, plot_h, _bottom = geom

        def pixel(temp, speed):
            return (
                left + (temp - 30) / 70.0 * plot_w,
                top + (1 - speed / 100.0) * plot_h,
            )

        # Drag CPU point 0 from (45C, 24%) towards (48C, 30%): speed is clamped
        # to the next point's speed (28%) to stay non-decreasing.
        x, y = pixel(45, 24)
        self.app._on_chart_press("cpu", SimpleNamespace(x=x, y=y))
        self.assertIsNotNone(self.app._drag_state)
        self.assertEqual(self.app._drag_state["index"], 0)
        tx, ty = pixel(48, 30)
        self.app._on_chart_drag("cpu", SimpleNamespace(x=tx, y=ty))
        self.app._on_chart_release("cpu", SimpleNamespace(x=tx, y=ty))
        self.assertEqual(self.app.vars_by_fan["cpu"]["t"][0].get(), "48")
        self.assertEqual(self.app.vars_by_fan["cpu"]["s"][0].get(), "28")
        self.assertTrue(self.app._custom_valid)

        # Drag the hottest point down/left: speed stays 100%, temperature moves
        # to 85C (still below the 90C cap and the required 100% point).
        x7, y7 = pixel(90, 100)
        self.app._on_chart_press("cpu", SimpleNamespace(x=x7, y=y7))
        self.assertEqual(self.app._drag_state["index"], 7)
        tx7, ty7 = pixel(85, 30)
        self.app._on_chart_drag("cpu", SimpleNamespace(x=tx7, y=ty7))
        self.app._on_chart_release("cpu", SimpleNamespace(x=tx7, y=ty7))
        self.assertEqual(self.app.vars_by_fan["cpu"]["t"][7].get(), "85")
        self.assertEqual(self.app.vars_by_fan["cpu"]["s"][7].get(), "100")
        self.assertTrue(self.app._custom_valid)
        self.assertEqual(self.app.chart_state["cpu"]["curve"].temps[0], 48)

        # Clicking empty chart space does not start a drag.
        self.app._on_chart_press("cpu", SimpleNamespace(x=left + 2, y=top + 2))
        self.assertIsNone(self.app._drag_state)

    def test_custom_preset_save_edit_apply_delete(self):
        with mock.patch.object(simpledialog, "askstring", return_value="  游戏模式  "):
            with mock.patch.object(messagebox, "showerror") as err:
                self.app.on_save_as_new()
                self.root.update()
        self.assertFalse(err.called)
        self.assertEqual([p.name for p in self.app.custom_store.presets], ["游戏模式"])
        entry = self.app.custom_store.presets[0]
        self.assertEqual(self.app.selected_custom_id, entry.id)
        self.assertEqual(self.service.active_info()["label"], "游戏模式")
        self.assertEqual(self.service.active_info()["source"], f"custom:{entry.id}")
        self.assertEqual(
            self.app.save_preset_btn.cget("text"), "保存并应用修改到“游戏模式”"
        )
        self.assertIn("游戏模式", self.app.banner_label.cget("text"))

        # Edit inside the selected custom preset; indicator shows unsaved changes.
        self.app.vars_by_fan["cpu"]["t"][0].set("46")
        self.root.update()
        self.assertTrue(self.app._custom_dirty)
        self.assertIn("未保存修改", self.app.validity_label.cget("text"))
        with mock.patch.object(messagebox, "showerror") as err:
            self.app.on_save_or_new()
            self.root.update()
        self.assertFalse(err.called)
        updated = self.app.custom_store.get(entry.id)
        self.assertEqual(updated.cpu.temps[0], 46)
        self.assertFalse(self.app._custom_dirty)
        self.assertEqual(self.service.active_info()["label"], "游戏模式")

        # Built-in click clears selection; custom card click reloads and applies.
        self.app.on_preset("quiet")
        self.root.update()
        self.assertIsNone(self.app.selected_custom_id)
        self.assertEqual(self.app.save_preset_btn.cget("text"), "存为新预设并应用…")
        self.app.on_custom_preset(entry.id)
        self.root.update()
        self.assertEqual(self.app.selected_custom_id, entry.id)
        self.assertEqual(self.app.vars_by_fan["cpu"]["t"][0].get(), "46")
        self.assertEqual(self.service.active_info()["source"], f"custom:{entry.id}")

        # Persisted on disk.
        reloaded = CustomPresetStore(self.service.data_dir / "custom_presets.json")
        self.assertEqual(reloaded.get(entry.id).name, "游戏模式")
        self.assertEqual(reloaded.get(entry.id).cpu.temps[0], 46)

        with mock.patch.object(messagebox, "askyesno", return_value=True) as ask_delete:
            self.app.on_delete_custom(entry.id)
            self.root.update()
        self.assertEqual(ask_delete.call_count, 1)
        self.assertEqual(self.app.custom_store.presets, [])
        self.assertIsNone(self.app.selected_custom_id)
        self.assertEqual(self.app.save_preset_btn.cget("text"), "存为新预设并应用…")

    def test_custom_preset_name_and_invalid_curve_errors(self):
        # Reserved built-in name is rejected, error dialog is shown.
        with mock.patch.object(simpledialog, "askstring", return_value="安静"):
            with mock.patch.object(messagebox, "showerror") as err:
                self.app.on_save_as_new()
        self.assertTrue(err.called)
        self.assertEqual(self.app.custom_store.presets, [])

        # Invalid curve never prompts for a name.
        self.app.vars_by_fan["cpu"]["t"][1].set(self.app.vars_by_fan["cpu"]["t"][0].get())
        self.root.update()
        with mock.patch.object(messagebox, "showerror") as err, mock.patch.object(
            simpledialog, "askstring"
        ) as ask:
            self.app.on_save_as_new()
        self.assertTrue(err.called)
        ask.assert_not_called()
        self.assertEqual(self.app.custom_store.presets, [])

    def test_primary_apply_with_selected_custom_does_not_overwrite_preset(self):
        with mock.patch.object(simpledialog, "askstring", return_value="日常"):
            self.app.on_save_as_new()
        entry = self.app.custom_store.presets[0]
        original_cpu = entry.cpu
        self.app.vars_by_fan["cpu"]["t"][0].set("46")
        self.root.update()
        self.app.on_apply_custom()
        self.root.update()
        self.assertEqual(self.app.custom_store.get(entry.id).cpu, original_cpu)
        self.assertTrue(self.app._custom_dirty)
        self.assertEqual(self.service.active_info()["label"], "自定义曲线")

    def test_startup_prefills_editor_from_active_record(self):
        self.service.apply_preset("max")
        root2 = tk.Tk()
        root2.withdraw()
        root2.tk.call("tk", "scaling", 1.3333333)
        try:
            app2 = FanControlApp(root2, self.service, auto_refresh=False)
            root2.update_idletasks()
            root2.update()
            self.assertEqual(app2.chart_state["cpu"]["curve"], PRESETS["max"].cpu)
            self.assertEqual(app2.vars_by_fan["cpu"]["s"][0].get(), "100")
            self.assertIn("最大", app2.current_label.cget("text"))
            self.assertIn("最大", app2.banner_label.cget("text"))
            self.assertFalse(app2._custom_dirty)
        finally:
            root2.destroy()

    def test_canvas_mouse_bindings_drive_drag(self):
        # Map the window briefly so Tk delivers real canvas mouse events.
        self.root.deiconify()
        self.root.update()
        try:
            self.app._draw_chart("cpu")
            geom = self.app.chart_state["cpu"]["geom"]
            _w, _h, left, top, plot_w, plot_h, _bottom = geom
            canvas = self.app.chart_state["cpu"]["canvas"]

            def px(temp, speed):
                return (
                    left + (temp - 30) / 70.0 * plot_w,
                    top + (1 - speed / 100.0) * plot_h,
                )

            x, y = px(45, 24)
            tx, ty = px(47, 26)
            canvas.event_generate("<ButtonPress-1>", x=int(x), y=int(y))
            canvas.event_generate("<B1-Motion>", x=int(tx), y=int(ty))
            canvas.event_generate("<ButtonRelease-1>", x=int(tx), y=int(ty))
            self.root.update()
            self.assertEqual(self.app.vars_by_fan["cpu"]["t"][0].get(), "47")
            self.assertEqual(self.app.vars_by_fan["cpu"]["s"][0].get(), "26")
            self.assertIsNone(self.app._drag_state)
        finally:
            self.root.withdraw()


if __name__ == "__main__":
    unittest.main(verbosity=2)
