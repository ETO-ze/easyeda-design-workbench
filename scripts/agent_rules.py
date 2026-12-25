"""Project-level instruction templates. Preview by default, create new files only."""

import json
import os
import stat
from pathlib import Path


PROFILES = {
    "codex": ("Codex", "AGENTS.md"),
    "claude": ("Claude Code", "CLAUDE.md"),
    "gemini": ("Gemini CLI", "GEMINI.md"),
    "cursor": ("Cursor", ".cursor/rules/easyeda-workbench.mdc"),
    "copilot": ("GitHub Copilot", ".github/copilot-instructions.md"),
    "opencode": ("OpenCode", "AGENTS.md"),
    "cline": ("Cline", ".clinerules/easyeda-workbench.md"),
    "generic": ("AGENTS.md", "AGENTS.md"),
}

GUIDE = """## EasyEDA Pro PCB checks

For EasyEDA Pro board work, use the installed `eda-wb` CLI from the project directory.

- Start with `eda-wb --json commands`. Run `eda-wb --json selftest` to check the installation offline.
- Treat examples as tool tests only. For a user board, identify the exact revision and PCB. Check pads against an independent pin contract with `eda-wb --json pins BOARD.epcb2 CONTRACT.json --pcb PCB1 --expect-sha256 SHA256`. Substitute actual, verified values.
- For mounting holes and connector orientation, use `eda-wb --json mechanics INTENT.json MEASURED.json`. Confirm the measurement frame and units.
- Use `data` and `exit_code` to separate findings from invalid input. Report the checked revision, evidence, unresolved issues and physical tests still needed. A successful command alone does not prove board operation.
- Stay read-only for reviews. Respect the requested scope before installing tools, modifying a project, starting a desktop session, or sharing files. Do not send board files or logs to third parties without authorization.
"""

CURSOR = """---
description: Review EasyEDA Pro board revisions, pin contracts and mechanical measurements
globs: "**/*.{epcb2,esch2,eprj3,epro2}"
alwaysApply: false
---

"""


def listing():
    return [{"id": key, "agent": name, "file": filename} for key, (name, filename) in PROFILES.items()]


def is_link(path):
    info = path.lstat()
    # Junctions on Windows can redirect a directory just like a symlink.
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0)
                                              & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def prepare(profile, project, write):
    """Never merge into an existing document or follow a redirected rules directory."""
    root = project.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("project must be an existing directory")
    name, relative = PROFILES[profile]
    target = root / relative
    content = (CURSOR if profile == "cursor" else "") + GUIDE
    result = {"agent": name, "file": relative, "status": "preview", "content": content}
    folder = root
    for part in Path(relative).parts[:-1]:
        folder = folder / part
        if os.path.lexists(folder):
            if is_link(folder) or not folder.is_dir():
                raise ValueError(f"refusing redirected or invalid directory: {part}")
        elif write:
            folder.mkdir()
    if os.path.lexists(target):
        if is_link(target) or not target.is_file():
            raise ValueError(f"refusing redirected or non-regular file: {relative}")
        equal = target.stat().st_size <= len(content.encode("utf-8")) * 2 and (
            target.read_bytes().replace(b"\r\n", b"\n") == content.encode("utf-8")
        )
        result["status"] = "unchanged" if equal else "conflict"
        result["written"] = False
        return result
    if write:
        with target.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
        result["status"] = "created"
    result["written"] = write
    return result


def mcp_config(profile, executable):
    """Print a mergeable snippet, never edit user or project MCP settings."""
    if not executable.strip() or any(ord(char) < 32 or ord(char) == 127 for char in executable):
        raise ValueError("provide an executable name or path without control characters")
    args = ["mcp"]
    key = "easyeda-workbench"
    if profile == "codex":
        content = (f"[mcp_servers.{key}]\ncommand = " + json.dumps(executable, ensure_ascii=False)
                   + '\nargs = ["mcp"]\n')
        return {"format": "toml", "content": content}
    command = {"command": executable, "args": args}
    if profile == "opencode":
        config = {"mcp": {"servers": {key: {"type": "local", "command": [executable, *args]}}}}
    elif profile == "copilot":
        config = {"servers": {key: {"type": "stdio", **command}}}
    else:
        config = {"mcpServers": {key: command}}
    return {"format": "json", "content": json.dumps(config, ensure_ascii=False, indent=2) + "\n"}
