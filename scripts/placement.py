"""Screen a board.js placement plan against inspected bounds, without touching EDA."""
import argparse
import json
import math
import sys
from pathlib import Path


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def bounds(obj):
    b = tuple(obj[k] for k in ("minX", "minY", "maxX", "maxY"))
    if not all(map(finite, b)) or b[0] >= b[2] or b[1] >= b[3]:
        raise ValueError(f"Invalid box {obj}")
    return b


def projected(c, p):
    left, bottom, right, top = bounds(c["bbox"])
    if p is None:
        return left, bottom, right, top
    if c.get("locked") or p.get("layer", c["layer"]) != c["layer"]:
        raise ValueError(f"Locked or side change: {c['ref']}")
    rotation = p.get("rotation", c["rotation"])
    if not all(map(finite, (p["x"], p["y"], c["x"], c["y"], rotation, c["rotation"]))):
        raise ValueError(f"Invalid position or angle: {c['ref']}")
    delta = (rotation - c["rotation"]) % 360
    if delta % 90:
        raise ValueError("Only multiples of 90 degrees relative to the inspected angle are supported")
    # Rotate about the footprint origin, which can differ from the bbox center.
    points = []
    for x in (left, right):
        for y in (bottom, top):
            dx, dy = x-c["x"], y-c["y"]
            for _ in range(int(delta // 90)):
                dx, dy = -dy, dx
            points.append((p["x"] + dx, p["y"] + dy))
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def conflicts(a, b, gap):
    return (a[0] < b[2]+gap and b[0] < a[2]+gap and
            a[1] < b[3]+gap and b[1] < a[3]+gap)


def screen(board, plan, gap, margin, box):
    if board.get("action") != "inspect" or board.get("units") != "mil" or plan.get("units", "mil") != "mil":
        raise ValueError("Expected inspect data and mil coordinates")
    if plan["action"] != "place" or not board["pcbId"] or plan["pcbId"] != board["pcbId"]:
        raise ValueError("Wrong placement action or PCB")
    if not all(finite(x) and x >= 0 for x in (gap, margin)):
        raise ValueError("Invalid clearance or margin")
    outline = bounds(board["outline"]["bbox"] if box is None else
                     dict(zip(("minX","minY","maxX","maxY"), box)))
    parts, moves = board["components"], plan["placements"]
    refs = {c.get("ref") for c in parts}
    targets = {p["ref"]: p for p in moves}
    if not all(isinstance(ref, str) and ref.strip() for ref in refs) or len(refs) != len(parts):
        raise ValueError("Ambiguous or missing designators")
    if not targets or len(targets) != len(moves) or not targets.keys() <= refs:
        raise ValueError("Duplicate, missing or unknown placement references")
    pairs, violations = [], []
    for c in parts:
        ref = c["ref"]
        b = projected(c, targets.get(ref))
        if (b[0] < outline[0]+margin or b[1] < outline[1]+margin or
                b[2] > outline[2]-margin or b[3] > outline[3]-margin):
            violations.append({"issue":"edge", "ref":ref, "bbox":b})
        for other, layer, bb in pairs:
            if c["layer"] == layer and conflicts(b, bb, gap):
                violations.append({"issue":"clearance", "refs":[other,ref], "layer":layer})
        pairs.append((ref,c["layer"],b))
    return {"pcbId": board["pcbId"], "screenPassed": not violations, "checked":len(parts),
            "units":"mil", "gap":gap, "margin":margin, "box":outline, "issues":violations}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inspection", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--gap", type=float, required=True, help="Same-side rectangular clearance in mil")
    parser.add_argument("--margin", type=float, required=True, help="Inset from box in mil")
    parser.add_argument("--box", type=float, nargs=4, metavar=("MINX","MINY","MAXX","MAXY"))
    args = parser.parse_args()
    try:
        data, plan = [json.loads(p.read_text(encoding="utf-8-sig")) for p in (args.inspection, args.plan)]
        report = screen(data, plan, args.gap, args.margin, args.box)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, allow_nan=False, indent=2))
    return int(not report["screenPassed"])


if __name__ == "__main__":
    sys.exit(main())
