# EasyEDA Design Workbench · 嘉立创 EDA 设计工作台

用命令行或编程 Agent 核对嘉立创 EDA 专业版工程。给出引脚分配、安装孔和制程要求，逐项检查网表、PCB、装配尺寸与生产文件。支持普通终端、项目指令文件和可选的本地 MCP 服务。

[安装 CLI](#安装-cli) · [接入 Agent](#接入-agent) · [四轴机器人案例](#四轴机器人案例) · [按任务选择](#按任务选择) · [完整命令与 MCP 示例](references/agents-cli.md) · [选型与兼容性](references/toolchain.md)

## 安装 CLI

需要 Python 3.10 或更新版本。建议在已激活的虚拟环境中安装。以下命令从 GitHub 源码安装，无需在 PyPI 查找同名包。

```sh
git clone https://github.com/ETO-ze/easyeda-design-workbench.git
cd easyeda-design-workbench
python -m pip install .
eda-wb --version
eda-wb selftest
eda-wb --json motion
```

最后两条命令无需打开 EDA 或连接网络。自检验证 6 个正反例。四轴示例会返回 8 个定时器、16 组接口和 2.40 mm 的最小插座间距。完整命令 `easyeda-workbench` 和短命令 `eda-wb` 等价。只想在仓库里试用可直接运行 `python cli.py selftest`。

## 接入 Agent

**能调用终端的 Agent** 可以直接读 `eda-wb --json commands` 获取命令及写入范围。结果包含 `ok`、`exit_code`、`data` 和 `diagnostics`。用 `eda-wb agent list` 查看可选模板，在自己的板卡工程目录中预览或新建规则。

| Agent | 预览项目规则 | 目标文件 |
|---|---|---|
| Codex | `eda-wb agent init codex` | `AGENTS.md` |
| Claude Code | `eda-wb agent init claude` | `CLAUDE.md` |
| Gemini CLI | `eda-wb agent init gemini` | `GEMINI.md` |
| Cursor | `eda-wb agent init cursor` | `.cursor/rules/easyeda-workbench.mdc` |
| GitHub Copilot | `eda-wb agent init copilot` | `.github/copilot-instructions.md` |
| OpenCode | `eda-wb agent init opencode` | `AGENTS.md` |
| Cline | `eda-wb agent init cline` | `.clinerules/easyeda-workbench.md` |
| 其他支持 AGENTS.md 的工具 | `eda-wb agent init generic` | `AGENTS.md` |

例如在板卡工程根目录执行 `eda-wb agent init claude --write`。省略 `--write` 只预览。已有同名文件且内容不同时，命令保留原文并给出可以合并的内容。共用 `AGENTS.md` 的客户端只需生成一次。各客户端的规则加载方式与官方文档见 [接入说明](references/agents-cli.md#项目指令)。

**支持 MCP 的 Agent** 可在本仓库安装 `python -m pip install ".[mcp]"`，再用 `eda-wb agent mcp-config cursor` 打印配置片段。将 `cursor` 换成上表的其他标识即可生成对应格式。服务通过 `eda-wb mcp` 使用本地标准输入输出，默认只能检查内置案例和传入数据。此命令与探测嘉立创桌面客户端的 `eda-wb native --mcp` 分工不同。[查看配置和固定 PCB 版本的方法](references/agents-cli.md#本地-mcp)

可以把下面这段任务直接交给 Agent。

> 先运行 `eda-wb --json selftest`，再运行 `eda-wb --json motion --fault polarity`。指出哪个插座的哪两针调换了，分别应该是什么网络。只使用内置样例，不修改我的工程。

## 四轴机器人案例

**[从双轴到四轴，机器人控制板怎样扩展？](references/robobridge-g4.md)** 这一版 RoboBridge G4 将两路电机接口扩展到四路，保留编码器和限位，增加双 CAN FD、USB-C 和现场采集。案例记录了选定时器、排插座、核对针序和修正丝印的过程，附正反面板图和可运行的故障示例。

[![RoboBridge G4 四轴版顶面，点击查看双轴和四轴对比及检查过程](assets/robobridge/b1-top.png)](references/robobridge-g4.md)

在仓库根目录运行下面两条命令即可复现一次布局评审。第一条通过，第二条在内存里把一组接口左移 1 mm，报告 J31 与 J33 的外壳间隙从 2.40 mm 降到 1.40 mm，低于项目设定的 2.00 mm。反例会返回退出码 1，不改工程。

```sh
python scripts/workbench.py motion
python scripts/workbench.py motion --fault gap
```

本项目由社区维护，不是嘉立创官方产品。不捆绑桌面客户端，不要求上传工程，也不把旧版专业版自动升级为 V4。适配器和版本选择见[选型与兼容性](references/toolchain.md)。

**[看 StopKey R1 整机案例](references/stopkey-r1.md)**：一块带 4.2 英寸墨水屏、USB-C 和面板键的板，边框标为 160 × 92 mm，导出却是 162.2 × 94.2 mm。案例也记录了外壳只导出螺丝柱的问题，附修正图、两件原生 STL 和可复查的尺寸数据。[模型绑定、生产板与装配页分离、开孔验收](references/native-assembly.md)

**[V4 原生 CLI / MCP 实测指南](references/native-v4.md)** · **[PCB 规则、设计和制造包验收](references/pcb-review.md)**。新增可重跑的指示灯演示：从 3 个器件的原理图和实际布线，到嘉立创 4.1.128 内核对、同步、重开、导出 Gerber，再独立核对铜和钻孔。不会用真实项目做写入测试。

| 初版：导出后位号被焊盘开窗裁掉 | 修订：同一走线，只调整顶层丝印 |
|---|---|
| ![初版顶层，J1、R1 和 D1 都压到开窗](assets/indicator-before.png) | ![修订版顶层，三个可见且居中的位号](assets/indicator-after.png) |

两次原生 DRC 都能在同步后通过，但实际丝印与阻焊开窗的矢量相交面积从 **0.794 mm²** 降到 **0**，最小间距变为 **0.233 mm**。图由真实演示板 Gerber 渲染，未叠加钻孔，不能用颜色判断孔型。[重跑检查、最近点与限制](references/pcb-review.md#cam) · [定位同步后丢失的样式](references/native-v4.md#ink)

## 用 Codex Skill 或连接桌面版

有 Python 3.10+ 即可运行环境自检、焊盘网名和安装孔检查。Windows 中可把以下 `python` 换成 `py`。要在 Codex 中以 skill 使用，将本仓库克隆到自己的技能目录，默认是 `~/.codex/skills/easyeda-design-workbench`（PowerShell 示例）；也可以克隆到普通目录，直接使用命令行。

```powershell
git clone https://github.com/ETO-ze/easyeda-design-workbench.git "$env:USERPROFILE/.codex/skills/easyeda-design-workbench"
cd "$env:USERPROFILE/.codex/skills/easyeda-design-workbench"
python scripts/workbench.py doctor
python scripts/workbench.py mechanics assets/mechanics-intent.json assets/mechanics-measured.json
```

新开 Codex 会话可直接说：

> 用 $easyeda-design-workbench 检查当前板。先告诉我你连上的是哪个文档，再核对 J1 的引脚和 USB 的插入方向；先不要改线。

如果只需离线检查，到这里就够了。若要生成 PCB 草稿、验证 Gerber 或阅读官方 API 文档，可按需安装固定版本的外部工具（打印计划时不下载）。生成草稿另需 Node.js，本次实测为 22；铜检查需要在运行工作台的 Python 环境内安装 Shapely 2.x，推荐使用虚拟环境。

```sh
python scripts/install_tools.py --tools eprj3 copper api-docs
python scripts/install_tools.py --tools eprj3 copper api-docs --apply
python -m pip install "shapely>=2,<3"
python scripts/workbench.py draft blink-draft
```

默认工具目录是 `~/.codex/easyeda-tools`；支持 `CODEX_HOME` 和显式的 `--tools-dir`。下载校验固定 SHA-256，已有目录不会被覆盖。只安装 `api-docs` 不会启动或连接 Gateway，在线写板需另外打开客户端、连接官方扩展并确认目标文档。无需拥有作者机器上的任何私有 skill。

**连接 V3：** 在专业版装好 [Run API Gateway](https://jlc-ext.com/item/oshwhub/run-api-gateway)，按[官方桥的启动步骤](https://github.com/easyeda/easyeda-api-skill/blob/998c0e304afaa813540b7446489982bc5256d37e/SKILL.md#quick-start)启动本机桥，打开要处理的文档，再运行 `python scripts/workbench.py context`。已有可用桥就复用，不要额外启动。多窗口时按返回的 ID 加 `--window ID`；如果桥选择了非默认端口，给 `doctor` 和 `context` 加相同的 `--port`。不要公开转发桥端口。

**连接 V4：** 已安装支持 CLI 的桌面版时，使用可信的应用程序绝对路径，按[部署说明](references/native-v4.md)核实版本和本机签名。以下在工作台目录执行；Windows 可改用 `py -3`，并替换示例路径。读取旧工程须用副本。

```sh
python scripts/workbench.py native --exe "D:/trusted-v4/lceda-pro.exe" --mcp --require-connected
python scripts/install_tools.py --tools routed format copper --apply
python scripts/workbench.py indicator offline-trial
python scripts/workbench.py review offline-trial/indicator-lab/pcb/PCB1.epcb2 --pcb PCB1 --rules assets/prototype-2l.json --contract assets/indicator-pins.json
```

前三个步骤分别是连接探测、安装可选工具、生成离线工程。只想离线体验可略过连接探测；检查几何前装好 Shapely 2.x。桌面回归另用 `indicator desktop-trial --exercise-client --exe 可信程序绝对路径`，只接受空闲、已连接的 4.1.128 离线桌面和新目录；会在**刚生成的测试工程**中同步、保存并导出，不接受现有板。

## 按任务选择

| 我想做什么 | 入口（接在 `eda-wb` 或 `python scripts/workbench.py` 后） | 输出能证明什么 |
|---|---|---|
| 试跑四轴机器人案例 | [`motion`](references/robobridge-g4.md) | 用 B1 摘录核对 8 个定时器、16 组接口、许可引脚和 XH 名义间隙。可加 `--fault timer`、`--fault polarity` 或 `--fault gap`。 |
| 知道现在能做到哪一步 | `doctor` | 本机工具是否在盘、回环桥和窗口状态；不会把“有进程”报成“可写当前板”。 |
| V4 本机 CLI 与 MCP | `native --mcp --require-connected` | 探测真实 MCP 握手与 doctor，比较桥版本。默认使用个人固定的客户端清单，也可加 `--exe`。 |
| V4 在线只查当前页 | `native --session ID --project 绝对路径 --inspect` | 核实会话、工程与文档；`--drc pcb --document UUID` 对指定页检查，不自动切换。 |
| 在线确认“你看到的是哪块板” | `context` 或 `context --window ID` | 通过 Gateway 固定的只读调用核对工程、当前文档和窗口回包；不自动切换窗口。 |
| 从引脚、器件和网络生成草案 | `draft my-board --design design.json` | 新目录中的 V4 原理图、PCB 初排、网表和报告。目标已存在则拒绝覆盖。未布铜不可直接下单。 |
| 核对显示屏、LED 等接口接线定义 | `pins backup.zip assets/oled-pins.json --pcb PCB1` | 读取旧版 EPRU 备份，用位号及**物理焊盘号**报出预期和实际网名；不会把 GPIO 编号当成焊盘号。 |
| 核对引脚、板框、线宽、转角、孔和连通 | `review board.epro2 --pcb PCB1 --rules rules.json --contract pins.json` | 顶面器件、简单双层布线的名义几何；`pins` 和 `review` 也支持完整 `.epcb2`。 |
| 准备制造验收表 | 在上述 `review` 命令加 `--prepare-fab prep` | 生成待复核的孔表与焊盘表，未声明脚位不猜网名。须人工核对坐标、NC 和制造层别后才能交给 `fab`。 |
| 同时验收板框、钻孔和实铜 | `fab fab.zip --geometry holes.json --pads pads.json --contract pins.json --out-dir fab-review` | 将预期、实铜和钻孔绑定到同一个 ZIP；层别和镀层必须有证据。见[格式与限制](references/pcb-review.md)。 |
| 量铜至铣边、内槽、丝印至开窗 | `cam fab.zip --edge-mm 0.20 --silk-gap-mm 0.15 --stroke-mm 0.15` | 嘉立创双层默认命名，输出两面的最近点、超界与阻断原因。[参数是示例，须按订单调整](references/pcb-review.md#cam)。 |
| 查安装孔偏移、孔径差 39.37 倍、USB 装反 | `mechanics intent.json measured.json` | 统一 mm/mil，给出每个孔的中心/孔径误差，并检查接口面别和插入方向。需从结构图和 PCB 分别取得输入；不代替 3D 干涉检查。 |
| 查实际铜层上的断路、短路、孔型问题 | `copper fab.zip pads.json --out copper-report.json` | 独立预期焊盘与受支持双层 Gerber/PTH/NPTH 是否一致。多层或不支持的文件不能算通过。 |
| 查两片壳合上后外廓是否正确 | `shell-size rear.stl front.stl --unit mm --expected-mm 160 92 33.2 --tolerance-mm 0.01` | 按导出时的坐标合并 STL 的轴向边界，逐轴比较；不会自动对齐布局，也不检查壁面和开口。数值只适用于本例。 |

对于 `pins`、`mechanics`、`copper`、`review`、`cam` 和 `fab`，退出码 **0** = 所声明范围通过，**1** = 有差异或需人工复核，**2** = 输入不足或不支持。检查器报告 `UNSUPPORTED` 表示未覆盖；`review` 也会将它记成阻断项（1）。自动报告的 `HOLD` 不是下单批准。`doctor` 是能力清单，应查看 JSON 内的状态。安装孔样例是合成的；OLED 引脚表只是格式示例，套用前须核实器件的具体封装版本。

**防止混版：** 派生工程可以有完全相同的 PCB UUID 和公共针脚。对已核实的交付版本，给 `pins / review` 传源文件的 `--expect-sha256`，给 `fab / cam` 传制造 ZIP 的 `--expect-sha256`。不要用来件自己作为可信基准。见[错版反例与复验命令](references/pcb-review.md#revision)。

## 已验证到哪一步

| 实测对象 | 结果 |
|---|---|
| [RoboBridge G4 B1](references/robobridge-g4.md) | 四轴版在 V4 保存重开后，原理图和 PCB 严格检查通过，飞线为 0。仓库可重跑选定接口的离线检查。六层铜连通复核为本案例的独立记录。 |
| V4 原生联调 | 4.1.128 测试工程保存重开后，两侧严格检查均为 true 且明细为空；6 焊盘、3 物理镀孔与预期一致。保留未覆铜警告；不证明实物功能。 |
| 官方离线生成器 · LED 小板 | 生成 1 页、4 个器件、4 个网络的原理图和 4 个封装的 PCB。独立核对 8 个引脚；初排后尚有 3 个多焊盘网络待布。 |
| 焊盘分配 | 在一个旧版导出样本上核对 11 个指定焊盘；错误网名的反例可复现。仓库测试使用合成数据，不发布原始工程。 |
| 机械验收 | 包含等值 mm/mil、误把数字当 mil、镜像、参考系不一致、连接器面别与插入方向等正反例。 |
| 上游铜层检查 | 26 项上游单测通过；10 个 Gerber 正反例中，3 个通过、7 个检出预设缺陷。仅覆盖受支持的双层贯穿孔模型。 |
| 真实在线编辑与装配 | 初次环境探测只有桥、没有连接窗口；后续独立的 StopKey R1 工程在专业版 3.2.91 完成文档回读、9 网核对、生产 PCB 的严格 DRC 与原生 OBJ/STL 导出。7 个板上件及 2 个板外件有实际网格；精细形状仍有简化。见[逐项结果与未验证项](references/stopkey-r1.md)。 |

```sh
python -B -m unittest discover -s tests -v
node --test tests/current-document.test.cjs tests/indicator-session.test.cjs
```

CI 在 Windows/Linux 运行离线测试，并在 Linux 用固定工具重新生成两种示例、运行上游铜层正反例及本仓库的制造包测试（正常、断线、镀孔不明、预期网名错误）。它不连接真实桌面或验证实物板。已安装铜层工具时可用 `python -B tests/integration_fab.py --tools-dir 你的工具目录` 重跑后四例。 矢量 CAM 另有 21 个合成用例，运行 `python -B tests/integration_cam.py --tools-dir 你的工具目录`；另用实际导出物做版本回归。

## 从案例选择检查方法

| 遇到的问题 | 可以复用的做法 |
|---|---|
| 两根轴单独正常，同时运转却不能各自调速 | [检查定时器分配](references/robobridge-g4.md#运行示例)。将独立脉冲发生器和编码器分别归到计数器实例，找出共用周期的通道 |
| 电路图正确，接线后插头却拔不下来 | [按外壳宽度计算间隙](references/robobridge-g4.md#布局取舍)，再检查 [StopKey 的开孔与装配基准](references/stopkey-r1.md) |
| 正负端子接反，网名集合却完全相同 | 用 `motion --fault polarity` 查看 J33 的逐针差异。自己的工程可用 [`pins` 和独立针脚表](references/pcb-review.md) |
| DRC 通过，位号仍可能被开窗裁掉 | [对比 U11 的两次实际输出](references/robobridge-g4.md#丝印复盘)。改完丝印要重新导出并复查，不能沿用旧制造包 |

工作台原创代码采用 [MIT](LICENSE)。外部工具分别来自[嘉立创官方](https://github.com/easyeda)和[社区铜层检查项目](https://github.com/zsy-smu/easyeda-pcb-design)，按固定版本按需下载，各自保留上游许可。
