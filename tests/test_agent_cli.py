"""Exercise a checkout from arbitrary working directories, with no GUI or network."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_pcb_pins import board

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "cli.py"


class AgentCliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="eda wb ")
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)

    def cli(self, *args, code=0):
        result = subprocess.run([sys.executable, "-B", CLI, "--json", *args], cwd=self.cwd,
                                capture_output=True, encoding="utf-8", timeout=30, check=False)
        self.assertEqual(result.returncode, code, (result.stdout[-400:], result.stderr))
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(result.stdout.splitlines()), 1)
        obj = json.loads(result.stdout)
        self.assertEqual(obj["schema"], "easyeda-workbench/v1")
        self.assertEqual(obj["exit_code"], code)
        self.assertEqual(obj["ok"], not code)
        return obj

    def test_catalog_and_version(self):
        commands = {v["name"]: v for v in self.cli("commands")["data"]}
        self.assertTrue({"native", "pins", "review", "cam", "motion", "agent", "mcp"} <= commands.keys())
        self.assertIn("--expect-sha256", commands["pins"]["usage"])
        self.assertIn("--apply", commands["tools"]["effect"])
        self.assertIn("eda-wb", self.cli("--version")["data"]["text"])
        self.assertIn("usage:", self.cli("--help")["data"]["text"])
        self.assertIn("usage:", self.cli("bogus", code=2)["diagnostics"])

    def test_selftest_and_child_failures(self):
        self.assertEqual(len(self.cli("selftest")["data"]["checks"]), 6)
        self.assertTrue(self.cli("motion")["data"]["passed"])
        self.assertFalse(self.cli("motion", "--fault", "timer", code=1)["data"]["passed"])
        self.assertTrue(self.cli("motion", "--input", "missing.json", code=2)["diagnostics"])
        self.assertFalse(any(self.cwd.iterdir()))

    def test_pins_digest_and_wrong_net(self):
        source = self.cwd / "sub board.epcb2"
        contract = self.cwd / "expected.json"
        source.write_text("\n".join(board()), encoding="utf-8")
        contract.write_text('{"J1": {"1": "5V"}}')
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        args = ["pins", source, contract, "--pcb", "Main", "--expect-sha256"]
        result = self.cli(*args, digest, code=1)
        self.assertEqual(result["data"]["pins"][0]["result"], "wrong-net")
        result = self.cli(*args, "0" * 64, code=2)
        self.assertIsNone(result["data"])
        self.assertIn("SHA-256", result["diagnostics"])

    def test_all_rule_locations_and_preview(self):
        profiles = self.cli("agent", "list")["data"]
        self.assertEqual(len(profiles), 8)
        for profile in profiles:
            with self.subTest(profile=profile["id"]):
                project = self.cwd / profile["id"]
                project.mkdir()
                cmd = ["agent", "init", profile["id"], "--project", project]
                data = self.cli(*cmd)["data"]
                self.assertEqual(data["status"], "preview")
                self.assertEqual(list(project.iterdir()), [])
                saved = self.cli(*cmd, "--write")["data"]
                path = project / profile["file"]
                self.assertEqual(saved["status"], "created")
                self.assertEqual(data["content"], path.read_text(encoding="utf-8"))
                self.assertEqual(self.cli(*cmd, "--write")["data"]["status"], "unchanged")
                if profile["id"] == "cursor":
                    self.assertTrue(data["content"].startswith("---\n"))
                    self.assertIn("alwaysApply: false", data["content"])

    def test_existing_preferences_are_never_replaced(self):
        existing = self.cwd / "AGENTS.md"
        original = b"keep my rules\r\n"
        existing.write_bytes(original)
        result = self.cli("agent", "init", "codex", "--write", code=1)
        self.assertEqual(result["data"]["status"], "conflict")
        self.assertEqual(existing.read_bytes(), original)

    def test_redirected_rules_directory_is_refused(self):
        elsewhere = self.cwd / "other"
        elsewhere.mkdir()
        try:
            os.symlink(elsewhere, self.cwd / ".cursor", target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"cannot create a directory symlink: {exc}")
        self.cli("agent", "init", "cursor", "--write", code=2)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_mcp_snippets_are_data_only(self):
        executable = r"C:\EDA tools\eda-wb.exe"
        for profile in self.cli("agent", "list")["data"]:
            name = profile["id"]
            data = self.cli("agent", "mcp-config", name, "--executable", executable)["data"]
            if name == "codex":
                self.assertIn("[mcp_servers.easyeda-workbench]", data["content"])
                self.assertIn(json.dumps(executable), data["content"])
                continue
            obj = json.loads(data["content"])
            if name == "opencode":
                self.assertEqual(obj["mcp"]["servers"]["easyeda-workbench"]["command"], [executable, "mcp"])
            else:
                server = obj["servers" if name == "copilot" else "mcpServers"]["easyeda-workbench"]
                self.assertEqual((server["command"], server["args"]), (executable, ["mcp"]))
        self.assertEqual(list(self.cwd.iterdir()), [])

    def test_examples_are_exported_once(self):
        result = self.cli("examples", "--dest", "fixtures")
        self.assertIn("robobridge/motion-b1.json", result["data"]["files"])
        self.cli("examples", "--dest", "fixtures", code=2)
        data = self.cli("mechanics", "fixtures/mechanics-intent.json", "fixtures/mechanics-measured.json")
        self.assertTrue(data["data"]["passed"])

    def test_tools_plan_respects_both_tools_dir_positions(self):
        for opts in (["--tools-dir", "custom", "tools"], ["tools", "--tools-dir", "custom"]):
            result = self.cli(*opts, "--tools", "routed")
            self.assertIn("custom", result["data"]["text"])
            self.assertIn("DRY RUN", result["data"]["text"])
        self.assertFalse((self.cwd / "custom").exists())

    def test_stdio_never_receives_json_wrappers(self):
        err = self.cli("mcp", code=2)["diagnostics"]
        self.assertIn("MCP protocol", err)
        result = subprocess.run([sys.executable, "-B", CLI, "mcp", "--source", "board.epcb2"],
                                capture_output=True, encoding="utf-8", cwd=self.cwd, timeout=15, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(result.stdout)
        self.assertIn("--expect-sha256", result.stderr)


if __name__ == "__main__":
    unittest.main()
