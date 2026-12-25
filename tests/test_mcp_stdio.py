"""Optional SDK test: launch a real stdio subprocess on an isolated synthetic fixture."""
import asyncio
import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

from test_pcb_pins import board

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(importlib.util.find_spec("mcp"), "install the mcp extra to run the stdio integration")
class StdioTest(unittest.TestCase):
    def test_stdio_tools(self):
        asyncio.run(asyncio.wait_for(self.exercise(), 50))

    async def exercise(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with tempfile.TemporaryDirectory() as temp:
            asset = ROOT / "assets"
            src = Path(temp) / "case.epcb2"
            src.write_text("\n".join(board()), encoding="utf-8")
            digest = hashlib.sha256(src.read_bytes()).hexdigest()
            for pinned in (False, True):
                args = ["-B", str(ROOT / "cli.py"), "mcp"]
                if pinned:
                    args += ["--source", str(src), "--pcb", "Main", "--expect-sha256", digest]
                spec = StdioServerParameters(command=sys.executable, args=args)
                async with stdio_client(spec) as streams:
                    async with ClientSession(*streams) as session:
                        await session.initialize()
                        tools = (await session.list_tools()).tools
                        self.assertEqual(len(tools), 4 if pinned else 3)
                        self.assertTrue(all(t.annotations.readOnlyHint for t in tools))
                        self.assertEqual("check_pins" in {t.name for t in tools}, pinned)
                        result = await session.call_tool("check_motion_example", {"fault": "gap"})
                        self.assertFalse(result.isError)
                        self.assertEqual(result.structuredContent["min_xh_gap_mm"], 1.4)
                        motion = json.loads((asset / "robobridge/motion-b1.json").read_text(encoding="utf-8"))
                        result = await session.call_tool("check_motion_data", {"data": motion})
                        self.assertTrue(result.structuredContent["passed"])
                        pair = {n: json.loads((asset / f"mechanics-{n}.json").read_text(encoding="utf-8"))
                                for n in ("intent", "measured")}
                        result = await session.call_tool("compare_mechanics", pair)
                        self.assertTrue(result.structuredContent["passed"])
                        if pinned:
                            # Tool calls use the pinned startup snapshot, never reopen a changed or new path.
                            src.write_text("\n".join(board(net="VCC")), encoding="utf-8")
                            result = await session.call_tool("check_pins", {"contract": {"J1": {"1": "GND"}}})
                            self.assertTrue(result.structuredContent["passed"])
                            self.assertEqual(result.structuredContent["input_sha256"], digest)


if __name__ == "__main__":
    unittest.main()
