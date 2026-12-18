# 实机验证记录：FX608LMG

验证日期：2026-12-16（Asia/Shanghai）
机器：ASUS `TX Gaming FX608LMG`，BIOS `FX608LMG.302`，Intel Core Ultra 7 255HX，NVIDIA GeForce RTX 5060 Laptop GPU
接口：`\\.\ATKACPI`（AsusWmiAcpi.sys 2.1.76.0，ASUS System Control Interface v3 3.1.73.0）
运行环境：DeepSeek Harness（DSH）工作区内的受限非管理员进程（`whoami /groups` 显示 Low Mandatory Level、Administrators 为 deny-only）。功能测试均使用项目内独立数据目录（`--data-dir`）；启动器测试额外验证了默认数据目录路径。

> 结论：**测试通过**。共 **63 个离线测试**通过（43 个核心/CLI + 7 个自定义预设存储 + 13 个 GUI 冒烟）；真实硬件上的只读探测、受控曲线写入、性能预设端到端应用、自动恢复与回读校验、源码 GUI 与打包 GUI EXE 验证、双击启动器（含无 AppData 写权限场景）均通过。后续追加的曲线拖动编辑与自定义预设功能由 GUI/存储单元测试覆盖。

## 1. 证据索引

| 证据 | 文件 |
|---|---|
| 63 个离线测试完整输出 | [unit_tests.txt](evidence/unit_tests.txt) |
| 首次曲线写入/恢复探针 JSON | [probe_custom_curve_write_test.json](evidence/probe_custom_curve_write_test.json) |
| 初始只读快照（原始曲线槽位与模式） | [initial_baseline_snapshot.json](evidence/initial_baseline_snapshot.json) |
| CLI 端到端应用、观察与恢复完整输出（最终版恢复逻辑） | [e2e_performance_apply_and_restore.log](evidence/e2e_performance_apply_and_restore.log) |
| CLI 端到端恢复后的转速回落日志 | [e2e_performance_restore_fan_rampdown.log](evidence/e2e_performance_restore_fan_rampdown.log) |
| CLI 端到端恢复归档（完整回读） | [restore_archive_console_e2e.json](evidence/restore_archive_console_e2e.json) |
| CLI 端到端事件日志 | [events_console_e2e.log](evidence/events_console_e2e.log) |
| 源码 GUI 自动应用/恢复事件与归档 | [events_gui_source.log](evidence/events_gui_source.log)、[restore_archive_gui_source.json](evidence/restore_archive_gui_source.json) |
| 打包 GUI EXE 自动应用/恢复事件与归档 | [events_gui_packaged_exe.log](evidence/events_gui_packaged_exe.log)、[restore_archive_gui_exe.json](evidence/restore_archive_gui_exe.json) |
| GPU 短暂负载（160 tokens）记录 | [gpu_short_load_no_spinup.log](evidence/gpu_short_load_no_spinup.log) |
| GPU 持续负载（900 tokens）风扇重启记录 | [gpu_idle_stop_then_spinup_under_load.log](evidence/gpu_idle_stop_then_spinup_under_load.log) |
| 打包 CLI 的 probe/status 输出 | [packaged_cli_probe.log](evidence/packaged_cli_probe.log)、[packaged_cli_status.log](evidence/packaged_cli_status.log) |
| 打包 GUI 界面截图 v1.1.0（“最大”生效状态，含拖动/我的预设；已裁剪掉窗口外区域） | [../assets/screenshot.png](../assets/screenshot.png) |
| 空闲状态界面截图（v1.0.0 验证阶段历史；已裁剪掉窗口外区域） | [../assets/screenshot_idle.png](../assets/screenshot_idle.png) |

## 2. 离线测试

```powershell
python -m unittest discover -s tests -v
```

