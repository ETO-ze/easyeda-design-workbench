"""Execute against freshly installed engines. Never touches a desktop session."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile


CLI = Path(__file__).resolve().parents[1] / "scripts/workbench.py"


def trial(root, tools, case, code):
    folder = root / case
    folder.mkdir()
    pad_list = [{"id": f"J{i}.1", "ref": f"J{i}", "pin": "1", "net": "S", "shape": "circle",
                 "width": 1.6, "height": 1.6, "layers": [1, 2], "x": x, "y": 3}
                for i, x in enumerate([2, 8], 1)]
    pads = {"schema": "easyeda-copper-expected/v1", "unit": "mm", "frame": "gerber",
            "expectedPadCount": 2, "minPadCoverage": .999, "rejectUnassignedIslands": True,
            "files": {"top": "f.gtl", "bottom": "b.gbl", "pth": ["pin.drl"], "npth": []},
            "pads": pad_list}
    geometry = {"board": {"widthMm": 10, "heightMm": 8, "expectedCopperLayers": 2,
                          "outlinePointsMm": [[0, 0], [10, 0], [10, 8], [0, 8], [0, 0]]},
                "holes": [{"id": str(x), "shape": "ROUND", "diameterMm": .8, "totalLengthMm": .8,
                           "rotationCanvasDeg": 0, "xMm": x, "yMm": 5, "plated": True} for x in [2, 8]]}
    pinmap = {"J1": {"1": "S"}, "J2": {"1": "PWR" if case == "intent" else "S"}}
    for name, data in (("geometry", geometry), ("pads", pads), ("pins", pinmap)):
        (folder / (name + ".json")).write_text(json.dumps(data), encoding="utf-8")
    header = "%FSLAX43Y43*%%MOMM*%%ADD10C,1.6*%%ADD11C,0.20*%G01*"
    pads_cam = "D10*X2000Y3000D03*X8000Y3000D03*"
    wire = "" if case == "cut" else "D11*X2000Y3000D02*X8000Y3000D01*"
    plating = "" if case == "unknown" else ";TYPE=PLATED\n"
    with ZipFile(folder / "fab.zip", "x") as z:
        z.writestr("f.gtl", header + pads_cam + wire + "M02*")
        z.writestr("b.gbl", header + pads_cam + "M02*")
        z.writestr("o.gko", header + "D11*X0Y0D02*X10000Y0D01*X10000Y8000D01*X0Y8000D01*X0Y0D01*M02*")
        z.writestr("pin.drl", "M48\n" + plating + "METRIC,LZ,000.000\nT01C0.8\n%\nG05\nG90\nT01\n"
                   "X2.0Y3.0\nX8.0Y3.0\nM30\n")
    cmd = [sys.executable, "-B", str(CLI), "--tools-dir", str(tools), "fab", "fab.zip",
           "--geometry", "geometry.json", "--pads", "pads.json", "--contract", "pins.json",
           "--out-dir", "review"]
    if case == "ok":
        bad = subprocess.run(cmd + ["--expect-sha256", "0"*64], cwd=folder,
                             text=True, capture_output=True, timeout=30)
        assert bad.returncode == 2 and "SHA-256 mismatch" in bad.stderr
        assert not bad.stdout and not (folder / "review").exists()
        cmd.extend(["--expect-sha256", hashlib.sha256((folder / "fab.zip").read_bytes()).hexdigest().upper()])
    result = subprocess.run(cmd, cwd=folder, text=True, capture_output=True, timeout=30)
    if result.returncode != code:
        raise AssertionError((case, result.returncode, result.stdout, result.stderr))
    summary = json.loads(result.stdout)
    assert summary["input_pinned"] is (case == "ok")
    assert summary["passed"] == (case == "ok") and summary["release"] == "HOLD"
    assert summary["geometry"] and summary["copper"] == (case != "cut")
    assert summary["plating_verified"] == (case != "unknown")
    assert bool(summary["requested_pin_mismatches"]) == (case == "intent")
    print(case, "matched")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tools-dir", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("ok", "cut", "unknown", "intent"):
            trial(Path(tmp), args.tools_dir.resolve(), name, int(name != "ok"))
