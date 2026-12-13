# 工具选型与兼容范围

调研基线：2026-12-13。这里的“主流”指官方入口及有公开实现和可验证用例的社区路线，不按星数排名。链接固定到当次核对的版本。安装本工作台不会替换已有插件、修改工程或升级桌面客户端。

| 方案 | 适合的工作 | 整合方式及证据 |
|---|---|---|
| [官方 easyeda-api-skill 1.1.85](https://github.com/easyeda/easyeda-api-skill/tree/998c0e304afaa813540b7446489982bc5256d37e) | 通过 Run API Gateway 操作正在打开的专业版工程 | V3 在线操作首选。文档采用固定版本；不以文档版本推断旧客户端支持全部方法。3.2.91 的[历史装配实测](stopkey-r1.md)与当次连接状态分开看。 |
| [官方 easyeda-eprj3-skill 1.36.1](https://github.com/easyeda/easyeda-eprj3-skill/tree/9d65dee4ad2e5dc0ae1ee3bf3e16ae824f230e13) | 从结构化器件、引脚和网络生成 V4 原理图和 PCB 初排 | 固定为本次**实测**的生成器。Node 22 上从零构建了一个 4 器件项目，再独立核对引脚分组。它生成的是一组工程文件而非单文件，交付时保留整个目录。 |
| [官方 CLI Skill](https://github.com/easyeda/easyeda-cli-skill/tree/0bbcd31e0903db6b4ca2db35129d8a68fea27bb0) 与 [客户端 CLI](https://github.com/easyeda/easyeda-client-cli) | V4 原生 CLI、MCP stdio | 基础入口要求桌面 4.1.70+；实测 **4.1.128** 的桥、MCP、文档固定、严格 DRC、导出和重开。具体方法依赖当前版本，见[操作与证据](native-v4.md)。 |
| [官方 easyeda-eprj3-skill 2.2.11](https://github.com/easyeda/easyeda-eprj3-skill/tree/acb1ed3a8c25cd4365cff95198885e46902b054d) | 结构化原理图、按输入的走线和过孔生成 PCB | `routed` 与旧版 `eprj3` 并存。`indicator` 走本版；走线由设计输入定义，不是可任意投板的全自动路由器。新模板先在独立目录回归。 |
| [官方 easyeda-format-skill](https://github.com/easyeda/easyeda-format-skill/tree/dd668f5ba5148365c89df0b45d5afc5e60ce8404) | 专业版格式和结构校验 | 工具安装器仅取完整源校验器与许可证，和本机 `format validate` 交叉测试；不替代电路、引脚或制造检查。 |
| [zsy-smu/easyeda-pcb-design](https://github.com/zsy-smu/easyeda-pcb-design/tree/bc3c73699624e7aa360ff135eb900d0284d3a8df) | 独立网表对比和双层 Gerber 实际铜连通检查 | **实测** 26 项单元测试、10 个铜层正反例、1 组逻辑引脚到实体焊盘映射。可选外部引擎，不替代编辑器 DRC。 |
| [新版铜层项目](https://github.com/zsy-smu/easyeda-pcb-design/tree/a9db780471a5ff1dfde7f63fa26dc17e014b6c2e) | 铜岛、PTH/NPTH、实铜回归、输入证据 | 另跑 10 个铜案例，与已固定的工具隔离；不静默替换用户原有引擎。 |
| [studio-edul/pcb-layout-skill](https://github.com/studio-edul/pcb-layout-skill/tree/62921624db3dffdb0afa097f6b270f68acde3c4d) | 功能分区、禁布、关键件距离、CAM 可视化和改版差异 | 独立实测其布局样例和制造文件清单、预览、按层比较（修改前后仅顶层丝印有差异）。像素预览不作为精密间距证据，不把经验值当工艺规范。 |
| [LuweiLiao/jlceda-skill](https://github.com/LuweiLiao/jlceda-skill/tree/7c3bf1b428ad28224d98bc971328ec8eb66d39a4) | 版图审查与限定修改范围 | 参考按修改对象分级验证；只作资料，不启用额外桥接或上传项目。 |
| [hyndex/easyeda-mcp](https://github.com/hyndex/easyeda-mcp/tree/6ca20e753fbffc70138456d830044de46a85d269) | 基于几何和确定性网表的原理图规划 | 参考了用实际引脚位置和独立网络分组检查原理图的方法，未安装此扩展。 |
| [SrijanCherupally/EasyEDA-MCP](https://github.com/SrijanCherupally/EasyEDA-MCP/tree/a8d7c658c00f6edc05598555fef14743b0fbe29a) | 社区 MCP 的交互式 PCB 操作 | 其仓库描述了走线、铺铜与制造输出。与官方 Gateway 部分重叠，列为替代适配器；本次没有验证这些操作。 |

## 选择策略

1. 已打开的生产工程：V3 复用已有 Gateway；支持原生 CLI 的 V4 参考[CLI 与 MCP](native-v4.md)，两条路径不同时写入。只有识别到目标窗口及文档、备份可恢复，才进入修改。客户端版本和文档类型不明确时先读不写。
2. 从零起草：用离线生成器生成全新的目录，在独立检查中比较预期网络与生成文件；不要向已有工程目录使用强制覆盖。
3. 制造复核：从独立设计意图或已核实的封装数据准备带坐标、层和孔型的预期焊盘表，对实际导出的 Gerber/钻孔做铜检查。不用待测 Gerber 自己推断全部期望，否则可能漏掉一致性错误。
4. 社区铜检查器当前覆盖双层、贯穿孔及受支持的简单实心光圈；内层、盲埋孔、宏光圈、铜弧或混合极性等超出范围时要报告“不支持”。不将跳过、无窗口或只做初排记成通过。