- 结果：`Ran 63 tests in 2.916s — OK`（最终输出见 [unit_tests.txt](evidence/unit_tests.txt)），退出码 0。
- 核心/CLI 测试（43 个）：曲线编解码与安全校验、预设合法性、文本解析；服务层应用（仅写 CPU/GPU 曲线端点、不写模式）、第二次应用保留初始基线、**只回写基线活动槽位并校验**、恢复要求所有命令被接受/回读一致/模式一致、无基线恢复报错、未验证机型拒绝 apply 与 restore、`--allow-untested` 显式放行、GPU 写入失败自动回滚、无效曲线不写入、热保护只触发一次且不创建基线、无活动曲线不触发保护、GPU 阈值与 0°C 忽略、恢复回读不一致或命令被拒时报错并保留状态、**模式改变时拒绝 apply/restore**、**基线缺失但活动记录存在时拒绝重新建基线**、**active.json 损坏时不当作“无活动”**、**坏基线 schema 拦截**、**pending 状态写入失败时不碰硬件**、**最终状态保存失败时保留 pending 记录且热保护仍生效**、**跨机型基线恢复被拒绝**、模式 0–3 的槽位映射恢复、机型名边界匹配、CLI 异常退出码映射、事件日志、NVML 回退与 ACPI 优先级、NVML 温度触发保护、**数据目录覆盖严格解析与不可写时回退顺序**等。
- 自定义预设存储测试（7 个）：新增/加载/更新/删除与持久化、名称规范化与重复/内置名/超长/非法字符拒绝、非法曲线拒绝且不落盘、数量上限、损坏文件报错后可恢复、坏条目跳过、保存失败回滚。
- GUI 冒烟测试（13 个，FakeAtk 后端、无真实硬件）：初始只读/可写状态、应用/恢复按钮与标签/横幅联动、非法编辑禁用应用按钮、GUI 刷新触发热保护、关闭窗口时对活动曲线/仅剩基线分别提示并恢复、取消关闭保持窗口、未验证机型只读、**曲线圆点拖动及边界约束（温度/转速/最高点 100%）**、**自定义预设保存/编辑并保存/应用/加载/删除/持久化**、**预设名称与非法曲线错误提示**、**只应用不覆盖自定义预设**、**启动时从 active.json 载入生效曲线到编辑器**、**Canvas 实际鼠标事件绑定触发拖动**。
- 证据：[unit_tests.txt](evidence/unit_tests.txt)。测试使用 FakeAtk/FakeNvml，不访问真实设备。

## 3. 只读能力探测（真实硬件）

命令：`AsusFanCtl.exe probe` / `status`。

| 项目 | 读到/观察到 | 结论 |
|---|---|---|
| 机型识别 | ASUS `TX Gaming FX608LMG`，BIOS `FX608LMG.302` | 机型验证通过（模型串以 `FX608LMG` 结尾） |
| CPU 风扇 | 2600–3700 RPM（原始值 26–37，×100） | 可读 |
| GPU 风扇 | 2700–3000 RPM；空闲恢复后可为 0 RPM | 可读；0 为固件空闲停转，见第 7 节 |
| 中置风扇 | 端点调用失败 | 本机为双风扇，不支持 |
| CPU 温度 | 约 48–83°C（随机器负载波动） | 可读 |
| GPU 温度（ACPI） | 独显运行时返回 0 | 不可靠，使用 NVML 兜底 |
| GPU 温度（NVML） | 与 Task Manager 一致（如 61°C、64°C） | 实际温度来源 |
| 当前固件模式 | 3 | Armoury Crate 注册表 `OPData.Mode=3` 一致 |
| 曲线槽位 | CPU/GPU 各 3 组可读（槽位 0/1/2） | 可读，基线保存 6 组共 96 字节 |
| 回差原始值 | `0x00010303`（up=3, down=3） | 只读记录，未修改 |
| CPU/GPU 曲线 floor | 读回 0 | 记录；未修改 |

初始只读快照见 [initial_baseline_snapshot.json](evidence/initial_baseline_snapshot.json)；最终探测输出见 [packaged_cli_probe.log](evidence/packaged_cli_probe.log)。

## 4. 受控曲线写入/恢复探针

脚本：`probe/probe_curve_write.py`（仅写 CPU/GPU 曲线端点，不切换模式、不改功耗/回差；`try/finally` 强制恢复）。

