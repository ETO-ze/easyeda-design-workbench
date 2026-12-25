"""RoboBridge G4 B1 example: audit a small, documented export, not a PCB file.

The expected assignments below are a design contract. They are intentionally
independent of the example's measured net names and placement coordinates.
"""

import argparse
import json
import math
import re
import sys
from pathlib import Path


SAMPLE = Path(__file__).resolve().parents[1] / "assets" / "robobridge" / "motion-b1.json"
FRAME = "top-left / top view / x right / y down / mm"
# LQFP100 pin, GPIO, peripheral signal, alternate function. Encoder A/B
# intentionally share a counter. Each independent pulse train gets its own.
TIMERS = {
    "X_STEP": (10, "PF9", "TIM15_CH1", "AF3"),
    "Y_STEP": (34, "PB2", "TIM20_CH1", "AF3"),
    "Z_STEP": (47, "PB10", "TIM2_CH3", "AF1"),
    "A_STEP": (67, "PC8", "TIM8_CH3", "AF4"),
    "XA": (20, "PA0", "TIM5_CH1", "AF2"),
    "XB": (21, "PA1", "TIM5_CH2", "AF2"),
    "YA": (28, "PA6", "TIM3_CH1", "AF2"),
    "YB": (29, "PA7", "TIM3_CH2", "AF2"),
    "ZA": (40, "PE9", "TIM1_CH1", "AF2"),
    "ZB": (42, "PE11", "TIM1_CH2", "AF2"),
    "AA": (59, "PD12", "TIM4_CH1", "AF2"),
    "AB": (60, "PD13", "TIM4_CH2", "AF2"),
}
ENABLE = {
    "J13": {"1": "RUN_N", "2": "GND"},
    "U16": {"1": "RUN_N", "19": "IO_ARM_N"},
    "U18": {"1": "RUN_N", "19": "ARM_N"},
    "U19": {"1": "RUN_N", "19": "ARM_N"},
}
GAP_MM = 2.0  # B1 design target between adjacent XH bodies, not a JST rating.


def exact_keys(obj, expected, where):
    if not isinstance(obj, dict) or set(obj) != set(expected):
        raise ValueError(f"{where}: expected exactly {sorted(expected)}")


def unique(items):
    data = {}
    for key, value in items:
        if key in data:
            raise ValueError(f"duplicate key {key!r}")
        data[key] = value
    return data


def number(value):
    return type(value) in (int, float) and -10000 < value < 10000 and math.isfinite(value)


def expected_ports():
    for i, a in enumerate("XYZA"):
        base = 31 + i * 10
        yield f"J{base}", ["5VS", a + "A_H", a + "B_H", a + "Z_H", "GND"]
        yield f"J{base+1}", [a + "L1", "GND", a + "L2"]
        yield f"J{base+2}", ["5VS", a + "P_OD", "5VS", a + "D_OD", "5VS", a + "E_OD"]
        yield f"J{base+3}", ["GND", a + "P_T", a + "D_T", a + "E_T"]


def audit(data):
    exact_keys(data, ["board", "frame", "timers", "ports", "enable"], "root")
    if data["board"] != "RoboBridge-G4-B1" or data["frame"] != FRAME:
        raise ValueError("expected B1 in top-left component-side mm, x right, y down")
    issues, counters = [], {}
    exact_keys(data["timers"], TIMERS, "timers")
    for name, expected in TIMERS.items():
        row = data["timers"][name]
        if not (isinstance(row, list) and len(row) == 4 and type(row[0]) is int
                and all(isinstance(v, str) for v in row[1:])
                and re.fullmatch(r"TIM[1-9][0-9]?_CH[1-4]", row[2])):
            raise ValueError(f"{name}: expected [pin, gpio, TIMn_CHn, af]")
        if tuple(row) != expected:
            issues.append(f"PINMUX {name}: expected {list(expected)}, got {row}")
        timer = row[2].split("_")[0]
        owner = name if name.endswith("_STEP") else name[0] + "_ENC"
        other = counters.setdefault(timer, owner)
        if other != owner:
            issues.append(f"TIMER {timer}: {other} conflicts with {owner}")

    exact_keys(data["enable"], ENABLE, "enable")
    for ref, pins in ENABLE.items():
        if data["enable"][ref] != pins:
            issues.append(f"ENABLE {ref}: expected {pins}, got {data['enable'][ref]}")

    exact_keys(data["ports"], dict(expected_ports()), "ports")
    xh = []
    for ref, nets in expected_ports():
        port = data["ports"][ref]
        exact_keys(port, ["nets", "xy", "rotation"], ref)
        xy, actual = port["xy"], port["nets"]
        if not (isinstance(xy, list) and len(xy) == 2 and all(number(v) for v in xy)
                and number(port["rotation"]) and isinstance(actual, list)
                and all(isinstance(v, str) for v in actual)):
            raise ValueError(f"{ref}: invalid net list, rotation or millimetre position")
        if actual != nets:
            issues.append(f"PINOUT {ref}: expected {nets}, got {actual}")
        if port["rotation"] != 90:
            issues.append(f"ROTATION {ref}: expected 90 degrees")
        x, y = xy
        is_xh = len(nets) in (5, 6)
        row_y = 114 if is_xh else 106.4
        if abs(y - row_y) > 0.050001:
            issues.append(f"ROW {ref}: expected y={row_y} mm")
        # A 5/6-position XH spans (N-1)*2.5 + 4.9 mm. Also require the
        # adjacent 2.54 mm header to be centred on its own XH in this design.
        width = (len(nets) - 1) * 2.5 + 4.9 if is_xh else len(nets) * 2.54
        if not width / 2 <= x <= 180 - width / 2:
            issues.append(f"EDGE {ref}: projected body outside 180 mm board")
        if is_xh:
            xh.append((ref, x, width))
        elif abs(x - xh[-1][1]) > 0.050001:
            issues.append(f"COLUMN {ref}: centre differs from {xh[-1][0]}")

    gaps = []
    for (left, x, w), (right, u, z) in zip(xh, xh[1:]):
        gap = u - x - (w + z) / 2
        gaps.append(gap)
        if gap < GAP_MM - 1e-8:
            issues.append(f"GAP {left}/{right}: {gap:.2f} mm < {GAP_MM:.2f} mm")
    return {"passed": not issues, "timer_instances": len(counters), "ports": len(data["ports"]),
            "min_xh_gap_mm": round(min(gaps), 4), "issues": issues}


def run_check(source=None, fault=None):
    data = json.loads((source or SAMPLE).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    result = audit(data)
    if fault and not result["passed"]:
        raise ValueError("the baseline already fails, refusing fault injection")
    if fault == "timer":
        data["timers"]["Y_STEP"][2] = "TIM15_CH2"
    elif fault == "polarity":
        nets = data["ports"]["J33"]["nets"]
        nets[0], nets[1] = nets[1], nets[0]
    elif fault == "gap":
        for ref in ("J33", "J34"):
            data["ports"][ref]["xy"][0] -= 1.0
    if fault:
        result = audit(data)
        result["injected"] = fault
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--input", type=Path, help="an export with the same B1 schema")
    group.add_argument("--fault", choices=("timer", "polarity", "gap"),
                       help="mutate only an in-memory copy of the built-in example")
    args = p.parse_args(argv)
    try:
        result = run_check(args.input, args.fault)
    except (OSError, ValueError, RecursionError) as exc:
        p.exit(2, f"Cannot check motion data: {exc}\n")
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
