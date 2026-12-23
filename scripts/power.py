"""DC nodal analysis of explicit PCB copper paths. See references/power.md."""

import argparse
import json
import math
import sys
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, f"duplicate JSON key: {key}")
        obj[key] = value
    return obj


def fields(obj, required, optional=()):
    require(isinstance(obj, dict), "expected an object")
    missing = set(required) - obj.keys()
    extra = obj.keys() - set(required) - set(optional)
    require(not missing, f"missing fields: {sorted(missing)}")
    require(not extra, f"unknown fields: {sorted(extra)}")


def number(value, name, positive=True):
    require(type(value) in (int, float) and math.isfinite(value), f"invalid {name}")
    require(not positive or value > 0, f"{name} must be positive")
    return float(value)


def label(value):
    require(isinstance(value, str) and value.strip() == value and value, "invalid name")
    return value


def segment(spec, rho):
    base = ("id", "a", "b", "kind", "length_mm")
    via = isinstance(spec, dict) and spec.get("kind") == "via"
    dimensions = ("hole_mm", "plating_um") if via else ("width_mm", "thickness_um")
    fields(spec, base + dimensions)
    require(spec["kind"] in ("trace", "pour", "via"), "unknown segment kind")
    for key in ("id", "a", "b"):
        label(spec[key])
    require(spec["a"] != spec["b"], f"self-loop: {spec['id']}")
    width, thickness = [number(spec[k], k) for k in dimensions]
    thickness /= 1000.0
    if via:
        # Finished inner diameter. Unroll the barrel along its midline.
        width = math.pi * (width + thickness)
    area = number(width * thickness, "copper area")
    ohm = number(rho * 1000 * number(spec["length_mm"], "length_mm") / area, "resistance")
    return {**spec, "area_mm2": area, "ohm": ohm}


def solve(edges, ref, currents, nodes):
    """Solve reduced graph Laplacian with Jacobi-preconditioned conjugate gradients."""
    index = {name: i for i, name in enumerate(sorted(nodes - {ref}))}
    n = len(index)
    index[ref] = n
    graph = [(index[e["a"]], index[e["b"]], 1 / e["ohm"]) for e in edges]
    diag = [0.0] * (n + 1)
    for i, j, g in graph:
        diag[i] += g
        diag[j] += g

    def matvec(v):
        y = [0.0] * (n + 1)
        for i, j, g in graph:
            current = (v[i] - v[j]) * g
            y[i] += current
            y[j] -= current
        return y[:n]

    def dot(a, b):
        return math.fsum(x * y for x, y in zip(a, b))

    rhs = [currents.get(name, 0.0) for name in sorted(nodes - {ref})]
    scale = max(map(abs, rhs))
    x = [0.0] * (n + 1)
    r = rhs[:]
    p = [0.0] * (n + 1)
    last = None
    for _ in range(4 * n + 32):
        if max(map(abs, r)) <= scale * 1e-10:
            residual = max(abs(a - b) for a, b in zip(rhs, matvec(x)))
            if residual <= scale * 1e-7:
                return {name: x[i] for name, i in index.items()}, residual
            raise ValueError("unreliable current balance, check extreme resistance ratios")
        z = [ri / d for ri, d in zip(r, diag)]
        rz = dot(r, z)
        beta = rz / last if last is not None else 0.0
        for i in range(n):
            p[i] = z[i] + beta * p[i]
        ap = matvec(p)
        alpha = rz / dot(p, ap)
        for i in range(n):
            x[i] += alpha * p[i]
            r[i] -= alpha * ap[i]
        last = rz
    raise ValueError("DC solve did not converge, check copper geometry and connectivity")