1. 基线（2026-12-16 21:44:05）：模式 3，CPU 风扇 27、GPU 风扇 30（×100 RPM），CPU 77°C；CPU 槽 2 曲线 `[40,58,64,68,72,75,78,95 | 24,32,40,46,55,67,77,100]`，GPU 槽 2 `[40,58,64,68,72,75,78,95 | 30,38,44,55,59,73,81,100]`。
2. 写入测试曲线（CPU/GPU 均为 `[40,45,50,55,60,65,70,80 | 60,70,75,80,85,90,95,100]`）：两次 `DEVS` 返回码均为 1。
3. **立即回读仍是旧曲线**（`cpu_readback`/`gpu_readback` 仍为基线槽 2）。
4. 实际风扇响应（12 秒，单位为 ×100 RPM）：

   | 时间 | CPU 风扇 | GPU 风扇 | CPU 温度 |
   |---|---|---|---|
   | 21:44:05 | 27 | 30 | 77°C |
   | 21:44:08 | 34 | 37 | 64°C |
   | 21:44:11 | 42 | 45 | 62°C |
   | 21:44:14 | 49 | 50 | 60°C |
   | 21:44:18 | 54 | 52 | 58°C |

5. 恢复：回写基线 6 个槽位与原始模式 3；回读校验 `cpu_restored=True, gpu_restored=True, mode=3`。继续观察后风扇逐步回落。

证据：[probe_custom_curve_write_test.json](evidence/probe_custom_curve_write_test.json)。该探针确认：**写入有效、立即回读可能滞后、恢复命令有效但 EC 降速缓慢**。该探针为早期版本，采用“回写所有槽位+模式”的保守恢复方式；正式程序后来按独立审查意见改为只回写与当前模式对应的活动槽位，见第 6、8 节。

## 5. 端到端验证：CLI、源码 GUI、打包 GUI EXE

### 5.1 CLI：性能预设 + 热保护 + 自动恢复（最终恢复逻辑）

命令：

```powershell
python fanctl.py --data-dir "data\e2e2" apply --preset performance --duration 12 --guard
```

输出摘要（2026-12-16 22:09:53–22:10:06，完整日志见证据文件）：

| 时刻 | CPU 温度 | GPU 温度 (NVML) | CPU 风扇 | GPU 风扇 |
|---|---|---|---|---|
| 22:09:53（应用后） | 74°C | 50°C | 2600 RPM | 2700 RPM |
| 22:09:55 | 63°C | 50°C | 3100 RPM | 3200 RPM |
| 22:09:58 | 71°C | 51°C | 3900 RPM | 3800 RPM |
| 22:10:01 | 62°C | 49°C | 4600 RPM | 4000 RPM |
| 22:10:05（观察结束） | 59°C | 48°C | 5000 RPM | 4100 RPM |

- 应用：`CPU 返回码 1，GPU 返回码 1`，自动创建基线快照。
- 恢复：`Restore verified: attempts=1 mode_readback=3 slot=2`；归档中 `verified=true, all_commands_accepted=true, slot=2, mismatches=[]`。
- 归档中的命令只有两条（**没有模式写入**）：

  ```json
  [{"kind": "cpu", "slot": 2, "accepted": true, "code": 1, "win_error": 0},
   {"kind": "gpu", "slot": 2, "accepted": true, "code": 1, "win_error": 0}]
  ```

- 恢复后的转速回落（见 [e2e_performance_restore_fan_rampdown.log](evidence/e2e_performance_restore_fan_rampdown.log)）：

  | 恢复后 | CPU 风扇 | GPU 风扇 | CPU 温度 |
  |---|---|---|---|
  | +00 s | 3700 RPM | 3100 RPM | 75°C |
  | +08 s | 3200 RPM | 3000 RPM | 59°C |
  | +10 s | 3100 RPM | 3000 RPM | 67°C |
  | +20 s | 3100 RPM | 3000 RPM | 60°C |
  | +40 s | 3400 RPM | 3000 RPM | 62°C |

  恢复后读数立即回到基线槽位的默认曲线读数；EC 转速仍会惯性回落，CPU 风扇在低负载时一度降到约 3100 RPM，随后随温度波动在 3100–3400 RPM 之间。更早一次 15 秒满速测试中，风扇从 5600/4800 回落到 3100/2200 用了约 44 秒。程序提示“EC 降速可能需要 30–60 秒”。
