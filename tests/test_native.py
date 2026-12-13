import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import native_client as nc


class NativeTests(unittest.TestCase):
    def test_doctor_rejects_malformed_connectivity_and_hidden_bridge_mismatch(self):
        class Bridge:
            version = (4, 1, 128)
            def call(self, *args):
                if args != ("doctor",):
                    raise AssertionError("unexpected session action")
                return {"connected": self.flag, "versionMatch": True, "bridgeVersion": "4.1.70"}
        cl = Bridge()
        cl.flag = "false"
        with self.assertRaises(ValueError):
            nc.status(cl)
        cl.flag = True
        self.assertFalse(nc.status(cl)["ready"])
        with self.assertRaises(ValueError):
            nc.value_of({"ok": False, "error": "unexpected"})
        with self.assertRaises(TimeoutError):
            nc.value_of({"ok": False, "error": {"code": "REQUEST_TIMEOUT"}})

    def test_desktop_version_not_a_random_number_from_help(self):
        self.assertEqual(nc.version("JLCEDA Pro 4.1.128.eafc08c8\nUsage:\n x"), (4, 1, 128))
        for wrong in ["tools 4.2.2", "EasyEDA Pro 3.2.91", "JLCEDA Pro 4.1.69", ""]:
            with self.assertRaises(ValueError):
                nc.version(wrong)

    def test_outer_success_with_business_failure_is_not_a_pass(self):
        for envelope in [{"ok": 1, "value": True}, {"ok": False, "value": True},
                         {"ok": True, "value": {"ok": False}}, {"ok": True}]:
            with self.assertRaises(ValueError):
                nc.value_of(envelope)
        self.assertIs(nc.value_of({"ok": True, "value": False}), False)

    def test_disconnected_not_probed_as_an_open_editor(self):
        class Offline:
            def call(self, *args):
                if args != ("doctor",):
                    raise AssertionError("a disconnected client must not be invoked again")
                return {"connected": False, "bridgeVersion": None, "versionMatch": None}
        result = nc.status(Offline())
        self.assertFalse(result["connected"])
        self.assertEqual(result["sessions"], [])
        self.assertFalse(result["ready"])

    def test_stale_or_mismatched_sessions_are_not_selected(self):
        with TemporaryDirectory() as temp:
            project = Path(temp) / "a.eprj3"
            project.touch()
            expected = dict(status="alive", sessionId="abc", origin="cli", path=str(project), headless=True)
            self.assertEqual(nc.select([expected], "abc", project, owned=True), expected)
            self.assertEqual(nc.select([{**expected, "origin": "user"}], "abc", project)["origin"], "user")
            for rows in [[], [expected, expected], *[[{**expected, **diff}] for diff in (
                {"status": "closed"}, {"sessionId": "other"}, {"origin": "user"},
                {"headless": False}, {"path": str(project.parent / "b.eprj3")}, {"path": project.name})]]:
                with self.subTest(rows=rows), self.assertRaises(ValueError):
                    nc.select(rows, "abc", project, owned=True)

    def test_drc_requires_boolean_and_unambiguous_verbose_list(self):
        self.assertTrue(nc.drc_passed({"gate": True, "details": []}))
        for report in [{"gate": True}, {"gate": True, "details": True},
                       {"gate": 1, "details": []}, {"gate": False, "details": []},
                       {"gate": True, "details": [{"list": [{"list": [1, 2]}]}]}]:
            self.assertFalse(nc.drc_passed(report))

    def test_pinned_digest_and_explicit_absolute_client_only(self):
        with TemporaryDirectory() as temp:
            fake = Path(temp) / "lceda-pro.exe"
            fake.write_bytes(b"not a client")
            with self.assertRaises(ValueError):
                nc.resolve_exe(Path("lceda-pro.exe"))
            with self.assertRaises(ValueError):
                nc.resolve_exe(fake, "0" * 64)

    def test_no_program_supplied_by_a_project(self):
        with TemporaryDirectory() as temp:
            result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/workbench.py"),
                                     "native", "--exe", "./lceda-pro.exe"], cwd=temp,
                                    capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("absolute", result.stderr)

    def test_three_tool_stdio_dialect_and_bad_envelopes(self):
        tools = [{"name": "lceda-pro." + x} for x in ("help", "discover", "call")]
        reply = {"isError": False, "content": [
            {"type": "text", "text": json.dumps({"ok": True, "path": "doctor", "data": {"connected": False}})}]}
        self.assertEqual(nc.mcp_doctor_tool(tools), "lceda-pro.call")
        self.assertEqual(nc.mcp_doctor_result(reply), {"connected": False})
        with self.assertRaises(ValueError):
            nc.mcp_doctor_tool(tools + [{"name": "other.call"}])
        for bad in [dict(reply, isError=True), {"content": []},
                    {"content": [{"type": "text", "text": json.dumps({"ok": False, "data": {}})}]},
                    {"content": [{"type": "text", "text": json.dumps({"ok": True, "path": "mode", "data": {}})}]}]:
            with self.assertRaises(ValueError):
                nc.mcp_doctor_result(bad)

    def test_mismatch_prevents_session_calls(self):
        class WrongVersion:
            def call(self, *args):
                if args != ("doctor",):
                    raise AssertionError("unexpected session call")
                return {"connected": True, "bridgeVersion": "4.1.80", "versionMatch": False}
        self.assertFalse(nc.status(WrongVersion())["ready"])
