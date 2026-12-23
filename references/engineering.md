# 7.0 四层板工程审查

先读板厂层叠、机械尺寸、供电规格、最坏负载和端接方案。核对 Type-C 的 CC、两组数据脚和实际接线，只有供电触点的插座不能承担 USB 通信。分开记录物理层序、铜厚及每段介质，增加层数后重新打开核实。未确认介质时不要把软件默认值当作制板要求。所有命令从技能根目录运行。外层布线和数值审查依赖 NumPy、SciPy、Shapely 2、Pillow。下列 Orion 样例只适用于对应样板的 ID、引脚和坐标。

## 1. 预留平面并试布

先完成高 di/dt 回路、电源与地扇出、时钟及要求耦合的差分对。在铺铜前用 board.js inspect 得到带 pads、copper、geometry 的全量快照。根据独立设计表选择未布线网络，拷贝 [试布参数](../assets/orion-route.json) 到工程目录修改。

- rect 为左下角 x、y、宽、高，单位 mil，独立于 board.js 板框矩形的上边坐标。只支持经人工确认的单矩形安全区。用 keepouts 明示所有没有出现在焊盘模型中的定位孔、开槽、机械和禁布区域。每个圆填 [x,y,半径]，半径含机械裕量，算法另加电气间距。复杂形状用多个保守圆覆盖，覆盖不全时不要试布。
- order 只填确认的普通网络，先排引脚密、出口少的网络。检查每脚一致性，已有走线、已注册差分对、非线性铜线及已铺铜工程不做自动补线。没有注册的差分网络须自行排除。脚本没有原生差分耦合、盲埋孔或任意形状板边求解能力。
- grid 为 1–6 的整数。width、clearance、hole、diameter 和 edge 使用 mil。edge 是中心到安全区边界的限制。viaCost、bendCost 是正数路径代价，默认 240、14，直走一格为 10。栅格规划有取整误差，所有结果须在 EDA 复核。
- 可选 junctionWidth 需经设计者明确允许，必须大于 width 且增量不超过 1 mil。它在共线分段交接处交替使用另一档线宽，减少客户端合并图元后丢线的情况。此选项不用于控阻网络。若未指定，保持单一线宽。失败时保留报告，更换走线次序、减小网格或人工调整局部，不缩减安全间距。

```powershell
python -B scripts/outer.py $snapshot $design $routeRules --out $candidateDir
python -B scripts/outer.py $project $design $routeRules --trial --page $page --pours $pourRequest --out $trialDir
```

第一条只生成候选 JSON，包含可写参数，不能据此宣称布通。第二条只接受本地 .eprj3 文件夹工程，在工程目录之外的新目录复制整个项目，在副本生成候选、写入、按选项执行 board.js 的完整 pour 请求、独立读回并复核。带内层的地及电源网络依赖铺铜时提供 --pours。原件不被替换。逐项查 before.json、candidate.json、write.json、after.json 和 check.json。按网络、层、线宽对比前后全部线段中心线，容许 0.02 mil 坐标误差，另查过孔和内层走线。失败副本保留作诊断。外层路径搜索使用启发式代价，不保证最优或全局可布通。即使试布通过，仍需在选定副本运行下方专项审查。

## 2. 评估信号与电源

将 [项目规则样例](../assets/orion-review.json) 的适用字段合并到原有 profile，保留 circuit、integrity 等原有约束。不得把样例阈值套用到其他板。输入采用 JSON 数值，不能用 null 代替未知量。

- stackRules 按上下顺序比对每段介质厚度和绝对误差，单位 mm。planes 以内层 ID 为键，核实指定网络存在已填充的铜区，拦截异网铺铜或走线。实际覆盖需逐段检查。
- signalPairs 对指定外层的平行等宽线段计算投影重叠，筛选重叠长度至少 minOverlapMil 且间距不大于 maxGapMil 的截面。用相邻层真实铺铜检查 marginMil 范围内的缺口。nearOwnVia 按同网过孔半径外加 marginMil 和 15 mil 分类，不豁免缺口。跨层未覆盖段、超出 maxViaDelta 的过孔数差异、无合适截面、网格未收敛及超差均阻断。检查记录包含线段 ID 和缺口范围。分支总长不是端到端时延，同时相邻的分支可重复入选。局部理想参考面求解忽略过孔、焊盘、掩膜和邻铜，不能作为眼图或整链路合规证据。
- powerBudget.regulators 从输入、输出、地引脚反查 PCB 网络。loadsA 为并发负载分项，单位 A。按最低输入与最高输出计算压差余量，按最低输出和布线压降核算负载下限。损耗用 (最高输入 − 最低输出) × 总电流 + 最高输入 × 静态电流。热估算按环境温度和给定 θJA 线性计算。thermalAndRatedCeilingA 只考虑额定电流与稳态热限制。maxAmbientC、maxThetaJA 给出当前负载所需的边界。buckEfficiency 为对比用降压效率假设，仅给出估计损耗，不代表具体器件选型。source 填写数据依据和工况。输入压降应用实际峰值电流下的测量或仿真上界。
- 可选 bias 核实上下拉电阻接线，以两只上限阻值、最小端接电阻和最小接收输入阻抗估算空闲差分最小值。maxEachPullOhm 为给定目标余量下每侧最大实际电阻，选值还需考虑公差、驱动负载、接收器漏电及多节点重复偏置。可选 decoupling 检查同面 IC 和去耦电容的供电脚中心距离、地脚到最近地通孔的直线距离。不能替代真实回路电感、电容降额及瞬态仿真。

```powershell
python -B scripts/engineering.py $snapshot $sweepRules --report $sweepReport
python -B scripts/jlc.py check --project $project --page $page --pcb $pcb --design $design --profile $profile --report $review
python -B scripts/jlc.py export --project $project --page $page --pcb $pcb --design $design --profile $profile --production --out $newFolder --report $release
```

[线宽间距扫描](../assets/orion-sweep.json) 最多 64 组，保持读回的层叠不变。按相对误差加网格变化量排序，无合格候选时 best 为空并返回 1。采用候选前须核实板厂线宽和间距限制、焊盘过渡、实板空间及实际回流。扫描不修改工程。导出只在用户请求交付时执行。专项审查失败时查看 --report，不能用基本 DRC 代替。继续用 KiPI 同一 ODB++ 的多工况结果与 diagnostics.py 核查热敏感性。

