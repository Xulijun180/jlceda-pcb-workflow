"""Check declared multilayer, routing, skew and return-path constraints on an inspect snapshot."""
import argparse
import json
import math
import sys
from pathlib import Path


def need(ok, message):
    if not ok:
        raise ValueError(message)


def keys(obj, required, optional=()):
    need(isinstance(obj, dict) and obj, "expected a nonempty object")
    need(set(required) <= obj.keys(), f"missing keys {set(required) - obj.keys()}")
    extra = obj.keys() - set(required) - set(optional)
    need(not extra, f"unknown keys {extra}")


def num(v, minimum=None):
    need(type(v) in (int, float) and math.isfinite(v) and (minimum is None or v >= minimum),
         f"invalid numeric value {v!r}")
    return v


def ids(values):
    need(isinstance(values, list) and values and all(type(x) is int and x > 0 for x in values)
         and len(set(values)) == len(values), "invalid copper layer IDs")
    return set(values)


def point(obj, prefix=""):
    x, y = (prefix + "X", prefix + "Y") if prefix else ("x", "y")
    return num(obj[x]), num(obj[y])


def intersects(track, box, extra):
    """Clip a segment against the void enlarged by half width and the requested margin."""
    lo, hi = 0.0, 1.0
    for start, end, left, right in zip(point(track, "start"), point(track, "end"), box[:2], box[2:]):
        left, right = left - extra, right + extra
        if start == end:
            if not left <= start <= right:
                return False
        else:
            a, b = (left-start)/(end-start), (right-start)/(end-start)
            lo, hi = max(lo, min(a, b)), min(hi, max(a, b))
            if lo > hi:
                return False
    return True


def entries(board, key):
    raw = board[key]
    if isinstance(raw, dict):
        raw = list(raw.values())
    need(isinstance(raw, list), f"missing {key}")
    return raw


