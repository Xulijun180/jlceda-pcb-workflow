"""Check raw driven columns independently of symmetry-filled Touchstone exports."""
import json,re
from pathlib import Path

def review(folder,log):
    import numpy as np
    import skrf as rf
    folder=Path(folder)
    cfg=json.loads((folder/"simulation.json").read_text(encoding="utf-8-sig"))
    ports=cfg["ports"]
    n=len(ports)
    active=[i for i,p in enumerate(ports) if p.get("excite",False)]
    folder_s=folder/"ems/simulation"
    files=sorted(folder_s.glob("Sx[0-9]*.csv"))
    if not files:
        raise ValueError("No measured columns")
    traces={}
    freq=None
    cols={}
    for f in files:
        a=np.loadtxt(f,delimiter=",",skiprows=1,ndmin=2)
        if len(a)<2 or a.shape[1]<3 or not np.isfinite(a).all() or not np.all(np.diff(a[:,0])>0):
            raise ValueError("Invalid columns "+f.name)
        if freq is None:
            freq=a[:,0]*1e6
        if not np.array_equal(freq,a[:,0]*1e6):
            raise ValueError("Frequency mismatch")
        traces[f.name]=len(a)
        if not re.fullmatch(r"Sx\d+(?:_all)?\.csv",f.name):
            continue
        idx=int(f.stem[2:].split("_")[0])
        if a.shape[1]!=2*n+1:
            continue
        with f.open() as stream:
            header=stream.readline().replace(" ","").strip().strip(",").split(",")
        if header[1:]!=[f"{part}(S{i}-{idx})" for part in ("re","im") for i in range(n)]:
            continue
        cols[idx]=a[:,1:n+1]+1j*a[:,n+1:]
    limit="reached before the end-criteria" in log
    finished=len(re.findall(r"Time for\s+\d+\s+iterations",log))
    port_energy={}
    for port,chunk in re.findall(r"Simulating with excitation on port #(\d+)(.*?)(?=Simulating with excitation on port #|\Z)",log,re.S):
        decibels=re.findall(r"Energy:.*?\((-\s*[\d.]+)dB\)",chunk)
        if decibels:
            port_energy[port]=float(decibels[-1].replace(" ",""))
    complete=sorted(cols)==active==list(range(n))
    data=dict(s_parameter_rows=traces,excited_ports=active,full_matrix=complete,
              step_limit_reached=limit,completed_solves=finished,boundary="PML_4")
    status="unconverged" if limit else "computed" if complete and finished==n else "incomplete"
    data["last_energy_db"]=port_energy
    if port_energy and (len(port_energy)!=len(active) or max(port_energy.values())>-60):
        status="unconverged"
    if complete:
        mat=np.stack([cols[i] for i in range(n)],axis=2)
        z=np.array([float(p["impedance"]) for p in ports])
        if not (np.isfinite(z)&(z>0)).all() or not np.allclose(freq[[0,-1]],[cfg["frequency"]["start"],cfg["frequency"]["stop"]]):
            raise ValueError("Invalid references or band")
        wavefile=folder/"ems/waves.npz"
        if wavefile.exists():
            with np.load(wavefile,allow_pickle=False) as w:
                a=w["a"].transpose(2,0,1)
                b=w["b"].transpose(2,0,1)
                if a.shape!=mat.shape or b.shape!=mat.shape or not np.allclose(w["f"],freq,rtol=1e-10):
                    raise ValueError("Wave dimensions or frequencies do not match")
            if not (np.isfinite(a).all() and np.isfinite(b).all()):
                raise ValueError("Invalid incident or reflected waves")
            diag=np.diagonal(a,axis1=1,axis2=2)
            if np.any(abs(diag)==0) or not np.allclose(b/diag[:,None,:],mat,rtol=1e-7,atol=1e-10):
                raise ValueError("Raw trace and wave data disagree")
            data["uncorrected_nonpassive_points"]=int((np.linalg.svd(mat,compute_uv=False)[:,0]>1.000001).sum())
            # Each column is a different source excitation. Normalize voltage
            # waves by sqrt(Zref), then solve B = S A, including off-diagonal
            # incident waves caused by imperfect source/load terminations.
            a=a/np.sqrt(z)[None,:,None]
            b=b/np.sqrt(z)[None,:,None]
            cond=float(np.max(np.linalg.cond(a)))
            if not np.isfinite(cond) or cond>1e8:
                raise ValueError("Incident wave matrix is ill-conditioned")
            mat=np.linalg.solve(a.transpose(0,2,1),b.transpose(0,2,1)).transpose(0,2,1)
            data.update(method="B=S A",max_condition=cond,
                        wave_residual=float(np.linalg.norm(mat@a-b)/max(np.linalg.norm(b),1e-30)))
        else:
            status="incomplete" if status=="computed" else status
        sigma=np.linalg.svd(mat,compute_uv=False)[:,0]
        data.update(max_singular_value=float(sigma.max()),nonpassive_points=int((sigma>1.000001).sum()),
                    reciprocity_error=float(np.abs(mat-mat.transpose(0,2,1)).max()))
        if data["nonpassive_points"] and status=="computed":
            status="nonpassive"
        if np.all(z==z[0]):
            dest=folder/"ems/results"
            dest.mkdir(exist_ok=True)
            if wavefile.exists():
                for f in list(dest.iterdir()):
                    if f.is_file() and f.name!=f"driven.s{n}p":
                        raw=folder/"ems/uncorrected"
                        raw.mkdir(exist_ok=True)
                        f.rename(raw/f.name)
            rf.Network(f=freq,s=mat,z0=z[0],f_unit="hz").write_touchstone("driven",dir=str(dest))
    if (folder/"loss.json").exists():
        data["loss"]=json.loads((folder/"loss.json").read_text())
    return dict(data,status=status)
