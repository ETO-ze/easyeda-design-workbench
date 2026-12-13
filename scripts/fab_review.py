"""Cross-check an actual export against independent mechanical and electrical intent."""
from collections import defaultdict
import hashlib
import json
import re
import subprocess
import sys
from zipfile import BadZipFile, ZipFile

from check_pcb_pins import check_digest, invalid_number, strict_object


HASHES = {
    "check_manufacturing.py": "0cc58789d850423d7625157e7c968bebf40e09d89c75c4a3a9b69a5cdac95347",
    "check_copper_connectivity.py": "6edbb7080a59d7b60027fb31c3334aef44eb5779075ecd260e64b923105b913c",
}


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read(path):
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=strict_object, parse_constant=invalid_number)


def bound_archive(path):
    if path.stat().st_size > 128 * 1024**2:
        raise ValueError("Gerber ZIP exceeds 128 MiB")
    try:
        with ZipFile(path) as z:
            entries = z.infolist()
            names = {e.filename.replace("\\", "/").casefold() for e in entries}
            if (not entries or len(entries) != len(names) or len(entries) > 1024
                    or sum(e.file_size for e in entries) > 256 * 1024**2
                    or any(e.flag_bits & 1 for e in entries)):
                raise ValueError("ambiguous, encrypted or oversized Gerber ZIP")
    except BadZipFile as exc:
        raise ValueError("not a readable Gerber ZIP") from exc


def roles_match(files, plating, layers):
    names = files["pth"] + files["npth"]
    return (len(names) == len(set(names)) and set(names) == set(plating)
            and all(plating[k] == "PLATED" for k in files["pth"])
            and all(plating[k] == "NON_PLATED" for k in files["npth"])
            and len(layers) == 2 and {row["layerNumber"]: row["file"] for row in layers}
            == {1: files["top"], 2: files["bottom"]})


def pin_conflicts(pads, pins):
    actual = defaultdict(set)
    for p in pads:
        actual[p["ref"], str(p["pin"])].add(p["net"])
    if not isinstance(pins, dict) or not pins:
        raise ValueError("empty pin contract")
    wrong = []
    for ref, mapping in pins.items():
        if not ref.strip() or not isinstance(mapping, dict) or not mapping:
            raise ValueError("bad pin contract")
        for pin, net in mapping.items():
            if not pin.strip() or not isinstance(net, str) or not net.strip():
                raise ValueError("missing pin or net")
            if actual[ref, pin] != {net}:
                wrong.append(f"{ref}.{pin}")
    return wrong


def preflight(tools):
    scripts = tools / "easyeda-pcb-design-bc3c736/scripts"
    for name, expected in HASHES.items():
        path = scripts / name
        if not path.is_file() or digest(path) != expected:
            raise ValueError("missing or changed copper engine; reinstall pinned copper in a fresh tools directory")
    try:
        from shapely import __version__
        if not __version__.startswith("2."):
            raise ImportError
    except ImportError as exc:
        raise ValueError("fab requires Shapely 2.x") from exc
    return scripts


def run_script(script, export, expected, report):
    if report.exists() or report.is_symlink():
        raise ValueError("using a new report path is mandatory")
    result = subprocess.run([sys.executable, "-B", str(script), str(export.resolve()),
                             "--expected", str(expected.resolve()), "--out", str(report.resolve())],
                            cwd=script.parent, stdin=subprocess.DEVNULL, capture_output=True, timeout=90)
    if result.returncode not in (0, 1) or not report.is_file():
        reason = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise ValueError(f"{script.name}: unsupported or incomplete input: {reason[:240]}")
    data = read(report)
    if data["passed"] is not (result.returncode == 0):
        raise ValueError(f"inconsistent {script.name} verdict")
    return data


def require_confirmed(spec):
    if "workbench_review" in spec and spec["workbench_review"].get("confirmed") is not True:
        raise ValueError("unreviewed template: independently verify frames, pin intent, NC, layer and file roles")