- 事件日志：[events_console_e2e.log](evidence/events_console_e2e.log)；恢复归档：[restore_archive_console_e2e.json](evidence/restore_archive_console_e2e.json)。

### 5.2 源码 GUI 自动测试

通过环境变量 `ASUS_FAN_CONTROL_GUI_AUTO_PRESET=balanced`、`ASUS_FAN_CONTROL_GUI_AUTO_RESTORE=15` 自动触发 GUI 的“均衡”卡片回调与“恢复固件自动曲线”按钮回调（与手动点击调用同一方法）：

- 22:12:09：基线保存，`label='均衡' source=preset:balanced cpu_code=1 gpu_code=1 baseline_created=True`；
- 22:12:23：`Restore verified: attempts=1 mode_readback=3 slot=2`；
- 新逻辑下重启/关闭确认、按钮状态、横幅和模式对齐检查由 GUI 冒烟测试（7 个）与打包 EXE 真机测试覆盖。
- 事件日志：[events_gui_source.log](evidence/events_gui_source.log)；归档：[restore_archive_gui_source.json](evidence/restore_archive_gui_source.json)（`verified=true, all_commands_accepted=true, slot=2`）。

### 5.3 打包 GUI EXE 自动测试

运行 `dist\AsusFanControl\AsusFanControl.exe`，设置 `ASUS_FAN_CONTROL_DATA=...\data\gui_exe2`、`ASUS_FAN_CONTROL_GUI_AUTO_PRESET=quiet`、`ASUS_FAN_CONTROL_GUI_AUTO_RESTORE=20`：

- 22:11:16：基线保存；应用“安静”（CPU 返回码 1，GPU 返回码 1）；
- 22:11:35：`Restore verified: attempts=1 mode_readback=3 slot=2`；归档 `verified=true, all_commands_accepted=true, slot=2`，仅两条曲线写入、无模式写入；
- 界面截图保存为 [../assets/screenshot.png](../assets/screenshot.png)（v1.1.0；图中为“最大”生效状态）；可见 CPU 温度、GPU NVML 温度、CPU/GPU 风扇、内置预设、“我的预设”/新建按钮、可拖动曲线编辑器、当前应用状态和恢复按钮；
- 通过 `WM_CLOSE` 关闭窗口，进程退出码 0；
- 事件日志：[events_gui_packaged_exe.log](evidence/events_gui_packaged_exe.log)；归档：[restore_archive_gui_exe.json](evidence/restore_archive_gui_exe.json)。

### 5.4 打包 CLI EXE 与打包方式说明

- `dist\AsusFanCtl\AsusFanCtl.exe` 的 `probe`/`status` 在重新打包后再次验证通过，输出见 [packaged_cli_probe.log](evidence/packaged_cli_probe.log)、[packaged_cli_status.log](evidence/packaged_cli_status.log)。
- 先尝试 PyInstaller `--onefile`，在本机 DSH 沙箱中启动时解包 `VCRUNTIME140.dll` 报 `Permission denied`（onefile 运行时需向临时目录解包，容易受沙箱/杀软策略影响），因此改用 **onedir** 发布（`dist/AsusFanControl/`、`dist/AsusFanCtl/` 连同 `_internal` 目录一起分发）。onedir 的 CLI 与 GUI 均已实机启动验证。**不要只复制 EXE 而遗漏 `_internal` 目录。**

### 5.5 启动器与默认数据目录修复（用户反馈“没法运行”之后）

用户第一次双击启动器后没有出现窗口。复现过程与结论：

