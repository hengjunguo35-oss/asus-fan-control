# 天选风扇控制 · AsusFanControl

面向 **华硕天选 TX Gaming FX608LMG**（SMBIOS：`TX Gaming FX608LMG`，BIOS `FX608LMG.302`，Intel Core Ultra 7 255HX + NVIDIA GeForce RTX 5060 Laptop GPU）的本地风扇曲线控制程序。它不直接写 EC 寄存器，而是调用华硕签名驱动暴露的 **ATKACPI 用户态接口**，把 8+8 字节风扇曲线交给 EC/BIOS 执行——这与 Armoury Crate 手动模式、G-Helper 使用的是同一条官方通道。

> 非华硕官方工具，与 ASUS 无关联。请先阅读[安全说明](#安全说明与限制)。程序只在本机 FX608LMG 上完成实机验证；其他机型默认只读（写入/恢复需显式 `--allow-untested`）。

![天选风扇控制界面 v1.1.0（可拖动曲线、我的预设；图中为“最大”生效状态）](assets/screenshot.png)

## 本机实测结论

| 项目 | 结果 |
|---|---|
| 硬件与固件 | ASUS TX Gaming FX608LMG，BIOS `FX608LMG.302`（2026-05-08），Ultra 7 255HX，RTX 5060 Laptop |
| 驱动接口 | `\\.\ATKACPI`（`AsusWmiAcpi.sys` 2.1.76.0 / ASUS System Control Interface v3 3.1.73.0），IOCTL `0x0022240C` |
| 风扇能力 | 双风扇；**无中置风扇**；CPU/GPU 转速可读（单位 ×100 RPM），6 个曲线槽位可读 |
| 写入验证 | “性能”预设：CPU 风扇 **2700→5600 RPM**，GPU 风扇 **3000→4800 RPM**，CPU 83→66°C，GPU 67→55°C；恢复命令被固件接受且回读校验通过 |
| 权限 | 在 DSH 的受限非管理员进程中即可完成读写；某些驱动策略下可能需要管理员，失败时请以管理员运行 |
| 热保护 | CPU ≥ 95°C 或 GPU ≥ 87°C 时，监控/GUI 会自动切换到 100% 曲线 |
| GPU 温度 | 本机 ACPI 的 GPU 温度端点返回 0，程序自动改用 NVIDIA NVML（`nvml.dll`）只读温度，真实反映独显温度 |
| 程序形态 | 图形界面 + 命令行；内置安全校验、自动基线、回滚、回读校验和操作日志；已打包为独立 EXE（Python 3.14 + PyInstaller onedir） |

完整过程、原始日志和截图证据见 [docs/VERIFICATION.md](docs/VERIFICATION.md)；官方文档、论坛与开源社区调研见 [docs/RESEARCH.md](docs/RESEARCH.md)。

## 快速开始

### 图形界面（推荐）

1. 双击项目根目录下的 **`启动风扇控制.bat`**，或直接运行 `dist\AsusFanControl\AsusFanControl.exe`。
2. 左侧点击“安静 / 均衡 / 性能 / 最大”即可立即应用对应曲线；右侧可编辑 8 个温度-转速点，或**直接用鼠标拖动曲线上的圆点**，然后点击“应用当前曲线”。
3. 点击“恢复固件自动曲线”回到首次应用前保存的固件曲线。退出程序**不会**自动撤销已应用的曲线；关闭窗口时会询问是否先恢复。
4. 如果曲线正在生效，先恢复再退出或使用“恢复固件自动曲线”最稳妥。底部状态栏会显示提交结果和错误。

EXE 不需要安装 Python 或额外组件。若 EXE 被杀毒软件误报，可直接用 Python 运行：`python fan_gui.py`。

### 拖动编辑与自定义预设

- **拖动圆点**：曲线图上的 8 个圆点都可以用鼠标拖动，横轴是温度、纵轴是转速；下方数值框会同步更新。拖动时自动保持温度严格递增、转速不下降，最右侧最高温点固定 100%（只能左右拖动）；温度达到 80°C / 85°C 时会自动满足 50% / 80% 的安全下限。
- **保存新预设**：调好曲线后点击“我的预设”旁的 **＋ 新建**，或右侧的 **存为新预设并应用…**，输入名称（1–20 个字符，不能与内置/已有预设重名，最多 20 个），即可保存当前 CPU+GPU 曲线并立即应用。
- **加载 / 编辑已有自定义预设**：点击左侧“我的预设”里的卡片即可加载并应用（卡片高亮）。随后拖动或修改数值，顶部会出现“有未保存修改”；点击右侧 **保存并应用修改到“名称”** 即保存回该预设并应用到风扇。
- **只应用不保存**：右侧 **应用当前曲线（不保存）** 只把当前编辑器内容写到风扇，不修改任何自定义预设。
- **删除**：点击自定义预设卡片右上角的 **×** 并确认；删除预设不会改变当前正在生效的风扇曲线。
- **重启后**：程序会从数据目录读取当前生效曲线并载入编辑器；如果生效曲线来自某个仍然存在的自定义预设，会同时高亮选中该预设。
- 自定义预设保存在数据目录的 `custom_presets.json`，重启后仍然存在；它与固件基线/`active.json` 相互独立。自定义预设管理目前只在图形界面中提供，CLI 的 `--preset` 仍只支持 4 个内置预设。

**如果双击没有反应**：

1. 确认是在完整的项目文件夹里启动：`dist\AsusFanControl\` 必须同时包含 `AsusFanControl.exe` 与 `_internal` 文件夹，不能只复制单个 EXE。
2. 重新双击 **`启动风扇控制.bat`**（它已使用绝对路径与 Windows 换行）。若仍然失败，查看 `dist\AsusFanControl\startup_error.log` 或 `%TEMP%\AsusFanControl_startup_error.log`，其中会记录启动失败原因。
3. 若提示权限/数据目录问题：新版程序会优先使用项目共享的 `data` 目录；不可写时自动回退到 `%LOCALAPPDATA%\AsusFanControl`，再回退到 `%TEMP%\AsusFanControl`。

### 命令行

可以直接使用打包的 `dist\AsusFanCtl\AsusFanCtl.exe`、根目录的 `fanctl.cmd`，或从源码运行 `python fanctl.py`：

```powershell
# 在项目根目录（包含 fanctl.py 的文件夹）执行

.\dist\AsusFanCtl\AsusFanCtl.exe status          # 温度、转速、当前状态
.\dist\AsusFanCtl\AsusFanCtl.exe probe           # 只读能力探测
.\dist\AsusFanCtl\AsusFanCtl.exe presets         # 查看内置曲线
.\dist\AsusFanCtl\AsusFanCtl.exe apply --preset quiet
.\dist\AsusFanCtl\AsusFanCtl.exe apply --preset performance --duration 30 --guard
.\dist\AsusFanCtl\AsusFanCtl.exe monitor --guard
.\dist\AsusFanCtl\AsusFanCtl.exe restore         # 恢复应用前的固件曲线
```

自定义曲线（必须同时给出 CPU 与 GPU，各 8 个“温度:转速”点）：

```powershell
.\dist\AsusFanCtl\AsusFanCtl.exe apply `
  --cpu "45:24,50:28,55:32,60:36,65:44,70:54,78:74,90:100" `
  --gpu "45:26,50:30,55:34,60:40,65:48,70:58,78:76,90:100"
```

- 不带 `--duration` 的 `apply` 会保留曲线（与 G-Helper/Armoury Crate 调参一致）。
- 带 `--duration N` 时会在观察 N 秒后自动恢复；加 `--guard` 则观察期内触发 95°C/87°C 阈值时切到 100% 曲线。
- 状态与日志默认在项目的共享 `data\` 目录（GUI、CLI 与源码启动共用）；那里不可写时自动回退到 `%LOCALAPPDATA%\AsusFanControl`，再回退到 `%TEMP%\AsusFanControl`。可用 `--data-dir` 或环境变量 `ASUS_FAN_CONTROL_DATA` 指定别处。

### 遇到问题立即恢复

1. 双击 **`恢复固件默认.bat`**，或运行 `.\dist\AsusFanCtl\AsusFanCtl.exe restore`。
2. 如果恢复失败：**不要删除数据目录**，保留 `baseline.json` 与日志；重启电脑，或在 Armoury Crate 中切换一次风扇/操作模式以让固件重载默认曲线。
3. 仍异常时按华硕官方 [EC Reset 文档](https://www.asus.com/support/faq/1050239/) 执行 EC Reset（不同机型按键/时长不同）。
4. 如果提示“性能模式与基线不一致”，说明应用曲线后固件模式被外部改变了（Armoury Crate、Fn+F5、拔电切换等）。请先切回应用曲线时的模式，再执行恢复；工具不会在不同模式之间盲目写曲线。

## 内置预设与安全规则

| Key | 名称 | 行为 |
|---|---|---|
| `quiet` | 安静 | 最低 20%，82°C 时 60/62%，90°C 达到 100% |
| `balanced` | 均衡 | 45→90°C，转速 24/26% 起步，90°C 达到 100% |
| `performance` | 性能 | 40°C 起步，80°C 即达到 100%，适合游戏/渲染 |
| `max` | 最大 | 全程 100% 占空比，散热最强、噪音最大 |

所有自定义曲线必须通过以下校验才会写入：

- 恰好 8 个温度点和 8 个转速点；
- 温度在 30–100°C 之间且**严格递增**；转速在 20–100% 之间且**随温度不下降**；
- 最高温度点必须 **100%**，且不得高于 90°C；
- 80°C 及以上至少 50%，85°C 及以上至少 80%；
- 写入/恢复前必须通过机型白名单（本机 `TX Gaming FX608LMG` 匹配 `FX608LMG`）；未验证机型默认只读，`apply` 与 `restore` 都需显式 `--allow-untested`（风险自负）。

## 工作原理（简述）

1. **能力探测**：打开 `\\.\ATKACPI`，用 `DSTS` 读取温度、转速、模式和曲线槽位；读不到 CPU/GPU 曲线即拒绝写入。
2. **自动基线**：第一次应用前，读取并保存当前固件模式、回差原始值和 CPU/GPU 全部可读曲线槽位到 `baseline.json`（全部槽位用于审计与恢复；真正回写的只有当前模式对应的活动槽位）。
3. **应用**：先确认当前固件模式与基线模式一致，并写入一条 `pending` 活动记录；随后把校验后的 16 字节曲线（8 温度 + 8 占空比）通过 `DEVS` 分别写入 `0x00110024` / `0x00110025`，两笔返回码都为 1 才算成功并把记录标为 applied。**不改功耗、不切性能模式、不写 EC 寄存器**。
4. **恢复与校验**：只把基线中与当前模式对应的活动槽位（模式 3 → 槽位 2；模式 0/1/2 → 槽位 0/2/1）分别回写给 CPU/GPU；要求**两条写入命令都被固件接受**、槽位回读与模式回读均一致，才删除 `baseline.json` / `active.json` 并归档到 `history/`。不写模式、不改功耗。GPU 写入失败会自动回滚。
5. **热保护**：GUI 与 `monitor --guard` 每秒读取温度；有活动自定义曲线且 CPU ≥ 95°C 或 GPU ≥ 87°C 时，直接写入 100% 曲线并提示。热保护路径**不读取也不创建基线**，即使状态文件/基线缺失也会优先把风扇拉到全速。
6. **GPU 温度兜底**：ACPI GPU 温度返回 0 时用 NVML 读取独显真实温度；ACPI 有正值时优先用 ACPI。

协议端点、槽位与官方/社区依据详见 [docs/RESEARCH.md](docs/RESEARCH.md)。

## 安全说明与限制

- **这是“风扇曲线控制”，不是“任意设定固定 RPM”**。本机公开固件接口没有“设定目标转速”的参数；EC 按曲线闭环执行。能实时写 PWM 的 G-Helper 实验版/AsusFanControl 依赖额外内核驱动或厂商私有 DLL，风险与兼容成本高得多，本项目刻意不采用。
- **曲线被固件接受后，回读可能暂时仍显示旧曲线**，但风扇转速会变化（本机已实测，ARMOURY CRATE/G-Helper 同样不依赖回读）；恢复时则以基线回读一致为准。
- **EC 降速很慢**：恢复后可能需要 30–60 秒甚至更久才回落到低转速；请以稍后的监控值为准。
- **性能模式端点写入在本机返回成功但读回仍为 3**，故程序完全不依赖切换性能模式；也不修改功耗/Windows 电源计划。
- **模式变化会阻止 apply/restore**：如果应用曲线后通过 Armoury Crate、Fn+F5 或拔电切换改变了固件模式，工具会在任何曲线写入前停止并要求先切回应用时的模式，避免把基线曲线写到错误的模式槽位。
- **跨进程互斥**：写操作（apply/restore/热保护）通过 `operation.lock` 串行化；第二个 GUI 或 CLI 写操作会在 8 秒内等待或报错，不会与当前操作同时覆盖基线与曲线。
- **基线丢失保护**：如果 `active.json` 还在而 `baseline.json` 丢失，再次 apply 会被拒绝，避免把已生效的自定义曲线误存为“原厂基线”；热保护仍会照常写 100%。此时请通过 Armoury Crate 切换模式/重启恢复固件默认，再清空数据目录重新开始。
- **状态文件健壮性**：写入硬件前先落盘 `pending` 活动记录；最终状态保存失败时保留 pending 记录（仍可触发热保护与关闭确认）；损坏的 `active.json` 不会被当成“无活动”，GUI/CLI 会提示状态损坏。
- **GPU 风扇空闲时可能停转**：本机空闲约 42°C 时 GPU 风扇显示 0 RPM，持续 GPU 负载下升到约 52–55°C 后自动回到 2400 RPM（见验证文档）。这属于固件策略，不是接口故障。
- **手动 100% 不等于物理最高转速**：华硕官方 FAQ 明确指出手动模式 100% 会为整机散热与体验留余量；`max` 预设是“手动 100%”，不是风扇诊断模式的物理极限。
- **可能与 Armoury Crate 冲突**：应用自定义曲线期间，不要在 Armoury Crate 里同时修改风扇/手动模式，否则它的设置可能成为下次保存的“基线”。出现异常时在 Armoury Crate 切换模式恢复默认。
- **系统更新/驱动差异**：本机验证环境为 BIOS `FX608LMG.302`、ASCI 3.1.73.0；其他 BIOS/驱动或其他型号未验证，默认只读。不要通过降级安全驱动来迁就本工具。
- **官方风险与保修**：华硕官方对调节 Fan Curve 给出了可能损害硬件的风险提示；因用户自行安装软件或设置不当造成的问题可能影响免费保修认定（见[华硕保修政策](https://www.asus.com.cn/support/article/634/)）。是否使用请自行评估。
- 本程序不是 ASUS 官方软件，也无 ASUS 支持；所有修改由你自行承担风险。

## 数据目录与文件

默认使用项目共享目录 `data\`（本机实测 `%LOCALAPPDATA%` 在当前沙箱/受限启动环境中不可写，因此改为项目目录优先，确保批处理、EXE、CLI 与源码使用同一份状态）。若项目目录不可写，程序依次回退到 `%LOCALAPPDATA%\AsusFanControl`、`%TEMP%\AsusFanControl`。可用环境变量 `ASUS_FAN_CONTROL_DATA` 或参数 `--data-dir` 覆盖（显式指定时严格使用该路径）：

- `baseline.json`：首次应用前保存的固件模式、回差与所有可读曲线槽位；
- `active.json`：当前由本工具提交的曲线、来源、提交时间与状态（`pending` / `applied`）；
- `custom_presets.json`：用户自定义预设（名称、CPU/GPU 曲线、创建/更新时间）；
- `operation.lock`：跨进程写操作锁文件（保留，不要手动占用）；
- `events.log`：应用、恢复、热保护等事件日志；
- `history/restore_*.json`：每次恢复回读校验的归档（含恢复前后状态）。

正常恢复成功后 `baseline.json` 与 `active.json` 会被移除，`history/` 保留供审计。**不要在自定义曲线仍生效时删除数据目录**；若已误删，请按上面的恢复步骤切换 Armoury Crate 模式或重启。

## 项目结构

```text
asus-fan-control/
├─ asusfan/                 # 核心库（纯标准库）
│  ├─ atk.py                # ATKACPI ctypes 封装
│  ├─ app.py                # 基线/应用/恢复/回滚/热保护/状态
│  ├─ curves.py             # 曲线模型、校验、解析
│  ├─ custom_presets.py     # 自定义预设持久化（校验/去重/增删改）
│  ├─ presets.py            # 安全预设
│  ├─ nvidia.py             # NVML 温度兜底（只读）
│  └─ sysinfo.py            # 机型识别与白名单
├─ fan_gui.py               # tkinter 图形界面
├─ fanctl.py                # 命令行
├─ tests/test_core.py       # 43 个核心/CLI 离线测试
├─ tests/test_custom_presets.py # 7 个自定义预设存储测试
├─ tests/test_gui_smoke.py  # 13 个 GUI 冒烟测试（含拖动/自定义预设/启动载入）
├─ assets/                  # 图标与界面截图
├─ dist/                    # 可直接运行的 EXE（onedir）
│  ├─ AsusFanControl/AsusFanControl.exe
│  └─ AsusFanCtl/AsusFanCtl.exe
├─ docs/RESEARCH.md         # 官方文档、论坛、GitHub 与本机接口调研
├─ docs/VERIFICATION.md     # 实机验证记录与异常分析
├─ docs/evidence/           # 原始日志与恢复归档
├─ probe/                   # 只读/受控探测脚本（开发与证据用）
├─ 启动风扇控制.bat / 恢复固件默认.bat / fanctl.cmd
└─ requirements*.txt, LICENSE
```

## 开发、测试与打包

仅运行 EXE 无需 Python。源码运行需要 Windows 10/11 x64 与 Python 3.10+（开发验证用 3.14.10，tkinter 9.0；无第三方运行时依赖）。

```powershell
python -m unittest discover -s tests -v   # 63 个离线测试（43 核心/CLI + 7 自定义预设 + 13 GUI），不需要硬件
python fan_gui.py                          # 从源码启动 GUI
python fanctl.py probe                      # 真实硬件只读探测
```

重新打包（onedir，已验证可在受限环境运行；onefile 在本机 DSH 沙箱中解包 VCRUNTIME140.dll 失败，因此不采用）：

```powershell
python -m PyInstaller --noconfirm --clean --onedir --windowed --name AsusFanControl `
  --icon "assets\app.ico" --add-data "assets\app.ico;assets" fan_gui.py
python -m PyInstaller --noconfirm --clean --onedir --console --name AsusFanCtl fanctl.py
```

自动测试钩子（仅当环境变量显式设置时生效，普通用户无需关心）：

- `ASUS_FAN_CONTROL_GUI_AUTO_PRESET=quiet|balanced|performance|max`：启动 1.5 秒后自动触发对应预设按钮的回调；
- `ASUS_FAN_CONTROL_GUI_AUTO_RESTORE=20`：启动 N 秒后自动触发“恢复固件自动曲线”；
- `ASUS_FAN_CONTROL_DATA=<dir>`：覆盖数据目录。

## 调研来源（节选）

本方案是三个并行研究智能体 + 本机驱动/接口侦察的共同结果，详细引用见 [docs/RESEARCH.md](docs/RESEARCH.md)：

- 华硕官方：[Armoury Crate V6 介绍](https://www.asus.com.cn/support/faq/1043747/)、[散热及风扇问题疑难排解](https://www.asus.com.cn/support/faq/1015064/)、[SCMI 说明](https://www.asus.com/support/faq/1045676/)、[EC Reset](https://www.asus.com/support/faq/1050239/)；
- 社区与开源：[G-Helper 的 AsusACPI.cs](https://github.com/seerge/g-helper/blob/main/app/AsusACPI.cs)、[G-Helper FAQ](https://github.com/seerge/g-helper/wiki/FAQ)、[G-Helper issue #5020（FX608 验证）](https://github.com/seerge/g-helper/issues/5020)、[r/asustuf G-Helper 指南](https://asustuf.gitbook.io/home/getting-started/installing-ghelper)、[Linux asus-wmi](https://github.com/torvalds/linux/blob/master/drivers/platform/x86/asus-wmi.c)、[AsusFanControl](https://github.com/Karmel0x/AsusFanControl)；
- 本机文件与驱动：`asussci2.inf`、`AsusWmiAcpi.sys`、`AsusEC_X64.dll`、`FanControlLibrary.dll`、Armoury Crate 服务配置与日志（只读检查，未修改）。

## License

本项目代码采用 [MIT License](LICENSE)。协议知识参考了公开的开源项目与文档，但未复制或打包任何第三方源代码。ASUS、TUF Gaming、ROG、Armoury Crate 等商标归其权利人所有。
