"""Couple KiPI net losses, via barrels, optional devices and layer temperatures."""
import math
import numpy as np
from kipi.dc.thermal.cosim import _Heat
from kipi.dc.solver.fem import solve
from kipi.dc.solver.post import compute_fields

def iterate(snapshot,model,problems,external,settings):
    n=settings.get("max_iterations",12)
    tol=settings.get("tolerance_c",0.01)
    if type(n)!=int or not 1<=n<=100 or type(tol) not in (float,int) or not 0<tol<=1:
        raise ValueError("Invalid iteration limit or tolerance")
    if not snapshot.outline or not problems:
        raise ValueError("Need board outline and DC inputs")
    if len(set(p.net for p,_ in problems))!=len(problems):
        raise ValueError("Duplicate net would double-count loss")
    temp=np.where(model.inside,model.settings.ambient_c,np.nan)[None].repeat(len(model.g),axis=0)
    history=[]
    last={}
    for it in range(n):
        heat=external.copy()
        sources=_Heat(snapshot)
        totals={}
        for problem,mesh in problems:
            problem.temperature=model.sampler(temp)
            fields=compute_fields(solve(snapshot,mesh,problem))
            sm=fields.summary
            if not (abs(sm["energy_balance_error"])<1e-4 and abs(sm["kcl_error"])<1e-6 and sm["v_min"]>0):
                raise ValueError("Invalid power solution "+problem.net)
            sources.add_field("copper",mesh.points[mesh.tris].mean(axis=1),np.nan_to_num(fields.tri_power),mesh.tri_layer)
            for via in fields.vias:
                sources.add_hole("barrel",via.owner_id,via.position,via.power)
            totals[problem.net]=sm
        xy,watts,layers=sources.arrays()
        model.deposit(heat,xy,watts,layers)
        power=sum(v["power_loss"] for v in totals.values())
        if not math.isclose(float(heat.sum()-external.sum()),power,rel_tol=1e-5,abs_tol=1e-11):
            raise ValueError("Heat deposition mismatch")
        updated=model.solve(heat)
        if not np.isfinite(updated[:,model.inside]).all():
            raise ValueError("Invalid temperatures")
        dt=float(np.nanmax(abs(updated-temp)))
        delta=max((abs(sm["power_loss"]-last[k]["power_loss"])/max(abs(sm["power_loss"]),1e-15)
                   for k,sm in totals.items()),default=0) if it else None
        history.append(dict(iteration=it+1,peak_c=float(np.nanmax(updated)),delta_c=dt,
            loss_w=power,relative_loss_change=delta,drop_v={k:v["max_drop"] for k,v in totals.items()}))
        temp,last=updated,totals
        if it and dt<=tol and delta<=1e-4:
            break
    return temp,heat,dict(converged=bool(it and dt<=tol and delta<=1e-4),history=history,
        nets=last,loss_w=power,by_kind=sources.by_kind,external_w=float(external.sum()))
