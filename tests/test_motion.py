"""B1 regression examples. No network access, project files or EDA install."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_motion as motion


class MotionTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(motion.SAMPLE.read_text(encoding="utf-8"))

    def command(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts" / "workbench.py"), "motion", *args],
            cwd=ROOT.parent, capture_output=True, encoding="utf-8", check=False,
        )

    def test_builtin_works_from_other_directory(self):
        result = self.command()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "passed": True, "timer_instances": 8, "ports": 16, "min_xh_gap_mm": 2.4, "issues": [],
        })

    def test_faults_do_not_touch_example(self):
        before = motion.SAMPLE.read_bytes()
        for fault, message in (("timer", "TIMER TIM15"), ("polarity", "PINOUT J33"), ("gap", "GAP J31/J33")):
            with self.subTest(fault=fault):
                result = self.command("--fault", fault)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, "\n".join(json.loads(result.stdout)["issues"]))
        self.assertEqual(motion.SAMPLE.read_bytes(), before)

    def test_explicit_file_and_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "export b1.json"
            path.write_bytes(motion.SAMPLE.read_bytes())
            self.assertEqual(self.command("--input", path).returncode, 0)
            path.write_text('{"x": 1, "x": 2}', encoding="utf-8")
            self.assertEqual(self.command("--input", path).returncode, 2)
            self.assertEqual(self.command("--input", path, "--fault", "gap").returncode, 2)

    def test_encoder_timer_cannot_drive_pulses(self):
        self.data["timers"]["Z_STEP"][2] = "TIM3_CH3"
        issues = "\n".join(motion.audit(self.data)["issues"])
        self.assertIn("TIMER TIM3", issues)
        self.assertIn("PINMUX Z_STEP", issues)

    def test_wrong_af_and_partial_oe(self):
        self.data["timers"]["AA"][3] = "AF1"
        del self.data["enable"]["U16"]["19"]
        issues = "\n".join(motion.audit(self.data)["issues"])
        self.assertIn("PINMUX AA", issues)
        self.assertIn("ENABLE U16", issues)

    def test_gap_limit_is_inclusive(self):
        for ref in ("J33", "J34"):
            self.data["ports"][ref]["xy"][0] = 34.5
        result = motion.audit(self.data)
        self.assertEqual(result["min_xh_gap_mm"], 2.0)
        self.assertTrue(result["passed"])
        self.data["ports"]["J33"]["xy"][0] -= 0.001
        self.assertFalse(motion.audit(self.data)["passed"])

    def test_misplaced_header_and_reversed_port(self):
        self.data["ports"]["J32"]["xy"] = [15, 104]
        self.data["ports"]["J53"]["rotation"] = 270
        self.data["ports"]["J63"]["xy"][0] = 178
        issues = "\n".join(motion.audit(self.data)["issues"])
        for finding in ("ROW J32", "COLUMN J32", "ROTATION J53", "EDGE J63"):
            self.assertIn(finding, issues)

    def test_incomplete_data_cannot_pass(self):
        for key in ("ports", "enable", "timers"):
            data = dict(self.data, **{key: {}})
            with self.assertRaises(ValueError):
                motion.audit(data)
        with self.assertRaises(ValueError):
            motion.audit(dict(self.data, frame="bottom"))
        for v in (True, "16.35", float("nan"), float("inf")):
            self.data["ports"]["J31"]["xy"][0] = v
            with self.assertRaises(ValueError):
                motion.audit(self.data)


if __name__ == "__main__":
    unittest.main()

