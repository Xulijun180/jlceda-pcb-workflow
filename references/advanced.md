# 4.1 物料、阻抗、参考面与多层电流

基础脚本仍只需 Python 标准库。数值模块需要 NumPy、SciPy、Shapely 2，输出 PNG 另需 Pillow。先使用本机已验证的解释器。切换机器时可在独立环境运行 `python -m pip install numpy scipy "shapely>=2" Pillow`。缺依赖或缺数据时不得以基础检查代替专项核验。

## 调用方式与数据可信度

`advanced.py 模块 快照 规则文件 --out 新目录` 生成 result.json。0 表示选定检查通过或候选表生成，1 表示规则失败，2 表示输入或覆盖不足。把规则文件的内容嵌入 [联合审查](v4.md) profile 的同名字段（impedance、coverage、mesh、avl），check 和 export 会对本次重新读取的数据执行同样检查。每份 profile 的 mesh 为一个工况，多个工况分别跑并保留报告。热图仅由独立命令生成。

用 board.js 的 inspect 读取，启用 `pads:true,copper:true,geometry:true`。geometry 仅读取已生成的铜区，不会自动重铺。先核实最近的网络变更和铺铜状态。写入已获授权时在工程副本执行 refill，保存后独立回读。以下命令中的变量由 list 结果及实际路径赋值。

```powershell
python -B scripts/jlc.py run --project $project --script scripts/board.js --args inspect.json --report board.json
python -B scripts/advanced.py impedance board.json impedance.json --out z-01
python -B scripts/advanced.py coverage board.json coverage.json --out return-01
python -B scripts/advanced.py mesh board.json mesh.json --out current-01
```

在立创 4.1.128，POURED 的路径和笔宽每单位 10 mil，线段与焊盘坐标每单位 1 mil。升级客户端先用已知尺寸验证。仅解析闭合轮廓、内孔、直线、ARC 和有宽度的热焊盘连接线；复杂形状、无效轮廓或坐标越界需人工核对。输出不是电磁兼容认证或板厂承诺。

## impedance 二维截面

```json
[{"nets":["USB_DP","USB_DM"],"layer":1,"referenceLayers":[15],"targetOhm":90,"tolerancePct":10}]
```

单端填一个网络。先核实板厂叠层、实际线宽、铜厚、工作频率对应的介电常数和回流层。外层取相邻铜层，内层按自上而下填两个相邻参考层，每侧仅支持一层介质。内层线侧用下侧介质近似。两根线必须同层等宽、平行且端点对齐，各为一段直线。拒绝换层、弧线和宽度变化。单端估算只描述均匀截面，转角、支路和焊盘不包含在内。

用矩形导体和理想参考平面，有限体积法解静电场。空气电容 C0 与实际介质电容 C 给出 Z = 1/(c√(C·C0))，对称差分用奇模阻抗的两倍。对比两档网格，偏差超过 2% 时再加密一次。仍未收敛或估值误差加网格变化超出目标容差时不通过。网格变化不包含阻焊、梯形蚀刻、邻近铜、介质损耗和边界截断误差。对实际控阻板要与板厂场求解、阻抗条或 TDR 数据比对。方法参考 [Polar AP135](https://www.polarinstruments.com/support/cits/AP135.pdf)。

## coverage 自动检查实际覆铜

```json
[{"signal":"CLK","layer":1,"reference":"GND","plane":15,"marginMil":5}]
```

将指定信号层上每段直线的完整线宽及两侧裕量投影到相邻参考层，和指定网络实际覆铜几何求差。报告未覆盖面积与边界，缺少参考铜时停止。需要逐层指定。仅判断该层上已识别的覆铜区域，不能证明铜岛连接至地或阻抗合规。结合 integrity.returns、飞线、跨层过孔、信号源与返回端核验。信号直接跨越缝隙、开窗及避空区应优先调整位置。

## mesh 多层直流和热图

```json
{"net":"VCC","ref":"J1.1","terminals":{"U1.2":-1},"pitchMil":2.5,"platingUm":25,"maxDropMv":20,"confirmedCopper":true}
```

只在已核对铜厚、几何覆盖、通孔镀层、成品孔径、负载和电源接点后填 true。负数表示负载取电，参考焊盘自动补齐。支持普通矩形表贴焊盘、直线、实际实心覆铜与贯穿孔。存在独立填充、未识别焊盘、内电层负片、其他开槽、盲埋孔或无法确认的铜连接时不要启用。可选 rhoOhmM 默认为 1.72e-8 Ω·m。

每层按铜厚和方阻离散为四邻接电阻网格，贯穿孔按层中心间距离和镀层截面积建模，焊盘均匀注入，参考焊盘等电位。用 1.5 倍步长复算，压降变化超过 5%、任一压降超过预算、焊盘断路、尺寸分辨率不足或大于 35 万铜网格时停止放行。不可为通过而任意增大步长。检查孤立网格、残差、孔壁分段电流与最窄铜颈。绿至红表示单位宽度电流增大，蓝色低，浅灰色无铜。每层图共用 fine.peakAperMm 上限，颜色按幅值开平方映射，Y 向上，峰值位置见 peakLocation。峰值随网格改变，图示电流分布，不是温度场、瞬态仿真或额定载流量。

## avl 公司批准清单

```powershell
python -B scripts/advanced.py candidates check.json --out pending-01
python -B scripts/advanced.py avl check.json approved.json --out avl-01
```

先以当前项目的原理图和 PCB 联合检查报告生成待审清单。由有权限的人员对照公司批准来源填写 revision，逐项标记 approved、blocked 或 pending。替代料按同一 ref 增加独立行。不得由待查 BOM 自行生成 approved。逐一匹配位号、制造商、MPN、供应商编号和项目封装标识，核对 PCB 侧字段。缺值、未批或版本为 pending 不放行。项目封装标识可能不同于团队库 UUID，跨项目先核对封装绑定。该工具不改团队库，没有连接公司审批系统。

使用 profile 导出时另外核对立创默认 Gerber 扩展名，要求上下铜层、板框、对应数量的内铜层，有过孔时还要求钻孔文件。其他命名体系需人工复查。