1. 在 DSH 受限会话中直接启动打包 GUI EXE（不设置 `ASUS_FAN_CONTROL_DATA`）时，进程立即以退出码 `-1` 结束，默认数据目录 `%LOCALAPPDATA%\AsusFanControl` 也没有被创建；`New-Item` 在同一环境写入该路径返回“访问被拒绝”。设置 `ASUS_FAN_CONTROL_DATA` 为工作区内路径后，GUI 正常启动且窗口可见。**根因：旧版把 `%LOCALAPPDATA%\AsusFanControl` 作为唯一默认数据目录，当前受限启动上下文无法创建它，程序在初始化阶段就退出了。**
2. 旧版批处理使用 LF 换行与相对路径，不够稳健；现改为 CRLF、基于 `%~dp0` 的绝对路径，并在打包 EXE 缺失时回退到 `pythonw` / `python` 源码启动，找不到时暂停并显示错误。
3. 默认数据目录改为优先使用**项目共享的 `data` 目录**（GUI EXE、CLI EXE 与源码统一使用同一份状态，路径解析分别针对 `dist\AsusFanControl`、`dist\AsusFanCtl` 与源码根目录做适配），然后依次回退 `%LOCALAPPDATA%\AsusFanControl`、`%TEMP%\AsusFanControl`；环境变量/`--data-dir` 显式指定时仍严格使用指定路径。
4. `fan_gui.py` 增加启动失败日志：初始化失败时写入 EXE/源码同目录的 `startup_error.log`（不可写则写入 `%TEMP%\AsusFanControl_startup_error.log`），并显示包含 `_internal` 与权限提示的错误对话框。
5. 重新用 PyInstaller 构建 GUI/CLI 后实测（2026-12-16 22:20:06）：在不设置任何 `ASUS_FAN_CONTROL_DATA` 环境变量的情况下，通过批处理（等价于双击）启动，GUI 进程正常运行、窗口可见且位于前台，状态目录落在项目共享 `data` 目录。单元测试新增 3 个数据目录回退测试（当时共 50 个；后续追加曲线拖动与自定义预设功能后总数为 63 个）。

### 5.6 追加功能：曲线拖动编辑与自定义预设（用户后续需求）

在原有预设/曲线数值编辑基础上追加以下功能，使用 FakeAtk 离线测试和界面检查验证；实际写风扇仍走已经实机验证的服务层 `apply_curves`：

- **曲线圆点拖动**：Canvas 上每个曲线点都有 14 像素命中半径；水平拖动改温度、垂直改转速，下方 Spinbox 实时同步。拖动逻辑强制温度严格递增、转速不下降、最右侧最高温点固定 100% 且温度不超过 90°C，80°C/85°C 时自动满足 50%/80% 的安全下限；编辑期间实时校验并控制“应用”按钮可用性。
  - GUI 测试 `test_chart_drag_updates_values_and_respects_bounds` 覆盖：把 CPU 点 0 拖向 (48°C, 30%) 时转速被夹到后一点的 28%；把最高温点拖向 (90°C→85°C, 100%→30% 方向) 时温度变 85°C、转速仍锁定 100%；点击空白不启动拖动。
- **自定义预设**：新增 `asusfan/custom_presets.py`，保存到数据目录的 `custom_presets.json`。支持新建、加载并应用、编辑后保存并应用、删除；最多 20 个，名称 1–20 个字符、规范空白、区分大小写不敏感地唯一、不能占用 4 个内置名称与 key。损坏/无效条目会被跳过并提示；写入为临时文件替换。
  - 左侧预设区改为可滚动列表：内置预设 + “我的预设（n/20）”；“＋ 新建”按钮和右侧“存为新预设并应用…”按钮均可创建预设；自定义卡片高亮表示已选中，右上角 × 删除（二次确认，不影响当前风扇曲线）。
  - 选中自定义预设后，右侧主按钮变为“应用当前曲线（不保存）”，副按钮变为“保存并应用修改到‘名称’”；编辑器与已保存预设不一致时，校验标签显示“有未保存修改”。未选中时副按钮为“存为新预设并应用…”。
