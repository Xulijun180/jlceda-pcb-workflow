"""Plan placement and ordered routing batches offline, never edit an EDA project."""
import argparse
import json
import math
from collections import Counter
from pathlib import Path

if __package__:
    from .placement import bounds, conflicts, finite, projected, screen
else:
    from placement import bounds, conflicts, finite, projected, screen


def require(ok, message):
    if not ok:
        raise ValueError(message)


def rectangle(row):
    require(isinstance(row, list) and len(row) == 4, "Expected [left,bottom,right,top]")
    return bounds(dict(zip(("minX", "minY", "maxX", "maxY"), row)))


def nonneg(x):
    require(finite(x) and x >= 0, f"Expected finite nonnegative number: {x}")
    return x


def batches(rules, nets, pcb):
    result, scheduled = [], set()
    require(isinstance(rules, list), "routing must be an ordered list")
    for row in rules:
        mode, wanted = row["mode"], row["nets"]
        require(set(row) == {"mode", "nets"} and mode in ("manual", "auto"), "Invalid routing mode")
        require(isinstance(wanted, list) and wanted and len(set(wanted)) == len(wanted)
                and set(wanted) <= nets and not scheduled.intersection(wanted), "Unknown or duplicate route net")
        scheduled.update(wanted)
        item = {"mode": mode, "nets": wanted}
        if mode == "auto":
            item["request"] = {"action": "autoroute", "pcbId": pcb, "nets": wanted, "write": False}
        result.append(item)
    return result, sorted(nets - scheduled)


