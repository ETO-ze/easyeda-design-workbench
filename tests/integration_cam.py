"""Small synthetic EasyEDA dialect exports; never requires a real PCB or a window."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

CLI = Path(__file__).resolve().parents[1] / "scripts/workbench.py"


def sample(case):
    # All dimensions are mm. The left copper flash extends to x=3; the mask opening to x=3.2.
    board = "X0Y0D02*X10000000Y0D01*X10000000Y9000000D01*X0Y9000000D01*X0Y0D01*"
    slot = "X3085000Y4000000D02*X4000000Y4000000D01*X4000000Y6000000D01*X3085000Y6000000D01*X3085000Y4000000D01*"
    if case == "slot":
        board = slot + board
    if case == "open":
        board = board.removesuffix("X0Y0D01*")
    if case == "arc":
        board = "X0Y0D02*X10000000Y0D01*X10000000Y8000000D01*G03X9000000Y9000000I-1000000J0D01*G01X0Y9000000D01*X0Y0D01*"
    if case == "edge":
        board = board.replace("X0Y", "X890000Y")
    if case == "panel":
        board += slot.replace("3085000", "13085000").replace("X4000000", "X14000000")
    copper = "%ADD10C,2*%D10*X2000000Y5000000D03*"
    solder = "%ADD10C,2.4*%D10*X2000000Y5000000D03*"
    x = {"mask": 3365000, "touch": 3300000, "border": 3450000, "reverse": 3365000}.get(case, 3800000)
    stroke = "0.1" if case == "thin" else "0.2"
    silk = f"%ADD10C,{stroke}*%D10*X{x}Y2000000D02*X{x}Y7000000D01*"
    if case == "outside":
        silk += "X3800000Y9000000D01*"
    if case == "polarity":
        silk = "%LPC*%" + silk
    if case == "wrong_macro":
        solder = "%AMRoundRect*1,1,1,0,0*%" + solder
    if case == "no_mask":
        solder = ""
    if case == "offboard":
        copper += "X15500000Y7000000D03*"
    files = {}
    for layer, ext, body in [
        ("BoardOutlineLayer", "GKO", "%ADD10C,0.1*%D10*" + board),
        ("TopLayer", "GTL", copper), ("BottomLayer", "GBL", copper),
        ("TopSolderMaskLayer", "GTS", solder), ("BottomSolderMaskLayer", "GBS", solder),
        ("TopSilkscreenLayer", "GTO", "" if case == "reverse" else silk),
        ("BottomSilkscreenLayer", "GBO", silk if case == "reverse" else ""),
    ]:
        name = f"Gerber_{layer}.{ext}"
        if case == "missing" and ext == "GBO":
            continue
        if case == "swap" and ext == "GBS":
            layer = "TopSolderMaskLayer"
        files[name] = f"G04 Layer: {layer}*\n%FSLAX26Y26*%\n%MOMM*%\n{body}M02*"
    if case == "extra":
        files["Gerber_Inner1.G1"] = files["Gerber_TopLayer.GTL"]
    if case == "conflicting":
        files["Gerber_TopLayer.GTL"] = "G04 #@! TF.FileFunction,Copper,L2,Bot*\n" + files["Gerber_TopLayer.GTL"]
    if case == "modal":
        files["Gerber_TopLayer.GTL"] = files["Gerber_TopLayer.GTL"].replace("M02*", "D03*M02*")
    return files


def run(tools, folder, case, code, expected=None):
    archive = folder / (case + ".zip")
    with ZipFile(archive, "x") as z:
        for name, content in sample(case).items():
            z.writestr(name, content)
    cmd = [sys.executable, "-B", str(CLI), "--tools-dir", str(tools), "cam", str(archive),
           "--edge-mm", ".20", "--silk-gap-mm", ".15", "--stroke-mm", ".15"]
    if case == "ok":
        bad = subprocess.run(cmd + ["--expect-sha256", "0"*64], cwd=folder,
                             capture_output=True, text=True, timeout=30)
        assert bad.returncode == 2 and "SHA-256 mismatch" in bad.stderr and not bad.stdout
        cmd.extend(["--expect-sha256", hashlib.sha256(archive.read_bytes()).hexdigest()])
    r = subprocess.run(cmd, cwd=folder, capture_output=True, text=True, timeout=30)
    if r.returncode != code or "Traceback" in r.stderr:
        raise AssertionError((case, code, r.returncode, r.stdout[:500], r.stderr[:500]))
    if code != 2:
        summary = json.loads(r.stdout)
        assert summary["input_pinned"] is (case == "ok")
        assert summary["passed"] is (code == 0) and summary["release"] == "HOLD"
        assert summary["gerber_sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
        if expected:
            assert expected in [f["code"] for f in summary["findings"]], (case, summary)
        if case == "slot":
            assert abs(summary["sides"]["top"]["cutouts"][0]["gap_mm"] - .085) < .00001
        if case in ("mask", "reverse"):
            row = summary["sides"]["bottom" if case == "reverse" else "top"]["silk_to_mask"]
            assert abs(row["gap_mm"] - .065) < .00001 and len(row["nearest_mm"]) == 2
    print(case, "matched")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tools-dir", type=Path, required=True)
    tools = parser.parse_args().tools_dir.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        run(tools, Path(tmp), "ok", 0)
        run(tools, Path(tmp), "arc", 0)
        for case, error in {"mask": "SILK_MASK", "slot": "COPPER_CUTOUT", "reverse": "SILK_MASK",
                            "touch": "SILK_MASK", "outside": "SILK_OUTSIDE", "thin": "THIN_SILK",
                            "border": "NEAR_LIMIT", "offboard": "COPPER_OUTSIDE", "edge": "COPPER_EDGE"}.items():
            run(tools, Path(tmp), case, 1, error)
        for case in ("wrong_macro", "polarity", "no_mask", "open",
                     "panel", "swap", "missing", "extra", "conflicting", "modal"):
            run(tools, Path(tmp), case, 2)
