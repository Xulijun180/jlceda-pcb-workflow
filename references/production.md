# 6.0 实板检查

## 新建与绘图

新建限新目录。首次初始化有延迟时，new 最多读四次同一个索引，连续两次一致并确认原理图及 PCB 已落盘才返回。失败时保留目录，先 list 复查。不要覆盖重建。

读本工程图页网格和真实引脚几何。先单独 draw 器件，重新 read，再在第二个 draw 的顶层传 gridStep 和 wires。例如在确认步距为 5 的图页上用下列格式，坐标需替换为实际位置。

```json
{"action":"draw","pageId":"PAGE","write":true,"gridStep":5,"wires":[{"net":"VCC","line":[100,120,145,120]}]}
```

原点按零处理。检查已有器件的全部引脚和本批导线所有顶点。报错时核对所列 shiftX、shiftY，单位为原理图坐标。只有同一器件所有引脚偏差一致才考虑整体平移，重读坐标再生成导线。禁止单独吸附引脚端点。混合写入时无法预检尚未添加的器件。已有导线和未设置步距的工程仍需原理图严格 DRC。

## 布线复查

通过 jlc.py run --script scripts/board.js 执行 autoroute 后，脚本会关闭写入会话并独立回读 PCB。postRoute 包含 PCB DRC、板框和飞线。分批布线存在剩余飞线时可能返回 1，先核实 saved 和未完成范围。直接用 JS 或内部 session 不会触发该入口。重铺铜后仍需完整 check。按 routingDiagnostics 查层、网络组合、违规对象和以 mil 报出的最小间距，保留原始 details。先备份，再局部调整、重铺及重新核对，不自动放宽规则或删除走线。

## 制造文件

```powershell
python scripts/jlc.py export --project $project --page $page --pcb $pcb --design $design --profile $profile --production --out $newFolder --report $newReport
```

使用实际器件和项目要求编写 profile。未获公司批准的器件不得标为已批准。CLI 基础导出为兼容旧项目保留，只有报告中的 production.pass 为 true 才表示本节检查通过。--production 要求默认英文表头、共享字符串、含全部位号的坐标表、毫米单位、与 PCB 相同的坐标原点和角度、完整 MPN 和供应商编号。逐项检查数量、位号、料号、两表封装名、面别、中心偏差不超过 0.002 mm 和角度偏差不超过 0.01 度。自定义模板、无料号的自制件和不导出插件的表格可能被拦截，先核对源文件。

Python 需 Pillow，Windows 用 WSL Ubuntu-22.04 的 gerbv，目录需 WSL 可访问。英文默认 Gerber 需 GTO/GBO/GTS/GBS，板框与导出坐标同源。统一窗口 2000 dpi，最多 6400 万像素。cam-review 中的 T/B-overlay.png 以红色标记丝印与阻焊开窗交集，白色为丝印，蓝色为开窗。核对原图、板框、方向、针脚标注和可读性。栅格有约 0.0127 mm 采样限制，不能证明丝印满足板厂最小间距。顶面空白需人工处理。基础审核通过但文件复核失败时保留 rejected.json，修正后在新目录重导，禁止沿用旧包。前置 DRC 或网表失败时看 --report，此时不会生成生产文件。

## 热敏感性与固件覆盖

```powershell
python scripts/diagnostics.py $odb $singlePinResult $distributedResult --report $newReport
```

给出 KiPI 的 result.json，固定 ODB++ 哈希、引擎版本、介质、总功率、电气工况、环境和网格，仅变更热源分配。检查收敛、spreadC 与 assumedDielectric，分别报告每组铜层峰温。不可从单个热源得到结温结论。未指定允许温升时不作温度合格判断。

固件记录 ELF 哈希、步数、串口原始字节、SRAM 断言和实际访问。把启动后才执行的 PWM、外设回显及 ADC 等列为单独测试。硬件接口引出、软件驱动存在、仿真通过和实板测量分别报告。

