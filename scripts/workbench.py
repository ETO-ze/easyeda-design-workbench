"""One command for environment, draft creation, design intent, and copper checks."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
ENGINE = "eprj3-v1.36.1"
COPPER = "easyeda-pcb-design-bc3c736"


def add_shell_size_options(parser):
    parser.add_argument("parts", type=Path, nargs="+", help="ASCII/binary shell STLs in the same assembled frame")
    parser.add_argument("--unit", choices=("mm",), required=True, help="declare STL coordinate units")
    parser.add_argument("--expected-mm", nargs=3, metavar=("X", "Y", "Z"), required=True,
                        help="positive target outer spans on the export axes")
    parser.add_argument("--tolerance-mm", required=True, help="absolute, inclusive per-axis tolerance")


def make_parser(prog=None):
    parser = argparse.ArgumentParser(prog=prog, description=__doc__)
    root = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    parser.add_argument("--tools-dir", type=Path, default=root / "easyeda-tools")
    sub = parser.add_subparsers(dest="action", required=True)
    doctor = sub.add_parser("doctor", help="read-only environment snapshot; no project edits")
    doctor.add_argument("--port", type=int, default=49620, help="Gateway port 49620-49629")
    native = sub.add_parser("native", help="read-only V4 CLI and optional stdio MCP diagnostics")
    native.add_argument("--exe", type=Path, help="trusted absolute desktop executable (not an installer)")
    native.add_argument("--mcp", action="store_true", help="initialize MCP stdio and call doctor")
    native.add_argument("--session", help="verify exact live session with --project")
    native.add_argument("--project", type=Path, help="absolute project file for --session")
    native.add_argument("--inspect", action="store_true", help="read focused document identity; no tab switching")
    native.add_argument("--drc", choices=("pcb", "sch"), help="strict gate and details for an explicit --document")
    native.add_argument("--document", help="pinned focused document UUID for --drc")
    native.add_argument("--show-paths", action="store_true", help="include personal project paths and titles")
    native.add_argument("--require-connected", action="store_true", help="fail if bridge is offline")
    native.add_argument("--source", type=Path, nargs="+", help="also check complete V4 source files")
    indicator = sub.add_parser("indicator", help="create a new routed regression fixture only")
    indicator.add_argument("dest", type=Path)
    indicator.add_argument("--exercise-client", action="store_true",
                           help="open, sync, save, reopen and check a Gerber export of only the new sample")
    indicator.add_argument("--exe", type=Path, help="trusted absolute V4.1.128 executable")
    context = sub.add_parser("context", help="read current project and document IDs from a pinned Gateway window")
    context.add_argument("--port", type=int, default=49620)
    context.add_argument("--window", help="exact window ID; required to disambiguate multiple windows")
    demo = sub.add_parser("draft", help="build a new placed-only V4 project directory")
    demo.add_argument("dest", type=Path, help="fresh directory that does not already exist")
    demo.add_argument("--design", type=Path, help="design.json (default: official blink fixture)")
    pins = sub.add_parser("pins", help="compare expected electrical names on selected PCB pads")
    pins.add_argument("source", type=Path, help="EPRU/ZIP/.epro2 backup or complete V4 .epcb2")
    pins.add_argument("contract", type=Path)
    pins.add_argument("--pcb", required=True, help="board UUID or unique board name")
    review = sub.add_parser("review", help="screen supported two-layer source geometry against explicit rules")
    review.add_argument("source", type=Path, help="EPRU/ZIP/.epro2 backup or .epcb2")
    review.add_argument("--pcb", required=True, help="exact PCB UUID or unique title")
    review.add_argument("--rules", type=Path, required=True, help="explicit rule profile with units")
    review.add_argument("--contract", type=Path, help="also compare independent designator → pin → net intent")
    review.add_argument("--prepare-fab", type=Path, help="new directory for unconfirmed geometry/pad templates")
    motion = sub.add_parser("motion", help="check the RoboBridge B1 four-axis example offline")
    motion_source = motion.add_mutually_exclusive_group()
    motion_source.add_argument("--input", type=Path, help="JSON using the B1 case schema")
    motion_source.add_argument("--fault", choices=("timer", "polarity", "gap"))
    mech = sub.add_parser("mechanics", help="compare measured mechanical features against intent")
    mech.add_argument("intent", type=Path)
    mech.add_argument("measured", type=Path)
    shell = sub.add_parser("shell-size", help="check the assembled outer envelope of native shell STLs")
    add_shell_size_options(shell)
    cop = sub.add_parser("copper", help="test supported two-layer Gerber copper with independent expected pads")
    cop.add_argument("fab", type=Path)
    cop.add_argument("expected", type=Path)
    cop.add_argument("--out", type=Path, required=True, help="new report path")
    fab = sub.add_parser("fab", help="cross-check a real two-layer export against geometry and copper intent")
    fab.add_argument("archive", type=Path)
    fab.add_argument("--geometry", type=Path, required=True, help="outline and hole expectations")
    fab.add_argument("--pads", type=Path, required=True, help="independent physical pad map")
    fab.add_argument("--contract", type=Path, help="also check selected schematic pin intent")
    fab.add_argument("--out-dir", type=Path, required=True, help="new report directory")
    cam = sub.add_parser("cam", help="screen EasyEDA Gerber copper/edges, cutouts and silk/mask")
    cam.add_argument("archive", type=Path)
    cam.add_argument("--edge-mm", type=float, required=True, help="minimum copper to routed GKO centerline")
    cam.add_argument("--silk-gap-mm", type=float, required=True, help="minimum ink to mask opening distance")
    cam.add_argument("--stroke-mm", type=float, required=True, help="minimum drawn ink stroke")
    for command in (pins, review, fab, cam):
        command.add_argument("--expect-sha256", action="append", help="approved SHA-256 of the entire source or Gerber ZIP")
    return parser, sub


def run(argv=None):
    parser, _ = make_parser()
    args = parser.parse_args(argv)
    expected = getattr(args, "expect_sha256", None)
    if expected:
        if len(expected) != 1:
            parser.error("supply exactly one --expect-sha256 for this input")
        expected = expected[0]
    tools = args.tools_dir.resolve()
    py = [sys.executable, "-B"]
    if args.action in {"native", "indicator", "fab", "cam"}:
        try:
            if args.action == "cam":
                from cam_review import screen
                result = screen(tools, args.archive, args.edge_mm, args.silk_gap_mm, args.stroke_mm,
                                expected=expected)
                print(json.dumps(result, indent=2, allow_nan=False))
                return 0 if result["passed"] else 1
            if args.action == "fab":
                from fab_review import audit
                result = audit(tools, args.archive, args.geometry, args.pads, args.out_dir, args.contract,
                               expected=expected)
                print(json.dumps(result, indent=2))
                return 0 if result["passed"] else 1
            if args.action == "native":
                from native_client import diagnose
                return diagnose(args)
            from indicator import build
            return build(args, tools)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError) as exc:
            parser.exit(2, f"Check stopped: {exc}\n")
    if args.action == "doctor":
        cmd = py + [HERE / "probe_workbench.py", "--tools-dir", tools, "--port", str(args.port)]
    elif args.action == "context":
        cmd = py + [HERE / "read_context.py", "--port", str(args.port)]
        if args.window is not None:
            cmd += ["--window", args.window]
    elif args.action == "review":
        cmd = py + [HERE / "review_pcb.py", args.source, "--pcb", args.pcb, "--rules", args.rules]
        if args.contract is not None:
            cmd += ["--contract", args.contract]
        if args.prepare_fab is not None:
            cmd += ["--prepare-fab", args.prepare_fab]
        if expected is not None:
            cmd += ["--expect-sha256", expected]
    elif args.action == "pins":
        cmd = py + [HERE / "check_pcb_pins.py", args.source, args.contract, "--pcb", args.pcb]
        if expected is not None:
            cmd += ["--expect-sha256", expected]
    elif args.action == "motion":
        cmd = py + [HERE / "check_motion.py"]
        if args.input:
            cmd += ["--input", args.input.resolve()]
        if args.fault:
            cmd += ["--fault", args.fault]
    elif args.action == "mechanics":
        cmd = py + [HERE / "check_mechanics.py", args.intent, args.measured]
    elif args.action == "shell-size":
        cmd = py + [HERE / "check_shell_size.py", "--unit", args.unit, "--expected-mm", *args.expected_mm,
                    "--tolerance-mm", args.tolerance_mm, "--", *args.parts]
    elif args.action == "draft":
        engine = tools / ENGINE
        script = engine / "scripts/make-board.js"
        design = args.design or engine / "examples/designs/blink.json"
        node = shutil.which("node")
        if not node or not script.is_file() or not design.is_file():
            parser.error("draft requires Node, the pinned eprj3 engine, and a readable design input; run doctor")
        if args.dest.exists() or args.dest.is_symlink():
            parser.error("draft destination already exists; use a fresh directory")
        cmd = [node, script, "--design", design.resolve(), "--dir", args.dest.resolve()]
    else:
        script = tools / COPPER / "scripts/check_copper_connectivity.py"
        if not script.is_file():
            parser.error("copper engine missing; see scripts/install_tools.py")
        if not args.fab.is_file() or not args.expected.is_file():
            parser.error("expected an existing Gerber ZIP and independent pad map JSON")
        if args.out.exists() or args.out.is_symlink():
            parser.error("report path already exists; use a fresh report name")
        cmd = py + [script, args.fab, "--expected", args.expected, "--out", args.out]
    try:
        return subprocess.run([str(item) for item in cmd], check=False).returncode
    except OSError as exc:
        parser.exit(2, f"Cannot launch check: {exc}\n")


if __name__ == "__main__":
    sys.exit(run())
