import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/workbench.py"
sys.path.insert(0, str(CLI.parent))


class IndicatorTests(unittest.TestCase):
    def test_shifted_land_reversed_polarity_and_unplanned_segment(self):
        from indicator_client import verify_geometry
        import copy
        original = {
            "components": [
                ["D1", 460, 280, 180, 1],
                ["J1", 100, 230, 0, 1],
                ["R1", 280, 280, 0, 1],
            ],
            "pads": [
                ["1", "ANODE", 428.9, 280, 1, 180, None, ["RECT", 33.5, 37.4, 0]],
                ["1", "IN", 100, 280, 12, 0, ["ROUND", 42], ["ELLIPSE", 76, 76]],
                ["1", "IN", 250.3, 280, 1, 0, None, ["RECT", 31.8, 34, 0]],
                ["2", "ANODE", 309.7, 280, 1, 0, None, ["RECT", 31.8, 34, 0]],
                ["2", "GND", 100, 180, 12, 0, ["ROUND", 42], ["ELLIPSE", 76, 76]],
                ["2", "GND", 491.1, 280, 1, 180, None, ["RECT", 33.5, 37.4, 0]],
            ],
            "lines": [
                ["ANODE", 1, 309.66, 280, 428.9, 280, 12],
                ["GND", 1, 491.1, 280, 530, 241.1, 16],
                ["GND", 2, 510, 180, 100, 180, 16],
                ["GND", 2, 530, 200, 510, 180, 16],
                ["GND", 2, 530, 241.1, 530, 200, 16],
                ["IN", 1, 100, 280, 250.34, 280, 12],
            ],
            "vias": [
                ["GND", 530, 241.1, 14, 28],
            ],
            "outline": [
                [11, {"polygon": ["R", 0, 400, 620, 400, 0, 0]}, 10],
            ],
        }
        verify_geometry(original)
        for collection, row, field, value in [("pads", 0, 1, "GND"), ("pads", 1, 6, ["ROUND", 4.2]),
                                              ("lines", 3, 4, 505), ("outline", 0, 0, 1), ("vias", 0, 3, 0),
                                              ("components", 0, 3, 0), ("lines", 1, 6, 15)]:
            candidate = copy.deepcopy(original)
            candidate[collection][row][field] = value
            with self.assertRaises(ValueError):
                verify_geometry(candidate)

    def test_unsafe_preconditions_never_open_sessions(self):
        from indicator_client import require_idle

        class SessionListing:
            version = (4, 1, 128)
            rows = []
            mode = "OFFLINE"

            def call(self, *args):
                return {("doctor",): {"connected": True, "bridgeVersion": "4.1.128", "versionMatch": True},
                        ("session", "list"): self.rows, ("mode", "query"): {"mode": self.mode}}[args]

        cl = SessionListing()
        require_idle(cl)
        for value in ([{"origin": "user", "status": "alive"}], [{"status": "starting"}], [{}]):
            cl.rows = value
            with self.assertRaises(ValueError):
                require_idle(cl)
        cl.rows = []
        cl.mode = "ONLINE"
        with self.assertRaises(ValueError):
            require_idle(cl)
        cl.mode = "OFFLINE"
        cl.version = (4, 1, 69)
        with self.assertRaises(ValueError):
            require_idle(cl)

    def test_native_readback_rejects_erased_value_and_wrong_pin(self):
        from indicator_client import verify_netlist
        pins = json.loads((ROOT / "assets/indicator-pins.json").read_text(encoding="utf-8"))
        native = {ref: {"name": name, "device": "d" + ref, "footprint": "f" + ref,
                        "uid": "id" + ref, "nets": pins[ref]} for ref, name in
                  [("R1", "470R"), ("J1", "3V3 logic input"), ("D1", "LED RED")]}
        verify_netlist(native)
        for changes in ({"name": "RES"}, {"nets": {"1": "GND", "2": "ANODE"}}, {"uid": ""}):
            with self.assertRaises(ValueError):
                verify_netlist({**native, "R1": {**native["R1"], **changes}})

    def test_only_move_matching_fixture_silk_and_preserve_led_cathode_side(self):
        from indicator import fixture_silk
        bar = {"width": 6, "polyType": "NORMAL", "layerId": 3, "netName": "", "locked": False,
               "path": [-19.69, -19.69, "L", -19.69, 19.69]}
        for wrong in ({"locked": True}, {"path": [1, 2, "L", 3, 4]}, {"netName": "IN"}):
            with self.assertRaises(ValueError):
                fixture_silk("FOOTPRINT", "LED0603", "POLY", dict(bar, **wrong))
        copper = dict(bar, layerId=1)
        self.assertIsNone(fixture_silk("FOOTPRINT", "LED0603", "POLY", copper))
        self.assertEqual(copper["path"], bar["path"])
        self.assertEqual(fixture_silk("FOOTPRINT", "LED0603", "POLY", bar), "LED0603")
        self.assertEqual(bar["path"], [-62, -24, "L", -62, 24])

    def test_declared_value_visible_to_the_native_client(self):
        data = json.loads((ROOT / "assets/indicator-v4.json").read_text(encoding="utf-8"))
        parts = {p["id"]: p for p in data["parts"]}
        self.assertEqual(parts["R1"]["value"], "470R")
        self.assertIn("470R", parts["R1"]["name"])
        self.assertIn("RED", parts["D1"]["name"])
        self.assertEqual(parts["D1"]["polarity"], {"1": "+", "2": "-"})

    def test_only_a_fresh_directory_is_eligible(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "original"
            dest.mkdir()
            project = dest / "original.eprj3"
            project.write_bytes(b"not a disposable demo")
            for flags in [[], ["--exercise-client"]]:
                result = subprocess.run(
                    [sys.executable, "-B", str(CLI), "--tools-dir", temp, "indicator", str(dest), *flags],
                    capture_output=True, text=True, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("already exists", result.stderr)
                self.assertEqual(project.read_bytes(), b"not a disposable demo")
                self.assertEqual(list(dest.iterdir()), [project])

    def test_missing_tools_never_leave_an_empty_project(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "test"
            result = subprocess.run(
                [sys.executable, "-B", str(CLI), "--tools-dir", temp, "indicator", str(dest)],
                capture_output=True, text=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("routed", result.stderr)
            self.assertFalse(dest.exists())
