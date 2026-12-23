# 5.1 仿真与复核

本机已安装的工具和基础命令见 [仿真入口](simulation.md)。以下均从技能根目录运行。每次用新目录，保留求解原文件和指标。只有本地可信的仿真文件才可执行。

## 原理图直接求解

```powershell
python -B scripts/sim.py D:/work/live.json --project $project --id $pageId --design D:/work/design.json --out D:/work/run01 --strict
```

live.json 省略 input。脚本先启动独立立创会话，以指定设计意图核验图页，再生成 check.json、checked.cir 和 result.json。只使用普通图页的连接关系，绕过独立仿真页不可激活的问题。也可不传这三个参数，改用 input 指向已通过 check --design 的报告。实际图页和报告中出现未映射器件、未填网络、DNP、未知单位或哈希不符时停止。报告需与当前工程版本一致，不能拿演示报告验收产品。

以下工况对两只并联 10 kΩ 电阻施加含 5 kΩ 源阻的电压扫描。每个测试工况都要重新确定接地、激励和允许范围。

```json
{
  "engine":"circuit","ground":"TEST_B",
  "sources":[{"positive":"TEST_A","negative":"TEST_B","type":"dc","values":[3.3],"series_ohm":5000}],
  "analysis":{"type":"dc","range":[0,3.3],"probes":{"voltage":{"net":"TEST_A","at":3.3}}},
  "measures":{"voltage":[1.6499,1.6501]}
}
```

从 assets/sim 的 dc-model、ac-model、tran-model 和 diode 四个 JSON 了解其他输入。range 分别是首个电源的直流扫描上下限、交流频率上下限 Hz、瞬态输出步长和结束时间 s。交流返回幅值 V，瞬态 pulse 数组依次为起始电压、最终电压、延迟、上升、下降、脉宽、周期。多电源只扫描第一个。测量名只用小写字母开头的英文、数字和下划线。

普通 R/L/C 默认使用理想双端模型。子电路按报告的完整 mpn 精确匹配。library 指向 JSON 映射，参考 models.json 与 nxp.json。file 默认相对映射目录，installed 为 true 时相对 WSL 的 ~/.local/share/jlc-sim5/models。每项绑定 SHA-256、subckt 名、声明端子 terminals 和对应的立创封装脚号 pins。只接受单个、自包含、首行不带额外参数的 .SUBCKT。厂家模型可能有加密、行为源、外部依赖或方言差异，先按数据手册和独立测试电路复核引脚、静态、动态及使用范围。仅比对名称和哈希不能证明精度。

本机另装了 [PySpice 示例收录的 NXP 1N4148](https://github.com/PySpice-org/PySpice/blob/master/examples/libraries/diode/switching/1N4148.lib)。SOD 27 封装 1 脚为阴极、2 脚为阳极，子电路端子顺序为阳极、阴极。此映射不可直接用于其他封装。ZIP 内只有索引，重装时按 source 下载到相应模型目录后检查哈希。DEMO_BUFFER 为理想演示模型，不能作为真实运放型号。

## 多网络稳态电热反馈

沿用 kipi 的 dc 和 thermal。加入 "coupling":{"max_iterations":12,"tolerance_c":0.005} 开启反馈，可设置 additional_nets 为不同网络的 dc 对象数组。每个网允许一个电压端和一个恒流负载。回流网要显式指定反向电流路径，按约定参考电位解释压降。不自动推断整机功耗、回路或芯片热阻。

求解器按三角形和铜层分配 I²R 损耗，按孔壁跨度分配过孔热量，把层温度反馈给下一轮电阻率。thermal.sources 是额外器件发热，可以为空，禁止重复计入铜损。每轮检查电流、能量和入热总量，最大温差及相对损耗变化须同时达到要求，后者上限 0.0001。查看 coupling.history、nets、by_kind 及 copper_c.npy。网格减半重算并报告差异，温度迭代收敛不能证明空间网格收敛。

介质缺失时明确保留默认参数。若有可信板厂资料，可按从上到下的每段介质填写 thermal.laminate 数组，每项给 material、mm、k_xy 和 source。厚度必须匹配 ODB++，横向热导率单位 W/(m·K)，厚度方向仍按 KiPI 的材料比例计算。测量校准前不可当作实际结温。

## 电磁双端口与网格复算

gerber 模式在每个方向添加四个吸收层单元，并在重新载入几何之后对每个激励显式设置 PML_4。运行前核实网格、材料、端口与参考平面。simulation.json 每个端口均需 excite=true 才能重建完整矩阵。保留每次激励下所有端口的入射波 A 和反射波 B。核对 Sx*.csv 后按参考阻抗归一化，并通过 B = S A 求解完整矩阵，避免把未驱动端口的入射波当作零。不做无源性裁剪。以 ems/results/driven.sNp 为准。ems/uncorrected 为第三方按单列换算的原始图表，不能作为校准后结果。mode 为 replay 时 input 指向已有完整 5.1 PML 运行目录，使用原始探针重新处理，不修改初始结果。所有参考阻抗相等时写出 Touchstone。对原始矩阵检查有限值、频率范围、最大奇异值和互易误差，保留非无源点。观察 engine.log 每个端口的实际能量曲线，达到步数上限时不能放行。

只有 stackup.json 已提供介电常数和损耗角正切且顺序明确时才可设置 loss_reference_hz。以该频点的等效电导率近似介质损耗，跨宽频带的误差需评估。导体仍是理想金属，不能预测全部插损或法规符合性。完整 Gerber 求解默认超时一小时，按网格量与端口数调整。

同一工况只更改 grid 复算后，用 {"engine":"mesh_compare","input":"coarse","other":"fine","max_absolute_delta":0.05} 比较全部频点的复数 S 元素。0.05 仅为示例，阈值须来自独立工程规格。两次都需通过完整性和无源性检查。对超差位置再细化网格，禁止裁剪 S 参数或更改允许误差以消除失败。

## STM32F103 离线固件

```powershell
python -B tests/smoke_51.py D:/work/regression01
```

脚本用本机 arm-none-eabi-gcc 编译 assets/sim/stm32.S 和 stm32.ld。测试固件在 0x08000000 启动，设置 PC13，读取 ODR 到 SRAM，USART1 输出 OK。使用 {"engine":"stm32","input":"firmware.elf","steps":23,"sram_address":536870912,"sram_value":8192,"uart_ascii":"OK","required_accesses":["GPIOA","GPIOC","USART1"]} 可复测。真实固件需按其执行路径调整步骤和断言。其他 MCU 或中断驱动测试用 renode 和独立 .resc。依据 [ST 的 CMSIS 头文件](https://github.com/STMicroelectronics/cmsis-device-f1/blob/master/Include/stm32f103xb.h) 增加 APB2ENR 的读写及使能顺序检查。仅监控 GPIOA_CRH、GPIOC_BSRR、USART1_DR 三个地址的 32 位写入，其他地址、访问宽度与时序不在覆盖范围内。离线平台省略联网 SVD 描述，不模拟完整 RCC 时钟门控、模拟电路、真实串口比特时序或负载。warnings 不为空时标记 limited，保留具体外设地址。

--strict 遇到未收敛、未完整、非无源、有限覆盖或推定介质时返回 3。执行异常或指标超界返回非零并保留日志。退出 0 只表明当前检查未失败。没有独立规格、实板和测量时不能宣称整机验收。


