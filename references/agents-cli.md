# CLI 与 Agent 接入

如果 Agent 能调用终端，优先试 `eda-wb --json selftest`。如果希望它在新会话里记住复核方法，添加项目指令。如果客户端只开放 MCP 工具，使用本地标准输入输出服务。可以单独选一种，也可以组合使用。

## 安装和自检

从本仓库根目录运行，Python 版本至少 3.10。若系统禁止修改全局 Python，可先创建虚拟环境。Windows PowerShell 用以下命令。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\eda-wb.exe selftest
```

macOS 或 Linux 可用以下命令。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/eda-wb selftest
```

下文使用短命令 `eda-wb`。未激活虚拟环境时，把它替换成上述可执行文件路径。安装后也可用 `easyeda-workbench` 或 `python -m easyeda_workbench`。从源码运行则使用 `python cli.py`。原有 `python scripts/workbench.py` 继续提供 13 个工作台子命令。

| 需要的能力 | 在同一个环境中安装 | 还需要什么 |
|---|---|---|
| 示例、引脚、机械与规则模板 | `python -m pip install .` | 运行时仅 Python 标准库 |
| PCB 几何、铜层与制造包检查 | `python -m pip install ".[pcb]"` | 按命令准备固定版本的外部工具。查看计划用 `eda-wb tools --tools copper` |
| 本地 MCP 服务 | `python -m pip install ".[mcp]"` | 支持启动 stdio 子进程的客户端 |
| 同时安装两项可选依赖 | `python -m pip install ".[pcb,mcp]"` | 不会自动下载嘉立创客户端或连接用户工程 |

安装 Python 包和工具下载需要相应的网络或本地缓存。基础功能可直接从源码离线运行。执行 `eda-wb tools --tools routed format copper` 仅列出计划，只有加 `--apply` 才执行安装。新建草稿需要 Node.js。参阅[工具链和版本](toolchain.md)。

```sh
eda-wb --version
eda-wb --json commands
eda-wb --json selftest
eda-wb examples --dest examples-local
eda-wb mechanics examples-local/mechanics-intent.json examples-local/mechanics-measured.json
eda-wb motion --input examples-local/robobridge/motion-b1.json
```

`examples` 省略 `--dest` 时只列出位置。指定目标时请用新目录。内置自检覆盖四轴基准、定时器冲突、针序调换、间隙不足、mm/mil 等价和插入方向反转。自检成功仅说明这些样例符合预期。

## 项目指令

先用 `eda-wb agent list` 查看标识。在想要使用规则的项目中预览。例如，下面两条命令分别预览和创建 Cursor 规则。

```sh
eda-wb agent init cursor --project .
eda-wb agent init cursor --project . --write
```

第一次写入返回 `created`，内容相同返回 `unchanged`。如果原文件内容不同，返回 `conflict` 和退出码 1，输出的 `content` 可供人工择段合并。命令不会自动追加或覆盖文件，也不会修改全局设置。生成规则不授予工具权限，不会绕过客户端自己的信任和命令审批。若客户端没有把虚拟环境加入 PATH，请在项目规则里把短命令换为已安装的可执行文件路径。

