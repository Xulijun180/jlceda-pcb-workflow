# 供电与回流的直流检查

用 `scripts/power.py` 比较相同负载下的电压损失、铜损、过孔分流和局部窄颈。它只分析显式提供的网络。立创 PCB 上的完整连通性仍需由原生 DRC、飞线和网表核对确认。

支持的多层、覆铜和热图任务优先看 [专项分析](advanced.md) 的 mesh。

## 从立创回读数据提取直线铜段

用 `board.js` 执行 `{"action":"inspect","pcbId":"实际PCB编号","pads":true,"copper":true}` 并保存为 `inspect.json`。仅在核实目标网络为双层板上的直线走线、表贴焊盘和普通通孔过孔，所有电气连接都在走线端点时使用自动提取。检查设计源数据、图形和 DRC，确认没有未报告的弧线、填充、自由焊盘、接触焊盘边缘、内部层或其他旁路，再填写 `confirmed_endpoints_only`。若无法核实，按下节手动建模。

用实际的板号、焊盘、负载及工艺参数编写 `loads.json`，如下例。两面铜厚须相同，含过孔才需要 `via_length_mm` 和 `plating_um`，并须确认回读孔径是成品内径。

```json
{
  "pcbId":"实际PCB编号", "confirmed_endpoints_only":true,
  "thickness_um":35, "via_length_mm":1.6, "plating_um":25,
  "note":"示例，持续负载 2 A，按实际设计替换",
  "cases":[{"name":"supply","net":"+5V","ref":"J1.1","terminals":{"U1.1":-2},"limits":{"drop_mV":15}}]
}
```

```powershell
python scripts/trace_model.py inspect.json loads.json --json model.json
python scripts/power.py model.json --json report.json
```

第一步按图元 ID 保留线宽和两端中心线长度，将同层完全重合、等宽的线段计一次并给出警告。默认精确匹配焊盘中心。如果已证实接口舍入造成偏差，可在 `loads.json` 顶层明确给出 `pad_tolerance_mil`（0 至 0.1 mil），逐条检查 `note.warnings` 中的匹配距离。公差不用于合并走线或过孔。目标网的铺铜、重号焊盘、不同宽度的重合线段、未拆分的 T 接或同层交叉、非普通过孔、未接通的端点网络均会停止转换。该脚本没有从焊盘轮廓推断接触关系。第一步成功仅表示模型已生成，第二步才报告超限。

## 建模

1. 先重铺铜并回读实际布线。按网络记录电源入口、负载引脚、地回流焊盘和必须连入的屏蔽点。供电、GND、保险丝两侧等不同网络各建一个工况。注明电流、成品铜厚、孔壁镀层和尺寸依据。用设计允许的同时负载，避免把总电流重复施加在每个支路。
2. 每个分叉、换层、线宽变化处拆段。只有确实导通的端点才用相同节点名，跨层必须有实际的过孔或镀通孔。同网但物理断开的焊盘请保留独立节点，列入 `required_nodes`。同号多焊盘也须核实连接。将立创返回值按本机 API 文档换算，若接口单位为 mil 则乘 0.0254 得到 mm。
3. `trace` 和 `pour` 以矩形截面建模。对铺铜，按有效通路分段，在热焊盘桥、避空切口、板边窄颈处使用实际最窄宽度和对应长度。并联通路需分别录入，重叠铜只算一次。矩形等效无法复现原 KiCad 版的铺铜栅格热点图。遇到复杂平面、未知铜厚或散热条件时，标出假设并用更完整的仿真或实测复核。
4. `via` 的 `length_mm` 是电流所经过的层间长度，`hole_mm` 为成品内径，`plating_um` 为单侧孔壁铜厚。过孔阵列每孔一段。用原始图元 ID 或“层名+坐标”作为段 `id`，便于回查。

## 可复算示例

在独立工作目录中将以下内容保存为 `cases.json`。从技能根目录运行 `python scripts/power.py 路径/cases.json --json 路径/report.json`。输出文件必须是新文件，省略 `--json` 时只写标准输出。

```json
{
  "note": "示例，2 A 直流负载，35 μm 铜厚。仅演示建模，限值不通用于其他板。",
  "cases": [
    {
      "name": "supply",
      "net": "+5V",
      "ref": "J1.1",
      "terminals": {"U1.1": -2},
      "limits": {"drop_mV": 15, "A_per_mm": 3},
      "segments": [
        {"id":"T1","a":"J1.1","b":"U1.1","kind":"trace","length_mm":10,"width_mm":1,"thickness_um":35}
      ]
    },
    {
      "name": "return",
      "net": "GND",
      "ref": "J1.2",
      "terminals": {"U1.2": 2},
      "required_nodes": ["P1"],
      "segments": [
        {"id":"G1","a":"J1.2","b":"P1","kind":"pour","length_mm":10,"width_mm":2,"thickness_um":35},
        {"id":"V1","a":"P1","b":"U1.2","kind":"via","length_mm":1.6,"hole_mm":0.3,"plating_um":25},
        {"id":"V2","a":"P1","b":"U1.2","kind":"via","length_mm":1.6,"hole_mm":0.3,"plating_um":25}
      ]
    }
  ]
}
```

`terminals` 以流入铜网为正。供电负载填负值，回流填正值。用空格分隔的一组节点会各自施加同一个值。`ref` 为零电位参考，自动补齐净电流，不能重复列入负载。要只检查连通性，可给待查引脚 0 A。每例可用 `rho_ohm_m` 覆盖铜电阻率，默认 1.72×10⁻⁸ Ω·m。

## 复核结果

- 用 R = ρL/S，孔壁截面积 S = πt(d+t)，将量纲统一后计算。例中正向供电压降约 9.829 mV，损耗约 19.657 mW。两个相同回流过孔各流过 1 A，从 b 流向 a 时 `current_A` 为负。应按同一负载的供电与回流 `node_mV` 相减求电压变化，避免把两个不同负载的最差值直接相加。
- `drop_mV` 为相对参考点的最大端口电位绝对值，`loss_W` 为全网铜损。各段按截面平均电流密度 `A_per_mm2` 降序排列。可在 `limits` 中为这三项指定正数上限，另可指定走线和铺铜的单位宽度电流 `A_per_mm`、单孔电流 `via_A`。按项目约束选择上限，缺省不作此项判定。
- 退出码 0 表示完成计算且未超出已填限值，1 表示有 `over_limit` 或 `disconnected`，2 表示输入、求解或文件错误。若出现 `unreachable`，先核对录入的节点与实际铜路径，该例不输出误导性的压降。检查 `max_residual_A` 与负载量级，复核电流平衡。
- 报告中标记为直流估算。未计入接触电阻、温升反馈、瞬态、纹波和交流损耗，不能由此证明安全载流量。修改布局后重新提取几何并用相同负载比较。
