"""V7 design reviews. Local uniform sections and explicit power budgets only."""

import math
from functools import lru_cache

from power import fields, label, number, require


def positive(x):
    return number(x, "positive value")


def nonnegative(x):
    n = number(x, "nonnegative value", False)
    require(n >= 0, "Negative value")
    return n


def stack(board, cfg):
    from field import layers

    fields(cfg, ("planes", "dielectricMm", "toleranceMm"))
    rows = layers(board)
    ids = board["copperLayers"]
    require(
        len(rows) == 2 * len(ids) - 1
        and all(
            r["kind"] == ("dielectric" if i % 2 else "copper")
            for i, r in enumerate(rows)
        ),
        "Invalid layer sequence",
    )
    actual = [r["mil"] * 0.0254 for r in rows[1::2]]
    require(
        len(actual) == len(cfg["dielectricMm"]) and cfg["planes"],
        "Missing stack requirements",
    )
    tol = nonnegative(cfg["toleranceMm"])
    issues = []
    for i, (got, want) in enumerate(zip(actual, cfg["dielectricMm"])):
        if abs(got - positive(want)) > tol:
            issues.append(f"Dielectric {i + 1}: {got:.5f} mm instead of {want}")
    for key, net in cfg["planes"].items():
        layer = int(key)
        label(net)
        require(layer in ids[1:-1], "Reserved plane must be internal")
        wrong = [
            t["id"] for t in board["tracks"] if t["layer"] == layer and t["net"] != net
        ]
        if wrong:
            issues.append(f"Layer {layer} has {len(wrong)} foreign tracks: {wrong[:8]}")
        if any(p["net"] != net for p in board["pours"] if p["layer"] == layer):
            issues.append(f"Foreign pour on layer {layer}")
        from copper import plane

        if plane(board, net, layer).is_empty:
            issues.append(f"Missing filled {net} on layer {layer}")
    return dict(issues=issues, dielectricMm=actual, **{"pass": not issues})


@lru_cache(maxsize=256)
def solve(w, t, h, er, gap):
    from field import line_impedance

    vals = []
    for grid in (12, 24, 48):
        vals.append(float(line_impedance(w, t, h, er, gap, n=grid)))
        if len(vals) > 1:
            change = 100 * abs(vals[-2] / vals[-1] - 1)
            if change <= 2:
                break
    return vals, change


def sweep(board, spec):
    from field import layers

    fields(
        spec,
        (
            "layer",
            "referenceLayer",
            "targetOhm",
            "tolerancePct",
            "widthsMil",
            "gapsMil",
            "minClearanceMil",
        ),
    )
    rows = layers(board)
    if spec["layer"] == 2:
        rows = rows[::-1]
    require(
        spec["layer"] in (1, 2)
        and rows[0]["layerId"] == spec["layer"]
        and rows[1]["kind"] == "dielectric"
        and rows[2]["layerId"] == spec["referenceLayer"],
        "Not an adjacent outer reference",
    )
    er = positive(rows[1]["permittivity"])
    goal = positive(spec["targetOhm"])
    tol = positive(spec["tolerancePct"])
    clearance = positive(spec["minClearanceMil"])
    require(
        er >= 1
        and tol < 100
        and 0 < len(spec["widthsMil"]) * len(spec["gapsMil"]) <= 64,
        "Invalid sweep domain",
    )
    choices = []
    for w in spec["widthsMil"]:
        for gap in spec["gapsMil"]:
            require(positive(gap) >= clearance, "Gap below permitted minimum")
            z, delta = solve(positive(w), rows[0]["mil"], rows[1]["mil"], er, gap)
            score = abs(z[-1] / goal - 1) * 100 + delta
            choices.append(
                {
                    "widthMil": w,
                    "gapMil": gap,
                    "ohm": z[-1],
                    "meshDeltaPct": delta,
                    "worstErrorPct": score,
                    "eligible": delta <= 2 and score <= tol,
                }
            )
    choices.sort(key=lambda x: (not x["eligible"], x["worstErrorPct"]))
    return {
        "choices": choices,
        "best": choices[0] if choices[0]["eligible"] else None,
        "scope": "Uniform ideal cross-section only. Confirm actual fabrication limits and routing space.",
    }


