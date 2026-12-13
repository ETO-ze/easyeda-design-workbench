"""Screen a narrow EasyEDA Gerber dialect for edge/cutout and legend problems.

No electrical/net inference. No GUI. All positions are in original Gerber mm.
Unsupported input stops the check, rather than silently skipping a layer.
"""
import hashlib
import math
from pathlib import Path
import re
import sys
from zipfile import BadZipFile, ZipFile

from check_pcb_pins import check_digest
from fab_review import bound_archive, digest, preflight


LAYERS = {
    "GKO": "BoardOutlineLayer", "GTL": "TopLayer", "GBL": "BottomLayer",
    "GTO": "TopSilkscreenLayer", "GBO": "BottomSilkscreenLayer",
    "GTS": "TopSolderMaskLayer", "GBS": "BottomSolderMaskLayer",
}
NAMES = {f"Gerber_{layer}.{ext}": ext for ext, layer in LAYERS.items()}
ANCILLARY = {"Gerber_TopPasteMaskLayer.GTP", "Gerber_BottomPasteMaskLayer.GBP",
             "Gerber_DocumentLayer.GDL", "Gerber_DrillDrawingLayer.GDD"}
# Exact RoundRect aperture macro body exported by 3.2.91 and 4.1.128, not a general AM interpreter.
ROUNDRECT = "4e63a5cd72d217abaa94a76cca9550d875d7ecfa80a51e21d11fb91c10c73dd1"
GUARD_MM = 0.005  # engineering review band; NOT a fab tolerance or a certified error bound


def parser_engine(tools):
    scripts = preflight(tools).resolve()
    sys.path.insert(0, str(scripts))
    try:
        import check_manufacturing as geom
        import check_copper_connectivity as engine
        if any(Path(m.__file__).resolve() != scripts / (m.__name__ + ".py") for m in (engine, geom)):
            raise ValueError("unexpected Gerber parser module")
        return engine
    finally:
        sys.path.pop(0)


def read_layers(archive):
    layers = {}
    with ZipFile(archive) as z:
        for entry in z.infolist():
            name = entry.filename
            if name in ANCILLARY or re.fullmatch(r"[^/\\]+\.(?:DRL|txt|json)", name):
                continue
            ext = NAMES.get(name)
            if ext is None or entry.file_size > 2**20:
                raise ValueError(f"unexpected layer or member over 1 MiB: {name[:96]}")
            raw = z.read(entry).decode("utf-8-sig")
            if re.findall(r"G04\s+Layer:\s*([^*]+)\*", raw) != [LAYERS[ext]]:
                raise ValueError(f"missing or contradictory EasyEDA layer header: {ext}")
            if raw.count("*") > 15000:
                raise ValueError(f"too many commands on {ext}")
            check_dialect(raw, ext)
            layers[ext] = raw
    if set(layers) != set(LAYERS):
        raise ValueError("need both copper, both masks, both silks and outline with original filenames")
    return layers


def check_dialect(raw, ext):
    """Reject hidden X2 annotations and modal shorthand not emitted by this exporter."""
    if "#@!" in raw or re.search(r"%\s*T[FADO]\b", raw):
        raise ValueError(f"{ext}: X2 attributes require a separate layer review")
    if raw.count("%FS") != 1 or raw.count("%MOMM*%") != 1:
        raise ValueError(f"{ext}: need one explicit metric precision declaration")
    # Bound the curved interpolation budget before invoking the parser.
    body = re.sub(r"%[^%]*%", "", raw)
    arc_mode = False
    arcs = 0
    for cmd in body.split("*"):
        cmd = cmd.strip()
        if not cmd or cmd.startswith("G04") or cmd in ("G75", "M02"):
            continue
        if re.fullmatch(r"(?:G54)?D[1-9]\d{1,3}", cmd):
            continue
        fields = re.fullmatch(r"(G0[123])?X-?\d{1,9}Y-?\d{1,9}(I-?\d{1,9}J-?\d{1,9})?D0([123])", cmd)
        if not fields:
            raise ValueError(f"{ext}: require explicit XY and D operations")
        mode, center, action = fields.groups()
        if mode:
            arc_mode = mode in ("G02", "G03")
        if arc_mode:
            arcs += 1
            if not center or action != "1" or arcs > 128 or ext not in ("GKO", "GTO", "GBO"):
                raise ValueError(f"{ext}: unsupported or excessive arcs")
        elif center:
            raise ValueError(f"{ext}: unexpected arc offset on a line")