| 标识 | 规则文件与适用范围 | 如何确认 |
|---|---|---|
| `codex` | [Codex 项目指令](https://developers.openai.com/codex/guides/agents-md/) 读取 `AGENTS.md` | 从相应目录开始新会话。检查同目录是否已有 `AGENTS.override.md`。已使用本仓库 Skill 时也可保留原来的工作方式 |
| `claude` | [Claude Code](https://code.claude.com/docs/en/memory) 使用项目根目录的 `CLAUDE.md` | 在项目中检查当前记忆文件，确认指令已载入 |
| `gemini` | [Gemini CLI](https://geminicli.com/docs/cli/gemini-md/) 默认使用 `GEMINI.md` | 确认项目上下文文件名没有被自定义设置替换 |
| `cursor` | [Cursor 项目规则](https://cursor.com/docs/context/rules) 使用 `.cursor/rules/easyeda-workbench.mdc` | 按扩展名关联 EDA 文件，未设置全局常驻。处理其他后缀时可手动附加规则 |
| `copilot` | [GitHub Copilot 仓库指令](https://docs.github.com/en/copilot/how-tos/configure-custom-instructions/add-repository-instructions) 使用 `.github/copilot-instructions.md` | 确认目标客户端已启用仓库指令。云端环境需要另行安装 CLI，无法直接控制本机 EDA |
| `opencode` | [OpenCode](https://opencode.ai/docs/instructions/) 使用 `AGENTS.md` | 已为 Codex 生成同文件时直接复用。检查项目配置发现是否启用 |
| `cline` | [Cline](https://docs.cline.bot/features/cline-rules) 使用 `.clinerules/easyeda-workbench.md` | 在工作区检查对应规则是否启用 |
| `generic` | 生成普通 `AGENTS.md` | 只适用于会加载该文件的客户端。其余工具可手工引用预览文本 |

要确认 Agent 真正调用了工具，可以要求它执行 `eda-wb --json motion --fault gap`，给出 `data.issues`、两只连接器的位号和计算得到的标称间隙。期望结果为 J31/J33、1.40 mm、退出码 1。不要把主动注入的错误报告成用户工程缺陷。

## 终端与 JSON

`eda-wb --json motion` 的输出示例如下。为方便阅读，示例做了换行。终端实际只输出一行 JSON。

```json
{
  "schema": "easyeda-workbench/v1",
  "version": "0.1.0",
  "command": "motion",
  "ok": true,
  "exit_code": 0,
  "data": {
    "passed": true,
    "timer_instances": 8,
    "ports": 16,
    "min_xh_gap_mm": 2.4,
    "issues": []
  },
  "diagnostics": ""
}
```

- `ok` 表示命令退出码为 0。判断工程时还要查看 `data` 中的检查范围和实际结论。比如 `doctor` 成功收集状态时，客户端仍可能离线。
- 对 `motion`、`mechanics` 和 `pins`，退出码 0 表示通过，1 表示存在差异，2 表示输入无效或无法完成检查。其他外部程序的退出码会原样传递。
- 纯文本结果位于 `data.text`。参数解析失败时 `command` 可为 `null`。外部命令的错误输出进入 `diagnostics`。报告可能含本机路径、工程标识或网络名，分享前先审阅。
- 对批处理应使用参数数组并检查返回码。故障样例有意返回 1，开启 `set -e` 的脚本不要直接串联这些命令。

```python
import json
import subprocess

p = subprocess.run(
    ["eda-wb", "--json", "motion", "--fault", "polarity"],
    capture_output=True, text=True, check=False, timeout=30,
)
report = json.loads(p.stdout)
assert report["schema"] == "easyeda-workbench/v1"
assert p.returncode == report["exit_code"] == 1
assert any("PINOUT J33" in issue for issue in report["data"]["issues"])
```

## 本地 MCP

`eda-wb mcp` 为 Agent 提供只读工具。它通过 stdio 与父进程通信，不监听 HTTP 端口。标准输出留给协议，不要给服务加 `--json`。服务进程保持等待是正常行为，通常由客户端启动。工作台使用 [MCP 官方 Python SDK](https://github.com/modelcontextprotocol/python-sdk) 的 1.x 接口。

`eda-wb native --mcp --require-connected` 则用于探测嘉立创专业版桌面桥。只有需要确认编辑器是否连接时才运行它，详见 [V4 联调](native-v4.md)。

### 生成配置片段

```sh
eda-wb agent mcp-config codex
eda-wb agent mcp-config claude
eda-wb agent mcp-config cursor --executable "D:/EDA Tools/.venv/Scripts/eda-wb.exe"
```

输出可合并到客户端现有配置，无需把整个文件替换掉。图形客户端可能看不到终端的 PATH，推荐使用安装了 `[mcp]` 的绝对可执行路径。不要在 `--executable` 中拼接参数。

| 标识 | 配置结构和官方参考 |
|---|---|
| `codex` | [Codex MCP](https://developers.openai.com/codex/mcp/) 使用 TOML 的 `[mcp_servers.easyeda-workbench]`。也可单独执行 `codex mcp add easyeda-workbench -- eda-wb mcp` 注册，执行前先确认使用的配置范围 |
| `claude`、`cursor`、`gemini`、`cline` | 生成 `mcpServers` 对象。分别参照 [Claude Code](https://code.claude.com/docs/en/mcp)、[Cursor](https://cursor.com/docs/context/mcp)、[Gemini CLI](https://geminicli.com/docs/tools/mcp-server/) 和 [Cline](https://docs.cline.bot/mcp/configuring-mcp-servers) 的项目或用户配置 |
| `copilot` | 面向 [VS Code 的 MCP 配置](https://code.visualstudio.com/docs/copilot/reference/mcp-configuration)，使用 `servers` 和 `type=stdio`。其他 Copilot 客户端的能力可能不同 |
| `opencode` | [OpenCode V2](https://opencode.ai/docs/mcp-servers/) 使用 `mcp.servers`，本地命令是数组。旧版按其版本调整 |
| `generic` | 通用 `mcpServers` JSON 片段，需对照目标客户端配置格式 |

### 工具范围

| MCP 工具 | 可检查的内容 |
|---|---|
| `check_motion_example` | 内置 B1 摘录，可传 `fault` 为 `timer`、`polarity`、`gap` |
| `check_motion_data` | 传入 `data` 对象，格式见 [四轴示例](../assets/robobridge/motion-b1.json) |
| `compare_mechanics` | 传入 `intent` 和 `measured` 两个对象，格式见 [目标](../assets/mechanics-intent.json) 与 [测量值](../assets/mechanics-measured.json) |
| `check_pins` | 仅在启动时同时指定文件、PCB 名称或 UUID、已核准的 SHA-256 后提供。调用参数只有 `contract`，例如 `{"J1":{"1":"VIN","2":"GND"}}` |

默认不读取用户 PCB。如确需接入某个已审核的导出版本，先核对文件和目标 PCB，再将客户端配置中的服务参数扩展为以下形式。请替换示例路径和摘要。

```text
eda-wb mcp --source "D:/board/PCB1.epcb2" --pcb PCB1 --expect-sha256 <approved-64-hex-digest>
```

启动时读取一次并校验整份文件。只提供指定 PCB 的内存快照，工具调用不接受文件路径。文件改变后需重新核准摘要并重启服务。接入后 Agent 能查询该快照中的管脚网络，请仅向获准使用这些数据的客户端开放。MCP 返回工具数据和 `passed`，不使用终端的 `exit_code` 外层对象。

## 测试与限制

完整回归还需要 Shapely。在仓库根目录先运行 `python -m pip install ".[pcb,mcp]"`，再执行 `python -B -m unittest discover -s tests`。有 MCP 依赖时会启动实际的测试子进程，使用合成 PCB 验证工具发现、正确与错误输入及固定快照。没有该依赖时跳过 stdio 集成测试。CLI 规则模板和配置片段可以自动测试，各品牌客户端的设置、权限和加载行为还需在目标版本确认。

[回到工作台](../README.md) · [四轴案例](robobridge-g4.md) · [PCB 检查范围](pcb-review.md)
