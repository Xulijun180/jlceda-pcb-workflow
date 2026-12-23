# 立创 EDA 专业版 PCB 工作流

[English](#english) · v7.0.0 · MIT

面向 Codex 的社区 Skill，通过嘉立创 EDA 专业版桌面 CLI 读取、设计和检查原理图与 PCB。支持本地 .eprj3 和 .eprj2 工程。项目独立维护，与嘉立创官方无隶属关系。

## 安装

在 Codex 中输入「请从 https://github.com/Xulijun180/jlceda-pcb-workflow 安装根目录的 Skill」。也可用 PowerShell 安装到默认用户目录。

~~~powershell
git clone --branch v7.0.0-pack.1 https://github.com/Xulijun180/jlceda-pcb-workflow.git "$HOME/.codex/skills/jlceda-pcb-workflow"
Set-Location "$HOME/.codex/skills/jlceda-pcb-workflow"
python scripts/jlc.py --version
~~~

需要 Python 3.10+ 和立创 EDA 专业版桌面 CLI，开发时使用 4.1.128。先检查 lceda-pro --help 和 lceda-pro mode query。必要时设置 JLCEDA_CLI 为可执行文件的完整路径。重启 Codex 后可尝试以下请求。

> 使用 $jlceda-pcb-workflow 只读检查 D:/work/demo/demo.eprj3，列出图页和 PCB，报告飞线与 DRC，先不要写入。

## 设计与验证

- [操作入口](SKILL.md) · [原理图](references/schematic.md) · [布局优化](references/optimize.md)
- [7.0 工程审查](references/engineering.md) 涵盖外层 A* 试布、铜线回读、差分截面扫描、回流检查、稳压器和总线偏置裕量。
- [仿真环境](references/simulation.md) · [模型与求解](references/simulation51.md) · [生产检查](references/production.md)

请先备份工程，仅在副本上试布。普通网络自动布线不覆盖高速差分对。示例中的 YOUR_PCB_ID、YOUR_PAGE_ID、器件、叠层与热参数需要按实际工程替换。专项检查需要显式配置 profile。仿真工具、第三方器件模型和桌面软件需单独安装。工程估算仍需板厂参数及样板验证。

从仓库根目录运行单元测试。数值测试需安装相关 Python 依赖，完整桌面和 WSL 联调另见上方指南。

~~~powershell
python -m unittest discover -s tests
~~~

## English

A Codex skill for schematic and PCB automation with the JLCEDA Pro desktop CLI. Includes constrained outer-layer trial routing, copper readback, differential impedance sweeps and power budget checks. Documentation is primarily in Chinese. Use a project copy and validate all model assumptions before fabrication.

## 许可与致谢

工作流程改编自 [hminhphi/kicad-pcb-workflow](https://github.com/hminhphi/kicad-pcb-workflow)，保留原作者版权声明。代码按 [MIT License](LICENSE) 发布。外部软件和器件模型遵循各自许可。
