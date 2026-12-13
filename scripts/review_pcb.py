"""Conservative two-layer source screening. Not native DRC, Gerber or release approval."""
import argparse
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import sys
from zipfile import BadZipFile

from check_pcb_pins import compare, documents, select_board, source_snapshot, strict_object

try:
    from shapely import LineString, Point, Polygon, box
    from shapely.affinity import rotate
    from shapely.errors import GEOSException
except ImportError:
    sys.exit("review requires Shapely 2.x; use a virtual environment")


MM = 0.0254
EPS = 0.0001  # mil; noise from five-decimal source coordinates, not a fab tolerance
LIMITS = ("min_width", "min_gap", "min_edge", "min_via_drill", "min_via_ring",
          "min_pth_drill", "min_pth_ring", "min_npth_drill", "min_npth_gap", "min_hole_gap")
META = {"META", "PRIMITIVE", "CANVAS", "ACTIVE_LAYER", "LAYER_PHYS", "RULE", "RULE_TEMPLATE",
        "RULE_SELECTOR", "SILK_OPTS", "PREFERENCE", "DELETE_DOC", "ELE_PLACEHOLDER", "D3_ATTRIBUTE",
        "SHELL", "SHELL_ENTITY", "BOSS", "CREASE"}
NON_COPPER = {3, 4, 5, 6, 7, 8, 9, 10, 13, 14, 48, 49, 50, 51, 53, 54, 55, 56, 57}


def metadata(kind, body):
    """Explicit allowlist: new geometry, panelization and inner layers are not screened."""
    layer = body.get("layerId")
    if kind == "LAYER":
        return (not body.get("use") or layer in NON_COPPER | {1, 2, 11, 12, 47})
    if kind == "PANELIZE":
        return body.get("on") is False
    if kind in {"STRING", "POLY", "LINE", "ARC", "FILL", "IMAGE", "OBJ", "RECT", "ATTR"}:
        return layer in NON_COPPER or (kind == "ATTR" and layer is None)
    return kind in META


def number(x, positive=False):
    if type(x) not in (float, int) or not math.isfinite(x) or (positive and x <= 0):
        raise ValueError("expected finite dimensions and positive sizes")
    return x


def load_rules(path):
    return parse_rules(path.read_bytes())


def parse_rules(data):
    raw = json.loads(data.decode("utf-8-sig"), object_pairs_hook=strict_object)
    keys = {"unit", "name", "net_widths", "bends", *LIMITS}
    if (not isinstance(raw, dict) or set(raw) != keys or raw["unit"] not in ("mm", "mil")
            or raw["bends"] not in ("45", "any") or not isinstance(raw["net_widths"], dict)
            or not isinstance(raw["name"], str) or not raw["name"].strip()):
        raise ValueError("invalid rule profile; see assets/prototype-2l.json")
    factor = MM if raw["unit"] == "mm" else 1
    rules = {k: number(raw[k], True) / factor for k in LIMITS}
    rules["net_widths"] = {k: number(v, True) / factor for k, v in raw["net_widths"].items()}
    rules["bends"] = raw["bends"]
    rules["name"] = raw["name"]
    return rules


def mm(v):
    return round(v * MM, 6) if math.isfinite(v) else None


def outline(path):
    if not isinstance(path, list):
        return
    if len(path) in (7, 8) and path[0] == "R" and all(v == 0 for v in path[5:]):
        x, y, w, h = map(number, path[1:5])
        if w > 0 and h > 0:
            return box(x, y-h, x+w, y)
    if len(path) >= 9 and path[2] == "L" and len(path) % 2 and len(path) <= 4097:
        parts = path[:2] + path[3:]
        if parts[:2] == parts[-2:] and all(type(v) in (int, float) for v in parts):
            points = list(map(number, parts))
            poly = Polygon(list(zip(points[::2], points[1::2])))
            if poly.is_valid and poly.area > 0:
                return poly


