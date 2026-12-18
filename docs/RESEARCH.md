# 调研报告：华硕天选 / ROG 笔记本风扇控制与 FX608LMG 方案

调研日期：2026-12-16（Asia/Shanghai）。本报告汇总三路并行调研（华硕官方资料、天选/ROG 社区与论坛、GitHub 开源实现）以及本机驱动、服务、注册表和接口侦察。**报告的结论只对已实机验证的 `TX Gaming FX608LMG`（BIOS `FX608LMG.302`）作出写入承诺**；其他机型的资料仅作参考。

## 1. 结论摘要

1. 华硕**没有公开**面向 TUF/ROG 笔记本的风扇控制 SDK、WMI 文档或 IOCTL 文档；官方可用入口是 Armoury Crate 的“手动模式 → Fan Curve”（8 个温度-转速点，部分 2026 新机型增加 Fan Hysteresis）。官方同时提示调节曲线有损害硬件的风险，并强调手动 100% 不等于物理最高转速。
2. 目前社区最成熟、风险最低的第三方路线，是调用华硕签名驱动 `AsusWmiAcpi.sys` 创建的 `\\.\ATKACPI` 设备：用 `DSTS` 读取温度/转速/曲线，用 `DEVS` 写入 16 字节风扇曲线，由 EC/BIOS 实时闭环执行。Armoury Crate 手动模式与 G-Helper 走的是同一条底层通道。
3. 本机实测表明，这条通道在 FX608LMG 上可读可写：不装内核驱动、不写 EC 寄存器，双风扇可从 2700/3000 RPM 提升到 5600/4800 RPM，并可回写基线完成恢复。因此本项目选择“**官方 ACPI 风扇曲线控制**”而不是直接 PWM 测试模式或 EC 直写。
4. 本机有三点重要实测现象：① 自定义曲线写入被固件接受后，**曲线立即回读可能仍是旧值**，但风扇已按新曲线变化；② 性能模式端点写入返回成功但读回仍为 `3`，因此本工具不依赖切换性能模式；③ ACPI 的 GPU 温度端点返回 0，需用 NVIDIA NVML 兜底读数。它们都已在程序设计中处理。

## 2. 本机平台与驱动侦察

### 2.1 身份信息（只读）

| 项目 | 值 |
|---|---|
| 厂商 / SMBIOS 产品名 | ASUS / `TX Gaming FX608LMG`（对应天选系列 FX608 平台；公开零售信息中常见 `FX608LM` 等后缀） |
| 主板 / BIOS | `FX608LMG` / `FX608LMG.302`（BIOS 日期 2026-05-08） |
| CPU | Intel Core Ultra 7 255HX（20 逻辑处理器） |
| GPU | NVIDIA GeForce RTX 5060 Laptop GPU（Task Manager / NVML 读取） |
| 系统 | Windows 11 25H2，Build 26200.9711（注册表 ProductName 仍为 Windows 10 Home China） |
| 其他 | 6 个 ACPI Fan 设备节点；ATK ACPI 设备 `ACPI\PNP0C14\ATK`；`ASUS2018`（System Control Interface v3）；`ASUS9001`（Armoury Crate Control Interface） |

### 2.2 驱动与服务

