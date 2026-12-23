# 立创 EDA 专业版 PCB 工作流

**JLCEDA PCB Workflow** · Codex Skill · Python 3.10+ · [v7.0.0](https://github.com/Xulijun180/jlceda-pcb-workflow/tags) · [MIT](LICENSE)

用自然语言驱动立创 EDA 专业版桌面 CLI，从原理图引脚核对、PCB 试布到生产文件检查。可以只读审查已有工程，也可以在副本上比较布线方案。

[快速安装](#快速安装) · [离线演示](#离线演示) · [四层板案例](#四层板案例) · [工程指南](SKILL.md) · [English](#english)

> **第一次体验？** 没有立创 EDA 或 PCB 工程也可以跑下面的阻抗扫描。用同一组线宽和间距，看看两种四层板叠层为什么会得出不同结果。

## 功能展示

```mermaid
flowchart LR
    A[读取工程] --> B[核对引脚和网表]
    B --> C[副本试布与铺铜]
    C --> D[回读铜线与 DRC]
    D --> E{专项检查}
    E -->|通过| F[导出并核对生产文件]
    E -->|未通过| G[查看问题与定位信息]
    G --> C
```

| 工程任务 | 可以检查什么 | 从哪里开始 |
| --- | --- | --- |
| 原理图审查 | 符号与封装、设计表与实际引脚、去耦及固件引脚映射 | [原理图](references/schematic.md) · [电路规则](references/circuit.md) |
| 布局与布线 | 约束布局、普通网络外层 A* 寻路、过孔与拐角代价、分支回读 | [布局优化](references/optimize.md) · [试布参数](assets/orion-route.json) |
| 信号完整性 | 扫描差分线宽与间距，定位参考面缺口和过孔数量差异 | [叠层与差分审查](references/engineering.md) |
| 电源设计 | LDO 压差、损耗与结温，去耦距离、铜箔压降和 RS485 偏置裕量 | [电源分析](references/power.md) · [规则样例](assets/orion-review.json) |
| 仿真验证 | SPICE 子电路、数字逻辑、STM32 固件、电磁与热仿真 | [环境配置](references/simulation.md) · [模型与验收](references/simulation51.md) |
| 生产检查 | 核对 BOM、贴片坐标与 Gerber，检查丝印压焊盘 | [生产文件](references/production.md) · [检查与导出](references/verify.md) |

## 快速安装

在 Codex 中发送下面的请求，或直接使用 PowerShell。已有同名 Skill 时，请先备份本地改动。

> 请从 https://github.com/Xulijun180/jlceda-pcb-workflow 安装仓库根目录的 Skill，安装后运行版本检查。

```powershell
$root = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { "$HOME/.codex" }
$skill = Join-Path $root "skills/jlceda-pcb-workflow"
git clone https://github.com/Xulijun180/jlceda-pcb-workflow.git $skill
Set-Location $skill
python scripts/jlc.py --version
```

默认安装主分支，当前 CLI 版本为 `7.0.0`。以下命令均从 Skill 根目录执行。重新启动 Codex 后，可用 `$jlceda-pcb-workflow` 指定技能。

**使用真实工程时**，请安装立创 EDA 专业版桌面客户端，运行 `lceda-pro --help` 和 `lceda-pro mode query` 检查环境。开发时使用 4.1.128。若 CLI 不在 PATH 中，将环境变量 `JLCEDA_CLI` 设为可执行文件的完整路径。仿真求解器及第三方器件模型需单独安装。

## 离线演示

**同一对 USB 走线，换叠层后还能接近 90 Ω 吗？** 仓库提供两份只含叠层参数的 Orion 工程快照。用[同一份扫描规则](assets/orion-sweep.json)分别计算 3 种线宽和 3 种间距，无需打开 EDA。

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install numpy scipy
$out = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
foreach ($board in 'reva','trial') {
    $report = Join-Path $out.FullName "$board.json"
    & $py scripts/engineering.py "assets/orion-stack-$board.json" assets/orion-sweep.json --report $report
    if ($LASTEXITCODE -ne 0) { throw "扫描未通过，请检查 $report" }
    $result = Get-Content $report -Raw | ConvertFrom-Json
    $result.best | Select-Object @{n='board';e={$board}},widthMil,gapMil,ohm,meshDeltaPct
}
```

| 输入叠层 | 顶层至参考面介质厚度 | 固定 7 / 8 mil 时 | 本次扫描最佳线宽 / 间距 | 估算差分阻抗 |
| --- | ---: | ---: | ---: | ---: |
| [Rev A](assets/orion-stack-reva.json) | 0.0994 mm | 90.31 Ω | 7 / 8 mil | **90.31 Ω** |
| [试布副本](assets/orion-stack-trial.json) | 0.1600 mm | 105.38 Ω | 9 / 8 mil | **94.21 Ω** |

参考面距离增大后，原来接近目标的组合偏离了 90 Ω。先核对板厂叠层，再选线宽与间距。这里的最佳值只在九组候选中比较。二维模型假设参考面连续，未包含焊盘、过孔、阻焊和邻铜影响，整条链路仍需验证。

## 四层板案例

Orion 是一块带 Type-C、CAN、RS485 和 3.3 V 稳压电源的 STM32F103 控制板。以下记录来自工程副本的软件回归。仓库仅提供示例参数与精简叠层数据，未附完整板卡工程。可把下面的提示词用于自己的项目。

### 1. 接手工程，先只读检查

> 使用 $jlceda-pcb-workflow 读取 D:/work/demo/demo.eprj3。列出板、原理图页和 PCB 的对应关系，检查 DRC 与飞线。列出缺少的独立设计资料，先不要保存或同步。

也可以先用 CLI 列出工程对象。把路径换为自己的本地工程。

```powershell
$project = 'D:/work/demo/demo.eprj3'
python scripts/jlc.py list --project $project
```

记录目标 `pageId` 与 `pcbId`，它们不能互换。要逐引脚核对，还需提供独立的设计表，参见[检查命令](references/verify.md)。

### 2. 保留内层，在副本上试布普通信号

> 保留内层 GND 和 3V3 平面，跳过已布线网络、USB 差分对和电源网络。先核对矩形安全区与机械禁布区，再在未铺铜的本地工程副本试布指定网络。铺铜后重新读取走线和过孔，报告几何差异、飞线及 DRC。

| Orion 试布副本 | 回读结果 |
| --- | --- |
| 选定的普通网络 | 27 个完成试布，新增 179 段走线、27 个过孔 |
| 写入后几何对比 | 缺失 0 段，意外新增 0 段 |
| 独立检查 | 核对 193 个引脚，飞线 0，原理图及 PCB DRC 各 0 |

`outer.py --trial` 仅支持本地 `.eprj3` 文件夹工程。先备份，按[试布指南](references/engineering.md)配置机械孔、禁布区和网络列表。普通网络寻路不提供差分耦合布线或盲埋孔求解。

### 3. DRC 通过后，继续查 USB 和供电

> 对 Rev A 启用 stackRules、signalPairs 和 powerBudget。分别报告参考平面缺口、D+ 与 D− 过孔数、稳压器最坏结温和 RS485 空闲偏置裕量。列出假设，任何专项失败时停止生产导出。

下表来自 **Rev A 的独立审查**，与上面的试布副本使用不同叠层。

| 检查项 | 发现 | 下一步 |
| --- | --- | --- |
| USB 回流 | D+ 有 2 个过孔，D− 为 0，6 段参考面覆盖不完整 | 定位换层点，评估同层走线及回流路径 |
| LDO 温升 | 示例工况下估算结温 110.6 °C，超过设定的 105 °C | 用实际负载、环境温度与板级热阻复算 |
| RS485 偏置 | 示例最坏工况下剩余裕量 17.8 mV，低于设定的 50 mV | 核查两端终端电阻、接收器负载及偏置阻值 |

**本次严格导出被阻止，生成生产文件 0 个。** 这些专项检查需要在 `check` 和 `export` 中显式传入 `--profile`。请将[示例规则](assets/orion-review.json)合并到项目配置，替换工程 ID、器件参数和验收阈值。以上估算没有经过实体板测量。

## 参与贡献

欢迎在 [Issues](https://github.com/Xulijun180/jlceda-pcb-workflow/issues) 提交最小复现、CLI 版本、预期结果与脱敏日志。请移除账号、团队库名称和私有工程标识。提交代码前运行 `python -m unittest discover -s tests`，涉及桌面写入的改动请附副本回读结果。

## English

A community Codex skill for JLCEDA Pro. Inspect schematics, trial-route ordinary nets on a copy, check signal and power constraints, and review fabrication outputs. The [offline demo](#离线演示) compares two four-layer stackups with Python, NumPy and SciPy. The desktop CLI is required for live projects.

## 许可与致谢

工作流程改编自 [hminhphi/kicad-pcb-workflow](https://github.com/hminhphi/kicad-pcb-workflow)，保留原作者版权声明。项目按 [MIT 许可](LICENSE) 发布，独立维护，与嘉立创官方无隶属关系。第三方工具和模型遵循各自许可。
