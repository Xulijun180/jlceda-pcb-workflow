"""Audit explicit schematic requirements against a jlc.py check report."""
import argparse
import json
import math
from pathlib import Path
import sys


def require(test, message):
    if not test:
        raise ValueError(message)


def label(v):
    require(isinstance(v, str) and v.strip() == v and v, f"invalid identifier: {v!r}")
    return v


def num(v):
    require(type(v) in (float, int) and math.isfinite(v), f"invalid number: {v!r}")
    return v


def fields(obj, names):
    require(isinstance(obj, dict) and set(obj) == set(names.split()), f"expected fields: {names}")


def mapping(obj):
    require(isinstance(obj, dict) and obj, "expected a nonempty mapping")
    return obj


def sequence(obj):
    require(isinstance(obj, list) and obj, "expected a nonempty list")
    return obj


def audit(check, rules):
    issues, measurements, checked = [], [], []
    try:
        sch = mapping(mapping(check)["schematic"])
        pins, parts = mapping(sch["pins"]), mapping(sch["parts"])
        if sch.get("pass") is not True or check.get("pass") is not True:
            issues.append("upstream check missing or failed")
        for key, net in pins.items():
            ref, _, pin = label(key).rpartition(".")
            require(ref in parts and pin and isinstance(net, str), f"invalid pin: {key}")
        for ref, item in parts.items():
            mapping(item)
            require(any(k.rpartition(".")[0] == label(ref) for k in pins), f"no pin data: {ref}")
        allowed = {"approved", "firmware", "catalog", "decoupling", "pullups", "levels"}
        require(mapping(rules).keys() <= allowed, "unknown circuit rules: " + str(set(rules)-allowed))

        def part(ref):
            item = parts[label(ref)]
            require(item.get("bom") == "yes", f"{ref}: not included in BOM or unknown")
            return label(item["mpn"])

        def pin_net(pin):
            return label(pins[label(pin)])

        if "firmware" in rules:
            for key, wanted in mapping(rules["firmware"]).items():
                actual = pin_net(key)
                if actual != label(wanted):
                    issues.append(f"{key}: firmware expects {wanted}, got {actual}")
                checked.append("firmware " + key)
        if "approved" in rules:
            for ref, choices in mapping(rules["approved"]).items():
                actual = part(ref)
                if actual not in {label(s) for s in sequence(choices)}:
                    issues.append(f"{ref}: MPN {actual} outside approved list")
                checked.append("approved " + ref)

        catalog = mapping(rules["catalog"]) if "catalog" in rules else {}
        for mpn, spec in catalog.items():
            label(mpn)
            if "ohm" in mapping(spec):
                fields(spec, "ohm")
                require(num(spec["ohm"]) > 0, "invalid resistance")
            else:
                fields(spec, "effective_nF rated_V")
                require(min(num(spec["effective_nF"]), num(spec["rated_V"])) > 0, "invalid capacitor")
        used = set()
        for group in ("decoupling", "pullups"):
            if group not in rules:
                continue
            cap = group == "decoupling"
            for row in sequence(rules[group]):
                fields(row, "pin rail ground refs min_nF min_rating_V" if cap else
                       "pin signal rail refs min_ohm max_ohm")
                pin = row["pin"]
                lhs, rhs = (label(row[k]) for k in (("rail", "ground") if cap else ("signal", "rail")))
                require(lhs != rhs, "distinct networks required")
                if pin_net(pin) != lhs:
                    issues.append(f"{pin}: expected {lhs}, got {pins[pin]}")
                values = []
                for ref in sequence(row["refs"]):
                    spec = catalog[part(ref)]
                    require(ref not in used, f"double-counted passive: {ref}")
                    used.add(ref)
                    nets = [v for k, v in pins.items() if k.rpartition(".")[0] == ref]
                    if sorted(nets) != sorted([lhs, rhs]):
                        issues.append(f"{ref}: expected {lhs} to {rhs}, got {nets}")
                    if cap:
                        values.append(spec["effective_nF"])
                        if spec["rated_V"] < num(row["min_rating_V"]):
                            issues.append(f"{ref}: voltage rating below requirement")
                    else:
                        values.append(1 / spec["ohm"])
                if cap:
                    require(min(num(row["min_nF"]), row["min_rating_V"]) > 0, "invalid capacitor limit")
                    value = num(math.fsum(values))
                    ok = value >= row["min_nF"]
                else:
                    # A known fitted resistor between the same nets is a parallel
                    # branch even when the author forgot it in refs.
                    for other, item in parts.items():
                        if other in row["refs"] or item.get("bom") == "no":
                            continue
                        if "ohm" not in catalog.get(item.get("mpn"), {}):
                            continue
                        branch = [v for k, v in pins.items() if k.rpartition(".")[0] == other]
                        require(sorted(branch) != sorted([lhs, rhs]),
                                f"{pin}: omitted parallel resistor {other} across {lhs} and {rhs}")
                    require(0 < num(row["min_ohm"]) <= num(row["max_ohm"]), "invalid pull-up range")
                    value = num(1 / math.fsum(values))
                    ok = row["min_ohm"] <= value <= row["max_ohm"]
                if not ok:
                    issues.append(f"{group} {pin}: {value:g} outside specified limits")
                measurements.append({"pin": pin, "effective_nF" if cap else "ohm": value})
                checked.append(group + " " + pin)
        if "levels" in rules:
            for row in sequence(rules["levels"]):
                fields(row, "driver receiver vol_max voh_min vil_max vih_min peak_min peak_max input_min input_max")
                src, dst = row["driver"], row["receiver"]
                require(src != dst, "different driver and receiver required")
                if pin_net(src) != pin_net(dst):
                    issues.append(f"{src} and {dst} not on same net")
                for k in row.keys() - {"driver", "receiver"}:
                    num(row[k])
                require(row["peak_min"] <= row["vol_max"] < row["voh_min"] <= row["peak_max"]
                        and row["input_min"] <= row["vil_max"] < row["vih_min"] <= row["input_max"],
                        "inconsistent voltage envelope")
                lo = num(row["vil_max"] - row["vol_max"])
                hi = num(row["voh_min"] - row["vih_min"])
                if min(lo, hi) < 0 or row["peak_min"] < row["input_min"] or row["peak_max"] > row["input_max"]:
                    issues.append(f"{src} -> {dst}: logic or input voltage limits violated")
                measurements.append({"driver": src, "receiver": dst, "margin_low_V": lo, "margin_high_V": hi})
                checked.append(f"levels {src} -> {dst}")
        require(checked, "no functional rules supplied")
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        issues.append(f"incomplete circuit audit: {type(exc).__name__} {exc}")
    return {"pass": not issues, "issues": issues, "checked": checked, "measurements": measurements}


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", type=Path)
    parser.add_argument("rules", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    try:
        result = audit(*(json.loads(p.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
                         for p in (args.check, args.rules)))
        text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
        if args.json:
            with args.json.open("x", encoding="utf-8") as file:
                file.write(text + "\n")
        print(text)
        return int(not result["pass"])
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