| 组件 | 本机发现 | 作用 |
|---|---|---|
| ASUS System Control Interface v3 | `asussci2.inf`（DriverStore 中有 3.1.73.0 / 3.1.72.0 两份，设备使用 `asussci2.inf_amd64_01a5341a45b84f7d` 3.1.73.0） | 安装 AsusAppService、ASUSOptimization 等；提供 EC Dll 与 WMI ACPI 驱动 |
| ATKWMIACPI / `AsusWmiAcpi.sys` | 服务 `ATKWMIACPIIO`（Boot 启动），文件版本 2.1.76.0 | 创建 `\\.\ATKACPI`；IOCTL `0x0022240C` 负责函数/WMI 调用 |
| Armoury Crate Service | 6.7.6.0；`ArmouryCrateService`、`ArmouryCrateControlInterface` 等服务在运行 | 官方控制中心；提供手动模式曲线与功耗设置；**本工具不修改它** |
| AsusECDLL | `AsusEC_X64.dll` 2.0.0.4；`EC_Update.txt` 记录 platform `0x22` | 华硕 EC 访问库（未在本项目中调用） |
| FanControlLibrary / FanControlPlugin | `FanControlLibrary.dll` 6.6.0.0、`ArmouryCrate.FanControlPlugin.dll` 6.5.2.0 | Armoury Crate 的风扇控制组件；仅做只读字符串/文件检查 |
| AsIO3 | `C:\Windows\System32\drivers\AsIO3.sys` 1.04.05，`Asusgio3` 服务 | AURA/GPU Tweak 等使用的底层 I/O 驱动（未在本项目中调用） |
| 其他 ASUS 服务 | AsusAppService、ASUSOptimization、AsusMsControl、ASUSSoftwareManager、ASUSSystemAnalysis、ASUSSystemDiagnosis、LightingService、ROG Live Service 等 | 未改动 |

本机 `C:\ProgramData\ASUS\Armoury Crate Service\Data\ThrottleGear_FX608LMG.xml`、`AC_Config.FanAcoustic.FX608LMG.cfg` 均为加密/专有格式，未解密、未修改；`ArmouryCrate.Service` 日志显示其内部使用 `FanController_Class`、`SetFanTuningValue(FanHysteresis)` 等；Armoury Crate 注册表 `ThrottlePlugin\ROG ATKStatus` 记录 `ThrottleModeOnAC=3`、`OPData.Mode=3`，与 ACPI 读到的当前模式 `3` 一致。

### 2.3 ATKACPI 协议（本机复核）

打开 `\\.\ATKACPI`，`DeviceIoControl` 控制码 `0x0022240C`；输入缓冲为 `uint32 method_id + uint32 args_len + args`，输出 16 字节（曲线读取使用 64 字节输出）。`DSTS = 0x53545344`（读），`DEVS = 0x53564544`（写）。`DSTS` 标量读取结果以 `raw - 0x10000` 解码；`DEVS` 返回码为 1 表示固件接受。

| 名称 | 端点 | 本机观察 |
|---|---|---|
| CPU / GPU 风扇转速 | `0x00110013` / `0x00110014` | 原始值 `0x0001001E` → 30 → 3000 RPM（×100 RPM） |
| 中置风扇 | `0x00110031` | 调用失败，本机无中置风扇 |
| 性能模式 | `0x00120075` | 当前返回 3；写入 0/1/2/4 均返回码 1，但回读仍为 3 |
| CPU / GPU 温度 | `0x00120094` / `0x00120097` | CPU 正常；GPU 端点在独显运行时返回 0，NVML 同时读到 61°C |
| CPU / GPU 曲线 | `0x00110024` / `0x00110025` | 第二参数 0/1/2 可读三组曲线；第二参数 ≥2 时读回同一组（当前活动/性能槽） |
| CPU / GPU 曲线槽位 | 当前活动槽（第二参数 2） | CPU：40→24% / 58→32% / 64→40% / 68→46% / 72→55% / 75→67% / 78→77% / 95→100%；GPU：40→30% / 58→38% / 64→44% / 68→55% / 72→59% / 75→73% / 78→81% / 95→100% |
| 其他曲线槽（第二参数 0/1） | 槽 0 / 槽 1 | 槽 0 类似均衡：CPU 60°C 起 20%，97°C 100%；槽 1 低转速平台：CPU 60–97°C 为 15%→40%→100% |
| 风扇回差 | `0x00110034` | 原始值 `0x00010303` → up=3、down=3 |
| 风扇范围/floor | `0x00110022/23`、`0x00110026/27` | `DevsCPUFan/GPUFan` 返回 100；CPU/GPU floor 读回 0（未修改） |

