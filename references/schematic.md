# 原理图、器件库与同步

在技能目录运行。一个 JSON 文件只执行一种操作。库检索、查符号可省略 `--project`，图页读写和同步要指定本地工程。写入前备份完整工程目录。

```powershell
python scripts/jlc.py run --script scripts/schematic.js --args search.json
python scripts/jlc.py run --project D:/work/demo/demo.eprj3 --script scripts/schematic.js --args draw.json
```

## 找到可复核的器件

1. `{"action":"libraries"}` 只读可见库。公司器件优先查已确认的团队库，例如 `{"action":"search","library":"示例团队库","keyword":"公司料号"}`。同名库改用 UUID。不要把查不到、未登录和库列表未就绪混为一谈。不要在脚本里切换运行模式或写云端库。
2. 查系统库可用 `{"action":"search","library":"system","keyword":"C25804"}`。C 编号按供应商编号精确搜索并二次过滤。其他词是模糊搜索，支持 `limit` 和 `page`，默认 10 条、第 1 页。核对 `devices` 中的型号、来源库、符号、封装、料号和数据手册。只要 `rejected` 非零，就有候选因库或料号不符被过滤。没有唯一结果时先消除歧义。
3. `{"action":"geometry","symbolUuid":"符号 UUID","libraryUuid":"符号所属库 UUID"}`，对应所选器件的 `symbol.uuid`、`symbol.libraryUuid`。符号所属库为空时先用同一器件的 `libraryUuid` 查询并核实返回的符号 UUID。多部件加 `subPartName`。先按 `bodyBBox`、`fullBBox`、相对引脚点和文字位置分配空间。实际器件锚点可能偏离几何中心。

若独立会话能看到系统库但团队库列表为空，不能据此判断团队库没有器件。检查当前授权和工程上下文。如果已有确认过的 32 位十六进制库 UUID，可直接作为 `library` 进行检索，此时只收录响应里明确标注该库的结果。不要擅自换系统库料号或切换全局模式。

本脚本只使用可放置的器件。团队库中若只有分开的符号与封装，需另行核对器件绑定和引脚到焊盘的映射。用户要求建库时，按项目指定的目标库和同名冲突约定执行，另开会话回读真实符号、焊盘和绑定关系。不要把系统库查询命中当作已入团队库。

## 按页生成并回读

用工程清单中的图页 UUID 作为 `pageId`。原理图 API 坐标每单位 10 mil。元件名称用 `devices[].name`，库用 `devices[].libraryUuid`。通过位号把设计意图与实际图元对应起来。

```json
{
  "action":"draw","write":true,"pageId":"图页 UUID",
  "components":[
    {"name":"0603WAF1002T5E","libraryUuid":"查询返回的库 UUID","designator":"R1","x":200,"y":200,"rotation":0}
  ]
}
```

用新会话执行 `{"action":"read","pageId":"图页 UUID","refs":["R1"]}`。省略 `refs` 读取整页普通器件，空数组只看导线。比对 `source.properties` 内的来源编号、封装、位号和唯一 ID。工程库可能复用同名同来源的旧版本。多部件重名时按整页结果区分 primitiveId。展开 `pins` 获取放置、旋转及镜像后的绝对引脚点和所在边。

仅在实际读到 R1 的 2 脚恰为 (220, 200) 且在右侧时，以下示例的走线起点才适用。1 脚的 NC 仅示范显式空脚，真实电路须按数据手册和网表决定。

```json
{
  "action":"draw","write":true,"pageId":"图页 UUID",
  "wires":[{"line":[220,200,260,200,260,240],"net":"TEST"}],
  "noConnect":[{"designator":"R1","pin":"1","noConnect":true}]
}
```

- 输入折线按 x、y 交替列点，邻点水平或垂直。每个应连通的引脚和 T 节点都要作为线段端点，穿越和视觉接触不保证连接。读取的画布导线可能是无序的独立线段组，不可原样当折线重放。
- `draw` 只追加。它预检同页重号、无效几何及完全重复的线段，无法识别所有重叠、跨页重号或误短接。NC 只处理本次调用前已存在的器件。工程级网表仍需校验，特别是跨页标签、隐藏电源脚、极性、Pin 1、调试与启动脚。
- 选填 `mirror`、`subPartName`。一般省略 `properties`，该字段可覆盖整张业务属性表，不可回传内部符号、封装、Unique ID。型号替换用 `SCH_SourcePrimitiveComponent.replace` 并保留唯一 ID，先在本机查签名。
- 用 `{"action":"assembly","write":true,"pageId":"图页 UUID","items":[{"designator":"R1","addIntoBom":false,"addIntoPcb":true}]}` 表示保留焊盘但不列入 BOM。另存装配变体约定，检查实际 BOM 和贴片清单，不能只看一个开关。

## 同步与验收

原理图检查及设计网表比对通过后，使用 `{"action":"sync","write":true,"pcbId":"PCB UUID","expectRefs":["R1"]}`。默认使用同板关联原理图。游离 PCB 要加同工程 `schematicId`，该值与图页 UUID 不同。同步会把源图变更**全量导入并保存**，`expectRefs` 只检查期望位号出现在画布和 PCB 网表，不能限制导入范围。

再次开独立会话读取 PCB，逐位号核对焊盘、网络和未接引脚，再进入布局。每个写入批次都可能部分成功。遇到超时、验证失败、返回 `notApplicable` 或 `independentReadRequired` 时，先读取已保存状态，定位缺失项后做最小修复。不要直接重放整批请求。
