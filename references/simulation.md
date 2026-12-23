# 5.1 本地仿真

5.1 新增的直接图页求解、器件模型、电热反馈、双端口复算与固件验证见 [详细说明](simulation51.md)。

Windows 从技能目录运行。WSL2 默认发行版 Ubuntu-22.04，可用 JLC_SIM_DISTRO 指定已有相同部署的发行版。工具位于该用户 ~/.local/share/jlc-sim5 及系统包目录，随技能分发的 ZIP 只包括接口和测试。Windows 端用 Python 3.10+。所有输出目录必须尚不存在。仿真脚本、SPICE 控制块、HDL、固件、网格和模型具有执行能力，仅运行用户可信来源。不要因模型缺失自动上传设计、下载外部固件或启用 GUI。

```powershell
python -B scripts/sim.py doctor --out D:/work/env01
python -B tests/smoke_sim.py D:/work/bench01
python -B scripts/sim.py assets/sim/rc.json --out D:/work/rc01
python -B scripts/sim.py odb --project $project --id $pcbId --out D:/work/odb01
python -B scripts/sim.py D:/work/power.json --out D:/work/dc01 --timeout 900
```

JSON 的相对路径基于配置文件所在目录。引擎运行目录是新建的输出目录。依赖文件采用 WSL 可访问的绝对路径或在可信副本中展开。保留 result.json、run.log 和求解原始文件。超时、非零返回、残缺或未收敛均不作为通过。computed 只表示完成计算，逐项核对物理模型、网格、波形、指标和误差。保存工程版本与输入哈希。仿真不改变 check 和 export 的门槛。

## 立创 PCB → KiPI

使用 odb 导出当前已确认、重铺铜的 PCB。ODB++ 是从 .eprj3/.eprj2 传给 KiPI 的中间文件。也支持独立 .epro2。先只用 engine 和 input 读取层、焊盘和假设。核实网名、焊盘位置、板框、铜厚、叠层和过孔跨度，再添加分析。盲埋孔、底面镜像、缺失材料需单独复核。下例仅适用于测试板。

```json
{
  "engine":"kipi","input":"odb01/board.tgz",
  "dc":{"source":["R1","1"],"load":["R2","1"],"net":"TEST_A","volts":3.3,"amps":0.1,"edge_mm":0.2},
  "thermal":{"ambient_c":25,"airflow_m_s":0,"grid_mm":0.5,"sources":[{"pin":["R1","1"],"watts":0.1}]}
}
```

dc 为一条网络的一对端子，max_drop 单位 V，power_loss 单位 W。另算回流并复核负载模型。thermal 独立施加指定焊盘热功率，copper_c.npy 按铜层、y、x 排列，坐标见 JSON。热源、风速、网格、边界决定结果。未配置 coupling 时不自动把铜损反馈到温升，不预测芯片结温。对网格减半重算并记录差异。需要完整热边界时用 Elmer。

## 原理图 → ngspice

- 有可信模型时用 spice 和外部 .cir，参考 assets/sim/rc.json。核实节点 0、激励、引脚映射、模型和寄生。用 .meas 导出单值，measures 每项为上下限，缺值或超限报错。波形文件在网表中指定。CLI 支持试用 spice-export --project 工程 --id 图页UUID --out 新目录。普通图页可能不提供仿真网表，独立仿真页也可能无法激活，失败不能视为模型有效。
- 仅双端已装纯电阻网络可用经过 jlc.py check --design 的报告。示例 {"engine":"resistors","input":"check.json","drive":"TEST_A","ground":"TEST_B","volts":3.3,"measures":{"drive_a":[-0.000661,-0.000659]}}。电流沿电压源正端流入为正。含未识别器件即停止。禁止为凑网表丢弃器件。

## 场求解与数字工具

- openems 使用完整 openEMS XML，见 pulse.json。核对 probe 是否非零、能量衰减和网格收敛。gerber 使用 {"engine":"gerber","input":"local_case","mode":"geometry"}。目录要含 simulation.json 和 fab 下的铜层 Gerber、PTH 钻孔、stackup.json、SP 端口坐标。按 gerber2ems/examples/stub_short 适配名称和原点，核实层序、单位、方向、端口参考层和材料。确认几何后改为 solve 并适当增加 --timeout。只把激励端口对应的 Sx*.csv 当成直接求解列，检查能量残差和被动性。生成的反向数据可能使用互易或对称假设。需按工程定义端口。辐射趋势不能证明 EMC 合规。
- rf 读取 Touchstone，见 rf.json，输出端口数、频率范围和各元素最大幅度。无源网络可加 "passive": true 检查最大奇异值和非无源频点。对 gerber 结果同时检查 upstream_status 和激励列。需要相位或混合模式时保留原始复数并确认配对和参考阻抗。
- elmer 读取 Gmsh .geo 和 Elmer .sif，见 slab.json。网格目录 mesh。scalar_heat 仅用于样例相同的单温度场 ASCII 输出。实际板需建立铜、介质、过孔、热源和边界。样例是均质体两侧定温的解析验证。
- verilog 用 files 列出 HDL 和测试平台。renode 用 input 指向离线 .resc，脚本以 quit 结束。使用唯一 expect 输出标记，实际工程需核对 MCU、ELF、外设与测点。参考 logic.json、mcu.json。测试固件不能替代电气实测。

## 环境记录

本机 WSL 系统包 ngspice 36、Icarus 11、openEMS 0.0.35、python3-openems、gerbv。用户目录中 renode/renode 1.17.1 和 fem/usr/bin/ElmerSolver 26.2。venv 用 Python 3.12、KiPI 1.0.3、Gmsh 5.0、scikit-rf 2.1。em 用 Python 3.10、NumPy 1.26.4、scikit-rf 2.3，链接 Ubuntu 的 CSXCAD 和 openEMS。em_compat.py 仅在该子进程适配旧版类型、端口读回和频域参考阻抗。gerber2ems 源码提交 61136c9299acc6f844f48b40b02c4dbb6ff01b14。变更环境后重跑 doctor、smoke_sim.py 及 Gerber 和实际板回归。