社区资料（Linux `asus-wmi` 补丁与 G-Helper 实测）表明，部分天选机型的 EC 会对自定义曲线施加**温度区间吸附**、**回差**、**最低转速 floor** 等固件策略；同一份曲线在不同机型/BIOS 上的实际转速可能不同。FX608LMG 的 floor 与分段规则未能从加密配置中可靠解码，因此本项目只承诺“写入曲线并观察实际响应”，不承诺线性插值转速。

### 2.4 风险与权限观察

- 本项目所有写入都是对 `0x00110024/0x00110025` 的 16 字节曲线写入（热保护同样只写这两条曲线端点）；恢复时只回写基线中与当前模式对应的活动槽位（要求活动模式与基线模式一致），不写性能模式。
- 在 DSH 的低完整性、非管理员进程中即可打开设备并完成曲线读写（见验证文档）；这不代表所有机器上的权限模型都相同。G-Helper 的发布版为 `asInvoker`，其部分功能（如 Ryzen 电压）才需要管理员，Direct PWM 实验版则依赖 PawnIO 内核驱动。
- 未调用 Armoury Crate 的 `FanControlLibrary`、未加载 `AsusWinIO64.dll`、未触碰 `AsIO3.sys`、未写 EC 0x62/0x66 端口，也未安装任何内核驱动。

## 3. 华硕官方技术资料

### 3.1 官方支持哪些调扇方式