def parse(engine, raw, ext):
    r = engine.parse_gerber(raw)
    if (r["unknown"] or r["unit"] != "mm" or r["fileFunction"] is not None or r["regions"]
            or r["format"] not in ("FSLAX26Y26", "FSLAX45Y45")
            or any(s["polarity"] != "dark" for s in r["paths"] + r["flashRecords"])):
        raise ValueError(f"{ext}: unsupported Gerber syntax, region, unit, format, attributes or polarity")
    if len(r["paths"]) + r["flashes"] > 5000:
        raise ValueError(f"{ext}: too many features")
    for name, items in r["macros"].items():
        if (ext not in ("GTS", "GBS") or name != "RoundRect"
                or hashlib.sha256("*".join(items).encode()).hexdigest() != ROUNDRECT):
            raise ValueError(f"{ext}: unrecognized aperture macro")
    return r


def positive(x):
    if not math.isfinite(x) or not 0 < x <= 100:
        raise ValueError("expected a finite positive dimension, at most 100 mm")
    return x


def stroke_width(layer, path):
    ap = layer["apertures"][path["aperture"]]
    if ap["shape"] != "C":
        raise ValueError("expected a solid circular drawing aperture")
    return positive(float(ap["parameters"]))


def profile(layer):
    """Take GKO centerlines, never the width of the tool used to draw them."""
    from shapely.geometry import Polygon
    if layer["flashes"] or not layer["paths"]:
        raise ValueError("profile must contain drawn closed paths")
    loops, chain = [], []
    for row in layer["paths"]:
        stroke_width(layer, row)
        pts = row["points"]
        if chain and chain[-1] != pts[0]:
            raise ValueError("profile is not a sequence of contiguous rings")
        if any(a == b for a, b in zip(pts, pts[1:])):
            raise ValueError("degenerate outline stroke")
        chain.extend(pts[1:] if chain else pts)
        if chain[-1] == chain[0]:
            if len(chain) < 4 or len(loops) >= 65:
                raise ValueError("degenerate or excessive outline rings")
            ring = Polygon(chain)
            if not ring.is_valid or not ring.area:
                raise ValueError("non-simple outline")
            loops.append(ring)
            chain = []
    if chain or not loops:
        raise ValueError("open outline")
    outer = max(loops, key=lambda ring: ring.area)
    inner = [p for p in loops if p is not outer]
    if (any(not outer.contains(p) or outer.boundary.intersects(p) for p in inner)
            or any(a.intersects(b) for i, a in enumerate(inner) for b in inner[:i])):
        raise ValueError("multiple boards, touching contours or nested cutouts are not supported")
    return Polygon(outer.exterior, [p.exterior for p in inner])


def solder_openings(engine, layer):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    if layer["paths"]:
        raise ValueError("only flashed mask openings are supported")
    shapes = []
    for row in layer["flashRecords"]:
        ap = layer["apertures"][row["aperture"]]
        vals = [float(x) for x in ap["parameters"].split("X")]
        if ap["shape"] == "RoundRect":
            d, a, b, c, e = vals
            x, y = row["point"]
            corners = Polygon([(x+a, y+b), (x+c, y+e), (x-a, y-b), (x-c, y-e)])
            if not corners.is_valid or not corners.area or max(map(abs, vals)) > 100:
                raise ValueError("invalid rounded opening")
            shapes.append(corners.buffer(positive(d)/2, quad_segs=128))
        else:
            for size in vals:
                positive(size)
            shapes.append(engine.aperture(ap, row["point"], 1))
    return unary_union(shapes)


def legend(layer):
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    if layer["flashes"]:
        raise ValueError("silk flashes are not supported")
    strokes, widths = [], []
    for row in layer["paths"]:
        w = stroke_width(layer, row)
        strokes.append(LineString(row["points"]).buffer(w / 2, quad_segs=128))
        widths.append(w)
    return unary_union(strokes), min(widths, default=None)


