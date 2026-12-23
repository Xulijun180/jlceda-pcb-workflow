"""Compare two completed driven-ports runs without silently aligning mismatched jobs."""
from pathlib import Path
import json,hashlib

def signature(folder):
    folder=Path(folder)
    config=json.loads((folder/"simulation.json").read_text(encoding="utf-8-sig"))
    mesh=config.pop("grid",{})
    files=sorted(f for f in (folder/"fab").rglob("*") if f.is_file())+[folder/"loss.json",folder/"netinfo.json"]
    hashes={p.relative_to(folder).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.exists()}
    return config,mesh,hashes

def compare(first,second,threshold):
    import numpy as np
    import skrf as rf
    a,b=Path(first),Path(second)
    c1,g1,h1=signature(a)
    c2,g2,h2=signature(b)
    if c1!=c2 or h1!=h2 or g1==g2:
        raise ValueError("Require same inputs except grid, and different grid settings")
    nets=[]
    states=[]
    for folder in (a,b):
        result=json.loads((folder/"result.json").read_text())
        if not result.get("full_matrix") or result.get("boundary")!="PML_4":
            raise ValueError("Need two driven matrices with the same boundary conditions")
        states.append(result["status"])
        nets.append(rf.Network(str(folder/"ems/results"/("driven.s%dp"%len(c1["ports"])))))
    n,m=nets
    if not (np.array_equal(n.f,m.f) and np.array_equal(n.z0,m.z0)):
        raise ValueError("Frequency or reference impedance mismatch")
    delta=np.abs(n.s-m.s)
    if not np.all(np.isfinite(delta)):
        raise ValueError("Non-finite matrix")
    idx,i,j=np.unravel_index(delta.argmax(),delta.shape)
    ok=all(s=="computed" for s in states) and float(delta.max())<=threshold
    maxima=delta.max(axis=(1,2))
    failed=n.f[maxima>threshold]
    bands=[]
    for trace in c1.get("traces",[]):
        for interface in trace.get("interface",[]):
            upper=interface.get("max_frequency")
            if upper and n.f[0]<=upper<=n.f[-1]:
                d=maxima[n.f<=upper]
                bands.append(dict(start_hz=float(n.f[0]),limit_hz=upper,samples=len(d),
                                  worst_absolute_delta=float(d.max()),exceedances=int((d>threshold).sum())))
    return dict(status="computed" if ok else "unverified",input_status=states,mesh_agreement=ok,
                exceedances=len(failed),first_exceedance_hz=float(failed[0]) if len(failed) else None,interfaces=bands,
                worst_absolute_delta=float(delta.max()),max_by_pair=delta.max(axis=0).tolist(),
                worst_hz=float(n.f[idx]),worst_port_indices=[int(i),int(j)],grid_choices=[g1,g2])