- 测试：`test_custom_presets.py` 7 个存储测试（增删改查/持久化、命名规则、非法曲线、上限、损坏文件恢复、坏条目跳过、保存失败回滚）；GUI 测试覆盖 `test_custom_preset_save_edit_apply_delete`、`test_custom_preset_name_and_invalid_curve_errors`、`test_primary_apply_with_selected_custom_does_not_overwrite_preset`。
- **重启后载入**：启动时读取 `active.json`，把当前生效的 CPU/GPU 曲线载入编辑器；若来源是仍然存在的自定义预设，同时高亮/选中它。GUI 测试 `test_startup_prefills_editor_from_active_record` 覆盖（应用“最大”后用同一数据目录新建窗口，编辑器与选中状态恢复）。界面截图更新为 [screenshot.png](../assets/screenshot.png)（v1.1.0，高亮拖动/自定义预设布局；已裁剪掉窗口外区域）。
- 汇总：离线测试由 50 个增加到 **63 个**（43 核心/CLI + 7 预设存储 + 13 GUI），全部通过。自定义预设的管理只在 GUI 中提供；CLI 仍使用内置预设与 `--cpu/--gpu` 参数。

## 6. 独立审查后的修改

在首轮真机验证后，一个独立审查智能体对核心服务和 GUI 做了只读审查，提出若干高/中优先级问题。逐项处理如下：

| 审查问题 | 风险 | 修复与测试 |
|---|---|---|
| 恢复时把基线槽 0/1/2 依次写到同一端点，且不校验模式/命令是否被接受；模式改变后可能覆盖错误槽位 | 高 | 恢复改为：先要求当前模式与基线模式一致，否则拒绝；只写该模式对应的活动槽位（模式 3→槽位 2）；要求两条命令都被接受、槽位与模式回读一致。任何一条不满足都保留数据并报错。测试覆盖模式改变拒绝、全模式槽位映射、命令被拒但回读巧合一致、模式改变后切回再恢复。 |
| baseline 缺失但 active 存在时，再次 apply 会把当前自定义曲线当成“原厂基线”快照 | 高 | apply 在创建新基线前检查 active 记录（文件或内存）；存在则拒绝并提示先恢复固件默认。热保护改为不依赖基线的独立直写路径，不创建基线。测试覆盖。 |
| 硬件写入成功但状态保存失败会失去热保护与关闭确认；损坏的 active.json 被当作“无活动” | 高 | 写入硬件前先持久化 `pending` 状态；维护内存活动记录；最终保存失败时保留 pending 并继续以内存状态进行热保护/关闭确认；active.json 损坏时返回 `corrupt` 哨兵，而不是 None；热保护直接写 100% 曲线，即使状态保存失败也尽量冷却，即使基线缺失也工作。测试覆盖 pending 保存失败不碰硬件、最终保存失败仍保护/关闭确认、损坏 active 触发 guard。 |
| restore 绕过机型白名单；基线 machine 字段畸形时抛出未捕获异常 | 高 | restore 现在先 `_ensure_writable()`（verified 或 `--allow-untested`），并核对基线机型与当前机型一致；`_baseline_is_valid` 严格校验 machine/mode/slot 结构；畸形基线被当作 RestoreError/FanServiceError 处理，不写入。测试覆盖。 |
| GUI 关闭只检查 active，不检查仅剩 baseline 的状态 | 中 | 关闭流程现在只要 active 或 baseline 存在就询问是否先恢复；GUI 冒烟测试覆盖“活动曲线”“仅剩基线”“取消”。 |
| 缺少跨进程互斥，两个实例可能同时写曲线/覆盖状态 | 中 | 所有写操作（apply / restore / guard）增加 `operation.lock` 字节范围锁，8 秒超时；只读监控不加锁。真机 E2E 已验证正常持锁路径。 |
| CLI 未捕获 OSError/ValueError/ApiError；归档写入失败未包装 | 中 | CLI 末尾统一兜底为退出码 3（可用 `ASUS_FAN_CONTROL_DEBUG=1` 查看堆栈）；归档写入失败只记录警告、不否定已通过校验的恢复；状态清理失败给出明确错误并保留重试路径；测试覆盖 CLI 退出码映射。 |
| 个别资源/打包/边界问题（NVML 初始化失败未 shutdown、机型后缀匹配过宽、环境变量相对路径、spec 绝对路径、cp936 下 ⚠ 字符） | 低 | NVML 初始化失败路径补充 `nvmlShutdown`；机型匹配要求完整词边界（`TX Gaming FX608LMG` 通过，`XXXFX608LMG` 拒绝）；数据目录用 `resolve()` 绝对化；重新打包脚本改为在项目内生成（构建目录已清理）；CLI 去掉 `⚠` 字符。 |