def signal(board, rules):
    from copper import plane
    from field import layers
    from shapely.geometry import LineString, Point
    from shapely.ops import unary_union

    rows = layers(board)
    results = []
    issues = []
    require(isinstance(rules, list) and rules, "Empty pair rules")
    for rule in rules:
        fields(
            rule,
            (
                "nets",
                "layer",
                "plane",
                "reference",
                "targetOhm",
                "tolerancePct",
                "minOverlapMil",
                "maxGapMil",
                "maxViaDelta",
                "marginMil",
            ),
        )
        names = rule["nets"]
        layer = rule["layer"]
        ids = board["copperLayers"]
        require(
            len(names) == 2
            and isinstance(names, list)
            and len(set(names)) == 2
            and layer in (1, 2),
            "Need outer pair",
        )
        require(
            all(n in board["nets"] and n not in board["nonLinearNets"] for n in names),
            "Missing or nonlinear signal",
        )
        require(
            ids[1 if layer == 1 else -2] == rule["plane"]
            and rule["reference"] not in names,
            "Invalid reference",
        )
        rows1 = rows if layer == 1 else rows[::-1]
        require(
            rows1[1]["kind"] == "dielectric" and rows1[2]["layerId"] == rule["plane"],
            "Bad stack",
        )
        h = rows1[1]["mil"]
        er = positive(rows1[1]["permittivity"])
        t = rows1[0]["mil"]
        require(er >= 1, "Invalid permittivity")
        ref = plane(board, rule["reference"], rule["plane"])
        require(not ref.is_empty, "Missing reference copper")
        target = positive(rule["targetOhm"])
        tol = positive(rule["tolerancePct"])
        require(tol < 100, "Invalid tolerance")
        mn = positive(rule["minOverlapMil"])
        mx = positive(rule["maxGapMil"])
        margin = nonnegative(rule["marginMil"])
        paths = []
        stats = []
        voids = []
        sections = []
        for n in names:
            wires = [x for x in board["tracks"] if x["net"] == n]
            holes = [v for v in board["vias"] if v["net"] == n]
            near = unary_union(
                [
                    Point(v["x"], v["y"]).buffer(v["diameter"] / 2 + margin + 15)
                    for v in holes
                ]
            )
            segments = []
            total = 0
            outside = 0
            for x in wires:
                line = LineString([(x["startX"], x["startY"]), (x["endX"], x["endY"])])
                w = positive(x["lineWidth"])
                total += line.length
                if x["layer"] != layer:
                    outside += line.length
                    continue
                require(line.length > 0, "Zero length trace")
                segments.append((line, w, x["id"]))
                missing = line.buffer(w / 2 + margin).difference(ref)
                if not missing.is_empty:
                    voids.append(
                        {
                            "net": n,
                            "id": x["id"],
                            "boundsMil": missing.bounds,
                            "areaMil2": missing.area,
                            "nearOwnVia": near.covers(missing),
                        }
                    )
            require(segments, "Missing selected layer segments " + n)
            stats.append(
                {
                    "net": n,
                    "allBranchesMil": total,
                    "unassessedOtherLayersMil": outside,
                    "vias": len(holes),
                }
            )
            paths.append(segments)
            if outside:
                issues.append(
                    n + " has other-layer segments without reference analysis"
                )
        if voids:
            issues.append(
                f"{names}: {len(voids)} return gaps, {sum(not x['nearOwnVia'] for x in voids)} away from own vias"
            )
        if abs(stats[0]["vias"] - stats[1]["vias"]) > nonnegative(rule["maxViaDelta"]):
            issues.append(f"{names}: asymmetric layer changes")
        for a, w, aid in paths[0]:
            x, y = a.coords[0]
            u, v = a.coords[1]
            dx = (u - x) / a.length
            dy = (v - y) / a.length
            for b, w2, bid in paths[1]:
                offsets = [(px - x) * dy - (py - y) * dx for px, py in b.coords]
                if abs(offsets[0] - offsets[1]) > 0.001:
                    continue
                gap = abs(offsets[0]) - (w + w2) / 2
                lo, hi = sorted((px - x) * dx + (py - y) * dy for px, py in b.coords)
                length = min(a.length, hi) - max(0, lo)
                if length < mn or gap > mx:
                    continue
                require(
                    gap > 0 and abs(w - w2) < 0.001,
                    "Overlapping or unequal-width coupled traces",
                )
                values, change = solve(w, t, h, er, round(gap, 5))
                good = (
                    change <= 2 and 100 * abs(values[-1] / target - 1) + change <= tol
                )
                if not good:
                    issues.append(
                        f"{aid}/{bid}: impedance or convergence out of bounds"
                    )
                sections.append(
                    {
                        "ids": [aid, bid],
                        "overlapMil": length,
                        "gapMil": gap,
                        "widthMil": w,
                        "ohm": values,
                        "meshDeltaPct": change,
                        "withinTolerance": good,
                    }
                )
        if not sections:
            issues.append(f"{names}: no qualifying parallel segments")
        results.append({"traces": stats, "gaps": voids, "sections": sections})
    return dict(
        pairs=results,
        issues=issues,
        scope="Local parallel candidates only. Branches can overlap. Ideal reference, no mask, pads, bends or via fields. No end-to-end signoff.",
        **{"pass": not issues},
    )


