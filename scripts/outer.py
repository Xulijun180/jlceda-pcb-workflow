"""Plan outer-layer routes for a rectangular JLC board. Trial writes only to a new copy."""

import argparse
import heapq
import itertools
import math
import shutil
from pathlib import Path

import jlc
import numpy as np
from field import layers
from PIL import Image, ImageDraw
from power import fields, number, require
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box


def plan(r, design, cfg):
    fields(
        cfg,
        (
            "pcbId",
            "rect",
            "order",
            "keepouts",
            "grid",
            "width",
            "clearance",
            "hole",
            "diameter",
            "edge",
        ),
        ("viaCost", "bendCost", "junctionWidth"),
    )
    require(
        r["pcbId"] == cfg["pcbId"] and not r["nonLinearNets"],
        "Wrong board or unmodeled copper",
    )
    layers(r)
    require(
        r["copperLayers"][0] == 1 and r["copperLayers"][-1] == 2, "Unknown outer layers"
    )
    require(not r["pours"], "Use a pre-pour snapshot and refill after routing")
    left, bottom, W, H = cfg["rect"]
    G = cfg["grid"]
    require(
        all(type(t) == int for t in (G, W, H))
        and 1 <= G <= 6
        and W * H <= 32000000
        and min(W, H) > 0,
        "Grid or raster out of bounds",
    )
    bb = r["outline"]["bbox"]
    require(
        len(r["outline"]["ids"]) == 1
        and bb["minX"] <= left
        and bb["minY"] <= bottom
        and bb["maxX"] >= left + W
        and bb["maxY"] >= bottom + H,
        "Confirm rectangular routing area",
    )
    width, clearance, hole, diameter, edge = [
        number(cfg[k], k) for k in ("width", "clearance", "hole", "diameter", "edge")
    ]
    require(
        diameter > hole and edge >= diameter / 2 + clearance and width <= diameter,
        "Invalid via or edge budget",
    )
    border = math.ceil(edge / G)
    viaCost = number(cfg.get("viaCost", 240), "viaCost")
    bendCost = number(cfg.get("bendCost", 14), "bendCost")
    obs = []
    pads = {}
    tracks = []
    vias = []
    order = cfg["order"]
    nets = design["nets"]
    require(
        isinstance(order, list)
        and order
        and len(order) == len(set(order))
        and set(order) <= nets.keys(),
        "Invalid net order",
    )
    require(
        not any(
            {p["positiveNet"], p["negativeNet"]}.intersection(order)
            for p in r["diffPairs"]
        ),
        "Exclude registered differential pairs",
    )
    require(
        not any(t["net"] in order for t in r["tracks"] + r["vias"]),
        "Route only untouched nets",
    )
    for c in r["components"]:
        for p in c["pads"]:
            k = c["ref"] + "." + p["pin"]
            require(
                k not in pads and p["layer"] in (1, 2, 12),
                "Duplicate or unsupported pad " + k,
            )
            pads[k] = p
            x, y = p["x"], p["y"]
            s = p["shape"]
            if s[0] == "POLYGON":
                raw = [v for v in s[1] if v != "L"]
                require(
                    len(raw) % 2 == 0 and all(type(v) in (float, int) for v in raw),
                    "Unsupported polygon",
                )
                g = Polygon(list(zip(raw[::2], raw[1::2]))).envelope
            else:
                require(s[0] in ("RECT", "OVAL", "ELLIPSE"), "Unsupported pad shape")
                a, b = s[1:3]
                g = affinity.rotate(
                    box(x - a / 2, y - b / 2, x + a / 2, y + b / 2), p["rotation"]
                )
            obs.append((p["net"], g, p["layer"], True))
    for x, y, radius in cfg["keepouts"]:
        obs.append(("", Point(x, y).buffer(number(radius, "keepout radius")), 12, True))
    for t in r["tracks"]:
        obs.append(
            (
                t["net"],
                LineString([(t["startX"], t["startY"]), (t["endX"], t["endY"])]).buffer(
                    t["lineWidth"] / 2
                ),
                t["layer"],
                False,
            )
        )
    for v in r["vias"]:
        obs.append(
            (v["net"], Point(v["x"], v["y"]).buffer(v["diameter"] / 2), 12, True)
        )

    def stamp(draw, g, val=1):
        draw.polygon(
            [(round(x - left), round(y - bottom)) for x, y in g.exterior.coords],
            fill=val,
        )

    def path(n, start, goals):
        ims = [Image.new("L", (W + 1, H + 1)) for _ in range(3)]
        dr = list(map(ImageDraw.Draw, ims))
        for m, g, l, hard in obs:
            if m != n:
                a = g.buffer(clearance + width / 2 + 1.6, quad_segs=4)
                if l != 2:
                    stamp(dr[0], a)
                if l != 1:
                    stamp(dr[1], a)
            if hard or m != n:
                stamp(dr[2], g.buffer(clearance + diameter / 2 + 2.2, quad_segs=4))
        arr = np.stack([np.asarray(i)[::G, ::G] for i in ims])
        _, h, w = arr.shape
        for u in arr:
            u[:border] = 1
            u[-border:] = 1
            u[:, :border] = 1
            u[:, -border:] = 1
        blocked = arr.tobytes()
        size = w * h

        def node(t):
            return t[0] + t[1] * w + t[2] * size

        def xy(k):
            return k % w, (k % size) // w, k // size

        target = node(start)
        tx, ty, _tz = start

        def score(x, y):
            a = abs(x - tx)
            b = abs(y - ty)
            return max(a, b) * 10 + min(a, b) * 4

        Q = []
        dist = {}
        prev = {}
        for t in goals:
            i = node(t)
            if blocked[i]:
                continue
            dist[i] = 0
            heapq.heappush(Q, (score(*t[:2]), 0, i, 0))
        dirs = [1, -1, w, -w, w + 1, w - 1, -w + 1, -w - 1]
        while Q:
            _, d, i, last = heapq.heappop(Q)
            if d != dist[i]:
                continue
            if i == target:
                out = [xy(i)]
                while i in prev:
                    i = prev[i]
                    out.append(xy(i))
                return out
            x, y, l = xy(i)
            for j, delta in enumerate(dirs):
                z = i + delta
                if blocked[z]:
                    continue
                nd = (
                    d
                    + (10 if j < 4 else 14)
                    + (bendCost if last and last != delta else 0)
                )
                if nd >= dist.get(z, 10**10):
                    continue
                dist[z] = nd
                prev[z] = i
                heapq.heappush(Q, (nd + score(z % w, (z % size) // w), nd, z, delta))
            z = i + size if not l else i - size
            if not blocked[2 * size + i % size] and d + viaCost < dist.get(z, 10**10):
                dist[z] = d + viaCost
                prev[z] = i
                heapq.heappush(Q, (d + viaCost + score(x, y), d + viaCost, z, 0))
        raise RuntimeError((n, start, blocked[target], len(goals), len(dist)))

    def emit(n, line):
        i = 0
        while i < len(line) - 1:
            a = line[i]
            b = line[i + 1]
            delta = tuple(y - x for x, y in zip(a, b))
            if delta[2]:
                x, y = a[0] * G + left, a[1] * G + bottom
                vias.append(
                    {"net": n, "x": x, "y": y, "hole": hole, "diameter": diameter}
                )
                obs.append((n, Point(x, y).buffer(diameter / 2), 12, True))
                i += 1
                continue
            j = i + 1
            while (
                j + 1 < len(line)
                and tuple(y - x for x, y in zip(line[j], line[j + 1])) == delta
            ):
                j += 1
            pp = [[v[0] * G + left, v[1] * G + bottom] for v in (a, line[j])]
            tracks.append({"net": n, "layer": a[2] + 1, "width": width, "points": pp})
            obs.append((n, LineString(pp).buffer(width / 2), a[2] + 1, False))
            i = j

    def loc(k):
        p = pads[k]
        x = round((p["x"] - left) / G)
        y = round((p["y"] - bottom) / G)
        require(
            border <= x <= W // G - border and border <= y <= H // G - border,
            "Pad outside routing window " + k,
        )
        return x, y, int(p["layer"] == 2)

    for n in order:
        keys = nets[n].copy()
        require(
            len(set(keys)) == len(keys) >= 2
            and set(keys) == {k for k, p in pads.items() if p["net"] == n},
            "Pin mismatch " + n,
        )
        goals = {loc(keys.pop(0))}
        while keys:
            k = min(keys, key=lambda k: min(math.dist(loc(k), t) for t in goals))
            keys.remove(k)
            a = loc(k)
            seq = path(n, a, goals)
            emit(n, seq)
            goals.update(seq)
            if pads[k]["layer"] == 12:
                goals.add((a[0], a[1], 1))
    result = split(tracks)
    if "junctionWidth" in cfg:
        alt = number(cfg["junctionWidth"], "junctionWidth")
        require(
            width < alt <= width + 1,
            "Junction width must be within 1 mil above normal width",
        )
        alternate(result, alt)
    return {
        "action": "route",
        "pcbId": r["pcbId"],
        "write": True,
        "tracks": result,
        "vias": vias,
    }


def alternate(tracks, alt):
    # Distinct allowed widths prevent the editor merging across pads or T vertices.
    seen = {}
    for t in sorted(tracks, key=lambda x: sorted(x["points"])):
        a, b = sorted(t["points"])
        dx = b[0] - a[0]
        dy = b[1] - a[1]
        direction = (int(dx > 0), int(dy > 0) - int(dy < 0))
        key = (t["layer"], t["net"], direction)
        if seen.get((key, tuple(a))) == t["width"]:
            t["width"] = alt
        seen[key, tuple(b)] = t["width"]


def split(tracks):
    # T junctions must be explicit vertices before the editor normalizes copper.
    groups = {}
    for t in tracks:
        groups.setdefault((t["net"], t["layer"]), set()).update(map(tuple, t["points"]))
    out = []
    for t in tracks:
        a, b = t["points"]
        g = LineString([a, b])
        pts = sorted(
            (p for p in groups[t["net"], t["layer"]] if g.distance(Point(p)) < 1e-6),
            key=lambda p: math.dist(a, p),
        )
        for u, v in itertools.pairwise(pts):
            out.append(dict(t, points=[list(u), list(v)]))
    return out


def compare(before, job, after):
    from shapely.ops import unary_union

    issues = []
    require(before["pcbId"] == after["pcbId"] == job["pcbId"], "Wrong readback")
    if before["copperLayers"] != after["copperLayers"] or not after.get(
        "stackupConsistent"
    ):
        issues.append("Stack changed or unavailable")
    if len(after["vias"]) != len(before["vias"]) + len(job["vias"]):
        issues.append("Unexpected via count")
    groups = {}
    for t in after["tracks"]:
        if t["layer"] not in (1, 2):
            issues.append("Inner routing " + t["id"])
        key = t["net"], t["layer"], round(t["lineWidth"], 3)
        groups.setdefault(key, []).append(
            LineString([(t["startX"], t["startY"]), (t["endX"], t["endY"])])
        )
    copper = {k: unary_union(v).buffer(0.02) for k, v in groups.items()}
    old = [
        {
            "net": t["net"],
            "layer": t["layer"],
            "width": t["lineWidth"],
            "points": [[t["startX"], t["startY"]], [t["endX"], t["endY"]]],
        }
        for t in before["tracks"]
    ]
    expected = {}
    for t in old + job["tracks"]:
        key = t["net"], t["layer"], round(t["width"], 3)
        expected.setdefault(key, []).append(LineString(t["points"]))
    for key, actual in groups.items():
        if key not in expected or not unary_union(expected[key]).buffer(0.02).covers(
            unary_union(actual)
        ):
            issues.append("Unexpected copper " + str(key))
    for t in old + job["tracks"]:
        key = t["net"], t["layer"], round(t["width"], 3)
        if key not in copper or not copper[key].covers(LineString(t["points"])):
            issues.append("Missing copper " + str(t))
    for v in before["vias"] + job["vias"]:
        if not any(
            a["net"] == v["net"]
            and math.hypot(a["x"] - v["x"], a["y"] - v["y"]) < 0.02
            and abs(a["diameter"] - v["diameter"]) < 0.02
            and abs(a["holeDiameter"] - v.get("hole", v.get("holeDiameter"))) < 0.02
            for a in after["vias"]
        ):
            issues.append("Missing via " + str(v))
    return issues


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("design")
    ap.add_argument("rules")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--trial", action="store_true")
    ap.add_argument("--page")
    ap.add_argument("--pours")
    a = ap.parse_args()
    cfg = jlc.read(a.rules)
    design = jlc.read(a.design)
    out = a.out.resolve()
    source = a.source.resolve(strict=True)
    if a.trial:
        require(
            a.page
            and source.suffix == ".eprj3"
            and not out.is_relative_to(source.parent),
            "Trial needs a folder project, page, and separate output",
        )
    else:
        require(
            source.suffix == ".json" and not a.pours,
            "Offline planning needs a JSON snapshot",
        )
    out.mkdir(parents=True, exist_ok=False)
    if a.trial:
        root = out / source.parent.name
        shutil.copytree(source.parent, root)
        project = root / source.name

        def run(args, js="board.js"):
            return jlc.session(project, None, jlc.HERE / js, args, 360)

        request = {
            "action": "inspect",
            "pcbId": cfg["pcbId"],
            "pads": True,
            "copper": True,
            "geometry": True,
        }
        before = run(request)
        jlc.emit(before, out / "before.json")
    else:
        before = jlc.read(source)
    job = plan(before, design, cfg)
    jlc.emit(job, out / "candidate.json")
    if not a.trial:
        return 0
    jlc.emit(run(job), out / "write.json")
    if a.pours:
        pour = jlc.read(a.pours)
        require(
            pour["action"] == "pour"
            and pour["pcbId"] == cfg["pcbId"]
            and pour["write"] is True,
            "Wrong pour target",
        )
        jlc.emit(run(pour), out / "pour.json")
    after = run(request)
    jlc.emit(after, out / "after.json")
    issues = compare(before, job, after)
    check = run(
        {"action": "check", "pageId": a.page, "pcbId": cfg["pcbId"], "design": design},
        "verify.js",
    )
    check["issues"].extend(issues)
    check["pass"] = check["pass"] and not issues
    check["version"] = jlc.VERSION
    jlc.emit(check, out / "check.json")
    return 0 if check["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
