import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fab_review as fab


class FabTests(unittest.TestCase):
    def setUp(self):
        self.plates = {"drill.drl": "PLATED", "mount.drl": "NON_PLATED"}
        self.files = {"top": "top.gtl", "bottom": "bottom.gbl", "pth": ["drill.drl"], "npth": ["mount.drl"]}
        self.layers = [{"layerNumber": 1, "file": "top.gtl"}, {"layerNumber": 2, "file": "bottom.gbl"}]

    def test_zero_exit_with_unconfirmed_or_deceptive_hole_role_is_not_enough(self):
        self.assertTrue(fab.roles_match(self.files, self.plates, self.layers))
        for plating in [dict(self.plates, **{"mount.drl": None}), {"drill.drl": "PLATED"},
                        dict(self.plates, **{"unexpected.drl": "PLATED"}),
                        dict(self.plates, **{"drill.drl": "NON_PLATED"})]:
            self.assertFalse(fab.roles_match(self.files, plating, self.layers))
        self.assertFalse(fab.roles_match({**self.files, "top": "bottom.gbl"}, self.plates, self.layers))
        self.assertFalse(fab.roles_match(self.files, self.plates, self.layers + [{"layerNumber": 3, "file": "inner"}]))

    def test_cannot_relabel_pad_geometry_to_hide_swapped_supply(self):
        pads = json.loads((ROOT / "assets/indicator-copper.json").read_text("utf-8"))["pads"]
        pins = json.loads((ROOT / "assets/indicator-pins.json").read_text("utf-8"))
        self.assertEqual(fab.pin_conflicts(pads, pins), [])
        pads[0]["net"], pads[1]["net"] = pads[1]["net"], pads[0]["net"]
        self.assertEqual(fab.pin_conflicts(pads, pins), ["J1.1", "J1.2"])
        self.assertEqual(fab.pin_conflicts(pads, {"X": {"1": "IN"}}), ["X.1"])

    def test_reject_invalid_or_ambiguous_zip_without_extraction(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / "in.zip"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("a/top.GTL", "not copper")
                z.writestr("A/TOP.gtl", "not copper")
            with self.assertRaises(ValueError):
                fab.bound_archive(p)
            self.assertEqual(list(p.parent.iterdir()), [p])

    def test_file_binding_changes_after_input_edit(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / "input"
            p.write_bytes(b"first")
            before = fab.digest(p)
            p.write_bytes(b"second")
            self.assertNotEqual(fab.digest(p), before)

    def test_two_manually_approved_templates_from_different_boards_cannot_mix(self):
        spec = {"workbench_review": {"confirmed": True, "source": {
            "pcb": "A", "source_text_sha256": "f"*64, "contract_sha256": "a"*64, "profile_sha256": "b"*64}}}
        fab.require_pair(spec, spec, {"contract": "a"*64})
        other = json.loads(json.dumps(spec))
        other["workbench_review"]["source"]["pcb"] = "B"
        for other_doc, hashes in [(other, {"contract": "a"*64}), (spec, {"contract": "c"*64}),
                                  (spec, {}), ({}, {"contract": "a"*64})]:
            with self.assertRaises(ValueError):
                fab.require_pair(spec, other_doc, hashes)
        fab.require_pair({}, {}, {})  # independently authored expectations remain supported
