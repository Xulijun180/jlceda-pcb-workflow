# 多层板、线长、供电和回流风险检查

先核对厂商批准的层叠、走线和装配要求。每个网络使用设计规定的限值。下列数字是格式示例，不是协议或制板标准。

## 输入与运行

用新版 `board.js` 的 `{"action":"inspect","pcbId":"实际板号","pads":true,"copper":true}` 在独立会话生成 `board.json`。核对板号和保存版本，勿混用不同版本的快照。把下方示例中适用的条目按实际情况写入 `rules.json`。单独调用时直接放检查条目，无需外层包装。

```powershell
python scripts/integrity.py board.json rules.json --json result.json
```

在双电阻样板新读出的双层板上可用以下例子验证两组网络的几何约束。这里没有要求在 EDA 中注册等长组。

```json
{
  "layerCount": 2,
  "nets": {"TEST_A": {"allowedLayers": [1], "minWidthMil": 10, "maxVias": 0}},
  "equalGroups": [{"nets": ["TEST_A","TEST_B"], "maxSkewMil": 1}]
}
```

多层板的完整示例如下。几何坐标沿用立创 PCB 数据坐标，宽度、长度、半径均为 mil。板厚和铜厚另按字段单位填写。

```json
{
  "layerCount": 4,
  "thicknessMm": [1.5, 1.8],
  "minCopperUm": {"1": 34, "15": 17, "16": 17, "2": 34},
  "nets": {
    "VBUS": {"minWidthMil": 32, "maxVias": 2},
    "D+": {"minWidthMil": 5.8, "maxWidthMil": 6.2, "allowedLayers": [1,2], "maxLengthMil": 1600},
    "D-": {"minWidthMil": 5.8, "maxWidthMil": 6.2, "allowedLayers": [1,2], "maxLengthMil": 1600}
  },
  "diffPairs": [{"name": "LINK", "nets": ["D+","D-"], "maxSkewMil": 5}],
  "equalGroups": [{"name": "DATA", "nets": ["D0","D1","D2"], "maxSkewMil": 40}],
  "voids": [
    {"net": "D+", "signalLayer": 1, "referenceLayer": 15, "box": [600,300,700,900], "marginMil": 8},
    {"net": "D-", "signalLayer": 1, "referenceLayer": 15, "box": [600,300,700,900], "marginMil": 8}
  ],
  "returns": [
    {"net": "D+", "returnNet": "GND", "radiusMil": 75},
    {"net": "D-", "returnNet": "GND", "radiusMil": 75}
  ]
}
```

## 如何解释结果

- `pass` 仅表示明确传入的项目通过。退出码 0 表示通过，1 表示存在超限或风险，2 表示输入或覆盖范围不完整，或文件读写异常。检查失败时使用 `issues` 中的位置信息和图元 ID 回查原板。指定 `--json` 时只能写入新文件。
- `copperLayers` 是按实体叠层顺序排列的铜层 ID。不要把物理第 2 层直接写成 ID 2。层切换后若 `stackupConsistent` 为假，重新打开并核对原生层叠与启用图层。板厚按编辑器总厚度换算，铜厚为层叠名义值，不能代替成品公差确认。用板厂叠层、介质厚度、介电常数和阻抗计算结果确定线宽与线距。
- `nets` 的线宽和允许层检查仅覆盖直线走线。目标网络含已知弧线或折线时停止相应几何检查。过孔数是整个网络的总数。铺铜、热焊盘、泪滴和填充形成的窄颈需独立检查。供电网络还需按 [直流检查](power.md) 分析并联支路、过孔和回流损耗。
- `diffPairs` 按正网、负网顺序填写。`equalGroups` 不要求成员顺序。给出 `name` 时还验证原生组名称、成员及差分极性。偏差以原生网络总布线长度的最大值减最小值计算。多分支网络、器件内部延迟、跨层传播和走线耦合需另行核对。没有对端口间时延、阻抗、差分间距或眼图作仿真。原生长度为零或缺失时不能判断等长。
- `voids` 要求先根据实际重铺后的参考铜面标出缺口、开槽或分割边界，`box` 用 [最小 X, 最小 Y, 最大 X, 最大 Y]。脚本将矩形向外扩展半线宽加指定裕量后检查同信号层直线相交，矩形角落可能保守告警。它不自动推断平面连续性，未声明区域没有覆盖。
- `returns` 在每个目标信号通孔附近查找指定回流网的最近通孔，按中心距判定。无信号过孔时该项无候选，未知类型及非通孔信号过孔要另查跨层范围。核对候选是否真正连到换层前后的参考铜。参考网不同、隔离栅和跨电源域不宜直接套用地缝合孔规则。

每次改动后重新重建相关铜区，复查原理图、PCB 严格 DRC 和飞线。报告要区分几何风险、模型估算及实测结论，不能据此宣称通过 EMC 认证或具备安全载流能力。
