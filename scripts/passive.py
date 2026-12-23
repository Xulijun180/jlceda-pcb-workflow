"""Generate a DC sweep from a checked two-terminal resistor schematic."""
import re, json, math
from pathlib import Path

def resistor_deck(report, cfg):
    s=report["schematic"]
    if report.get("pass") is not True or not report.get("designChecked") or s.get("omitted") or not s["parts"]:
        raise ValueError("Require a passing, design-checked report without omissions")
    if any(set(s["parts"][r].get("bom","").lower().split())!={"yes"} for r in s["parts"]):
        raise ValueError("Confirm populated BOM")
    pins=s["pins"]
    if set(pins)!={r+"."+k for r in s["parts"] for k in ("1","2")}:
        raise ValueError("Only complete two-pin resistors supported")
    nets=sorted(set(pins.values()))
    if "" in nets or cfg["ground"]==cfg["drive"] or not {cfg["ground"],cfg["drive"]}<=set(nets):
        raise ValueError("Check ground/drive")
    nodes={n:("0" if n==cfg["ground"] else "n"+str(i)) for i,n in enumerate(nets)}
    v=cfg["volts"]
    if type(v) not in (float,int) or not math.isfinite(v) or v<=0:
        raise ValueError("Invalid voltage")
    lines=["JLCEDA resistor DC test",f"Vdrive {nodes[cfg['drive']]} 0 {v}"]
    edges=[]
    for r,part in s["parts"].items():
        m=re.fullmatch(r"(\d+(?:\.\d+)?)\s*([mkKMG]?)(?:Ω|ohm)?",part["value"].strip())
        if not re.fullmatch(r"R[0-9]+",r) or not m:
            raise ValueError("Unsupported part or value "+r)
        ohms=float(m[1])*{"":1,"m":1e-3,"k":1e3,"K":1e3,"M":1e6,"G":1e9}[m[2]]
        a,b=pins[r+".1"],pins[r+".2"]
        if not math.isfinite(ohms) or ohms<=0 or a==b:
            raise ValueError("Invalid resistor "+r)
        edges.append({a,b})
        lines.append(f"{r} {nodes[a]} {nodes[b]} {ohms}")
    seen={cfg["ground"]}
    for _ in nets:
        for edge in edges:
            if seen & edge:
                seen.update(edge)
    if seen!=set(nets):
        raise ValueError("Disconnected network")
    lines.extend([f".dc Vdrive 0 {v} {v/10}",f".meas dc drive_a FIND i(Vdrive) AT={v}",".end"])
    return "\n".join(lines)+"\n",nodes
