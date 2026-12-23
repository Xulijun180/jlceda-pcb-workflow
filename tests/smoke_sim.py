"""Run the six independent solver fixtures via Windows -> WSL."""
import json, sys, subprocess
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

skill = Path(__file__).resolve().parents[1]
out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True,exist_ok=False)
def simulate(name):
    job = "doctor" if name=="doctor" else skill/"assets"/"sim"/(name+".json")
    dest = out/name
    subprocess.run([sys.executable,"-B",skill/"scripts"/"sim.py",job,"--out",dest],check=True,stdout=subprocess.DEVNULL)
    r=json.loads((dest/"result.json").read_text())
    if name=="slab":
        # With insulated sides, the exact temperature is linear in z.
        mesh=dest/"mesh"
        nodes={int(a[0]):float(a[4]) for a in (line.split() for line in (mesh/"mesh.nodes").read_text().splitlines())}
        lines=(mesh/"heat.result").read_text().splitlines()
        n=len(nodes)
        # In this full scalar ASCII result the values are already in mesh node order.
        vals=list(map(float,lines[-n:]))
        err=max(abs(vals[k-1]-(300+10000*z)) for k,z in nodes.items())
        if err>1e-5: raise ValueError(f"Slab error {err}")
        r["max_error_k"]=err
    if name=="pulse" and (r["step_limit_reached"] or r["samples"]<10):
        raise ValueError("Pulse did not converge")
    if name=="rf" and (r["ports"]!=2 or r["peak_abs_s"][1][0]!=0.8):
        raise ValueError("Touchstone mismatch")
    return name,r
with ThreadPoolExecutor(3) as pool:
    results=dict(pool.map(simulate,["doctor","rc","logic","mcu","rf","slab","pulse"]))
(out/"verified.json").write_text(json.dumps(results,indent=2))
print("Solver fixtures passed",list(results))