修复后：

- 单元/冒烟测试由 26 个增加到 **63 个**（含 3 个数据目录回退、7 个自定义预设存储、曲线拖动与自定义预设 GUI 测试），全部通过（见 [unit_tests.txt](evidence/unit_tests.txt)）；
- 重新在真机执行了 CLI 性能预设 E2E（第 5.1 节）、源码 GUI 自动测试（第 5.2 节）、打包 GUI EXE 自动测试（第 5.3 节）；
- 两次 GUI 测试的恢复归档均显示 `all_commands_accepted=true, slot=2`，且 `commands` 中只有 CPU/GPU 两条曲线写入，确认不再写性能模式；
- 重新构建并测试了 `dist/` 中的两个 EXE。

## 7. 现象调查：GPU 风扇空闲 0 RPM 与负载重启

GUI 测试期间观察到“应用均衡并恢复后 GPU 风扇显示 0 RPM（CPU 风扇仍约 2200 RPM，GPU 温度约 42°C）”，为确认不是工具导致的停转，做了两步排查（此时无活动自定义曲线，固件自动模式）：

1. **短暂 GPU 负载**：通过本机 Ollama 的 `qwen3.5:4b` 生成 160 tokens（约 2.5 秒）。GPU 温度 43→50→44°C，GPU 风扇仍为 0 RPM（负载太短，温度未持续上升）。日志：[gpu_short_load_no_spinup.log](evidence/gpu_short_load_no_spinup.log)。
2. **持续 GPU 负载**：生成 900 tokens（约 13.3 秒）。GPU 温度 52–55°C；GPU 风扇从 0 逐步上升：+6s 为 1300 RPM、+11s 为 1700 RPM、+19s 为 2200 RPM、+22s 为 2400 RPM，之后温度回落到 49–50°C 仍维持约 2400 RPM。日志：[gpu_idle_stop_then_spinup_under_load.log](evidence/gpu_idle_stop_then_spinup_under_load.log)。

结论：**GPU 空闲停转是固件的省电/噪音策略；负载升温后 GPU 风扇会正常重新起动。** 因此界面在 GPU 风扇 0 RPM 时提示“空闲停转（负载时恢复）”，命令行显示“0 RPM（空闲停转）”。此现象不应被误判为 ATKACPI 读取错误或恢复失败。

## 8. 验证中确认的固件行为与程序对策

| 现象 | 影响 | 处理 |
|---|---|---|
| 自定义曲线写入后立即回读仍显示旧曲线 | 不能用回读判断应用是否成功 | 以 `DEVS` 返回码 1 + 实际转速响应为准；恢复以基线回读一致为准；界面明确说明 |
| 性能模式端点写入返回 1 但读回仍为 3 | 切换模式不可靠，且模式联动功耗 | 应用/恢复/热保护完全不写模式；基线记录原始值用于一致性检查，不用于切换 |
| 恢复后 EC 降速缓慢（30–60 秒） | 恢复后立刻读数仍偏高，容易被误认为失败 | 自动测试等待并记录回落；界面/命令行提示等待 30–60 秒 |
| ACPI GPU 温度端点返回 0 | GPU 热保护失效、界面误显示休眠 | 增加 NVML 只读兜底；ACPI 有正值时优先 ACPI |
| GPU 空闲停转 | 0 RPM 容易被误认为故障 | 通过 160/900 token 负载验证；UI 与 CLI 增加“空闲停转”提示 |
| 机型白名单匹配失败（SMBIOS 为 `TX Gaming FX608LMG`） | 首次探测错误显示“未验证/只读” | 改为按词边界匹配已验证型号后缀（`FX608LMG`），并加单元/真机验证 |
| GPU 风扇写入失败时旧活动状态可能不一致 | 状态文件与硬件状态不符 | 回滚成功后清理活动状态；单元测试覆盖 GPU 失败回滚 |
| 模式改变后再恢复可能写错槽位 | 覆盖错误模式的曲线且校验失败 | 要求模式与基线一致，只写对应活动槽位；模式变化时拒绝（单元测试覆盖） |
| 基线丢失后误把自定义曲线当基线 | 原厂曲线永久丢失 | 存在 active 记录时拒绝创建新基线；热保护不创建基线（单元测试覆盖） |
| onefile 打包在受限环境无法解包 VCRUNTIME140.dll | 启动失败 | 改用 onedir，并验证打包后的 CLI/GUI |

