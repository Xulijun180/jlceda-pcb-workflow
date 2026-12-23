---
name: jlceda-pcb-workflow
description: 用嘉立创 EDA 专业版（立创 EDA、JLCEDA Pro、EasyEDA Pro）桌面 CLI 静默创建和审核原理图及 PCB。支持公司选件、去耦与电平检查、固件引脚核对、PCB 同步、约束布局优化、外层约束自动布线、分支回读、差分线宽间距扫描、回流缺口定位、稳压器与偏置裕量检查、分批布线、铺铜、多层板叠层、差分等长、二维阻抗估算、EMC 回流筛查、多层铺铜电流图、RLC 与 SPICE 子电路映射、KiPI 电热耦合、全端口 S 参数及网格复核、STM32F103 固件验证、三维电磁与热仿真、数字逻辑与 MCU 测试、公司批准清单、网格预检、布线后独立 DRC、BOM 与坐标核对、Gerber 丝印压焊盘检查和生产文件导出。用于 .eprj3 和 .eprj2 工程，纯 KiCad 编辑或商城询价不使用。
metadata:
  version: "7.0.0"
---

# 立创 EDA 专业版 PCB 工作流 7.0

按用户指定的阶段执行。检查请求只读，不顺带同步、自动布线、保存、建库或下单。所有示例从本技能目录运行，输入、报告和工程使用工作区绝对路径。只将可信的脚本交给 `invoke`。

## 7.0 布线、信号与电源

四层板、自动布线、阻抗、回流或供电评估先读 [工程审查和试布](references/engineering.md)。用独立的叠层和供电规格设计，检查连接器真实引脚、定位孔和保留区。需要保留内层时，优先手工完成关键网络与差分对，再在未铺铜工程副本使用 outer.py 试布普通网络。不得把普通 autoroute 的选网参数当作层限制。未核实几何不得自动写回。试布后检查实际铜线、过孔、重铺、独立 DRC 和完整网表。

对适用项目将 stackRules、signalPairs、powerBudget 合入同一份项目 profile，check 和 export 均传入。三项互相独立，只有实际运行且报告通过的项目才可称通过。若缺板厂参数、热数据或负载，区分示例压力测试和正式限值。报告未覆盖项和任何阻断，不用删规则换取通过。

## 设计与交付

开始绘图、布线或生产文件交付前，读 [6.0 实板检查](references/production.md)。先确定图页网格，分开写入器件和导线，用 gridStep 检查引脚与导线。自动布线后查 postRoute，失败时按 routingDiagnostics 定位，保留原规则。交付使用同一 design 和 profile 并加 --production，检查实际导出的 BOM、坐标与丝印。核对报告 production.pass，未运行该项必须明示。团队库不可见时说明来源和 AVL 缺口。对比电热模型时用 diagnostics.py 绑定同一 ODB++。固件单步结果只覆盖实际观察到的外设和时间段。

## 仿真入口

仿真任务先读 [基础环境](references/simulation.md) 和 [5.1 求解与验收](references/simulation51.md)，用 `python scripts/sim.py doctor --out <新目录>` 检查 WSL 环境。先核对输入来源、激励、材料、边界与验收阈值。只运行可信模型。验收使用 --strict 并核对原始警告。区分已计算、收敛、符合规格与实物测量。不得把示例、未收敛波形或仿真结果当作整板生产放行。

## 专项入口

对控阻、回流、铺铜电流或公司批准清单的任务，先读 [专项分析](references/advanced.md)。使用 geometry 快照和独立规格，按需在 profile 中加入 impedance、coverage、mesh、avl。缺少真实参数时不推定，报告覆盖范围与未验项。

执行综合检查、试排或多层板设计前先读 [联合审查与试排](references/v4.md)。根据任务选择下面的规则，逐项记录依据和缺失信息。样例只用于回归。

- [电路功能和器件审查](references/circuit.md) 核对固件网名、公司优选 MPN、去耦、并联上拉和逻辑电平。先从数据手册和固件取得独立约束。
- [布局优化与分批布线](references/optimize.md) 用真实焊盘位置迭代筛选候选。只允许移动明示位号。用 trial.py 在新工程副本评估，不能只比较估算跨度。
- [多层与信号完整性](references/integrity.md) 核实层数、铜厚、关键网线宽、走线层、长度、差分极性与偏差、参考面缺口和回流过孔。区分几何筛查、阻抗仿真和 EMC 实测。
- 有项目规则时对 check 和 export 使用同一份 --profile 和 --design。没有规则时列出未覆盖的项目，禁止将基础检查通过描述为完整设计验收。

