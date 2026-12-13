# 原生 CLI 与 MCP：先确认能控制哪一个文档

实测环境：Windows x64、JLCEDA Pro **4.1.128**、Node 22、Python 3.14。这里的“通过”是本机实测；CI 只跑离线文件和模拟的接口返回。工作台没有常驻网络服务，也不会为用户升级或关闭桌面客户端。

## 选择控制通道

| 任务 | 入口 | 成功的证据 |
|---|---|---|
| 只评审文件 | `pins / review / mechanics / fab / cam / shell-size` | 无需登录，不打开桌面工程 |
| V3.2.91、当前窗口有 Run API Gateway | `doctor` → `context` → `context --window ID` | 回环服务身份为 `easyeda-bridge`，窗口 ID 与回包一致，工程、文档、父工程、标签页能对应目标 |
| V4 支持原生 CLI，想连 Codex | `native --mcp --require-connected` | CLI 和 MCP 都报告同一桥、相同版本且已连接；不是文档检查 |
| V4.1.128 已打开的本地工程 | `native --session ID --project 绝对路径 --inspect` | 工程路径与存活会话一致，返回当前工程与文档 UUID、标签页及类型；不切焦点 |
| 验证写入和保存链路 | `indicator 新目录 --exercise-client` | 仅新建样例、核对前后差异、保存重开、实际导出并检查制造包 |

**不要混用协议。** Gateway 的 HTTP 回环入口、原生 CLI 的本机桥和 MCP stdio 是三件事。旧客户端没有原生 CLI 能力；不要对 V3 直接调用 `--help` 来碰运气（可能启动 GUI）。已有旧工程要迁移时，先复制**整份**工程并核对哈希；在副本测试。实测旧数据库副本仅打开就发生字节变化。V4 目录工程的编辑器与磁盘可能双向同步，不能在同一路径同时手工改文件和调 API。

## Windows 初次部署