def xy(seq):
    return [round(float(v), 6) for v in seq]


def measure_side(engine, files, side, board, limits, findings):
    from shapely.ops import nearest_points

    def finding(code, **fields):
        findings.append({"code": code, "side": side, **fields})

    def measure(a, b, rule, code, **label):
        gap = float(a.distance(b))
        if not math.isfinite(gap):
            raise ValueError(f"{side}: no reliable distance")
        pair = nearest_points(a, b)
        result = {"gap_mm": round(gap, 6), "nearest_mm": [xy(p.coords[0]) for p in pair]}
        limit = limits[rule]
        if gap <= limit + GUARD_MM:
            finding(code if gap < limit - GUARD_MM or gap == 0 else "NEAR_LIMIT",
                    check=code, minimum_mm=limit, **result, **label)
        return result

    tag = "GT" if side == "top" else "GB"
    cu, mask, silk = (tag + suffix for suffix in ("L", "S", "O"))
    copper_layer = parse(engine, files[cu], cu)
    if any(row["mode"] != 1 for row in copper_layer["paths"]):
        raise ValueError(f"{side}: unsupported curved copper")
    for ap in copper_layer["apertures"].values():
        for value in ap["parameters"].split("X"):
            positive(float(value))
    copper, _ = engine.render_gerber(files[cu])
    openings = solder_openings(engine, parse(engine, files[mask], mask))
    ink, width = legend(parse(engine, files[silk], silk))
    if copper.is_empty or openings.is_empty or not all(g.is_valid for g in (copper, openings, ink)):
        raise ValueError(f"{side}: require usable copper and mask and a valid legend layer")
    measurements = {
        "outer": measure(copper, board.exterior, "edge_mm", "COPPER_EDGE"),
        "cutouts": [measure(copper, ring, "edge_mm", "COPPER_CUTOUT", cutout=i)
                    for i, ring in enumerate(board.interiors, 1)],
        "silk_to_mask": None, "min_silk_stroke_mm": width,
    }
    for code, geom in [("COPPER_OUTSIDE", copper), ("SILK_OUTSIDE", ink)]:
        if not geom.is_empty and not board.covers(geom):
            outside = geom.difference(board)
            finding(code, area_mm2=round(outside.area, 6), bounds_mm=xy(outside.bounds))
    if width is not None:
        measured = measure(ink, openings, "silk_gap_mm", "SILK_MASK")
        measured["overlap_mm2"] = round(ink.intersection(openings).area, 6)
        measurements["silk_to_mask"] = measured
        if width < limits["stroke_mm"]:
            finding("THIN_SILK", minimum_mm=limits["stroke_mm"], measured_mm=width)
    return measurements


def screen(tools, archive, edge, silk_gap, stroke, *, expected=None):
    engine = parser_engine(tools)
    from shapely.errors import ShapelyError
    limits = {"edge_mm": positive(edge), "silk_gap_mm": positive(silk_gap), "stroke_mm": positive(stroke)}
    try:
        bound_archive(archive)
        start = digest(archive)
        check_digest(start, expected)
        files = read_layers(archive)
        board = profile(parse(engine, files["GKO"], "GKO"))
        findings = []
        sides = {side: measure_side(engine, files, side, board, limits, findings)
                 for side in ("top", "bottom")}
        if digest(archive) != start:
            raise ValueError("archive changed during review")
    except (BadZipFile, NotImplementedError, ArithmeticError, ShapelyError, IndexError) as exc:
        raise ValueError(f"incomplete Gerber geometry: {exc}") from exc
    return {
        "passed": not findings, "release": "HOLD", "gerber_sha256": start, "input_pinned": expected is not None,
        "scope": "Nominal routed GKO centerlines, copper, flashed mask openings and drawn silk. "
                 "Not net connectivity, drills, milling tolerance, text legibility or release.",
        "frame": "Gerber XY in mm; not mirrored, not normalized",
        "limits": limits, "review_band_mm": GUARD_MM,
        "board_bounds_mm": xy(board.bounds), "cutout_bounds_mm": [xy(r.bounds) for r in board.interiors],
        "sides": sides, "findings": findings,
    }
