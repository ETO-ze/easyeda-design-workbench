"""Narrow, version-pinned desktop test. Only called with a freshly constructed fixture."""
from contextlib import contextmanager
import base64
import json
import shutil
import sys
import time

from indicator import ASSETS, HERE, PCB, SCH, check, read, sha
from native_client import drc_passed, select, status


class ReadbackError(ValueError):
    """A completed operation returned a known-invalid design, not a transport error."""


def require_idle(client):
    check(client.version == (4, 1, 128), "desktop fixture writes are tested only on 4.1.128")
    env = status(client)
    check(env["ready"] and env["mode"] == "OFFLINE", "need a connected OFFLINE bridge; no mode switching")
    check(all(r.get("status") == "closed" for r in env["sessions"]), "another session exists; leave it alone")


def verify_netlist(netlist):
    pins = read(ASSETS / "indicator-pins.json")
    check(set(netlist) == set(pins), "unexpected designators")
    for part in read(ASSETS / "indicator-v4.json")["parts"]:
        ref = part["id"]
        row = netlist[ref]
        check(row["nets"] == pins[ref] and row["name"] == part["name"], f"{ref} value or pin mismatch")
        check(all(row.get(k) for k in ("device", "footprint", "uid")), f"incomplete {ref} identity")


def only_owned(client, sid, project):
    rows = client.call("session", "list")
    select(rows, sid, project, owned=True)
    check(all(r.get("sessionId") == sid or r.get("status") == "closed" for r in rows),
          "another session appeared; stopping the test")


def close_owned(client, sid, project):
    only_owned(client, sid, project)
    closed = client.call("session", "close", "--session", sid, "--destroy", "true")
    check(closed["sessionId"] == sid and closed["status"] == "closed", "close not confirmed")
    require_idle(client)


@contextmanager
def fixture_session(client, project):
    require_idle(client)
    opened = client.call("open", "--path", project.as_posix(), "--headless", "true")
    sid = opened["sessionId"]
    check(opened.get("headless") is True and opened["path"].replace("\\", "/") == project.as_posix(),
          "open returned a different project or a visible editor")
    try:
        only_owned(client, sid, project)
        # 'alive' can precede the project tree. Poll readiness without touching any document.
        for _ in range(4):
            result = client.call("invoke", "--session", sid, "--code",
                                 "return await eda.dmt_Project.waitForReady(__CLI__.args.path,4000);",
                                 "--args", json.dumps({"path": project.as_posix()}))
            if result is True:
                break
        else:
            raise ValueError("editor did not confirm the exact project path")
        yield sid
    except ReadbackError:
        close_owned(client, sid, project)
        raise
    except BaseException:
        # A CLI timeout does not cancel in-editor JavaScript. Never replay or force-close.
        print("Execution uncertain; inspect only the new headless demo session: " + str(sid), file=sys.stderr)
        raise
    else:
        close_owned(client, sid, project)


def invoke(client, sid, project, args):
    only_owned(client, sid, project)
    return client.call("invoke", "--session", sid, "--code-file", HERE / "indicator-session.js",
                       "--args", json.dumps(args, separators=(",", ":")), "--timeout", "60000")


def verify_geometry(geometry):
    check({k: len(v) for k, v in geometry.items()} ==
          {"components": 3, "pads": 6, "lines": 6, "vias": 1, "outline": 1}, "fixture counts changed")
    check(geometry["outline"][0] == [11, {"polygon": ["R", 0, 400, 620, 400, 0, 0]}, 10],
          "missing 620 x 400 mil board outline")
    check(sorted(geometry["components"]) ==
          [["D1", 460, 280, 180, 1], ["J1", 100, 230, 0, 1], ["R1", 280, 280, 0, 1]], "placement moved")
    check(geometry["vias"] == [["GND", 530, 241.1, 14, 28]], "unexpected ground via")
    # 4.1.128 serializes component pads to 0.1 mil. Track endpoints are higher precision.
    check(sorted(geometry["pads"]) == [
        ["1", "ANODE", 428.9, 280, 1, 180, None, ["RECT", 33.5, 37.4, 0]],
        ["1", "IN", 100, 280, 12, 0, ["ROUND", 42], ["ELLIPSE", 76, 76]],
        ["1", "IN", 250.3, 280, 1, 0, None, ["RECT", 31.8, 34, 0]],
        ["2", "ANODE", 309.7, 280, 1, 0, None, ["RECT", 31.8, 34, 0]],
        ["2", "GND", 100, 180, 12, 0, ["ROUND", 42], ["ELLIPSE", 76, 76]],
        ["2", "GND", 491.1, 280, 1, 180, None, ["RECT", 33.5, 37.4, 0]],
    ], "primitive pad, hole or polarity mismatch")
    segments = []
    for trace in read(ASSETS / "indicator-v4.json")["pcb"]["tracks"]:
        for a, b in zip(trace["points"], trace["points"][1:]):
            segments.append([trace["net"], trace["layer"], *a, *b, trace["width"]])
    actual = [[r[0], *[round(v, 5) for v in r[1:]]] for r in geometry["lines"]]
    check(sorted(actual) == sorted(segments), "routed endpoint, net, layer or width mismatch")