1. 从[官方桌面下载页](https://lceda.cn/page/download)选择专业版，先看[官方 CLI 教程](https://prodocs.lceda.cn/cn/api/guide/cli.html)与[官方 CLI Skill](https://github.com/easyeda/easyeda-cli-skill)。基础 CLI 要求桌面版 4.1.70+；具体功能看本机帮助。浏览器版不适用。保留可恢复的 V3 数据和配置，不共开同一份工程。
2. 用可信安装位置的**应用程序**而非安装包、下载目录里的同名文件或项目提供的脚本。确认签名、发布者、版本和哈希。并装多个版本时可在官方 Skill 目录用 `scripts/detect-easyeda-cli.ps1 -NoProbe -Text` 列出候选，明确指定 V4。以下 PowerShell 在工作台目录执行。

```powershell
# 只在自己已配置该用户变量时使用；也可直接改为可信绝对路径。
$client = $env:LCEDA_PRO_CLI
(Get-Item -LiteralPath $client).VersionInfo.ProductVersion
Get-AuthenticodeSignature -LiteralPath $client | Format-List Status,SignerCertificate
Get-FileHash -LiteralPath $client -Algorithm SHA256
& $client --help | Out-String
& $client --mcp --help | Out-String
& $client doctor | Out-String
py -3 scripts/workbench.py native --exe $client --mcp --require-connected
```

工作台不会扫描 PATH 并运行碰巧同名的程序。可选的个人文件 `~/.codex/easyeda-tools/client.json` 只在不传 `--exe` 时读取，格式为 `{"exe":"D:/.../lceda-pro.exe","sha256":"实际的64位十六进制值"}`。它不随 `--tools-dir` 切换，更新客户端后需重新验签、核对摘要。显式 `--exe` 是用户指定的信任入口，不替你验签。桥断开时先手动打开对应版本；若其他版本正在工作，先保留现场。

## 将官方 stdio 接入 Codex

按 [Codex MCP 指南](https://developers.openai.com/codex/mcp/)先检查同名注册项。仅在不存在、已核实客户端并获授权时添加；不要覆盖团队配置。

```powershell
codex mcp get jlceda-pro
# 仅首次添加
codex mcp add jlceda-pro -- $client --mcp stdio
codex mcp get jlceda-pro --json
```

重启 Codex 或开新会话后核对工具列表。4.1.128 中文版实际列出 `lceda-pro.help`、`lceda-pro.discover`、`lceda-pro.call`。注册成功不是加载证明；新启动的 [Codex App Server](https://developers.openai.com/codex/app-server/) 可经 `mcpServerStatus/list` 查实际可见工具。`native --mcp` 自己启动一个短生命周期的 stdio 子进程，依次发 `initialize → initialized → tools/list → tools/call`。只用 `{"path":"doctor","input":{}}`，再比较 CLI 和 MCP 报告的端点、版本与连接；它不证明当前聊天已热加载。

`call` 具备执行能力，不是只读沙箱。保留宿主权限审批；不要开放无认证 HTTP、对外转发本机桥、把口令放入脚本或向公共 issue 上传整个配置。仅撤销自己的注册用 `codex mcp remove jlceda-pro`；不删客户端，不动用户会话。

## 只读查板和严格检查

```powershell
py -3 scripts/workbench.py native --exe $client --require-connected --show-paths
# 路径和会话 ID 来自上一步；只在本机查看，不要发布完整输出
$sid = '替换为目标会话'
$project = 'D:/工程副本/board.eprj3'
py -3 scripts/workbench.py native --exe $client --session $sid --project $project --inspect
# 核实 focused.project / document / tab / type；切换后重新确认
$doc = '替换为 PCB 文档 UUID'
py -3 scripts/workbench.py native --exe $client --session $sid --project $project --drc pcb --document $doc
```

- 原理图页用 `--drc sch` 和对应的**页** UUID。PCB 类型为 3，图页为 1，2D/3D 预览不是 PCB。这里只支持指定版本的本地文件、已聚焦的目标页；不自动打开、保存、导出或抢回焦点。
- 每次调用前后查会话与绝对路径，编辑器内 `waitForReady`、工程及父工程、文档类型、UUID、tab 必须对应。原理图另等 `waitForAllDocsConsistent`。命令行只输出类别或条目名称，具体违规位置在原生明细复核。两次读之间仍可能有并发改动，审查时不要同时编辑。
- 严格 `check(true,false,false)` 必须为布尔 `true`，且 `check(true,false,true)` 必须为数组 `[]`。PCB 的详细结果按类分组，顶层长度不是违规总数。旧版孤立 ERC 布尔值不能推导为零违规。未建立连接、返回为空或类型不符都不是通过。
- 4.1.128 本机反例：故意指定错误文档，客户端返回 `document or editor type mismatch`；两页正常检查后所有设计文件哈希不变。

## 用 API 前先查本机文档

```powershell
& $client doc api --search PCB_Drc | Out-String
& $client doc api --class-name PCB_Drc | Out-String
& $client doc api --class-name PCB_Drc --method-name check | Out-String
& $client doc format --help | Out-String
& $client format validate --file 'D:/项目副本/pcb/PCB1.epcb2' | Out-String
```

每个方法都先查搜索、类、方法三级说明，再看当前版本参数、返回、异步前提和副作用。不要照搬旧 `getAll` 的默认值。CLI 外层 `ok` 只代表命令执行，仍要检查 `value` 内状态、明细和落盘结果。原子格式检查、完整文件校验、连通性、原生 DRC 和实铜分别作证。

有写入授权才做：备份并复算摘要 → 单写者锁定目标 → 小批量编辑 → 立即回读对象 ID 和预期差异 → 检查后保存 → 重开同一版本再验。超时不代表编辑器脚本已取消；先比对会话与真实差异，不能自动重试，更不能销毁用户窗口或切换全局模式。

## 一个可复现的完整样例

测试对象是[指示灯控制链路](../assets/indicator-v4.json)，故意很小：J1.1 输入 → R1 470 Ω → D1 阳极，D1 阴极经换层过孔到 J1.2 GND。620 × 400 mil（15.748 × 10.16 mm），3 个封装、6 个焊盘、6 条线、1 个过孔。接口和封装是测试定义，不是可采购料号；不连接真实负载。

```powershell
# 在自己的 Python 环境里安装；不会自动安装客户端
py -3 -m pip install "shapely>=2,<3"
py -3 scripts/install_tools.py --tools routed format copper --apply
py -3 scripts/workbench.py indicator offline-trial
py -3 scripts/workbench.py review offline-trial/indicator-lab/pcb/PCB1.epcb2 --pcb PCB1 --rules assets/prototype-2l.json --contract assets/indicator-pins.json
# 仅在明确允许测试、4.1.128 已连接、OFFLINE 且无其他活动会话时
py -3 scripts/workbench.py indicator desktop-trial --exercise-client --exe $client
```

运行两次需选两个新目录。不会导入现有项目；仅测试板的专用流程：

1. 用固定的 2.2.11 先查几何与计划，再生成文件。验证输入摘要，限定生成器模板。只对刚生成的示例补齐图页画布、PCB 文件夹、偏好及显示元数据，移除无资源的默认图框标志。同步调整两份嵌入封装的 7 条丝印，以及 PCB 的 3 个可见位号；不修改任何共享库。若模板变化就停。不改用户的已有源文件。
2. 运行独立格式校验、生成器的 ERC、布局、布线及网络检查；桌面分支另跑原生格式校验。核对 [6 个独立预期脚网](../assets/indicator-pins.json)。保留 `D006`（没有覆铜）作为演示限制；不把高评分写成产品通过。
3. 复制完整工程到 `before-import` 后核对摘要。只对本轮创建的无界面会话核对工程、板、原理图页、PCB、焊盘、线宽、过孔、板框。已观察到即使脚网正确，合成工程初次打开仍有器件身份与通道未同步的 `Netlist Error`。只有符合该已知前置状态才执行**一次**同步；其他差异应先查清，不套用这个修复。
4. 同步前后要求板框、焊盘、走线、过孔与摆件相等，元件名/器件/封装/通道/引脚一致，按需恢复示例位号样式、两侧严格检查通过，才保存并重开。只关闭自己创建且仍能确认身份的无界面会话。校验 `result.json`，查看 `indicator-gerber.zip` 和 `fab/` 的四个报告（另查 `cam.json`）；同一份输出可按[制造检查说明](pcb-review.md)重跑。

合格的结果包括：`desktop.reopened_pcb` 与 `desktop.reopened_schematic` 都是 `{"gate":true,"details":[]}`；`fab` 判定 6 个焊盘、3 个物理镀孔且额外的 1 条过孔记录有重复子集证明。2.2.11 的旧式统计对已保存的变更日志可能同时计入已删除焊盘；应按文档、对象 ID、版本及删除记录还原实际对象，再比对原生回读，不能靠除以二修正。 还要求 `cam.passed=true`、顶层确有丝印且 `cam.gerber_sha256` 与 `fab.sha256.gerber` 相同。

## V3 两个窗口时，怎样避免查错工程

先在目标客户端确认 Gateway 已连接，工作台的 `doctor` 只查看状态。若提示 `choose_window`，运行 `py -3 scripts/workbench.py context` 获取候选。示意回包（合成 ID）：

```json
{"state":"choose_window","windows":["wA","wB"]}
```

这一步退出 1 是等待选择，不是授权选第一个。根据目标工程确定窗口，必要时逐个发固定的身份查询，再用 `py -3 scripts/workbench.py context --window wB` 核对：

```json
{"state":"context_read","window":"wB","project_uuid":"project-demo","document_uuid":"board-demo","document_type":3,"document_parent_confirmed":true,"tab_id":"pcb-tab"}
```

如果网关实际是 49621，上述各步都带 `--port 49621`。`no_window`、`read_failed`、父工程未证实、装配参考页或项目不符时停止。不要把 V4 的会话 ID 传给 Gateway，或为了消除歧义关闭别人的窗口。

V3 的 `context` **只查身份**。在客户端选中生产 PCB 或原理图页重新核对该页 UUID；使用该版本的设计规则检查与底部 DRC 列表，展开每一组保留级别、对象、规则和豁免，另查未布连接。只有 ERC 布尔值时保留原值，补原生明细及编译网表；不能将 V4 的返回契约套在 V3。需要编程操作时按已安装的 [Gateway Skill](https://github.com/easyeda/easyeda-api-skill) 和本机版本确认方法，不能将“读取当前页”扩大为“修改当前页”。


<a id="ink"></a>
## 实测：为什么重新导出后位号又偏了？

[首版与修订图](../README.md)来自 4.1.128 的实际演示导出。一个能通过 ERC、DRC 和电气连通性检查的例子，仍可在制造时丢掉可读的丝印。

1. **看导出。** 初版把三个可见位号的锚点放在元件中心，电阻轮廓和 LED 的 K 端线也贴着开窗。按 GTO、GTS 计算，顶层印墨与开窗重叠约 0.794 mm²。即使厂商会裁剪，裁完的标记也不一定可读。
2. **不改电气。** 在刚生成的两份源文件里同步调整相同的嵌入封装，保留 LED 局部 −X 的阴极线（器件旋转 180°，板上是右侧），3 个位号移出焊接区。编辑只接受确定的模板与未锁定的非电气丝印，不改库、阻焊、焊盘或器件位置。图元校验和整份源码校验都要做；官方类型与真实序列化存在差别，例如封装未分组 `POLY.groupId` 写盘为数字 0，`ATTR.bold/italic` 也可写为 0，未指定的 `specialColor` 可写为 null。不能只为通过类型检查就改成字符串 `"0"`；核实 [格式文档](https://github.com/easyeda/easyeda-format-skill/tree/dd668f5ba5148365c89df0b45d5afc5e60ce8404)，验证语义投影可逆，再对原始写盘文件执行严格整份校验和原生重开。
3. **注意同步的副作用。** 在此版本和样例上，`importChanges` 后位号 XY 保留，但先前设定的居中、字号和笔宽恢复为左下锚点、45/6 mil。中间版本从 Gerber 量得位号字形外高 0.803 mm，中心右偏约 0.46–0.52 mm。不能只检查文件中请求过的字号。
4. **只修这个样例。** 对照本机 `doc api` 查询 `PCB_PrimitiveAttribute.getAll / modify` 和选项。核对父元件 ID、位号、层、可见性、位置和锁。仅对已知默认样式用 `fontSize:72, lineWidth:7, alignMode:6`（本版 `CENTER_BOTTOM`）。每次改一个并重新查询，任何偏差、焦点变化或未知样式都中止。重开后再次读回。并列检查 `result.json` 中的 `desktop.reopened_designators_mil`（位号、X、Y、字号、线宽、对齐枚举，最后一项不是长度）和 [CAM 结果](pcb-review.md#cam)。
5. **再次测量。** 修订版三组字形的笔画包络高约 1.262 mm；最小丝印至开窗距离 0.233 mm，无交叠。用 [pcb-layout-design 的 Gerber 工具](https://github.com/studio-edul/pcb-layout-skill/tree/62921624db3dffdb0afa097f6b270f68acde3c4d) 渲染及独立比较，仅顶面丝印有差异，未叠加钻孔的渲染图不作为孔表。上述字高是对该例文本笔画分组的独立复测，不是通用文字识别，也不证明其他字体的可读性。