def power_budget(board, check, rules):
    fields(rules, ("regulators",), ("bias", "decoupling"))
    issues = []
    rows = []
    bias = []
    require(
        isinstance(rules["regulators"], list) and rules["regulators"],
        "Missing regulators",
    )
    pins = check["pcb"]["pins"]

    def pin(k, n):
        require(pins.get(k) == label(n), "Pin does not match " + k + " " + n)

    for s in rules["regulators"]:
        fields(
            s,
            (
                "inPin",
                "outPin",
                "groundPin",
                "input",
                "output",
                "ground",
                "vinMin",
                "vinMax",
                "vout",
                "tolerancePct",
                "dropoutV",
                "iqA",
                "ratedA",
                "inputDropV",
                "outputDropV",
                "loadMinV",
                "loadsA",
                "ambientC",
                "thetaJA",
                "limitC",
                "buckEfficiency",
                "source",
            ),
        )
        label(s["source"])
        require(
            len({s[k].split(".")[0] for k in ("inPin", "outPin", "groundPin")}) == 1
            and len({s[k] for k in ("input", "output", "ground")}) == 3,
            "Ambiguous regulator pins",
        )
        for k, n in [("inPin", "input"), ("outPin", "output"), ("groundPin", "ground")]:
            pin(s[k], s[n])
        lo, hi, vo, imax, theta, eta = [
            positive(s[k])
            for k in ("vinMin", "vinMax", "vout", "ratedA", "thetaJA", "buckEfficiency")
        ]
        amb, limit = [number(s[k], k, False) for k in ("ambientC", "limitC")]
        e = nonnegative(s["tolerancePct"]) / 100
        require(
            lo <= hi and hi > vo and 0 < eta < 1 and e < 1 and amb < limit,
            "Check voltage, temperature and efficiency bounds",
        )
        require(isinstance(s["loadsA"], dict) and s["loadsA"], "Missing load breakdown")
        i = sum(positive(a) for a in s["loadsA"].values())
        iq = nonnegative(s["iqA"])
        vmin = vo * (1 - e)
        vmax = vo * (1 + e)
        loss = (hi - vmin) * i + hi * iq
        temp = amb + loss * theta
        margins = {
            "dropoutV": lo
            - nonnegative(s["inputDropV"])
            - vmax
            - nonnegative(s["dropoutV"]),
            "loadV": vmin - nonnegative(s["outputDropV"]) - positive(s["loadMinV"]),
            "currentA": imax - i,
            "thermalC": limit - temp,
        }
        for k, m in margins.items():
            if m < 0:
                issues.append(s["outPin"] + " negative margin " + k)
        rows.append(
            {
                "output": s["output"],
                "source": s["source"],
                "loadA": i,
                "lossW": loss,
                "estimatedJunctionC": temp,
                "margins": margins,
                "thermalAndRatedCeilingA": max(
                    0, min(imax, ((limit - amb) / theta - hi * iq) / (hi - vmin))
                ),
                "maxThetaJA": (limit - amb) / loss,
                "maxAmbientC": limit - loss * theta,
                "illustrativeBuckLossW": vo * i * (1 / eta - 1),
            }
        )
    for s in rules.get("bias", []):
        fields(
            s,
            (
                "pullUp",
                "pullDown",
                "a",
                "b",
                "rail",
                "ground",
                "supplyMinV",
                "pullMaxOhm",
                "terminationsMinOhm",
                "inputMinOhm",
                "thresholdV",
                "reserveV",
            ),
        )
        for ref, n1, n2 in [
            (s["pullUp"], s["rail"], s["a"]),
            (s["pullDown"], s["b"], s["ground"]),
        ]:
            require(
                n1 != n2
                and {pins.get(ref + ".1"), pins.get(ref + ".2")}
                == {label(n1), label(n2)},
                "Bias wiring mismatch " + ref,
            )
        load = 1 / sum(
            1 / positive(z) for z in [*s["terminationsMinOhm"], s["inputMinOhm"]]
        )
        idle = positive(s["supplyMinV"]) * load / (load + 2 * positive(s["pullMaxOhm"]))
        margin = idle - positive(s["thresholdV"])
        if margin < nonnegative(s["reserveV"]):
            issues.append(s["a"] + " insufficient idle differential reserve")
        goal = s["thresholdV"] + s["reserveV"]
        bias.append(
            {
                "idleMinV": idle,
                "reserveV": margin,
                "loadOhm": load,
                "maxEachPullOhm": max(0, load * (s["supplyMinV"] / goal - 1) / 2),
            }
        )
    caps = []
    if rules.get("decoupling"):
        pads = {}
        for c in board["components"]:
            for p in c["pads"]:
                pads.setdefault(c["ref"] + "." + str(p["pin"]), []).append(p)

        def point(k, net):
            pin(k, net)
            require(
                len(pads.get(k, [])) == 1 and pads[k][0]["net"] == net,
                "Missing or ambiguous pad " + k,
            )
            p = pads[k][0]
            return (p["x"], p["y"], p["layer"])

        for c in rules["decoupling"]:
            fields(
                c, ("ic", "cap", "return", "rail", "ground", "maxPinMil", "maxViaMil")
            )
            require(
                c["cap"].split(".")[0] == c["return"].split(".")[0]
                and c["ic"].split(".")[0] != c["cap"].split(".")[0]
                and c["rail"] != c["ground"],
                "Invalid decoupling endpoints",
            )
            p = point(c["ic"], c["rail"])
            q = point(c["cap"], c["rail"])
            g = point(c["return"], c["ground"])
            require(
                p[2] == q[2] == g[2] and p[2] in (1, 2),
                "Only same-side decoupling supported",
            )
            d = math.dist(p[:2], q[:2])
            v = min(
                (
                    math.dist(g[:2], (v["x"], v["y"]))
                    for v in board["vias"]
                    if v["net"] == c["ground"] and v["viaType"] == 0
                ),
                default=None,
            )
            if (
                d > positive(c["maxPinMil"])
                or v is None
                or v > positive(c["maxViaMil"])
            ):
                issues.append(c["ic"] + " decoupling placement or return via")
            caps.append(
                {
                    "ic": c["ic"],
                    "cap": c["cap"],
                    "straightMil": d,
                    "nearestGroundViaMil": v,
                }
            )
    return dict(
        regulators=rows,
        bias=bias,
        decoupling=caps,
        issues=issues,
        scope="User-supplied worst-case assumptions. Steady LDO model. No transient, stability or package validation.",
        **{"pass": not issues},
    )


def audit(board, check, key, cfg):
    try:
        if key == "stackRules":
            return stack(board, cfg)
        if key == "signalPairs":
            return signal(board, cfg)
        if key == "powerBudget":
            return power_budget(board, check, cfg)
        raise ValueError("Unknown review")
    except (
        ImportError,
        KeyError,
        TypeError,
        ArithmeticError,
        ValueError,
        IndexError,
        AttributeError,
        RuntimeError,
    ) as exc:
        return {"pass": False, "incomplete": True, "issues": [str(exc)]}


if __name__ == "__main__":
    import argparse

    import jlc

    p = argparse.ArgumentParser(
        description="Rank differential pair width/gap combinations on a measured stack"
    )
    p.add_argument("board")
    p.add_argument("spec")
    p.add_argument("--report", required=True)
    a = p.parse_args()
    result = sweep(jlc.read(a.board), jlc.read(a.spec))
    jlc.emit(result, a.report)
    raise SystemExit(0 if result["best"] else 1)