- **Armoury Crate 手动模式**：华硕 Armoury Crate 介绍文档列出了 Windows / 静音 / 性能 / 增强 / 手动等操作模式。手动模式可编辑 **Fan Curve**，每组曲线提供 8 个点，后一点的风扇速率必须高于前一点；官方文档称天选手动模式自 2022 年及以后机型支持。2026 版 Armoury Crate 文档还加入了 Fan Hysteresis 说明。来源：[Armoury Crate 介绍 V6（中国）](https://www.asus.com.cn/support/faq/1043747/)、[Armoury Crate 介绍 V5（ROG HK）](https://rog.asus.com/hk/support/faq/1047107/)。
- **MyASUS**：主要提供“系统诊断 → 风扇”测试（短时物理全速）以及部分轻薄机型的 Fan Profile；ROG/TUF 的风扇调节官方指引指向 Armoury Crate。来源：[MyASUS Device Settings](https://www.asus.com/support/faq/1045651/)。
- **BIOS / 主板工具不适用于笔记本**：Fan Xpert 4、BIOS Q-Fan、Fan Profile 等属于主板/台式机功能。笔记本 BIOS 公开菜单没有用户可调的 Fan Curve；默认曲线存在于固件/EC 中。来源：[Fan Xpert 4](https://www.asus.com/support/faq/1050426/)、[BIOS Q-Fan](https://rog.asus.com/support/faq/1044236/)。

### 3.2 官方确认的限制

- **没有公开 API/SDK**。官方文档提及 ASUS System Control Interface v3（SCMI）、ATKACPI 驱动与 Armoury Crate 服务，但没有发布面向 TUF/ROG 笔记本的风扇控制 API、WMI 类或 IOCTL 文档。公开的 Smart Fan SDK 面向工业平台；Aura SDK 只负责灯效。来源：[SCMI 说明](https://www.asus.com/support/faq/1045676/)、[SCMI 驱动属性](https://www.asus.com.cn/support/faq/1047338/)、[Armoury Crate 安装 SOP](https://rog.asus.com/support/faq/1037674/)。
- **手动 100% 不是物理极限**：官方 FAQ 说明，手动模式风扇 100% 会为整机散热与体验保留余量，只有 MyASUS 风扇诊断等测试模式才会短时推到物理最大值。来源：[散热及风扇问题疑难排解](https://www.asus.com.cn/support/faq/1015064/)、[ROG 静音风扇文章](https://rog.asus.com/articles/guides/how-to-quiet-a-noisy-laptop-fan-2/)。
- **性能模式与功耗耦合**：静音/性能/增强/Turbo 不仅改变风扇曲线，也改变 CPU/GPU 功率限制；官方 V6 还提供“电源模式同步”。因此单独写风扇曲线并不等于切换内置性能模式。
- **风险提示**：官方 Armoury Crate 手动模式在应用 Fan Curve 前给出硬件损害风险提示；中国大陆笔记本保修政策把“用户自行安装软件及设定不当造成的使用问题与故障”等列为非免费保修情形。来源：[保修政策](https://www.asus.com.cn/support/article/634/)。
- **异常恢复**：官方提供 EC Reset 流程；出现风扇异常时可参考 [EC Reset](https://www.asus.com/support/faq/1050239/)。此外，断电重启或在 Armoury Crate 中切换模式通常会让 EC 重载默认曲线。

## 4. 天选 / ROG 社区与论坛

### 4.1 社区验证过的安全路线

- **G-Helper 常规版**（[seerge/g-helper](https://github.com/seerge/g-helper)）：不安装驱动、不实时写风扇 PWM，而是在当前性能模式上把用户曲线写进固件，由 BIOS/EC 实时控制。官方 FAQ 原文大意：“It doesn't control fans in real time… set a custom fan profile to the current performance mode via the same endpoint Armoury uses in Manual mode.” 参见 [G-Helper Wiki FAQ](https://github.com/seerge/g-helper/wiki/FAQ)、[r/asustuf G-Helper 指南](https://asustuf.gitbook.io/home/getting-started/installing-ghelper)。
- **FX608 已进入 G-Helper 支持范围**：G-Helper 的 `AppConfig.IsFanRequired()` 包含 `FX608`，用于在应用功耗限制时自动同时应用风扇曲线；issue [#5020](https://github.com/seerge/g-helper/issues/5020) 记录了 TUF F16 2025 FX608LM / TX6 Pro 的“必须应用风扇曲线后功耗限制才生效”，维护者随后加入自动处理。G-Helper 也在 `ColorProfileHelper.cs` 中列出了 `FX608LMG` 的屏幕色彩配置。这说明 2025–2026 款 FX608 平台与 G-Helper 的曲线路线兼容。
- **显式手动模式**：G-Helper 支持 `manual_mode` 配置；对 G733 等机型在应用功耗/曲线时切到 Manual（模式 4），其他机型一般保持 BIOS 模式并写曲线。FX608 在本机上可直接写当前模式曲线，无需切模式；本机也没有把“写曲线”作为进入手动功耗模式的唯一条件。

### 4.2 天选常见现象、失败案例与边界

- **EC 固件会解释/覆盖曲线**：Linux 内核补丁与 G-Helper 讨论显示，TUF 机型常见以下行为：把每个温度点吸附到 `30+10×(Z−1)` 开始的 10°C 区间；点间不插值；降温回差约 5°C；实际输出 `max(curve, floor)`。FA507NV 的实测 floor 为 CPU `{0,0,0,0,25,48,58,74}%`、GPU `{0,0,0,0,26,57,68,91}%`。来源：[Linux asus-wmi 补丁](https://lkml.iu.edu/hypermail/linux/kernel/2611.0/00212.html)、[asus-wmi.c](https://github.com/torvalds/linux/blob/master/drivers/platform/x86/asus-wmi.c)、[G-Helper issue #4540](https://github.com/seerge/g-helper/issues/4540)。FX608LMG 不保证采用相同数字，但本项目按同样原则在说明中提示实际转速可能与设定不同。
- **旧机型不支持曲线**：社区指南指出 TUF 2021 及更早机型通常没有自定义风扇曲线（G-Helper 会提示“BIOS rejected fan curve”）；这些机型若要用第三方软件控扇，只能使用直接测试模式或内核级方案，风险明显更高。
- **故障案例**：有用户在 FA607PI 上报告自定义曲线让风扇锁在最高转速，重启无效、完全断电后才恢复（[#4883](https://github.com/seerge/g-helper/issues/4883)）；G14 用户报告风扇 0 RPM（[#3928](https://github.com/seerge/g-helper/discussions/3928)）；合盖长休眠后实验版控速失效（[#3519](https://github.com/seerge/g-helper/issues/3519)）。这些案例说明任何调扇工具都应提供回滚与官方恢复途径，而不应绕过固件保护。
- **ASCI 版本冲突**：G-Helper 实验版与 AsusFanControl 的 Direct PWM 路线在 ASUS System Control Interface 3.1.41+ 上受限（[#3151](https://github.com/seerge/g-helper/issues/3151)、[AsusFanControl #40](https://github.com/Karmel0x/AsusFanControl/issues/40)），社区通过回退驱动解决，但这会丢失安全更新，不应作为通用建议。
- **直接 PWM / 测试模式**：G-Helper Experimental 使用 PawnIO 内核驱动每秒写 PWM；AsusFanControl/Enhanced 通过 MyASUS 风扇诊断同源的 `AsusWinIO64.dll`、`HealthyTable_SetFanTestMode` 等直接写占空比。它们能绕过 BIOS 的曲线解释，但需要自建闭环、可能残留测试模式，并且依赖额外内核驱动/专有 DLL。参见 [G-Helper 实验版讨论 #2272](https://github.com/seerge/g-helper/discussions/2272)、[AsusFanControl](https://github.com/Karmel0x/AsusFanControl)、[Enhanced](https://github.com/Darren80/AsusFanControlEnhanced)。
- **NBFC / EC 直写**：Windows NBFC 多年未更新，依赖 WinRing0 与逐机型 EC 配置；ArchWiki 仅记录旧 TUF FX504GD 的 0x5E 档位，并警告写错 EC 会导致副作用。现代天选没有通用 EC 配置。来源：[NBFC](https://github.com/hirschmann/nbfc)、[ArchWiki Fan speed control](https://wiki.archlinux.org/title/Fan_speed_control)。

### 4.3 中文社区情况

中文社区（贴吧、B站、知乎、NGA 等）关于天选 5 Pro/6 Pro 的调扇讨论大量引用 G-Helper 或 Armoury Crate 手动模式；常见“天选 6 Pro + G-Helper”组合，以及通过限制功耗/降压从源头降低风扇转速的做法。未发现独立于 G-Helper 的、经过大规模验证的 FX608 专用开源实现。

## 5. GitHub 开源实现与技术细节

| 项目 | 语言 / 许可 | 核心做法 | 对本机的意义 |
|---|---|---|---|
| [G-Helper](https://github.com/seerge/g-helper) | C# / GPL-3.0 | `\\.\ATKACPI` + `AsusWmiAcpi.sys`；`AsusACPI.cs` 实现读转速/温度、写曲线；主版不实时调 PWM | **协议与安全路线的主要参照**；FX608 在支持列表内 |
| [G-Helper Experimental](https://github.com/seerge/g-helper-experimental-release) | 二进制发布 | PawnIO 写 EC、每秒 PWM | 高风险备选，未采用；本项目不安装内核驱动 |
| [AsusFanControl](https://github.com/Karmel0x/AsusFanControl) / [Enhanced](https://github.com/Darren80/AsusFanControlEnhanced) | C# / MIT（ASUS DLL 专有） | MyASUS 诊断测试模式直设 PWM（`HealthyTable_*`）；3.1.41+ 需 LocalSystem | 仅适用于无曲线旧机型；本机不需要也不采用 |
| [asusctl / asusd](https://github.com/OpenGamingCollective/asusctl) | Rust / MPL-2.0 | Linux hwmon `asus_custom_fan_curve`、D-Bus | Linux 参考；其 ABI 解释了本机曲线语义与 floor 概念 |
| [Linux asus-wmi / asus-nb-wmi](https://github.com/torvalds/linux/blob/master/drivers/platform/x86/asus-wmi.c) | C / GPL-2.0 | WMI/ACPI 驱动；5.17+ CPU/GPU 曲线，6.6+ 中置风扇 | 协议权威参考；Windows 不可直接用 |
| [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) / [FanControl](https://github.com/Rem0o/FanControl.Releases) | C# / MPL-2.0 / 闭源 | ASUS EC 主要是桌面主板传感器；FanControl 对笔记本支持有限 | 不适用于现代 TUF/ROG 笔记本 |
| [NBFC](https://github.com/hirschmann/nbfc) | C# / GPL-3.0 | WinRing0 访问 EC 0x62/0x66，逐机型配置 | 旧机参考；高风险 |

### 5.1 G-Helper 的 `AsusACPI.cs` 关键事实（已核对源码）

- `FILE_NAME = @"\\.\ATKACPI"`，`CONTROL_CODE = 0x0022240C`；`DSTS = 0x53545344`，`DEVS = 0x53564544`。
- 写方法输入：`methodId (u32) + argLen (u32) + args`；`DEVS` 返回码为 1 即成功。
- 曲线 16 字节 = 8 个温度点（摄氏）+ 8 个转速百分比；CPU/GPU 曲线端点 `0x00110024`/`0x00110025`。
- `GetFan` 读取后取低 16 位，并把 `0x00110013/14` 的 `raw - 0x10000` 解释为 ×100 RPM；中置风扇为 `0x00110031`。
- `SetFanCurve` 先对转速做 0–100 截断；读取时第二参数 0/1/2 对应三种曲线槽；在部分机型上 G-Helper 对 TUF 提供 10°C 吸附选项。
- G-Helper 模式常量：Balanced=0、Turbo=1、Silent=2、FullSpeed=3、Manual=4（来源：[AsusACPI.cs](https://github.com/seerge/g-helper/blob/main/app/AsusACPI.cs)）。本机读回当前模式 3，但曲线控制本身无需切模式。

### 5.2 Linux `asus-wmi` 的曲线语义（参考）

- sysfs：`pwmN_auto_point[1-8]_temp` / `_pwm`，`pwmN_enable`（1 启用曲线、2 交还固件、3 重置）；写任一点会禁用曲线，需要重新使能；占空比以 0–255 存储。
- ABI 文档指出：EC 把每个温度点限制到相应 10°C 区间；部分 TUF 点间不插值、下行有回差，实际输出为 `max(curve, floor)`。控制写入对应 `ASUS_WMI_METHODID_DEVS` 的 `FAN_CURVE_DEV_*`，部分机型会置 `FANM=4`（Manual）。
- 参考：[LKML ABI 文档](https://lkml.iu.edu/hypermail/linux/kernel/2611.0/00213.html)、[Linux asus-wmi.h](https://github.com/torvalds/linux/blob/master/include/linux/platform_data/x86/asus-wmi.h)、[asusctl 使用文档](https://github.com/OpenGamingCollective/asusctl/blob/main/docs/usage/asusctl.md)。

### 5.3 许可说明

G-Helper、NBFC 为 GPL-3.0；LHM、asusctl 为 MPL-2.0；AsusFanControl 代码为 MIT，但随附 ASUS DLL 为专有软件。本项目**没有复制**这些项目的代码、没有打包它们的二进制；协议常量与端点属于接口事实，代码为独立实现（MIT）。若后续维护者希望直接复用 GPL 代码，需要按 GPL-3.0 重新评估分发方式。

## 6. 方案对比与取舍

| 方案 | 控制粒度 | 依赖 | 风险 | 本项目结论 |
|---|---|---|---|---|
| Armoury Crate 手动模式 | 8 点曲线，固件执行 | 官方 Armoury Crate | 官方支持；但只能手动点 GUI、无批处理/自动热保护 | 用户的第一选择；本项目与其兼容，不修改其配置 |
| **ATKACPI 写风扇曲线（本项目）** | 8 点曲线，固件执行 | 仅 ASUS 签名驱动（本机已装） | 中低；可回滚、可校验；不装驱动；行为受 EC/BIOS 解释 | **采用** |
| 切换性能模式（0–4） | 只能选择内置曲线/功耗策略 | 同一驱动 | 本机模式写入返回成功但读回不变；且会联动功耗 | 不依赖；仅记录基线原始值 |
| G-Helper Experimental / PawnIO | 实时 PWM 百分比 | 内核驱动、管理员 | 高；可能残留状态、反作弊冲突、需自建热保护 | 不采用 |
| AsusFanControl 测试模式（WinIO64） | 直设 PWM | ASUS 私有 DLL/服务、权限 | 高；3.1.41+ 权限收紧；可能残留测试模式 | 不采用 |
| EC 直写 / NBFC | 寄存器档位/PWM | WinRing0、逐机型配置 | 很高；错误值可能导致风扇停转/失控 | 不采用 |

### 6.1 本机实测暴露的关键技术点（写入方案设计依据）

1. **固件接受后曲线回读不变**：写入测试曲线后立刻 `DSTS` 读取，仍是旧曲线；但风扇已从 2700/3000 RPM 升到 5400/5200 RPM，CPU 温度从 77°C 降到 58°C。恢复后回读与基线一致。因此程序把“返回码 + 风扇响应”作为应用依据，把“基线回读一致”作为恢复依据。
2. **恢复是渐进的**：控制台端到端测试中，恢复后 40 秒内 CPU 风扇仍从 3700 RPM 缓慢回落到 3400 RPM、GPU 风扇 3100→3000 RPM；更早的高负载测试中，风扇从 5200/4500 回落到 3100/2200 用了 40 秒以上。程序提示用户“EC 降速需 30–60 秒”。
3. **模式写入无效**：对 `0x00120075` 写 0/1/2/4 均返回码 1，但轮询 3 秒读回始终是 3；Armoury Crate 日志也未记录模式变化。因此本项目不尝试切换模式，避免误以为已改变功耗策略。
4. **GPU 温度端点不可靠**：独显运行在 95% 负载、61°C 时，`0x00120097` 返回 0。加入 NVML 兜底后，GUI/CLI 显示真实 GPU 温度，热保护也使用它。
5. **GPU 空闲停转**：恢复后 GPU 空闲约 42°C 时，GPU 风扇读数为 0；以 Ollama 4B 生成 900 token 持续约 13 秒，GPU 温度升到 55°C 后 GPU 风扇从 0 升到 2400 RPM，随后保持。该现象是固件空闲策略，不是风扇失灵。
6. **模式不确定性下的恢复策略**：由于 DEVS 曲线写入没有 mode/槽位参数，恢复只能作用于当前活动模式；如果应用曲线后模式被外部改变，盲目回写会覆盖错误槽位。因此最终程序在任何写入前要求当前模式与基线模式一致（否则拒绝并提示先切回），恢复只写该模式对应的槽位，并要求两条写入命令都被接受、槽位回读与模式回读均一致。

这些观察与 G-Helper 维护者的社区说明一致：第三方能做的是写入配置，**实时如何执行由固件决定**。

## 7. 适用边界与风险清单

- 仅 `FX608LMG`（SMBIOS 以 `FX608LMG` 结尾）被标记为实机验证；其他机型一律默认只读。跨机型经验（如 TUF 10°C 吸附、floor）只能作为风险提示，不能直接套用。
- 本机验证的 BIOS 是 `FX608LMG.302`，ASCI 为 3.1.73.0；BIOS/驱动更新后需重新探测和验证曲线响应。
- 高温下仍应依赖硬件/固件的过温保护；本工具的 95/87°C 保护是额外一层，不替代散热器维护、导热硅脂、通风环境或 Armoury Crate/MyASUS 官方诊断。
- 修改风扇曲线可能影响保修认定；使用前请确认你接受官方风险提示。
- 若窗口关闭时保留曲线，程序会提示；之后可用 GUI 或 `restore` 恢复。若曲线导致异常而无法恢复，重启或 EC Reset。
- 本工具不提供 Real-time PWM，也不支持设置固定目标 RPM；这是有意的安全取舍。

## 8. 参考来源（主列表）

**官方**

- [Armoury Crate 介绍 V6（ASUS 中国）](https://www.asus.com.cn/support/faq/1043747/)
- [Armoury Crate 介绍 V5（ROG HK，含手动模式 8 点 Fan Curve 说明）](https://rog.asus.com/hk/support/faq/1047107/)
- [散热及风扇问题疑难排解](https://www.asus.com.cn/support/faq/1015064/)
- [ASUS System Control Interface 安装及功能说明](https://www.asus.com/support/faq/1045676/)
- [ASUS System Control Interface 驱动属性与签名](https://www.asus.com.cn/support/faq/1047338/)
- [Armoury Crate 安装 SOP](https://rog.asus.com/support/faq/1037674/)
- [MyASUS Device Settings](https://www.asus.com/support/faq/1045651/)
- [EC Reset](https://www.asus.com/support/faq/1050239/)
- [Fan Xpert 4](https://www.asus.com/support/faq/1050426/)
- [BIOS Q-Fan](https://rog.asus.com/support/faq/1044236/)
- [ROG 静音风扇文章](https://rog.asus.com/articles/guides/how-to-quiet-a-noisy-laptop-fan-2/)
- [ASUS 笔记本保修政策](https://www.asus.com.cn/support/article/634/)

**开源、社区与内核**

- [G-Helper 仓库](https://github.com/seerge/g-helper) / [AsusACPI.cs](https://github.com/seerge/g-helper/blob/main/app/AsusACPI.cs) / [AppConfig.cs](https://github.com/seerge/g-helper/blob/main/app/AppConfig.cs)
- [G-Helper Wiki FAQ](https://github.com/seerge/g-helper/wiki/FAQ)
- [G-Helper issue #5020：FX608 需要在应用功耗时一并应用风扇曲线](https://github.com/seerge/g-helper/issues/5020)
- [G-Helper 讨论 #4385：理解风扇曲线](https://github.com/seerge/g-helper/discussions/4385)
- [G-Helper 实验版手动风扇控制讨论 #2272](https://github.com/seerge/g-helper/discussions/2272)
- [G-Helper issue #3151（ASCI 3.1.41+）](https://github.com/seerge/g-helper/issues/3151) / [#4883](https://github.com/seerge/g-helper/issues/4883) / [#3519](https://github.com/seerge/g-helper/issues/3519) / [#3928](https://github.com/seerge/g-helper/discussions/3928)
- [r/asustuf G-Helper 指南](https://asustuf.gitbook.io/home/getting-started/installing-ghelper)
- [Linux asus-wmi.c](https://github.com/torvalds/linux/blob/master/drivers/platform/x86/asus-wmi.c) / [asus-wmi.h](https://github.com/torvalds/linux/blob/master/include/linux/platform_data/x86/asus-wmi.h)
- [LKML：asus-wmi fan floor 补丁（FA507NV 实测）](https://lkml.iu.edu/hypermail/linux/kernel/2611.0/00212.html) / [ABI 文档](https://lkml.iu.edu/hypermail/linux/kernel/2611.0/00213.html)
- [asusctl 使用文档](https://github.com/OpenGamingCollective/asusctl/blob/main/docs/usage/asusctl.md)
- [AsusFanControl](https://github.com/Karmel0x/AsusFanControl) / [Enhanced](https://github.com/Darren80/AsusFanControlEnhanced)
- [NBFC](https://github.com/hirschmann/nbfc) / [ArchWiki Fan speed control](https://wiki.archlinux.org/title/Fan_speed_control)
- [FanControl.Releases](https://github.com/Rem0o/FanControl.Releases) / [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor)

> 注：外部资料中涉及具体机型（FA507NV、FA607PI、G14 等）的结论是为方案取舍提供背景，不是对 FX608LMG 的承诺。本机事实以 `docs/VERIFICATION.md` 与其中的原始日志为准。
