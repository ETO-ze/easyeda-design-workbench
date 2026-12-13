"""Create only the fixed disposable indicator design. No existing-project argument."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

from check_pcb_pins import compare, read_source, select_board
from native_client import Client


HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "assets"
DESIGN = ASSETS / "indicator-v4.json"
DESIGN_SHA = "dad03a591f71ddb5c095677bcb551417b4f1c106c92175871d6a0833550f563a"
MISSING_FRAME_IMAGE = "blob:56eab000776c877d1322f55b5cf782d47e0f458623dfd2bbcc2fb4c34ddd8233"
SCH = "sch/Schematic1/P1.esch2"
PCB = "pcb/PCB1.epcb2"


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture_silk(doc, title, kind, body):
    """Move known generated ink only, never copper or a user library."""
    if not body or body.get("layerId") != 3:
        return None
    if doc == "PCB" and kind == "ATTR" and body.get("key") == "Designator":
        ref = body["value"]
        starts = {"J1": (100, 230), "R1": (280, 280), "D1": (460, 280)}
        check(ref in starts and (body["x"], body["y"]) == starts[ref]
              and body["parentId"] and body["valueVisible"] is True and body["locked"] is False
              and not body["mirror"] and body["angle"] == 90, "unexpected reference style")
        body.update(y=60, origin="CENTER_BOTTOM", angle=0, fontSize=72, strokeWidth=7)
        return ref
    if doc != "FOOTPRINT" or kind != "POLY":
        return None
    check(body["polyType"] == "NORMAL" and body["width"] == 6 and body["locked"] is False
          and body["netName"] == "", "unrecognized footprint ink")
    path = body["path"]
    if title == "LED0603":
        # Pad 2/K is on the local negative X side (positive X after 180 degree placement).
        check(path == [-19.69, -19.69, "L", -19.69, 19.69], "different polarity mark")
        body["path"] = [-62, -24, "L", -62, 24]
    else:
        check(title == "R0603" and len(path) == 5 and path[2] == "L"
              and all(abs(path[i]) in (16.78, 54.531) for i in (0, 3))
              and all(abs(path[i]) == 26.008 for i in (1, 4)), "different resistor outline")
        body["path"] = [v if v == "L" else {16.78: 17, 54.531: 62, 26.008: 34}[abs(v)]
                        * (1 if v > 0 else -1) for v in path]
    return title


def adapt_fixture(path, sheet):
    """Only on our just-created 2.2.11 fixture. Preserve all unrelated lines verbatim."""
    current = title = None
    ink = []
    changes = []
    output = []
    decode = json.JSONDecoder().raw_decode
    for line in path.read_text(encoding="utf-8").splitlines():
        head, end = decode(line)
        kind = head["type"]
        check(line[end:end+2] == "||" and line.endswith("|"), "unexpected generator record")
        body = json.loads(line[end+2:-1] or "null")
        if kind == "DOCHEAD":
            current = body["docType"]
            title = None
            output.append(line)
            if current == "SCH_PAGE" and sheet:
                output.append('{"type":"CANVAS","ticket":1,"id":"CANVAS"}||'
                              '{"originX":0,"originY":0,"yAxisDirection":"up"}|')
                changes.append("sheet-canvas")
            continue
        if current == "SYMBOL" and sheet and kind == "OBJ" and head["id"] == "e727" and body.get("content") == MISSING_FRAME_IMAGE:
            changes.append("omit-absent-frame-logo")
            continue
        if current == "FOOTPRINT" and kind == "META":
            title = body["title"]
        moved = fixture_silk(current, title, kind, body) if kind in {"POLY", "ATTR"} else None
        if moved:
            ink.append(moved)
            line = line[:end+2] + json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "|"
        if current == "PCB" and not sheet and kind in {"META", "PREFERENCE", "PRIMITIVE"}:
            key, val = {"META": ("folder", ""), "PREFERENCE": ("preferenceConfig", "user"),
                        "PRIMITIVE": ("display", True)}[kind]
            if key not in body:
                changes.append(key)
                body[key] = val
                line = line[:end+2] + json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "|"
        output.append(line)
    expected = (["omit-absent-frame-logo", "sheet-canvas"] if sheet
                else ["folder", "preferenceConfig"] + ["display"] * 4)
    check(changes == expected, "different generator template; refusing compatibility edits")
    check(ink == ["R0603"] * 6 + ["LED0603"] + ([] if sheet else ["J1", "R1", "D1"]),
          "unexpected fixture silkscreen")
    changes.append(f"reposition-ink:{len(ink)}")
    path.write_text("\n".join(output) + "\n", encoding="utf-8", newline="\n")
    return changes


def node_run(node, script, *args, as_json=False):
    r = subprocess.run([node, str(script), *map(str, args)], cwd=script.parent,
                       capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    if r.returncode:
        error = (r.stderr or r.stdout).decode("utf-8", "replace")
        raise ValueError(f"{script.name} failed: {error[-600:]}")
    if as_json:
        return json.loads(r.stdout)


def check_pins(source, uuid):
    _, live = select_board(read_source(source), uuid)
    result = compare(live, read(ASSETS / "indicator-pins.json"))
    counts = {t: sum(1 for k, _ in live if k == t) for t in ("COMPONENT", "PAD_NET", "LINE", "VIA")}
    check(counts == {"COMPONENT": 3, "PAD_NET": 6, "LINE": 6, "VIA": 1}, "unexpected live geometry")
    check(len(result) == 6 and all(r["result"] == "match" for r in result), "fixture pad mismatch")
    return counts


def build(args, tools):
    if args.dest.exists() or args.dest.is_symlink():
        raise ValueError("destination already exists; use a fresh demo directory")
    dest = args.dest.resolve()
    engine = tools / "eprj3-v2.2.11"
    scripts = engine / "scripts"
    fmt = tools / "format-dd668f5/skill_zh-cn/validate-source.js"
    node = shutil.which("node")
    check(node and (scripts / "build.js").is_file() and fmt.is_file(),
          "need Node 18+ and install_tools.py --tools routed format --apply")
    check(read(engine / "package.json")["version"] == "2.2.11", "different routed engine")
    check(sha(fmt) == "0ac0f9c9af7fa4a8aca9ff2a7cd8cfaf91e83eef563a7b0c090479544463a511",
          "unexpected format validator")
    check(hashlib.sha256(DESIGN.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == DESIGN_SHA,
          "only the original indicator fixture can be exercised")
    client = None
    if args.exercise_client:
        from fab_review import audit as fab_audit, preflight
        from indicator_client import require_idle
        preflight(tools)
        client = Client(args.exe)
        require_idle(client)
    elif args.exe:
        raise ValueError("--exe is only used with --exercise-client")
    dest.mkdir(parents=True, exist_ok=False)
    root = dest / "indicator-lab"
    project = root / "indicator-lab.eprj3"
    argv = ("--design", DESIGN, "--dir", root)
    for flag in ("--geometry", "--plan"):
        node_run(node, scripts / "build.js", *argv, flag)
    node_run(node, scripts / "build.js", *argv, "--report", dest / "build.json")
    drc = read(dest / "build.json")["drc"]
    check(drc["mode"] == "routed" and drc["errors"] == 0, "local DRC failed")
    changes = {}
    for rel in (SCH, PCB):
        path = root / rel
        check(path.resolve(strict=True) == path and path.stat().st_size < 2_000_000, "invalid fixture path")
        changes[rel] = adapt_fixture(path, rel == SCH)
        valid = node_run(node, fmt, path, "--json", as_json=True)
        check(valid["ok"] is True and valid["summary"]["warning"] == 0, "standalone format check failed")
        if client:
            check(client.validate(path)["ok"], "desktop source check failed")
    for job in ("validate", "erc", "lint-layout", "drc", "netcheck"):
        extra = ["--design", DESIGN] if job == "erc" else []
        node_run(node, scripts / (job + ".js"), "--dir", root, *extra)
    audit = dest / "netlist-audit.json"
    node_run(node, scripts / "netlist.js", *argv, "--audit", audit)
    check(read(audit)["mechanical"]["ok"] is True, "netlist audit differs from the spec")
    profile = read(project)["profile"]
    check(len(profile["pcbs"]) == 1, "unexpected board count")
    pcb = next(iter(profile["pcbs"]))
    counts = check_pins(root / PCB, pcb)
    report = {"project": str(project), "compatibility": changes, "live": counts,
              "local_drc": drc, "desktop": None, "release": "HOLD: test fixture, not a product"}
    if client:
        from indicator_client import exercise
        report["desktop"] = exercise(client, project, profile)
        check_pins(root / PCB, pcb)
        for rel in (SCH, PCB):
            check(client.validate(root / rel)["ok"], "reopened source failed desktop validation")
            check(node_run(node, fmt, root / rel, "--json", as_json=True)["ok"], "reopened format failed")
        report["fab"] = fab_audit(tools, dest / "indicator-gerber.zip", ASSETS / "indicator-manufacturing.json",
                                  ASSETS / "indicator-copper.json", dest / "fab", ASSETS / "indicator-pins.json")
        check(report["fab"]["passed"], "manufacturing mismatch; inspect fab/summary.json")
        from cam_review import screen
        cam = screen(tools, dest / "indicator-gerber.zip", .20, .15, .15)
        report["cam"] = cam
        with (dest / "fab" / "cam.json").open("x", encoding="utf-8") as out:
            json.dump(cam, out, indent=2)
        check(cam["gerber_sha256"] == report["fab"]["sha256"]["gerber"]
              and cam["passed"] and cam["sides"]["top"]["silk_to_mask"] is not None,
              "fixture CAM mismatch; inspect fab/cam.json")
    with (dest / "result.json").open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    print(json.dumps(report, indent=2))
    return 0