## 9. 最终状态检查

所有真机测试结束后运行打包 CLI：

```powershell
dist\AsusFanCtl\AsusFanCtl.exe status
```

关键输出（完整输出见 [packaged_cli_status.log](evidence/packaged_cli_status.log)）：

```text
机型：ASUS TX Gaming FX608LMG  |  BIOS FX608LMG.302 (05/08/2026)
数据目录：<项目目录>\data
写入权限：允许
CPU 59°C  GPU 43°C (NVML)  CPU 风扇 3100 RPM  GPU 风扇 2900 RPM  固件模式 3
当前状态：固件自动（本工具未应用自定义曲线）
```

没有 `baseline.json`/`active.json` 留在默认数据目录（项目共享 `data/`）；测试期间使用的独立数据目录与原始日志已归档到 [evidence](evidence/) 后清理，项目本身不保留运行状态。没有遗留的风扇控制进程；硬件当前由固件自动控制。

> 发布前隐私清理：历史日志和文档中的本机项目绝对路径已替换为 `<项目目录>` 或相对路径；两张界面截图已重新裁剪，只保留程序界面内容（去掉标题栏和窗口外桌面区域）；未发现用户名、邮箱、设备序列号、UUID、令牌或截图隐私信息。

## 10. 本次验证未覆盖的内容

以下事项没有做完整验证，使用或二次开发时应特别注意：

- **改变性能模式后的恢复路径仅在单元测试中验证**：本机模式端点写入不生效，无法在真机上把模式切走再切回，因此“模式不一致拒绝”和“模式 0/1/2 槽位映射”由 FakeAtk 测试覆盖，未在实机触发；
- 睡眠/唤醒、合盖长休眠、电池/交流切换后的曲线持久性与自动重应用（本工具目前不提供后台服务，GUI 关闭后不会自动重应用）；
- 数小时连续满载/游戏的长时间稳定性与温度日志；热保护的 95°C/87°C 阈值没有在真实过温场景中触发过（仅单元测试与 NVML 阈值测试覆盖）；
- 其他 FX608 子型号、其他 BIOS 版本、ASCI 3.1.41+ 行为差异；其他天选/ROG 机型完全未验证；
- 与 Armoury Crate 手动模式同时编辑时的竞争条件；Armoury Crate 服务更新/重装后的行为；
- 管理员/UAC 提权场景、非 DSH 沙箱环境、不同 Windows 区域设置/显示 DPI 下的 GUI；
- 跨进程锁的并发压力测试（仅单实例真机路径 + 锁代码路径验证，未做高并发疲劳测试）；
- EXE 代码签名、安装器、自动更新与开机自启；Windows Defender 对未签名 EXE 的拦截情况；
- 直接实时 PWM（PawnIO/Asio/WinIO）路线——有意不实现。

## 11. 复现方式

```powershell
# 在项目根目录执行
python -m unittest discover -s tests -v
python fanctl.py probe
python fanctl.py apply --preset performance --duration 15 --guard
```

GUI 自动测试钩子与数据目录覆盖方式见 [README](../README.md#开发测试与打包) 与 [RESEARCH](RESEARCH.md)。硬件写测试会短暂提高风扇转速，请在供电稳定、通风正常的条件下运行；带 `--duration` 时程序会自动恢复，结束时也可用 `restore` 手动恢复。