@dataclass
class Copper:
    label: str
    net: str
    layers: frozenset
    core: object  # point, line centre or exact rectangle
    radius: float  # drill-free envelope; no polygonal approximation of circles
    kind: str


def point(data):
    return number(data["centerX"]), number(data["centerY"])


def turn(x, y, angle):
    a = math.radians(number(angle))
    return x*math.cos(a) - y*math.sin(a), x*math.sin(a) + y*math.cos(a)


class Screen:
    def __init__(self, rules):
        self.rules = rules
        self.errors, self.warnings = [], []
        self.metal, self.holes = [], []
        self.junctions = defaultdict(list)
        self.bends, self.nominal_pads = set(), []
        self.board = None
        self.lengths = defaultdict(float)
        self.segments = set()
        self.minima = {key: math.inf for key in ("gap", "edge", "npth_gap", "hole_gap")}

    def issue(self, code, where, warn=False, **values):
        bucket = self.warnings if warn else self.errors
        if len(bucket) < 200:
            bucket.append(dict(code=code, at=where, **values))
        elif len(bucket) == 200:
            bucket.append(dict(code="TRUNCATED", at="more than 200 findings"))

    def floor(self, key, value, label, minimum=None):
        if key in self.minima:
            self.minima[key] = min(self.minima[key], value)
        target = self.rules["min_" + key] if minimum is None else minimum
        if value + EPS < target:
            self.issue("CLEARANCE" if key == "gap" else key.upper(), label,
                       measured_mm=mm(value), required_mm=mm(target))

    def trace(self, label, data):
        a = number(data["startX"]), number(data["startY"])
        b = number(data["endX"]), number(data["endY"])
        width, layer, net = number(data["width"], True), data["layerId"], data["netName"]
        if not isinstance(net, str) or not net:
            self.issue("UNNAMED_TRACK", label)
            return
        if math.dist(a, b) < EPS:
            self.issue("ZERO_LENGTH", label)
            return
        shape_key = layer, net, tuple(sorted((a, b)))
        if shape_key in self.segments:
            self.issue("DUPLICATE", label)
        self.segments.add(shape_key)
        self.floor("width", width, label, max(self.rules["min_width"], self.rules["net_widths"].get(net, 0)))
        angle = math.degrees(math.atan2(b[1]-a[1], b[0]-a[0]))
        if self.rules["bends"] == "45" and abs(angle - 45*round(angle/45)) > 0.05:
            self.issue("DIRECTION", label, angle=round(angle, 3))
        self.metal.append(Copper(label, net, frozenset([layer]), LineString([a, b]), width/2, "line"))
        self.lengths[net] += math.dist(a, b)
        for p, q in [(a, b), (b, a)]:
            self.junctions[net, layer, tuple(round(v, 4) for v in p)].append((label, q))

    def via(self, label, data):
        if data.get("viaType") != "NORMAL":
            self.issue("UNSUPPORTED", label, kind="not a through via")
            return
        pt, net = Point(point(data)), data["netName"]
        if not net:
            self.issue("UNNAMED_VIA", label)
        drill = number(data["holeDiameter"], True)
        outer = number(data["viaDiameter"], True)
        self.floor("via_drill", drill, label)
        self.floor("via_ring", (outer-drill)/2, label)
        self.holes.append((label, pt, drill/2, True))
        self.metal.append(Copper(label, net, frozenset([1, 2]), pt, outer/2, "via"))

    def pad(self, label, data, net, origin=(0, 0), angle=0, identity=None):
        layer = data["layerId"]
        if type(layer) is not int or layer not in (1, 2, 12) or data.get("specialPad"):
            self.issue("UNSUPPORTED", label, kind="pad stack")
            return
        dx, dy = turn(*point(data), angle)
        x, y = origin[0]+dx, origin[1]+dy
        pt = Point(x, y)
        pd = data["defaultPad"]
        w, h = number(pd["width"], True), number(pd["height"], True)
        hole = data.get("hole") or {}
        drill = number(hole.get("width", 0))
        if drill or hole.get("height") or layer == 12:
            if (layer != 12 or drill <= 0 or hole.get("height") != drill or hole.get("holeType") != "ROUND"
                    or data.get("padOffsetX", 0) or data.get("padOffsetY", 0) or type(data.get("plated")) is not bool):
                self.issue("UNSUPPORTED", label, kind="non-circular, unknown or offset hole")
                return
            plated = data["plated"]
            self.holes.append((label, pt, drill/2, plated))
            self.floor("pth_drill" if plated else "npth_drill", drill, label)
            if not plated:
                if net or pd["padType"] != "ELLIPSE" or max(w, h) > drill + EPS:
                    self.issue("UNSUPPORTED", label, kind="copper on NPTH")
                return
            self.floor("pth_ring", (min(w, h)-drill)/2, label)
        if pd["padType"] == "RECT" and not pd.get("radius"):
            # relativeAngle and padOffset describe the hole, not an SMD land.
            core = rotate(box(x-w/2, y-h/2, x+w/2, y+h/2), angle+number(data["padAngle"]), origin=(x, y))
            radius = 0
        elif pd["padType"] == "ELLIPSE" and w == h:
            core, radius = pt, w/2
        else:
            self.issue("UNSUPPORTED", label, kind="pad shape")
            return
        layers = frozenset([1, 2] if layer == 12 else [layer])
        self.metal.append(Copper(label, net, layers, core, radius, "pad"))
        self.nominal_pads.append({"pad": label, "net": net, "x_mm": mm(x), "y_mm": mm(y),
                                  "layer": layer, "width_mm": mm(w), "height_mm": mm(h),
                                  "shape": "rect" if radius == 0 else "circle",
                                  "rotation": (angle + number(data["padAngle"])) % 360,
                                  "identity": identity})

    def components(self, live, footprints):
        attrs, assignments = {}, {}
        for (kind, key), body in live.items():
            if kind == "ATTR" and body.get("key") in ("Footprint", "Designator"):
                field = body["parentId"], body["key"]
                if field in attrs:
                    self.issue("AMBIGUOUS_ATTRIBUTE", key)
                attrs[field] = body.get("value")
            if kind == "PAD_NET":
                typ, cid, num, elem = json.loads(key)
                if typ != kind or (cid, str(num), str(elem)) in assignments:
                    raise ValueError("ambiguous pad key")
                assignments[cid, str(num), str(elem)] = body["padNet"] or ""
        refs = set()
        for (kind, cid), component in live.items():
            if kind != "COMPONENT":
                continue
            ref = attrs.get((cid, "Designator"))
            fp = footprints.get(attrs.get((cid, "Footprint")))
            if not ref or ref in refs or not fp:
                self.issue("UNRESOLVED_COMPONENT", cid)
                continue
            refs.add(ref)
            if component["layerId"] != 1 or component.get("isMirror") or component.get("pinSwap"):
                self.issue("UNSUPPORTED", ref, kind="bottom, mirrored or swapped component")
                continue
            origin = number(component["x"]), number(component["y"])
            angle = number(component["angle"])
            count = 0
            for (typ, elem), item in fp.items():
                if typ == "PAD":
                    count += 1
                    num = str(item["num"])
                    key = (cid, num, elem)
                    if key not in assignments and item.get("plated", True):
                        self.issue("MISSING_PAD_NET", f"{ref}.{num}")
                    self.pad(f"{ref}.{num}", item, assignments.pop(key, ""), origin, angle, (ref, num))
                # Library layer palettes (often without layerId) and name declarations
                # are not copper. All actual footprint shapes still need known layers.
                elif typ not in {"LAYER", "NET"} and not metadata(typ, item):
                    self.issue("UNSUPPORTED", ref, kind=f"embedded {typ}")
            if count == 0:
                self.issue("NO_PADS", ref)
        if assignments:
            self.issue("ORPHAN_ASSIGNMENTS", "PAD_NET", count=len(assignments))

    def collect(self, live, footprints):
        boundaries, nets = [], set()
        for (kind, key), item in live.items():
            layer = item.get("layerId")
            if kind == "NET":
                pair = json.loads(key)
                if not isinstance(pair, list) or len(pair) != 2 or pair[0] != "NET":
                    raise ValueError("unsupported NET key")
                nets.add(pair[1])
            elif kind == "POLY" and item.get("polyType") == "BOARD_OUTLINE" and layer == 11:
                boundaries.append(outline(item["path"]))
            elif kind == "LINE" and type(layer) is int and layer in (1, 2):
                self.trace(key, item)
            elif kind == "VIA":
                self.via(key, item)
            elif kind == "PAD":
                self.pad(key, item, item.get("netName") or "")
            elif kind not in {"COMPONENT", "PAD_NET"} and not metadata(kind, item):
                self.issue("UNSUPPORTED", key, kind=kind)
        if len(boundaries) == 1 and boundaries[0] is not None:
            self.board = boundaries[0]
        else:
            self.issue("OUTLINE", "need one non-degenerate layer-11 BOARD_OUTLINE rectangle or closed simple polyline")
        self.components(live, footprints)
        if not self.segments or not self.nominal_pads:
            self.issue("EMPTY_LAYOUT", "missing routed lines or pads")
        for item in self.metal:
            if not isinstance(item.net, str):
                raise ValueError("invalid net name")
            if item.net and item.net not in nets:
                self.issue("UNDECLARED_NET", item.label, net=item.net)
        if not any(k in {"POUR", "POURED", "FILL"} and v.get("netName") == "GND" and v.get("layerId") in (1, 2)
                   for (k, _), v in live.items()):
            self.issue("NO_GROUND_REGION", "review reference planes and return paths", warn=True)
        if len(self.metal) + len(self.holes) > 2500:
            raise ValueError("small-board screening limit: 2500 copper and drill shapes")

    def corners(self):
        for (net, layer, origin), rays in self.junctions.items():
            if len(rays) == 1:
                pt = Point(origin)
                label = rays[0][0]
                if not any(c.label != label and c.net == net and layer in c.layers
                           and c.core.distance(pt) <= c.radius + EPS for c in self.metal):
                    self.issue("DANGLING", label, net=net, layer=layer, xy_mm=list(map(mm, origin)))
            if len(rays) != 2:  # not an ordinary bend; e.g., a branch
                continue
            pt = Point(origin)
            if any(c.kind != "line" and c.net == net and layer in c.layers
                   and c.core.distance(pt) <= c.radius + EPS for c in self.metal):
                continue  # pad/via entry, reviewed separately
            u, v = [math.atan2(p[1]-origin[1], p[0]-origin[0]) for _, p in rays]
            interior = round(math.degrees(math.acos(max(-1, min(1, math.cos(u-v))))), 3)
            if interior > 179.95:
                continue
            self.bends.add(interior)
            if self.rules["bends"] == "45" and abs(interior-135) > 0.05:
                self.issue("BEND", [r[0] for r in rays], net=net, layer=layer, interior_deg=interior,
                           xy_mm=list(map(mm, origin)))

    def edges(self):
        lands = [m for m in self.metal if m.kind == "pad" and len(m.layers) == 1]
        via_labels = {m.label for m in self.metal if m.kind == "via"}
        for i, (label, pt, radius, plated) in enumerate(self.holes):
            if label in via_labels:
                for land in lands:
                    edge_gap = land.core.distance(pt) - radius - land.radius
                    if edge_gap <= EPS:
                        self.issue("VIA_IN_PAD", [label, land.label], net=land.net,
                                   xy_mm=[mm(pt.x), mm(pt.y)])
            for other, centre, r, _ in self.holes[:i]:
                self.floor("hole_gap", pt.distance(centre)-radius-r, [label, other])
            if not plated:
                for metal in self.metal:
                    self.floor("npth_gap", metal.core.distance(pt)-radius-metal.radius, [label, metal.label])
            if self.board is not None and (not self.board.contains(pt)
                                           or pt.distance(self.board.boundary) <= radius):
                self.issue("HOLE_OUTSIDE", label)
        if self.board is not None:
            for metal in self.metal:
                d = self.board.boundary.distance(metal.core)
                if not self.board.covers(metal.core):
                    d = -d
                self.floor("edge", d-metal.radius, metal.label)

    def networks(self):
        parent = list(range(len(self.metal)))

        def root(i):
            while i != parent[i]:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        # One node per copper primitive. A plated barrel belongs to both sides;
        # unplated holes never enter this graph. Two unlabeled pads are NOT a net.
        for i, a in enumerate(self.metal):
            for j, b in enumerate(self.metal[:i]):
                if a.layers.isdisjoint(b.layers):
                    continue
                gap = a.core.distance(b.core) - a.radius - b.radius
                if a.net and a.net == b.net:
                    if gap <= EPS:
                        parent[root(i)] = root(j)
                else:
                    if gap <= EPS:
                        self.issue("SHORT", [a.label, b.label], nets=[a.net, b.net])
                    self.floor("gap", gap, [a.label, b.label])

        groups = defaultdict(lambda: defaultdict(list))
        for i, a in enumerate(self.metal):
            if a.net:
                groups[a.net][root(i)].append(a)
        for name, islands in groups.items():
            if len(islands) > 1:
                self.issue("OPEN", name, islands=len(islands),
                           members=[[e.label for e in items[:4]] for items in list(islands.values())[:8]])
            pads = [p for items in islands.values() for p in items if p.kind == "pad"]
            if len(pads) < 2:
                self.issue("SINGLE_OR_NO_PAD", name, pads=len(pads), warn=bool(pads))
        return len(groups)

    def prepare(self, dest, contract, report):
        """Draft shapes from the source, never electrical intent from observed copper."""
        if dest.exists() or dest.is_symlink():
            raise ValueError("template destination exists; choose a new directory")
        if not report["passed"] or not self.holes or not self.nominal_pads or self.board is None:
            raise ValueError("templates need a supported routed board with drilled features")
        review = {"confirmed": False, "source": {k: v for k, v in report.items()
                                                if k == "pcb" or k.endswith("_sha256")}}
        x0, y0, x1, y1 = self.board.bounds
        via_ids = {m.label for m in self.metal if m.kind == "via"}
        geom = {
            "workbench_review": review, "toleranceMm": 0.003,
            "board": {"expectedCopperLayers": 2, "widthMm": mm(x1-x0), "heightMm": mm(y1-y0),
                      "outlinePointsMm": [[mm(x-x0), mm(y1-y)] for x, y in self.board.exterior.coords]},
            "holes": [
                {"id": f"H{i}:{name}", "kind": ("via" if name in via_ids else "pin") if plated else "mount",
                 "shape": "ROUND", "xMm": mm(pt.x-x0), "yMm": mm(y1-pt.y), "plated": plated,
                 "rotationCanvasDeg": 0, "diameterMm": mm(2*r), "totalLengthMm": mm(2*r)}
                for i, (name, pt, r, plated) in enumerate(self.holes, 1)
            ]
        }
        pads = []
        pending = []
        for index, p in enumerate(self.nominal_pads, 1):
            if not p["identity"] or not all(p["identity"]):
                raise ValueError("templates require named component pads; standalone lands need manual mapping")
            ref, pin = p["identity"]
            land = {"id": f"P{index}:{ref}.{pin}", "ref": ref, "pin": pin, "x": p["x_mm"], "y": p["y_mm"],
                    "width": p["width_mm"], "height": p["height_mm"], "shape": p["shape"],
                    "rotation": p["rotation"], "layers": [1, 2] if p["layer"] == 12 else [p["layer"]]}
            if pin in contract.get(ref, {}):
                land["net"] = contract[ref][pin]
            else:
                pending.append(land["id"])
            pads.append(land)
        copper = {
            "schema": "easyeda-copper-expected/v1", "unit": "mm", "frame": "gerber",
            "workbench_review": review, "minPadCoverage": 0.999, "rejectUnassignedIslands": True,
            "files": {"top": "", "bottom": "", "pth": [], "npth": []},
            "expectedPadCount": len(pads), "pads": pads,
        }
        dest.mkdir(parents=True, exist_ok=False)
        for filename, data in (("holes.json", geom), ("pads.json", copper)):
            with (dest / filename).open("x", encoding="utf-8") as stream:
                json.dump(data, stream, indent=2)
        return {"confirmed": False, "unresolved_pad_ids": pending,
                "frames": "holes: upper left/Y down; pads: source XY in mm, confirm Gerber transform",
                "required": "Check outline, holes, layer/file roles, full pin population and frame independently"}

    def report(self, uuid, source):
        self.edges()
        self.corners()
        nets = self.networks()
        dims = None
        if self.board is not None:
            x0, y0, x1, y1 = self.board.bounds
            dims = [mm(x1-x0), mm(y1-y0)]
        counts = {k+"s": sum(c.kind == k for c in self.metal) for k in ("pad", "line", "via")}
        counts.update(nets=nets, npth=sum(not x[3] for x in self.holes))
        return {
            "scope": "Nominal source geometry, top components, two copper layers. Not an order decision.",
            "pcb": uuid, "profile": self.rules["name"], "release": "HOLD", "passed": not self.errors,
            "source_text_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "board_mm": dims, "counts": counts, "bends_deg": sorted(self.bends),
            "minima_mm": {k: mm(v) for k, v in self.minima.items()},
            "routed_length_mm": {k: mm(v) for k, v in sorted(self.lengths.items())},
            "holes_mm": [{"id": label, "x": mm(pt.x), "y": mm(pt.y), "drill": mm(2*r), "plated": plated}
                         for label, pt, r, plated in self.holes],
            "pads": self.nominal_pads, "warnings": self.warnings, "errors": self.errors,
            "not_checked": ["net intent and polarity", "etched copper and annular breakout",
                            "mask, paste, silk and assembly", "return paths, impedance and power", "native DRC"],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--pcb", required=True)
    parser.add_argument("--rules", type=Path, required=True)
    parser.add_argument("--contract", type=Path)
    parser.add_argument("--prepare-fab", type=Path)
    parser.add_argument("--expect-sha256", help="approved digest of the entire input file")
    args = parser.parse_args()
    if args.prepare_fab and not args.contract:
        parser.error("--prepare-fab needs a separately reviewed --contract")
    try:
        text, sha = source_snapshot(args.source, args.expect_sha256)
        uuid, live = select_board(text, args.pcb)
        profile = args.rules.read_bytes()
        screen = Screen(parse_rules(profile))
        screen.collect(live, documents(text, "FOOTPRINT"))
        extra = dict(input_sha256=sha, input_pinned=args.expect_sha256 is not None)
        if args.contract:
            raw = args.contract.read_bytes()
            contract = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=strict_object)
            pins = compare(live, contract)
            extra.update(contract_sha256=hashlib.sha256(raw).hexdigest(), pins=pins)
            wrong = [f"{r['ref']}.{r['pad']}" for r in pins if r["result"] != "match"]
            if wrong:
                screen.issue("PIN_CONTRACT", wrong[:20], count=len(wrong))
        report = screen.report(uuid, text)
        report.update(extra)
        report["profile_sha256"] = hashlib.sha256(profile).hexdigest()
        if args.prepare_fab and report["passed"]:
            report["unconfirmed_templates"] = screen.prepare(args.prepare_fab, contract, report)
        print(json.dumps(report, ensure_ascii=True, allow_nan=False, indent=2))
        return 0 if report["passed"] else 1
    except (OSError, ValueError, BadZipFile, RuntimeError, TypeError, KeyError, AttributeError,
            ArithmeticError, GEOSException, IndexError) as exc:
        parser.exit(2, f"PCB input error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
