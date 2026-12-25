"""Portable entry point for humans, shell agents and an optional stdio MCP server."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

if __package__:
    from .scripts import agent_rules, check_mechanics, check_motion, install_tools, workbench
else:  # python cli.py from a checkout
    from scripts import agent_rules, check_mechanics, check_motion, install_tools, workbench


VERSION = "0.1.0"
ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT / "scripts"
ASSETS = ROOT / "assets"
SCHEMA = "easyeda-workbench/v1"
EFFECTS = {
    "doctor": "local-probe", "context": "gateway-read", "native": "desktop-read",
    "indicator": "create example, optionally sync and save it with --exercise-client",
    "draft": "create-project", "copper": "create-report", "fab": "create-reports",
    "review": "read, optionally create templates with --prepare-fab", "tools": "plan, install with --apply",
    "agent": "preview, create a new rules file with init --write",
    "examples": "list, create a new directory with --dest", "mcp": "read-only stdio server",
}


def build_parser():
    parser, sub = workbench.make_parser(prog="eda-wb")
    parser.description = __doc__
    parser.add_argument("--version", action="version", version=f"eda-wb {VERSION}")
    parser.add_argument("--json", action="store_true", help="emit one versioned result, except for stdio MCP")
    sub.add_parser("commands", help="list commands, usage and possible side effects")
    sub.add_parser("selftest", help="run six offline positive and negative checks")
    ex = sub.add_parser("examples", help="locate the included JSON examples or export to a new directory")
    ex.add_argument("--dest", type=Path, help="fresh destination for a working copy")
    agent = sub.add_parser("agent", help="preview or create project instructions for a coding agent")
    act = agent.add_subparsers(dest="agent_action", required=True)
    act.add_parser("list", help="show supported agent profiles and project-relative paths")
    config = act.add_parser("mcp-config", help="print a local stdio config snippet without writing files")
    config.add_argument("profile", choices=list(agent_rules.PROFILES))
    config.add_argument("--executable", default="eda-wb", help="installed command or absolute executable path")
    init = act.add_parser("init", help="preview instructions and preserve existing files")
    init.add_argument("profile", choices=list(agent_rules.PROFILES))
    init.add_argument("--project", type=Path, default=Path("."), help="existing target project root")
    init.add_argument("--write", action="store_true", help="create only if the file does not exist")
    tools = sub.add_parser("tools", help="print optional tool installation plan, install only with --apply")
    install_tools.add_arguments(tools, inherit_tools_dir=True)
    mcp = sub.add_parser("mcp", help="start the optional read-only local stdio server")
    for opt in ("source", "pcb", "expect-sha256"):
        mcp.add_argument("--" + opt, action="append", help="part of the optional pinned board selection")
    return parser, sub


def selftest():
    cases = {"motion": check_motion.run_check()["passed"]}
    for fault, reason in (("timer", "TIMER TIM15"), ("polarity", "PINOUT J33"), ("gap", "GAP J31/J33")):
        result = check_motion.run_check(fault=fault)
        cases[fault] = not result["passed"] and any(issue.startswith(reason) for issue in result["issues"])
    intent, actual = (check_mechanics.read_json(ASSETS / f"mechanics-{s}.json") for s in ("intent", "measured"))
    cases["unit_conversion"] = check_mechanics.compare(intent, actual)["passed"]
    actual["interfaces"]["J1"]["insertion"] = "-x"
    cases["reversed_connector"] = not check_mechanics.compare(intent, actual)["passed"]
    return {"passed": all(cases.values()), "checks": cases, "scope": "offline fixtures only"}


def examples(dest):
    paths = sorted(ASSETS.glob("*.json")) + [check_motion.SAMPLE]
    base = ASSETS
    if dest is not None:
        base = dest.expanduser().absolute()
        base.mkdir(exist_ok=False)
        for source in paths:
            target = base / source.relative_to(ASSETS)
            target.parent.mkdir(exist_ok=True, parents=True)
            with source.open("rb") as inp, target.open("xb") as out:
                shutil.copyfileobj(inp, out)
    return {"directory": str(base), "files": [p.relative_to(ASSETS).as_posix() for p in paths],
            "written": dest is not None}


def commands(sub):
    # Derive usage from the actual parsers so legacy options stay discoverable.
    return [{"name": name, "effect": EFFECTS.get(name, "read"),
             "usage": " ".join(p.format_usage().strip().split())} for name, p in sub.choices.items()]


def child(script, args, machine):
    flags = {"capture_output": True} if machine else {}
    env = dict(os.environ, PYTHONIOENCODING="utf-8") if machine else None
    proc = subprocess.run([sys.executable, "-B", str(SCRIPTS / script), *args],
                          check=False, env=env, **flags)
    if not machine:
        return proc.returncode, None
    raw = proc.stdout.decode("utf-8", "replace").strip()
    if proc.stderr:
        print(proc.stderr.decode("utf-8", "replace").rstrip(), file=sys.stderr)
    try:
        data = json.loads(raw) if raw else None
        # Reject NaN/Infinity even when produced by a downstream tool.
        json.dumps(data, allow_nan=False)
    except (ValueError, RecursionError):
        data = {"text": raw}
    return proc.returncode, data


def dispatch(argv, machine, state):
    parser, sub = build_parser()
    if not argv:
        parser.print_help()
        return 0, None
    args = parser.parse_args(argv)
    name = state["command"] = args.action
    if name == "commands":
        return 0, commands(sub)
    if name == "selftest":
        data = selftest()
        return (0 if data["passed"] else 1), data
    if name == "examples":
        return 0, examples(args.dest)
    if name == "agent":
        if args.agent_action == "list":
            return 0, agent_rules.listing()
        if args.agent_action == "mcp-config":
            return 0, agent_rules.mcp_config(args.profile, args.executable)
        data = agent_rules.prepare(args.profile, args.project, args.write)
        return (1 if data["status"] == "conflict" else 0), data
    if name == "tools":
        params = ["--tools", *args.tools, "--tools-dir", str(args.tools_dir)]
        if args.archive_dir:
            params.extend(["--archive-dir", str(args.archive_dir)])
        if args.apply:
            params.append("--apply")
        return child("install_tools.py", params, machine)
    if name == "mcp":
        if machine:
            parser.error("standard output belongs to the MCP protocol; remove --json")
        selected = [args.source, args.pcb, args.expect_sha256]
        if any(selected) and not all(v and len(v) == 1 and v[0].strip() for v in selected):
            parser.error("use --source, --pcb, --expect-sha256 exactly once each, or omit all three")
        params = (["--source", args.source[0], "--pcb", args.pcb[0], "--expect-sha256",
                   args.expect_sha256[0]] if any(selected) else [])
        return child("mcp_server.py", params, False)
    return child("workbench.py", argv, machine)


def run(argv, machine, state):
    try:
        return dispatch(argv, machine, state)
    except SystemExit as exc:
        return int(exc.code or 0), None
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print(f"Cannot run check: {exc}", file=sys.stderr)
        return 2, None


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    state = {"command": None}
    boundary = args.index("--") if "--" in args else len(args)
    if "--json" not in args[:boundary]:
        code, data = run(args, False, state)
        if state["command"] == "agent" and isinstance(data, dict):
            if "status" in data:
                print(f"{data['status']}  {data['file']}\n")
            print(data["content"], end="")
        elif data is not None:
            print(json.dumps(data, indent=2, ensure_ascii=True, allow_nan=False))
        return code
    filtered = [a for a in args[:boundary] if a != "--json"] + args[boundary:]
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code, data = run(filtered, True, state)
    if data is None and out.getvalue():
        data = {"text": out.getvalue().strip()}
    envelope = {"schema": SCHEMA, "version": VERSION, "command": state["command"],
                "ok": code == 0, "exit_code": code, "data": data, "diagnostics": err.getvalue().strip()}
    print(json.dumps(envelope, ensure_ascii=True, allow_nan=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
