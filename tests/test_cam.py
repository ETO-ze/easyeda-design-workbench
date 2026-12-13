from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cam_review as cam


def loop(x, y, side):
    a, b = x + side, y + side
    return {"points": [(x, y), (a, y), (a, b), (x, b), (x, y)], "aperture": 10}


def ring_data(*paths):
    return {"paths": paths, "flashes": 0, "apertures": {10: {"shape": "C", "parameters": "0.1"}}}


class CamTests(unittest.TestCase):
    def test_closed_slot_order_does_not_determine_board(self):
        g = cam.profile(ring_data(loop(1, 1, 2), loop(0, 0, 10)))
        self.assertEqual(g.area, 96)
        self.assertEqual(len(g.interiors), 1)
        self.assertEqual(g.bounds, (0, 0, 10, 10))

    def test_reject_nested_touching_and_disjoint_profiles(self):
        for extra in (loop(1.2, 1.2, 1), loop(3, 1, 2), loop(0, 6, 2), loop(11, 3, 1)):
            with self.assertRaises(ValueError):
                cam.profile(ring_data(loop(1, 1, 2), loop(0, 0, 10), extra))

    def test_explicit_positive_limits_only(self):
        for bad in (-1, 0, float("nan"), float("inf"), 101):
            with self.assertRaises(ValueError):
                cam.positive(bad)

    def test_unrecognized_layer_instructions_never_fall_back_to_names(self):
        for cmd in ("G04 #@! TF.FileFunction,Copper,L2,Bot*", "D03*", "X50D01*", "G02X1Y1I1J1D01*"):
            with self.assertRaises(ValueError):
                cam.check_dialect("%FSLAX45Y45*%%MOMM*%" + cmd, "GTL")