## 先确定工程

- 基础功能需要 Python 3.10+ 标准库及桌面版 CLI，数值模块依赖见专项分析。先运行 `lceda-pro --help`、`lceda-pro mode query`。本技能在立创 4.1.128 测试。升级后按本机 `lceda-pro doc api --class-name PCB_Drc --method-name check` 等命令复核所用签名。找不到程序时用环境变量 `JLCEDA_CLI` 指定完整路径。不可擅自切换全局模式或激活用户窗口。
- 默认运行 `python scripts/jlc.py list --project "D:/work/demo/demo.eprj3"`。在线工程有明确授权和准确工程 UUID 时可将 `--project 文件` 换成 `--uuid 工程UUID`。只操作清单中指定的板和图页。板内 `schematicId` 对应 `pages[].schematicId`，图页的 `pageId` 与 PCB 的 `pcbId` 各不相同。多板不明确时先消除歧义。
- 新建本地工程用 `python scripts/jlc.py new --dir "D:/work/demo"`，目标目录必须尚不存在。由编辑器初始化，再重新打开确认图页和 PCB。此命令只创建本地文件夹工程。
- 先核实已有设计、层叠和约束。写入前对完整工程做可恢复快照，`.eprj3` 要保留整个同级目录，先确认没有未保存的并发编辑。对团队工程按其版本管理约定留存恢复点。给本次生成的 JSON 及核验结果留独立目录。只读任务可用副本避免旧客户端自动升级文件。
- `jlc.py` 使用独立 headless 会话，等待目标工程就绪，完成后仅销毁自己开的会话。每次写后重新执行读取命令，核对实体、引脚、坐标或文件。超时或异常可能已有部分改动，先回读再补缺。不要依赖 CLI 外层 ok、作业完成或保存返回值判定成功。

## 按阶段调用

1. **设计意图**。记录电源与最大同时负载、接口针序、固件复用、封装、板框与孔位、装配变体、关键线阻抗和板厂约束。明确未知项。先按需求写独立的 `design.json`，避免从待核验网表反推预期。参见 [网表与制造检查](references/verify.md)。
2. **器件与原理图**。按 [原理图操作](references/schematic.md) 查询指定团队库、复核料号与实际符号封装。使用当前项目指定的器件库。按功能分块，先放件再读取实际引脚，算出导线端点。用 `check --page` 对照设计。通过后再按需求导入 PCB，复核新增、删除、网络和 DNP。
3. **布局和布线**。按 [布局布线](references/board.md) 取得真实焊盘和板框。先做机械布局和碰撞初筛，再放件、处理电源/地回流及敏感线，最后布剩余网络、重铺铜。局部修正优先。保存关键阶段的 inspect 结果，比较长度、过孔和窄颈。不得为通过检查擅自放宽规则。
4. **供电和回流**。按 [直流分析](references/power.md) 用 `trace_model.py` 从已核实的双层直线网络提取铜段，或手动列出等效支路。用 `power.py` 分开核对电源、GND、过孔和热焊盘。报告假设及计算值。复杂铺铜和温升需进一步仿真或实测。
5. **验收与交付**。按 [网表与制造检查](references/verify.md) 使用同一块板的图页与 PCB 做严格检查。只有请求交付时才导出。报告目标板、实际改动、网表差异、DRC、未布线、电气风险、文件位置及未验证事项。没有检查的项目单独说明。

执行例子如下。每个动作的 JSON 见对应参考文件，`--report` 总是指定新文件。命令返回非零时先处理原因。

```powershell
$project = 'D:/work/demo/demo.eprj3'
python scripts/jlc.py list --project $project
python scripts/jlc.py run --project $project --script scripts/board.js --args D:/work/inspect.json --report D:/work/board.json
python scripts/jlc.py check --project $project --page $pageId --pcb $pcbId --design D:/work/design.json --report D:/work/check.json
```

工作流程改编自 [hminhphi/kicad-pcb-workflow](https://github.com/hminhphi/kicad-pcb-workflow/tree/7d457ccd2f8246f9cb9e9ef71db79e9de0bae45d)，许可见 [LICENSE](LICENSE)。执行使用立创原生 API，不需要 KiCad 或其 MCP。原版网格路由、整板栅格电流热图及 KiCad 工程编辑器没有打包进来。