def review(board, rules, out):
    keys(rules, (), ("layerCount", "nets", "diffPairs", "equalGroups", "voids", "returns",
                     "thicknessMm", "minCopperUm"))
    need(board["action"] == "inspect" and board["units"] == "mil" and board["pcbId"], "expected a mil inspect snapshot")
    layers = ids(board["copperLayers"])
    need(board.get("stackupConsistent", True) is True, "stackup and active copper layers disagree")
    out["pcbId"] = board["pcbId"]
    out["copperLayers"] = board["copperLayers"]
    issue = out["issues"].append
    if "layerCount" in rules:
        count = rules["layerCount"]
        need(type(count) is int and count > 0, "invalid layerCount")
        if len(layers) != count:
            issue(f"expected {count} copper layers, observed {len(layers)}")
    if rules.keys() & {"thicknessMm", "minCopperUm"}:
        stack = board["stackup"]
        factor = {"mil": .0254, "mm": 1.0, "um": .001}[stack["unit"].lower()]
        copper = [layer for layer in stack["layers"] if layer["kind"] == "copper"]
        if any("zIndex" in layer for layer in copper):
            copper.sort(key=lambda layer: num(layer["zIndex"]))
            need(len(set(l["zIndex"] for l in copper)) == len(copper), "ambiguous copper layer order")
        need([l["layerId"] for l in copper] == board["copperLayers"], "stackup and copper layer order differ")
    if "minCopperUm" in rules:
        limits = rules["minCopperUm"]
        need(isinstance(limits, dict) and limits, "expected layer ID to minimum copper thickness")
        observed = {str(l["layerId"]): num(l["thickness"], 0)*factor*1000 for l in copper}
        out["copperUm"] = observed
        for layer, lower in limits.items():
            need(layer in observed and num(lower) > 0, f"invalid copper threshold on {layer}")
            if observed[layer] < lower:
                issue(f"layer {layer}: copper {observed[layer]:g} um below {lower}")
    if "thicknessMm" in rules:
        thick = num(stack["totalThickness"], 0) * factor
        bounds = rules["thicknessMm"]
        need(isinstance(bounds, list) and len(bounds) == 2 and 0 < num(bounds[0]) <= num(bounds[1]),
             "expected thicknessMm [min,max]")
        out["thicknessMm"] = thick
        if not bounds[0] <= thick <= bounds[1]:
            issue(f"stack thickness {thick:g} mm outside {bounds}")
    for k in ("diffPairs", "equalGroups", "voids", "returns"):
        if k in rules:
            need(isinstance(rules[k], list) and rules[k], f"empty or invalid {k}")
    need(all(isinstance(board[k], list) for k in ("nets", "tracks", "vias")), "inspect with copper:true")
    known = set(board["nets"])
    tracks, vias = {}, {}
    for t in board["tracks"]:
        tracks.setdefault(t["net"], []).append(t)
    for v in board["vias"]:
        need(not v["net"] or v["net"] in known, "unknown via net")
        vias.setdefault(v["net"], []).append(v)

    def network(n):
        need(isinstance(n, str) and n.strip() and n in known, f"unknown net {n!r}")
        return n

    def geometry(n):
        network(n)
        need(n in tracks, f"{n}: no straight tracks to check")
        need(isinstance(board.get("nonLinearNets"), list), "missing nonLinearNets coverage")
        need(n not in board["nonLinearNets"], f"{n}: non-linear copper, inspect manually")
        for t in tracks[n]:
            need(type(t["layer"]) is int and t["layer"] in layers, f"{n}: unknown layer")
            need(num(t["lineWidth"]) > 0 and point(t, "start") != point(t, "end"), f"{n}: invalid track")
        return tracks[n]

    def length(n):
        network(n)
        value = num(board["netLengths"][n], 0)
        need(value > 0, f"{n}: no positive native routed length")
        out["lengthsMil"][n] = value
        return value

    by_net = rules.get("nets", {})
    need(isinstance(by_net, dict) and (by_net or "nets" not in rules), "empty or invalid nets")
    for n, r in by_net.items():
        network(n)
        keys(r, (), ("minWidthMil", "maxWidthMil", "allowedLayers", "maxVias", "maxLengthMil"))
        if "maxLengthMil" in r and length(n) > num(r["maxLengthMil"], 0):
            issue(f"{n}: length {length(n):g} mil exceeds {r['maxLengthMil']}")
        if "maxVias" in r:
            need(type(r["maxVias"]) is int and r["maxVias"] >= 0, "invalid maxVias")
            number = len(vias.get(n, ()))
            if number > r["maxVias"]:
                issue(f"{n}: {number} vias exceeds {r['maxVias']}")
        if r.keys() & {"allowedLayers", "minWidthMil", "maxWidthMil"}:
            allowed = ids(r["allowedLayers"]) if "allowedLayers" in r else layers
            need(allowed <= layers, f"{n}: rule names nonexistent layer")
            low = num(r.get("minWidthMil", 0), 0)
            high = num(r["maxWidthMil"], low) if "maxWidthMil" in r else math.inf
            for t in geometry(n):
                if t["layer"] not in allowed:
                    issue(f"{n}/{t['id']}: prohibited layer {t['layer']}")
                if not low <= t["lineWidth"] <= high:
                    issue(f"{n}/{t['id']}: width {t['lineWidth']} mil outside limits")

    for kind in ("diffPairs", "equalGroups"):
        for rule in rules.get(kind, []):
            keys(rule, ("nets", "maxSkewMil"), ("name",))
            names = rule["nets"]
            pair = kind == "diffPairs"
            need(isinstance(names, list) and len(set(names)) == len(names) and
                 (len(names) == 2 if pair else len(names) >= 2), f"invalid members of {kind}")
            lengths = [length(n) for n in names]
            spread = max(lengths) - min(lengths)
            out["groups"].append(dict(kind=kind, nets=names, skewMil=spread))
            if spread > num(rule["maxSkewMil"], 0):
                issue(f"{kind} {names}: skew {spread:g} mil exceeds {rule['maxSkewMil']}")
            if "name" in rule:
                name = rule["name"]
                need(isinstance(name, str) and name.strip(), "invalid group name")
                matches = [g for g in entries(board, kind) if g["name"] == name]
                if len(matches) != 1:
                    issue(f"{kind}: missing or ambiguous native group {name}")
                else:
                    g = matches[0]
                    same = ([g["positiveNet"], g["negativeNet"]] == names if pair
                            else sorted(g["nets"]) == sorted(names))
                    if not same:
                        issue(f"{kind} {name}: member or polarity mismatch")

    for v in rules.get("voids", []):
        keys(v, ("net", "signalLayer", "referenceLayer", "box"), ("marginMil",))
        n, layer, ref, box = v["net"], v["signalLayer"], v["referenceLayer"], v["box"]
        need(ids([layer, ref]) <= layers, f"{n}: invalid signal/reference layers")
        need(isinstance(box, list) and len(box) == 4 and num(box[0]) < num(box[2]) and num(box[1]) < num(box[3]),
             "invalid void box")
        margin = num(v.get("marginMil", 0), 0)
        for t in geometry(n):
            if t["layer"] == layer and intersects(t, box, t["lineWidth"]/2 + margin):
                issue(f"{n}/{t['id']}: crosses declared reference void on layer {ref}")

    for r in rules.get("returns", []):
        keys(r, ("net", "returnNet", "radiusMil"))
        n, ref = network(r["net"]), network(r["returnNet"])
        geometry(n)
        radius = num(r["radiusMil"])
        need(n != ref and radius > 0, "invalid return-via rule")
        candidates = [v for v in vias.get(ref, []) if type(v.get("viaType")) is int and v["viaType"] == 0]
        for via in vias.get(n, []):
            xy = point(via)
            need(type(via.get("viaType")) is int and via["viaType"] == 0,
                 f"{n}: verify non-through or unknown via manually")
            distances = []
            for other in candidates:
                distance = math.dist(xy, point(other))
                if distance <= (num(via.get("diameter", 0), 0) + num(other.get("diameter", 0), 0))/2:
                    issue(f"{n}/{via['id']}: touching or overlapping return via {other['id']}")
                else:
                    distances.append(distance)
            nearest = min(distances, default=None)
            out["returns"].append({"net": n, "via": via["id"], "nearestMil": nearest})
            if nearest is None or nearest > radius:
                issue(f"{n}/{via['id']}: no {ref} through via within {radius:g} mil")


def audit(board, rules):
    out = {"pass": False, "issues": [], "lengthsMil": {}, "groups": [], "returns": []}
    try:
        review(board, rules, out)
    except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError) as exc:
        out["issues"].append(f"Incomplete input or coverage: {exc}")
        out["incomplete"] = True
    out["pass"] = not out["issues"]
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("rules", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    try:
        def unique(items):
            obj = dict(items)
            need(len(obj) == len(items), "duplicate JSON object keys")
            return obj
        result = audit(*(json.loads(p.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
                         for p in (args.board, args.rules)))
        text = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)
        if args.json:
            with args.json.open("x", encoding="utf-8") as f:
                f.write(text + "\n")
        print(text)
        return 2 if result.get("incomplete") else int(not result["pass"])
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
