"""Build a DC copper model from a confirmed two-layer, straight-track inspection."""
import argparse
import json
import math
import sys
from pathlib import Path

from power import analyze, fields, label, number, require, unique


def point(obj, prefix=""):
    keys = (prefix + "X", prefix + "Y") if prefix else ("x", "y")
    return tuple(number(obj[k], k, positive=False) for k in keys)


def distance(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)
    t = min(1.0, max(0.0, t))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def side(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def check_pair(a, b, c, d, gap, ids):
    shared = {a, b} & {c, d}
    if shared:
        origin = next(iter(shared))
        x, y = (b if a == origin else a), (d if c == origin else c)
        # Permit adjacent segments at a real junction, but not a doubled-back path.
        require(min(distance(x, origin, y), distance(y, origin, x)) > 1e-9,
                f"overlapping centerlines: {ids}")
        return
    crossing = (side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0)
    clearance = min(distance(a, c, d), distance(b, c, d), distance(c, a, b), distance(d, a, b))
    require(not crossing and clearance > gap, f"crossing, T or non-endpoint contact: {ids}")


def model(board, cfg, case, warnings):
    fields(case, ("name", "net", "ref", "terminals"), ("limits", "rho_ohm_m"))
    net = label(case["net"])
    require(net in board["nets"], f"missing net: {net}")
    require(not any(p["net"] == net for p in board["pours"]), f"{net}: copper pour requires manual model")
    copper = number(cfg["thickness_um"], "thickness_um")
    tol = number(cfg.get("pad_tolerance_mil", 0), "pad_tolerance_mil", positive=False)
    require(0 <= tol <= 0.1, "pad_tolerance_mil must be 0..0.1 mil")
    paths, endpoints, originals = [], set(), {}
    for t in board["tracks"]:
        if t["net"] != net:
            continue
        layer, uid = t["layer"], label(t["id"])
        require(type(layer) is int and layer in (1, 2), f"unsupported track layer: {uid}")
        a, b = point(t, "start"), point(t, "end")
        require(a != b, f"zero-length track: {uid}")
        width = number(t["lineWidth"], "lineWidth")
        key = layer, frozenset((a, b))
        if key in originals:
            old, prev = originals[key]
            require(width == prev and old != uid, f"ambiguous overlap: {old}, {uid}")
            warnings.append(f"{net}: identical copper {uid} counted once with {old}")
            continue
        originals[key] = uid, width
        for other, level, c, d, w in paths:
            if level == layer:
                check_pair(a, b, c, d, (width + w) / 2, (uid, other))
        paths.append((uid, layer, a, b, width))
        endpoints.update(((layer, a), (layer, b)))
    require(paths, f"{net}: no straight copper tracks found")
    node = {k: f"@{k[0]}:{k[1][0]},{k[1][1]}" for k in endpoints}
    assigned, pads, refs = set(), set(), set()
    for component in board["components"]:
        ref = label(component["ref"])
        require(ref not in refs, f"ambiguous designator: {ref}")
        refs.add(ref)
        require(isinstance(component["pads"], list), "inspect with pads:true")
        for pad in component["pads"]:
            if pad["net"] != net:
                continue
            pin = pad["pin"]
            require(type(pin) in (str, int), "invalid pad number")
            name = ref + "." + label(str(pin))
            require(not name.startswith("@") and name not in pads, f"ambiguous pad: {name}")
            require(sum(str(p["pin"]) == str(pin) for p in component["pads"]) == 1,
                    f"repeated pad number: {name}")
            pos, layer = point(pad), pad["layer"]
            require(type(layer) is int and layer in (1, 2), f"unsupported pad layer or plated pad: {name}")
            choices = [k for k in endpoints if k[0] == layer and math.dist(pos, k[1]) <= tol]
            require(len(choices) == 1 and choices[0] not in assigned,
                    f"{name}: expected one unique same-layer endpoint within {tol} mil")
            k = choices[0]
            if pos != k[1]:
                warnings.append(f"{name} matched {node[k]} at {math.dist(pos, k[1]):.6g} mil")
            node[k] = name
            assigned.add(k)
            pads.add(name)
    require(isinstance(case["terminals"], dict), "expected terminals")
    named = {name for group in case["terminals"] for name in group.split()} | {case["ref"]}
    require(named <= pads, f"{net}: unknown pad(s) {named - pads}")
    edges = [dict(id=uid, a=node[layer, a], b=node[layer, b], kind="trace",
                  length_mm=math.dist(a, b) * 0.0254, width_mm=w * 0.0254, thickness_um=copper)
             for uid, layer, a, b, w in paths]
    vias = {}
    for v in board["vias"]:
        if v["net"] != net:
            continue
        pos, uid = point(v), label(v["id"])
        require(type(v["viaType"]) is int and v["viaType"] == 0, f"unsupported via type: {uid}")
        hole = number(v["holeDiameter"], "holeDiameter")
        diameter = number(v["diameter"], "diameter")
        require(diameter > hole, f"invalid annulus: {uid}")
        require(all((layer, pos) in endpoints for layer in (1, 2)),
                f"{uid}: via requires exact track endpoints on both layers")
        require(not any((layer, pos) in assigned for layer in (1, 2)), f"via in pad: {uid}")
        require(all(math.dist(pos, q) > (diameter + d) / 2 for q, d in vias.items()),
                f"ambiguous or overlapping via: {uid}")
        vias[pos] = diameter
        for other, _, a, b, w in paths:
            require(pos in (a, b) or distance(pos, a, b) > (diameter + w) / 2,
                    f"via touches non-endpoint: {uid}, {other}")
        edges.append(dict(id=uid, a=node[1, pos], b=node[2, pos], kind="via", hole_mm=hole * 0.0254,
                          length_mm=number(cfg.get("via_length_mm"), "via_length_mm"),
                          plating_um=number(cfg.get("plating_um"), "plating_um")))
    output = dict(case, required_nodes=sorted(pads), segments=edges)
    report = analyze(output)
    require(report["status"] != "disconnected",
            f"{net}: disconnected, inspect manually: {report.get('unreachable')}")
    return output


def convert(board, cfg):
    require(board.get("stackupConsistent", True) is True and board.get("copperLayers", [1,2]) == [1,2],
            "Automatic DC extraction only supports a consistent two-layer board")
    fields(cfg, ("pcbId", "confirmed_endpoints_only", "thickness_um", "cases"),
           ("note", "via_length_mm", "plating_um", "pad_tolerance_mil"))
    require(board["action"] == "inspect" and board["units"] == "mil", "expected board.js mil inspection")
    require(label(board["pcbId"]) == cfg["pcbId"], "wrong PCB")
    require(cfg["confirmed_endpoints_only"] is True,
            "verify two-layer straight-track topology and absence of unreported copper first")
    for key in ("components", "tracks", "vias", "pours", "nets"):
        require(isinstance(board[key], list), "inspect with pads:true and copper:true")
    require(isinstance(cfg["cases"], list) and cfg["cases"], "expected cases")
    require(all(c["net"] not in board.get("nonLinearNets", []) for c in cfg["cases"]),
            "Arc or polyline detected. Model this network manually")
    warnings = []
    cases = [model(board, cfg, c, warnings) for c in cfg["cases"]]
    require(len({c["name"] for c in cases}) == len(cases), "duplicate case names")
    return {"note": {"pcbId": board["pcbId"], "source": cfg.get("note"),
                     "assumption": "two-layer endpoint model; verify pad contacts and missing copper",
                     "warnings": warnings}, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inspect", type=Path)
    parser.add_argument("loads", type=Path)
    parser.add_argument("--json", type=Path, required=True, help="New model for power.py")
    args = parser.parse_args()
    try:
        data = convert(*(json.loads(p.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
                         for p in (args.inspect, args.loads)))
        output = json.dumps(data, allow_nan=False, indent=2, ensure_ascii=False)
        with args.json.open("x", encoding="utf-8") as f:
            f.write(output + "\n")
        for message in data["note"]["warnings"]:
            print(f"warning: {message}", file=sys.stderr)
        print(f"Created {len(data['cases'])} case(s). Check note and run power.py for limits.")
    except (OSError, ArithmeticError, ValueError, KeyError, AttributeError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