def analyze(case):
    fields(case, ("name", "net", "ref", "terminals", "segments"),
           ("limits", "rho_ohm_m", "required_nodes"))
    ref = label(case["ref"])
    require(not any(c.isspace() for c in ref), "ref must be a single node")
    rho = number(case.get("rho_ohm_m", 1.72e-8), "rho_ohm_m")
    limits = case.get("limits", {})
    fields(limits, (), ("drop_mV", "loss_W", "A_per_mm", "A_per_mm2", "via_A"))
    for key, value in limits.items():
        number(value, key)
    currents = {}
    require(isinstance(case["terminals"], dict) and case["terminals"], "expected terminals")
    for group, value in case["terminals"].items():
        for node in label(group).split():
            require(node != ref and node not in currents, f"duplicate terminal or ref: {node}")
            currents[node] = number(value, "injected amps", positive=False)
    currents[ref] = -math.fsum(currents.values())
    required = case.get("required_nodes", [])
    require(isinstance(required, list), "required_nodes must be an array")
    nodes = set(currents).union(label(n) for n in required)
    require(isinstance(case["segments"], list), "segments must be an array")
    edges = [segment(s, rho) for s in case["segments"]]
    require(len({e["id"] for e in edges}) == len(edges), "repeated segment id")
    adj = {}
    for e in edges:
        a, b = e["a"], e["b"]
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    nodes.update(adj)
    require(all(len(n.split()) == 1 for n in nodes), "node names cannot contain whitespace")
    seen, stack = {ref}, [ref]
    while stack:
        for node in adj.get(stack.pop(), ()):
            if node not in seen:
                seen.add(node)
                stack.append(node)
    result = {"name": label(case["name"]), "net": label(case["net"]), "ref": ref,
              "injections_A": currents, "rho_ohm_m": rho, "limits": limits}
    if nodes - seen:
        return dict(result, status="disconnected", unreachable=sorted(nodes - seen))

    volts, residual = solve(edges, ref, currents, nodes)
    violations = []

    def check(metric, value, element):
        if metric in limits and value > limits[metric]:
            violations.append({"metric": metric, "id": element, "value": value,
                               "limit": limits[metric]})

    for e in edges:
        amps = (volts[e["a"]] - volts[e["b"]]) / e["ohm"]
        e.update(current_A=amps, loss_W=amps * amps * e["ohm"],
                 A_per_mm2=abs(amps) / e["area_mm2"])
        check("A_per_mm2", e["A_per_mm2"], e["id"])
        if e["kind"] == "via":
            check("via_A", abs(amps), e["id"])
        else:
            e["A_per_mm"] = abs(amps) / e["width_mm"]
            check("A_per_mm", e["A_per_mm"], e["id"])
    worst = max(sorted(set(currents) - {ref}), key=lambda n: abs(volts[n]))
    drop = abs(volts[worst]) * 1000
    loss = math.fsum(e["loss_W"] for e in edges)
    check("drop_mV", drop, worst)
    check("loss_W", loss, case["net"])
    return dict(result, status="over_limit" if violations else "computed",
                max_residual_A=residual, drop_mV=drop, worst_terminal=worst, loss_W=loss,
                node_mV={k: v * 1000 for k, v in volts.items()}, violations=violations,
                segments=sorted(edges, key=lambda e: -e["A_per_mm2"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--json", type=Path, help="also create a new UTF-8 report file")
    args = parser.parse_args()
    try:
        model = json.loads(args.model.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
        fields(model, ("cases",), ("note",))
        require(isinstance(model["cases"], list) and model["cases"], "expected nonempty cases")
        results = [analyze(c) for c in model["cases"]]
        require(len({c["name"] for c in results}) == len(results), "duplicate case name")
        output = json.dumps({"model": "explicit DC graph", "note": model.get("note"),
                             "cases": results}, ensure_ascii=False, allow_nan=False, indent=2)
        if args.json:
            with args.json.open("x", encoding="utf-8") as file:
                file.write(output + "\n")
        print(output)
        return int(any(c["status"] != "computed" for c in results))
    except (ValueError, ArithmeticError, OSError) as error:
        print(f"power: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