def require_pair(spec, dimensions, hashes):
    require_confirmed(spec)
    require_confirmed(dimensions)
    if not any("workbench_review" in doc for doc in (spec, dimensions)):
        return None  # two independently written manifests
    source = spec.get("workbench_review", {}).get("source")
    if (not isinstance(source, dict) or not source.get("pcb")
            or source != dimensions.get("workbench_review", {}).get("source")
            or source.get("contract_sha256") != hashes.get("contract")
            or ("input_sha256" in source and not re.fullmatch("[0-9a-f]{64}", source["input_sha256"]))
            or any(not re.fullmatch("[0-9a-f]{64}", source.get(k, "")) for k in
                   ("contract_sha256", "profile_sha256", "source_text_sha256"))):
        raise ValueError("mismatched templates: supply one source revision and its original --contract")
    return source


def audit(tools, archive, geometry, pads, dest, contract=None, *, expected=None):
    """Return the two independent verdicts and their bindings. Never grant release."""
    if dest.exists() or dest.is_symlink():
        raise ValueError("report directory already exists; choose a new directory")
    scripts = preflight(tools)
    bound_archive(archive)
    inputs = {"gerber": archive, "geometry": geometry, "pads": pads}
    if contract is not None:
        inputs["contract"] = contract
    hashes = {k: digest(p) for k, p in inputs.items()}
    check_digest(hashes["gerber"], expected)
    spec, dimensions = read(pads), read(geometry)
    source = require_pair(spec, dimensions, hashes)
    if any("net" not in pad for pad in spec["pads"]):
        raise ValueError("incomplete pad intent: assign every net, using null only for confirmed NC")
    if (dimensions["board"]["expectedCopperLayers"] != 2
            or spec.get("rejectUnassignedIslands") is not True
            or not 0.98 <= spec["minPadCoverage"] <= 1
            or spec["expectedPadCount"] != len(spec["pads"])):
        raise ValueError("fab needs two layers, a full pad count, coverage >= 0.98 and no unassigned islands")
    wrong = pin_conflicts(spec["pads"], read(contract)) if contract else None
    dest.mkdir(parents=True, exist_ok=False)
    geom = run_script(scripts / "check_manufacturing.py", archive, geometry, dest / "geometry.json")
    copper = run_script(scripts / "check_copper_connectivity.py", archive, pads, dest / "copper.json")
    if (geom["exportSha256"] != hashes["gerber"] or geom["expectedManifest"]["sha256"] != hashes["geometry"]
            or copper["inputs"]["export"]["sha256"] != hashes["gerber"]
            or copper["inputs"]["expected"]["sha256"] != hashes["pads"]
            or any(digest(p) != hashes[k] for k, p in inputs.items())):
        raise ValueError("input files changed during the check; discard the reports")
    drills = geom["drills"]
    plated = drills["platingClassification"]["verified"] is True
    roles = roles_match(spec["files"], {r["file"]: r["declaredPlating"] for r in drills["files"]},
                        geom["copperLayers"]["layers"])
    report = {
        "template_source": source, "input_pinned": expected is not None,
        "passed": bool(geom["passed"] and copper["passed"] and plated and roles and not wrong),
        "release": "HOLD", "scope": "Export geometry, plating and two-layer copper. Not native DRC or product approval.",
        "sha256": hashes, "geometry": geom["passed"], "drill_roles": drills["fileRoles"]["status"],
        "plating_verified": plated, "layer_and_file_roles_match": roles, "copper": copper["passed"],
        "requested_pin_mismatches": wrong, "pad_count": copper["padCount"],
        "physical_pth": copper["physicalPTHFeatures"], "physical_npth": copper["physicalNPTHFeatures"],
        "raw_drill_records": copper["rawDrillRecords"],
    }
    with (dest / "summary.json").open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2)
    return report
