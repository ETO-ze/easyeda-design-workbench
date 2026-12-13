"""Synthetic source records; no editor or user data required."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/workbench.py"
RULES = ROOT / "assets/prototype-2l.json"


def row(t, i, data, ticket=1):
    return json.dumps({"type": t, "ticket": ticket, "id": i}) + "||" + (
        json.dumps(data) if data is not None else "") + "|"


def pad(i, x, y, net="S", layer=1):
    return row("PAD", i, dict(centerX=x, centerY=y, layerId=layer, netName=net, padAngle=0,
                             defaultPad={"padType": "RECT", "width": 30, "height": 30}, hole=None))


def line(i, a, b, net="S", layer=1, width=10):
    return row("LINE", i, dict(startX=a[0], startY=a[1], endX=b[0], endY=b[1], layerId=layer,
                               netName=net, width=width))


def via(x=200, y=100, drill=12, diameter=26):
    return row("VIA", "v", dict(centerX=x, centerY=y, netName="S", holeDiameter=drill,
                               viaDiameter=diameter, viaType="NORMAL"))


def fixture():
    return [
        row("DOCHEAD", None, {"docType": "PCB", "uuid": "id"}),
        row("META", "META", {"title": "PCB1"}),
        row("CANVAS", "CANVAS", {"unit": "mm"}),
        row("NET", '["NET","S"]', {}), row("NET", '["NET","B"]', {}),
        row("POLY", "edge", dict(layerId=11, polyType="BOARD_OUTLINE", path=["R", 0, 400, 500, 400, 0, 0])),
        pad("a", 100, 100), pad("b", 400, 200),
        line("t1", (100, 100), (200, 100)), line("t2", (200, 100), (300, 200)),
        line("t3", (300, 200), (400, 200)),
    ]


@unittest.skipUnless(importlib.util.find_spec("shapely"), "optional dependency: shapely 2")
class ReviewTests(unittest.TestCase):
    def test_public_entry_points_reject_cloned_pcb_before_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            contract = root / "pins.json"
            contract.write_text('{"J1":{"1":"S"}}', encoding="utf-8")
            path = root / "same-id.epro2"
            # Two valid revisions under a shared UUID and title. Compare the
            # outer ZIP, even when the inner EPRU bytes are unchanged.
            for attempt in range(2):
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("copy.epru", "\n".join(fixture()))
                    archive.comment = ("rev-%d" % attempt).encode()
                if attempt == 0:
                    trusted = hashlib.sha256(path.read_bytes()).hexdigest()
            for verb, opts in (("review", ["--rules", RULES, "--contract", contract,
                                            "--prepare-fab", root / "out"]), ("pins", [contract])):
                cmd = [sys.executable, "-B", CLI, verb, path, *opts, "--pcb", "id", "--expect-sha256"]
                r = subprocess.run([*cmd, trusted], cwd=temp, capture_output=True, text=True, timeout=25)
                self.assertEqual(r.returncode, 2)
                self.assertIn("SHA-256 mismatch", r.stderr)
                self.assertFalse(r.stdout)
                self.assertFalse((root / "out").exists())
            current = hashlib.sha256(path.read_bytes()).hexdigest()
            r = subprocess.run([sys.executable, "-B", CLI, "review", path, "--pcb", "id",
                                "--rules", RULES, "--expect-sha256", current.upper()],
                               cwd=temp, capture_output=True, text=True, timeout=25)
            self.assertEqual(r.returncode, 0, r.stderr)
            doc = json.loads(r.stdout)
            self.assertEqual(doc["input_sha256"], current)
            self.assertTrue(doc["input_pinned"])
            self.assertNotEqual(doc["source_text_sha256"], current)

    def inspect(self, rows, code=1, *, rules=None, ext=".epro2", contract=None):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / ("copy" + ext)
            if ext == ".epro2":
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("copy.epru", "\n".join(rows))
            else:
                path.write_text("\n".join(rows), encoding="utf-8")
            before = path.read_bytes()
            profile = RULES
            if rules is not None:
                profile = path.with_suffix(".json")
                profile.write_text(json.dumps(rules), encoding="utf-8")
            cmd = [sys.executable, "-B", str(CLI), "review", str(path), "--pcb", "PCB1", "--rules", str(profile)]
            if contract:
                expected = Path(temp) / "pins.json"
                expected.write_text(json.dumps(contract), encoding="utf-8")
                cmd += ["--contract", str(expected)]
            result = subprocess.run(cmd, cwd=temp,
                                    capture_output=True, text=True, timeout=25)
            self.assertEqual(before, path.read_bytes())
            self.assertEqual(code, result.returncode, result.stderr or result.stdout[:800])
            if code == 2:
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(result.stdout)
                return
            doc = json.loads(result.stdout)
            self.assertEqual(doc["release"], "HOLD")
            self.assertIs(doc["passed"], code == 0)
            return doc

    def detects(self, rows, name):
        report = self.inspect(rows)
        self.assertIn(name, {e["code"] for e in report["errors"]}, report)

    def test_nominal_and_display_unit_does_not_change_storage(self):
        doc = self.inspect(fixture(), 0)
        self.assertEqual(doc["board_mm"], [12.7, 10.16])
        self.assertEqual(doc["counts"]["lines"], 3)
        self.assertEqual(doc["bends_deg"], [135])
        self.assertIn("NO_GROUND_REGION", [w["code"] for w in doc["warnings"]])

    def test_wrong_layer_and_deleted_outline(self):
        f = fixture()
        self.detects(f[:5] + f[6:], "OUTLINE")
        self.detects(f + [row("POLY", "edge", None, 20)], "OUTLINE")
        self.detects([v.replace('"layerId": 11', '"layerId": 1') for v in f], "OUTLINE")

    def test_right_turn_including_diagonal_to_diagonal_and_tee_exemption(self):
        f = fixture()[:-3]
        self.detects(f + [line("x", (100, 100), (400, 100)), line("y", (400, 100), (400, 200))], "BEND")
        self.detects(f + [line("x", (100, 100), (300, 300)), line("y", (300, 300), (400, 200))], "BEND")
        self.inspect(fixture() + [line("s", (200, 100), (200, 250)), pad("third", 200, 250)], 0)

    def test_short_gap_open_and_min_width(self):
        self.detects(fixture() + [line("b1", (130, 60), (130, 160), "B")], "SHORT")
        self.detects(fixture() + [line("b1", (140, 112), (175, 112), "B")], "CLEARANCE")
        self.detects(fixture()[:-1], "OPEN")
        self.detects(fixture()[:-1] + [line("x", (300, 200), (400, 200), width=3)], "WIDTH")

    def test_cross_layer_requires_metal_and_drill_ring_check(self):
        f = fixture()[:7] + [pad("b", 400, 200, layer=2), fixture()[8],
                            line("s", (200, 100), (300, 200), layer=2),
                            line("t", (300, 200), (400, 200), layer=2)]
        self.detects(f, "OPEN")
        self.inspect(f + [via()], 0, ext=".epcb2")
        self.detects(f + [via(drill=5)], "VIA_DRILL")
        self.detects(f + [via(diameter=14)], "VIA_RING")

    def test_unknown_forms_and_bad_units_do_not_pass(self):
        self.inspect(fixture(), 2, rules={"unit": "mils"})
        self.detects(fixture() + [row("POUR", "p", {"layerId": 1, "netName": "GND"})], "UNSUPPORTED")
        self.detects(fixture() + [line("x", (80, 55), (80, 55))], "ZERO_LENGTH")
        self.detects(fixture() + [line("x", (80, 55), (499, 55))], "EDGE")

    def test_no_hidden_copper_or_ambiguous_layers(self):
        for item in [row("NEW_FILLED_PATH", "x", {"layerId": 1}), row("CUTOUT", "x", {}),
                     line("x", (130, 70), (130, 150), layer=90),
                     row("LAYER", "c", {"use": True, "layerId": 16})]:
            self.detects(fixture() + [item], "UNSUPPORTED")

    def test_dangling_stub_and_via_in_pad_even_if_net_connected(self):
        self.detects(fixture() + [via(100, 100)], "VIA_IN_PAD")
        self.detects(fixture() + [via(120, 100)], "VIA_IN_PAD")
        self.detects(fixture() + [line("stub", (140, 100), (140, 240))], "DANGLING")
        # Landing on an unsplit same-net trace, rather than its endpoint, is connected.
        self.inspect(fixture() + [line("tap", (140, 100), (140, 240)), pad("c", 140, 240)], 0)

    def test_rules_mm_equivalent_and_unconnected_component_contract(self):
        rules = json.loads(RULES.read_text("utf-8"))
        metric = {k: v * .0254 if type(v) in (float, int) else v for k, v in rules.items()}
        metric["unit"] = "mm"
        metric["net_widths"] = {k: w * .0254 for k, w in metric["net_widths"].items()}
        self.inspect(fixture(), 0, rules=metric)
        report = self.inspect(fixture(), contract={"J1": {"1": "GND", "2": "VCC"}})
        self.assertIn("PIN_CONTRACT", [e["code"] for e in report["errors"]])
        self.assertEqual(len(report["pins"]), 2)

    def test_same_dimensions_as_unplated_drill_still_need_correct_shape(self):
        drill = {"width": 80, "height": 80, "holeType": "ROUND"}
        mount = {"layerId": 12, "centerX": 250, "centerY": 320, "padAngle": 0,
                 "hole": drill, "plated": False, "defaultPad": {"width": 80, "height": 80, "padType": "ELLIPSE"}}
        self.inspect(fixture() + [row("PAD", "m", mount)], 0)
        mount["defaultPad"]["padType"] = "RECT"  # corners would survive the drill
        self.detects(fixture() + [row("PAD", "m", mount)], "UNSUPPORTED")

    def test_smd_geometry_not_rotated_by_hole_angle(self):
        # A 90 deg component with a 32 x 36 mil land. Copper = x 82..118, y 84..116.
        part = row("COMPONENT", "cid", {"layerId": 1, "x": 100, "y": 100, "angle": 90})
        attrs = [row("ATTR", k, dict(key=k, parentId="cid", value=v))
                 for k, v in [("Designator", "J1"), ("Footprint", "lib")]]
        pin = row("PAD_NET", '["PAD_NET","cid","1","e1"]', {"padNet": "S"})
        lib = [row("DOCHEAD", None, {"docType": "FOOTPRINT", "uuid": "lib"}),
               row("LAYER", "layer1", {"layerType": "TOP", "use": True}),
               row("NET", '["NET",""]', {}),
               row("PAD", "e1", {"num": "1", "layerId": 1, "centerX": 0, "centerY": 0,
                                  "padAngle": 0, "relativeAngle": 90, "padOffsetX": 0.005,
                                  "defaultPad": {"padType": "RECT", "width": 32, "height": 36}})]
        f = fixture()
        f = f[:6] + f[7:] + [part, *attrs, pin, *lib]
        report = self.inspect(f, 0, contract={"J1": {"1": "S"}})
        self.assertEqual(report["minima_mm"]["edge"], round(82 * .0254, 6))
        # Geometry alone can't prove J1 is wired as expected.
        report = self.inspect(f, contract={"J1": {"1": "VCC"}})
        self.assertEqual(report["pins"][0]["result"], "wrong-net")
        self.detects(f + [line("inner", (50, 60), (50, 75), layer=16)], "UNSUPPORTED")

    def test_fab_templates_do_not_copy_unverified_net_names(self):
        sys.path.insert(0, str(CLI.parent))
        from review_pcb import Screen, load_rules, outline
        from fab_review import require_confirmed
        s = Screen(load_rules(RULES))
        s.board = outline(["R", 100, 500, 500, 400, 0, 0])
        s.via("v", dict(viaType="NORMAL", centerX=300, centerY=200, netName="X", holeDiameter=12, viaDiameter=26))
        data = json.loads(pad("id", 100, 0).split("||")[1][:-1])
        s.pad("J1.1", data, "S", (300, 200), 90, ("J1", "1"))
        s.pad("J1.2", data, "UNVERIFIED", (300, 200), 0, ("J1", "2"))
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp) / "new"
            s.prepare(d, {"J1": {"1": "S"}}, {"pcb": "abc", "passed": True})
            geom = json.loads((d / "holes.json").read_text())
            links = json.loads((d / "pads.json").read_text())
            self.assertEqual(geom["holes"][0]["kind"], "via")
            self.assertEqual(geom["holes"][0]["xMm"], 5.08)
            self.assertEqual(geom["holes"][0]["yMm"], 7.62)
            self.assertEqual(links["pads"][0]["rotation"], 90)
            self.assertEqual(links["pads"][0]["y"], 7.62)
            self.assertEqual(links["pads"][0]["net"], "S")
            self.assertNotIn("net", links["pads"][1])
            self.assertNotIn("UNVERIFIED", json.dumps(links))
            for document in [geom, links]:
                with self.assertRaises(ValueError):
                    require_confirmed(document)
            with self.assertRaises(ValueError):
                s.prepare(d, {"J1": {"1": "S"}}, {"pcb": "abc", "passed": True})