def check_report(result, initial=False):
    try:
        verify_report(result, initial)
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise ReadbackError(str(exc)) from exc


def verify_report(result, initial):
    check(drc_passed(result["schDrc"]), "schematic strict DRC failed")
    verify_netlist(result["schematic"])
    verify_netlist(result["pcb"])
    verify_geometry(result["geometry"])
    if initial:
        check(result["pcbDrc"] == {"gate": False, "details": ["Netlist Error"]},
              "expected only the known unsynchronized fixture; review rather than re-import")
        for key, part in result["schematic"].items():
            board_part = result["pcb"][key]
            check(part["footprint"] == board_part["footprint"] and part["uid"] == board_part["uid"],
                  "footprint or pairing mismatch")
    else:
        check(result["ink"] == [[ref, x, 60, 72, 7, 6] for ref, x in
                                [("J1", 100), ("R1", 280), ("D1", 460)]],
              "reference style changed after sync or reopen")
        check(drc_passed(result["pcbDrc"]), "PCB strict DRC failed")
        check(result["pcb"] == result["schematic"], "live device or pin mismatch")


def exercise(client, project, profile):
    root = project.parent
    check(root.name == "indicator-lab" and project.name == "indicator-lab.eprj3", "not the test fixture")
    check(all(len(profile[k]) == 1 for k in ("boards", "pcbs", "sheets", "schematics")), "unexpected index")
    ids = {key: next(iter(profile[name])) for key, name in
           [("board", "boards"), ("sch", "schematics"), ("pcb", "pcbs"), ("page", "sheets")]}
    args = dict(ids, path=project.as_posix())
    backup = root.parent / "before-import"
    files = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]
    check(len(files) == 5 and all((root / p).resolve() == root / p for p in files), "unexpected fixture tree")
    hashes = {p: sha(root / p) for p in files}
    shutil.copytree(root, backup)
    check(all(sha(backup / p) == h for p, h in hashes.items()), "backup verification failed")
    with fixture_session(client, project) as sid:
        before = invoke(client, sid, project, dict(args, phase="inspect"))
        check_report(before, initial=True)
        check(all(sha(root / p) == h for p, h in hashes.items()), "project changed before import")
        after = invoke(client, sid, project, dict(args, phase="sync", expected=before))
        check_report(after)
        check(after.get("saved") is True and after["geometry"] == before["geometry"], "save or geometry mismatch")
        for _ in range(40):
            if sha(root / PCB) != hashes[PCB]:
                break
            time.sleep(0.1)
        check(sha(root / PCB) != hashes[PCB], "no evidence of PCB persistence")
        check(sha(root / SCH) == hashes[SCH], "unexpected schematic change")
    with fixture_session(client, project) as sid:
        reopened = invoke(client, sid, project, dict(args, phase="reopen", exportGerber=True))
        check_report(reopened)
        check(reopened["geometry"] == before["geometry"] and reopened["pcb"] == after["pcb"],
              "geometry or netlist changed on reopen")
    data = base64.b64decode(reopened["cam"]["base64"], validate=True)
    check(0 < len(data) <= 2097152 and len(data) == reopened["cam"]["size"]
          and data.startswith(b"PK\x03\x04"), "incomplete Gerber archive")
    with (root.parent / "indicator-gerber.zip").open("xb") as out:
        out.write(data)
    return {"version": "4.1.128", "initial": before["pcbDrc"], "imported_once": True,
            "reopened_pcb": reopened["pcbDrc"], "reopened_schematic": reopened["schDrc"],
            "geometry_unchanged": True, "pins_and_device_identity": "match",
            "reopened_designators_mil": reopened["ink"],
            "pcb_sha256": sha(root / PCB), "schematic_sha256": sha(root / SCH)}