def optimize(board, rules):
    """Coordinate descent with hard constraints ordered ahead of weighted pin span."""
    allowed = {"pcbId", "movable", "box", "gap", "margin", "step", "iterations", "rotate",
               "keepouts", "distances", "net_weights", "routing"}
    require(isinstance(rules, dict) and not set(rules) - allowed, "Unknown placement setting")
    pcb, order = rules["pcbId"], rules["movable"]
    require(isinstance(pcb, str) and pcb.strip() and pcb == board["pcbId"] and
            board["action"] == "inspect" and board["units"] == "mil", "Wrong inspection or PCB")
    require(isinstance(order, list) and order and len(order) == len(set(order)), "Invalid movable list")
    rotate = rules.get("rotate", [])
    require(isinstance(rotate, list) and set(rotate) <= set(order), "Only movable parts can rotate")
    step, limit = nonneg(rules["step"]), rules.get("iterations", 20)
    require(step > 0 and type(limit) is int and 1 <= limit <= 200, "step must be positive, iterations 1..200")
    box = rectangle(rules["box"])
    if "outline" in board:
        edge = bounds(board["outline"]["bbox"])
        require(box[0] >= edge[0] and box[1] >= edge[1] and box[2] <= edge[2] and box[3] <= edge[3],
                "Placement box extends beyond inspected outline")
    gap, margin = nonneg(rules["gap"]), nonneg(rules["margin"])
    require(isinstance(rules.get("keepouts", []), list), "Invalid keepouts")
    keepouts = [rectangle(x) for x in rules.get("keepouts", [])]
    nets = set(board["nets"])
    require(all(isinstance(x, str) and x.strip() for x in nets), "Invalid nets")
    groups, unplanned = batches(rules.get("routing", []), nets, pcb)
    differential = {pair[key] for pair in board.get("diffPairs", [])
                    for key in ("positiveNet", "negativeNet")}
    require(not any(row["mode"] == "auto" and differential.intersection(row["nets"]) for row in groups),
            "Use manual routing for differential networks")
    weights = rules.get("net_weights", {})
    require(isinstance(weights, dict) and set(weights) <= nets, "Unknown weighted net")
    for value in weights.values():
        nonneg(value)
    parts = {c["ref"]: c for c in board["components"]}
    require(len(parts) == len(board["components"]) and set(order) <= parts.keys(), "Unknown or duplicate ref")
    pose, pads, names = {}, {}, Counter()
    for ref, c in parts.items():
        require(isinstance(ref, str) and ref.strip() and c["layer"] in (1, 2)
                and type(c["locked"]) is bool and not (c["locked"] and ref in order), f"Invalid or locked: {ref}")
        require(all(finite(c[k]) for k in ("x", "y", "rotation")), f"Invalid coordinates: {ref}")
        pose[ref] = {k: c[k] for k in ("ref", "x", "y", "rotation", "layer")}
        require(isinstance(c["pads"], list), "Inspect with pads:true")
        pads[ref] = []
        for p in c["pads"]:
            n = p.get("net")
            require((n in (None, "") or n in nets) and finite(p["x"]) and finite(p["y"]), "Invalid pad")
            key = f"{ref}.{p['pin']}"
            pads[ref].append((n, key, p["x"] - c["x"], p["y"] - c["y"]))
            names[key] += 1
    distances = rules.get("distances", [])
    require(isinstance(distances, list), "Invalid distances")
    for d in distances:
        require(set(d) == {"a", "b", "max"} and d["a"] != d["b"] and
                all(names[d[k]] == 1 for k in ("a", "b")), "Unknown or ambiguous pin pair")
        nonneg(d["max"])
    start = {ref: p.copy() for ref, p in pose.items()}
    moving = set(order)

    def evaluate():
        issues, penalty, placed, pins, points = [], 0.0, [], {}, {}
        for ref, c in parts.items():
            p = pose[ref]
            b = projected(c, p if ref in moving else None)
            overflow = max(0, box[0]+margin-b[0], box[1]+margin-b[1],
                           b[2]+margin-box[2], b[3]+margin-box[3])
            if overflow:
                issues.append(f"edge {ref}")
                penalty += overflow
            for other, layer, bb in placed:
                if layer == c["layer"] and conflicts(b, bb, gap):
                    issues.append(f"clearance {ref}/{other}")
                    penalty += gap + min(b[2]-bb[0], bb[2]-b[0], b[3]-bb[1], bb[3]-b[1])
            placed.append((ref, c["layer"], b))
            for idx, area in enumerate(keepouts):
                if conflicts(b, area, gap):
                    issues.append(f"keepout {ref} #{idx+1}")
                    penalty += gap + min(b[2]-area[0], area[2]-b[0], b[3]-area[1], area[3]-b[1])
            turns = round((p["rotation"] - c["rotation"]) / 90) % 4
            for net, key, dx, dy in pads[ref]:
                for _ in range(turns):
                    dx, dy = -dy, dx
                xy = p["x"]+dx, p["y"]+dy
                pins[key] = xy
                if net:
                    points.setdefault(net, []).append(xy)
        for d in distances:
            length = math.dist(pins[d["a"]], pins[d["b"]])
            if length > d["max"]:
                issues.append(f"distance {d['a']}/{d['b']} {length:g} > {d['max']}")
                penalty += length - d["max"]
        spans = {}
        for n, pts in points.items():
            xs, ys = zip(*pts)
            spans[n] = max(xs)-min(xs) + max(ys)-min(ys)
        score = math.fsum(v * weights.get(n, 1) for n, v in spans.items())
        require(finite(score) and finite(penalty), "Nonfinite geometry or score")
        return (len(issues), penalty, score), {"issues": issues, "weightedHPWL": score, "spanMil": spans}

    rank, before = evaluate()
    after = before
    tried = 0
    for i in range(limit):
        changed = False
        for ref in order:
            orig = best = pose[ref]
            for angle in ((0, 90, 180, 270) if ref in rotate else (0,)):
                for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1),
                               (1, 1), (-1, 1), (1, -1), (-1, -1)):
                    if not (dx or dy or angle):
                        continue
                    pose[ref] = dict(orig, x=orig["x"]+dx*step, y=orig["y"]+dy*step,
                                     rotation=(orig["rotation"]+angle) % 360)
                    candidate, detail = evaluate()
                    tried += 1
                    if candidate < rank:
                        rank, after, best = candidate, detail, pose[ref]
                        changed = True
            pose[ref] = best
        if not changed:
            break
    plan = dict(action="place", pcbId=pcb, units="mil", write=False,
                baseline=[dict(start[r], locked=c["locked"]) for r, c in parts.items()],
                placements=[pose[r] for r in order if pose[r] != start[r]])
    checked = screen(board, dict(plan, placements=[pose[r] for r in order]), gap, margin, box)
    ok = not after["issues"] and checked["screenPassed"]
    notes = []
    if not all(isinstance(board.get(k), list) for k in ("tracks", "vias", "pours", "nonLinearNets")):
        notes.append("Copper data incomplete. Inspect with copper:true before moving.")
    if any(board.get(k) for k in ("tracks", "vias", "pours", "nonLinearNets")):
        notes.append("Existing copper: review connections and re-route after moving. No copper removed.")
    return {"pcbId": pcb, "pass": ok, "issues": after["issues"] + checked["issues"],
            "warnings": notes, "before": before, "after": after, "iterations": i+1, "tried": tried,
            "plan": plan if ok and plan["placements"] else None,
            "routing": groups if ok else [], "unplannedNets": unplanned}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("rules", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        def unique(pairs):
            d = dict(pairs)
            require(len(d) == len(pairs), "Duplicate JSON field")
            return d
        data = optimize(*(json.loads(p.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
                          for p in (args.board, args.rules)))
        args.out.mkdir(parents=True, exist_ok=False)

        def save(name, obj):
            with (args.out / name).open("x", encoding="utf-8") as f:
                json.dump(obj, f, indent=2, ensure_ascii=False, allow_nan=False)

        if data["plan"]:
            save("place.json", data["plan"])
        for pos, group in enumerate(data["routing"], 1):
            if group["mode"] == "auto":
                save(f"route-{pos:02d}.json", group["request"])
        save("report.json", data)
        print(f"pass={data['pass']}, weighted HPWL {data['before']['weightedHPWL']:g} -> {data['after']['weightedHPWL']:g}")
        return int(not data["pass"])
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
