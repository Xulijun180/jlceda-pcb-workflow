# 立创 PCB 布局与布线

用 `scripts/board.js` 操作指定 PCB。先用工程清单确定 `pcbId`，再在工程副本上运行。写操作会保存工程。每次只执行一个动作，先看返回值，再用独立会话核对，避免失败或超时后重复添加铜和过孔。

以下命令以技能目录为当前目录。把参数保存为 UTF-8 JSON。数值示例仅说明字段，按真实板框、焊盘和制造约束替换。

```powershell
python scripts/jlc.py run --project "$project" --script scripts/board.js --args inspect.json --report snapshot.json
```

```json
{"pcbId":"目标PCB的UUID","action":"inspect","pads":true,"copper":true}
```

- 使用 PCB 数据坐标，长度统一为 mil，1 mm 等于 1000/25.4 mil。Y 向上为正，角度用度。顶层为 1，底层为 2。转换画布原点需查本机 `PCB_Document` 方法。
- `inspect` 默认读取板框线、圆弧和折线的合并包围盒、网络名、器件位号、位置、锁定状态、包围盒和铺铜名称。大型工程可用 `bbox:false` 跳过逐器件包围盒查询。加 `pads:true` 可看焊盘坐标和网络，`copper:true` 额外列出启用铜层的直线及过孔。这里的直线可能包含无网络图形，不含铜弧、铺铜内部几何或异形铜皮，不可当作完整电气模型。
- 所有写操作都要求 JSON 中明确给出 `"write":true`。改动前按位号核对器件和封装，保留固定孔、连接器、天线、散热与外壳禁布区。需要预先备份整个工程目录，命令组只能回滚部分操作，保存失败和重建覆铜失败都可能已产生修改。

`copper:true` 时 `routingSummary` 按网络统计启用铜层的直线总长、段数、最小线宽和过孔数量。用相同网络、相同起终点比较不同方案。重叠线段按图元计数，弧线和铺铜内路径不计，不能把总长当作电源入口至负载的距离。

叠层和原生网络组操作见 [多层板操作](v4.md)。带 baseline 的布局方案会复核全部器件的位置、层面、角度和锁定状态，防止旧方案覆盖新布局。普通自动布线拒绝包含已注册差分网络的批次。

## 板框与布局

矩形按 `[左上角X,左上角Y,宽,高]` 给出，底边在 `Y-高`。仅在没有既有板框图元的新板上用 `outline`。异形板、开槽和内部挖空需单独核实几何。

```json
{"pcbId":"目标PCB的UUID","action":"outline","write":true,"rect":[0,940,1475,940],"width":10}
```

先约束机械位置，再按电源路径、回流、时钟和接口顺序安排器件。电源入口与保护和稳压器靠近，去耦回路短，关键排针顺序尽量减少交叉。位号必须唯一，锁定器件和跨面移动会被拒绝。移动已布线器件后复查其原走线端点。

```json
{"pcbId":"目标PCB的UUID","action":"place","write":true,"placements":[{"ref":"C1","x":328,"y":261,"rotation":180}]}
```

把上述计划存为 `place.json`，先在本地预检。根据项目约束指定同面间距与板边间距。显式 `--box minX minY maxX maxY` 可消除板框线宽影响，省略时取实测板框包围盒，边界包含半个线宽。

```powershell
python scripts/placement.py snapshot.json place.json --gap 8 --margin 15 --box 0 0 1475 940
python scripts/jlc.py run --project "$project" --script scripts/board.js --args place.json
```

先检查第一条命令结果，退出码 0 表示矩形初筛通过，1 表示越界或间距冲突，2 表示数据错误。脚本按封装原点旋转外包矩形，仅支持相对当前角度旋转 90° 的整数倍。包围盒并非精确装配庭院，不能识别凹形板、跨面通孔、器件高度、安装禁区或引脚级干涉。结合实际封装和 DRC 复核。

## 关键走线与过孔

先规划大电流路径、开关回路、差分、射频和回流，按已确认的线宽、孔径、环宽与间距生成坐标。检查两端焊盘网络和坐标，必要时在关键线条上设 `locked:true`。下例仅说明一段连续路径以及过孔的输入格式。

```json
{"pcbId":"目标PCB的UUID","action":"route","write":true,"tracks":[{"net":"VCC","layer":1,"width":16,"points":[[200,200],[300,200],[350,250]],"locked":true}],"vias":[{"net":"VCC","x":350,"y":250,"hole":12,"diameter":24}]}
```

脚本只添加明确指定的线段和通孔，拒绝未知网络、原坐标完全相同的线段和重复孔位。局部重叠、浮空、锐角及跨网冲突需再检查。过孔外径为 `diameter`，孔径为 `hole`。添加地缝合孔前确认两层有可连接的实际地铜。

## 其余网络与铺铜

```json
{"pcbId":"目标PCB的UUID","action":"autoroute","write":true,"nets":["VCC"],"timeoutMs":120000}
```

先确认板框闭合、器件摆放和网络规则。按明确列出的网络分批布线。当前使用保留已有铜的常规引擎，极速引擎会忽略 `RoutingNets`。CLI 调用超时要大于布线预算并留出开板与保存时间。超时后脚本尝试取消，取消请求不保证已生效。遇到超时、失败或 `partial` 时检查实际落盘结果再决定是否重试。即使任务 `completed`，仍要检查飞线和 DRC。

```json
{"pcbId":"目标PCB的UUID","action":"pour","write":true,"pours":[{"name":"GND_BOTTOM","net":"GND","layer":2,"rect":[20,920,1435,900],"priority":1,"width":10}]}
```

仅支持矩形实心覆铜，不保留孤岛。名称须唯一，编辑器可能大写名称、重排优先级。检查返回的实际顺序和铜区连通性。新增覆铜时重建全板铜区，已有铺铜需要单独重建时用以下参数。

```json
{"pcbId":"目标PCB的UUID","action":"refill","write":true}
```

最后用新会话重新运行 `inspect`，对照位号、角度、网络、走线、过孔和铺铜实际优先级。重建组数不代表每块铺铜都已连接。复核地网、关键路径瓶颈、未连通项、DRC 与网表一致性，再决定是否导出。
