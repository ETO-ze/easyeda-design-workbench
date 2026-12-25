"""Optional local stdio transport. Tool calls never accept filesystem paths."""

import argparse
import json
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from zipfile import BadZipFile

import check_mechanics
import check_motion
import check_pcb_pins


def create_server(snapshot=None):
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    server = FastMCP("EasyEDA Design Workbench")
    hints = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @server.tool(annotations=hints)
    def check_motion_example(fault: Literal["timer", "polarity", "gap"] | None = None) -> dict[str, Any]:
        """Check the bundled four-axis B1 example, optionally exercising one intentional fault."""
        return check_motion.run_check(fault=fault)

    @server.tool(annotations=hints)
    def check_motion_data(data: dict[str, Any]) -> dict[str, Any]:
        """Check a supplied B1 pin, timer, enable and connector JSON object. No file access."""
        return check_motion.audit(data)

    @server.tool(annotations=hints)
    def compare_mechanics(intent: dict[str, Any], measured: dict[str, Any]) -> dict[str, Any]:
        """Compare two supplied hole/connector JSON objects in a declared coordinate frame."""
        def exact(obj):
            return json.loads(json.dumps(obj, allow_nan=False), parse_float=Decimal, parse_int=Decimal)

        return check_mechanics.compare(exact(intent), exact(measured))

    if snapshot is not None:
        live, sha = snapshot

        @server.tool(annotations=hints)
        def check_pins(contract: dict[str, dict[str, str]]) -> dict[str, Any]:
            """Check selected pad assignments on the one board pinned at server startup."""
            rows = check_pcb_pins.compare(live, contract)
            return {"passed": all(r["result"] == "match" for r in rows), "pins": rows, "input_sha256": sha}

    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--pcb")
    parser.add_argument("--expect-sha256")
    opts = parser.parse_args()
    snapshot = None
    if any(v is not None for v in (opts.source, opts.pcb, opts.expect_sha256)):
        if not (opts.source and opts.pcb and opts.expect_sha256):
            parser.error("board access requires --source, --pcb and --expect-sha256 together")
        try:
            text, sha = check_pcb_pins.source_snapshot(opts.source, opts.expect_sha256)
            _, live = check_pcb_pins.select_board(text, opts.pcb)
            snapshot = live, sha
        except (OSError, BadZipFile, ValueError, TypeError, AttributeError, RuntimeError, OverflowError) as exc:
            parser.exit(2, f"Cannot pin board: {exc}\n")
    try:
        server = create_server(snapshot)
    except ImportError as exc:
        parser.exit(2, f"Install the optional [mcp] extra in this environment: {exc}\n")
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
