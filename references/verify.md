# 独立检查与制造交付

## 设计网表

从已确认的引脚表、原理和接口约束独立编制 UTF-8 的 `design.json`，使用实际网络全名、器件位号和电气引脚编号。示例是两只并联电阻的测试电路。

```json
{"nets":{"TEST_A":["R1.1","R2.1"],"TEST_B":["R1.2","R2.2"]}}
```

可选字段 `"noConnects":[{"componentRef":"J1","pinName":"4"}]` 要求在网表中该脚是空网络，仍要另查 NC 标志。可选 `"stacked":{"Q1":{"2":1,"3":1}}` 为与 Q1.1 等电位的额外脚，不要在 nets 中重复列出。重复位号、未标注位号、未知引脚结构、未预期的脚、漏脚及网名差异都要处理。原理图中明确设为不转 PCB 的器件列入 omitted，设计网表按转板器件准备。多部件同一位号需先核实导出网表是否合并，不能擅自忽略冲突。

## 检查范围

以下命令在技能根目录执行，先由 `list` 取得图页和 PCB ID 并赋给相应变量。选择同板任一普通图页以激活原理图，按所属原理图导出网表，多页工程还要复查跨页端口和作用域。

```powershell
python scripts/jlc.py check --project $project --page $pageId --design D:/work/design.json --report D:/work/sch-check.json
python scripts/jlc.py check --project $project --pcb $pcbId --report D:/work/pcb-check.json
python scripts/jlc.py check --project $project --page $pageId --pcb $pcbId --design D:/work/design.json --report D:/work/full-check.json
```

- 只给一侧 ID 就只查该侧。两侧都给时，比较板归属、位号、每脚网络、封装标识、制造商料号和 BOM 标志。未传 `--design` 时只能确认两份数据是否相符，不能检出二者共同的设计错误。
- `issues` 为失败原因。`schematic` 和 `pcb` 包含实际器件、引脚、严格 DRC 结果和明细。原理图严格模式会阻止含警告的导出。PCB 明细是分组树，`count` 递归数叶子项。分别核实短路、开路、间距、孔径、丝印、网络类和铺铜间距。核查 GND 返回路径、热焊盘连接、屏蔽孔及孤岛，即使同名网络也要检查物理连接。
- 飞线须启用计算且为零。报告最多附 20 条样本。只认板框层的直线、折线与圆弧，存在图元并不能证明板框闭合。其他轮廓形式需另行验证。核查机械图、槽、板厚、层叠、铜厚、禁布区及实际制造能力。
- `jlc.py` 退出码 0 表示本次操作成功或已执行检查通过，1 表示检查未通过，2 表示参数、执行或结果验证异常。失败时先看 stderr、目标文件及独立回读结果。检查未通过时保留报告，不能把未生成的文件当成已交付。

## 制造文件

```powershell
python scripts/jlc.py export --project $project --page $pageId --pcb $pcbId --design D:/work/design.json --out D:/work/fab-v1 --report D:/work/fab-v1-check.json
```

必须指定新目录。导出在当前会话内重新检查两侧，检查失败不调用制造接口。只有出现 `verified.json` 且退出码为 0 才表示文件长度、ZIP 完整性、Gerber 层文件及工作表结构通过基本检查。异常时目录可能留有部分结果，单独保留排查，不投产。

- `Gerber.zip` 使用编辑器默认一键参数。逐层查看有效铜层、阻焊、钢网、丝印、板框、镀孔、非镀孔和开槽，按实际工艺检查钻孔文件。检查层叠和阻抗要求，勿从压缩包名推断。
- `BOM.xlsx` 与 `Positions.xlsx` 使用立创默认模板，坐标单位为 mm。对照实际变体、DNP、连接器与手焊件，检查料号、数量、位号、原点、角度、正反面和 Pin 1。脚本不代替物料与贴片方向确认。
- `verified.json` 含检查明细、字节数、文件列表及 SHA-256。报告有工程数据，给板厂只提供用户授权的交付内容。脚本不下单。

## 可选外部布线

```powershell
python scripts/jlc.py dsn --project $project --pcb $pcbId --out D:/work/route-v1
python scripts/jlc.py ses --project $copy --pcb $pcbId --file D:/work/route-v1/board.ses --write
```

第一条生成 `board.dsn`。需要外部布线时，用已确认的本地 Freerouting 版本处理该 DSN，保留输出日志和对应板的快照。不要把设计上传到公共服务。第二条**会修改并保存**，仅在同一版本工程副本上导入与该 DSN 匹配的 SES。导入后重新铺铜，检查走线锁定、层映射、过孔、规则、飞线和完整网表。不能从接口可用推定外部工具往返无损。
