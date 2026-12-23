"""Linux batch backends. Never run untrusted simulation inputs."""
import sys, os, json, shutil, subprocess, math, re, hashlib
from pathlib import Path
from importlib.metadata import version

root = Path.home()/".local/share/jlc-sim5"
fem = root/"fem/usr"
os.environ.update(PATH=f"{root}/venv/bin:{root}/renode:{fem}/bin:"+os.environ["PATH"],
    ELMER_HOME=str(fem), ELMER_LIB=str(fem/"share/elmersolver/lib"),
    ELMER_SOLVER_HOME=str(fem/"share/elmersolver"), MPLBACKEND="Agg", OMP_NUM_THREADS="2",
    OPENBLAS_NUM_THREADS="1", QT_QPA_PLATFORM="offscreen")
out = Path(sys.argv[2]).resolve()
os.chdir(out)
case = Path(sys.argv[1])
cfg = {"engine":"doctor"} if sys.argv[1]=="doctor" else json.loads(case.read_text(encoding="utf-8-sig"))
engine = cfg["engine"]
result = {"engine":engine,"version":"7.0.0","status":"computed"}
def check(ok,msg):
    if not ok:
        raise ValueError(msg)
def run(*args):
    print("Running", *args, flush=True)
    if engine=="gerber":
        with open("engine.log","wb") as stream:
            p=subprocess.run(args,stdout=stream,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL)
        p.check_returncode()
        return Path("engine.log").read_text(errors="replace")
    p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    log=p.stdout.decode(errors="replace")
    print(log,flush=True)
    p.check_returncode()
    return log
def num(x):
    check(type(x) in (int,float) and math.isfinite(x),"Expected finite number")
    return x
def positive(x):
    check(num(x)>0,"Expected positive number")
    return x
def source(key="input"):
    f=(case.parent/cfg[key]).resolve(strict=True)
    if f.is_file():
        result.setdefault("sha256",{})[key]=hashlib.file_digest(f.open("rb"),"sha256").hexdigest()
    return f
def checks(log):
    check(not re.search(r"(?im)^\s*(?:fatal|error|simulation interrupted|doAnalyses:)|\[ERROR\]|There was an error|No such command|Command failed|timestep too small|simulation\(s\) aborted",log),"Solver logged failure")
    if "expect" in cfg:
        check(cfg["expect"] and cfg["expect"] in log,"Expected marker missing")
        result["verified_marker"]=cfg["expect"]

def kipi():
    from kipi.dc.solver import CurrentLoad,NetProblem,SolveSettings,VoltageSource,run as solve
    from kipi.dc.thermal.model import BoardThermalModel,ThermalSettings,board_geometry
    from shapely.geometry import Point
    import numpy as np
    f=source()
    if f.suffix.lower()==".epro2":
        from kipi.sources.easyeda_pro.reader import read_board
    else:
        from kipi.sources.odbpp.reader import read_board
    s=read_board(f)
    check(s.stackup.copper and s.pads,"Missing layers or pads")
    result.update(layers=[dict(name=c.name,mm=c.thickness_mm) for c in s.stackup.copper],
        tracks=len(s.tracks),vias=len(s.vias),pads=[(p.footprint,p.number,p.net) for p in s.pads],assumptions=s.assumed)
    def pad(pair):
        ref,pin=pair
        hits=[p for p in s.pads if p.footprint==ref and p.number==str(pin)]
        check(len(hits)==1 and hits[0].shapes,f"Missing/ambiguous pad {pair}")
        return hits[0]
    coupled="coupling" in cfg
    check(not coupled or ("dc" in cfg and "thermal" in cfg and isinstance(cfg["coupling"],dict)),"Coupling needs DC + thermal")
    problems=[]
    for d in ([cfg["dc"]]+cfg.get("additional_nets",[]) if "dc" in cfg else []):
        a,b=pad(d["source"]),pad(d["load"])
        check(a.id!=b.id and a.net==b.net==d["net"] and a.net,"Inconsistent terminals")
        problem=NetProblem(a.net,[VoltageSource(a.footprint,[a.id],positive(d["volts"]))],
            [CurrentLoad(b.footprint,[b.id],positive(d["amps"]))],SolveSettings(max_edge_mm=positive(d["edge_mm"])))
        r=solve(s,problem)
        problems.append((problem,r.mesh))
        result["dc"]=r.fields.summary
        check(abs(result["dc"]["energy_balance_error"])<1e-4 and abs(result["dc"]["kcl_error"])<1e-6,"DC residual")
    check(coupled or "additional_nets" not in cfg,"additional_nets requires coupling")
    if "thermal" in cfg:
        t=cfg["thermal"]
        if "laminate" in t:
            from kipi.dc.thermal.materials import lookup
            layers=t["laminate"]
            check(len(layers)==len(s.stackup.dielectrics) and layers,"Provide each dielectric top to bottom")
            for layer,item in zip(s.stackup.dielectrics,layers):
                check(item["source"].strip() and not lookup(item["material"]).assumed,"Unknown laminate or missing evidence")
                check(math.isclose(layer.thickness_mm,positive(item["mm"]),abs_tol=1e-4),"Layer thickness mismatch")
                layer.material=item["material"]
                layer.k_w_mk=positive(item["k_xy"])
            result["through_plane_k"]="KiPI material ratio applied to supplied k_xy"
        m=BoardThermalModel(s,ThermalSettings(enabled=True,ambient_c=num(t["ambient_c"]),grid_mm=positive(t["grid_mm"]),airflow_m_s=num(t["airflow_m_s"])))
        check((coupled or t["sources"]) and t["airflow_m_s"]>=0,"Need heat sources and nonnegative airflow")
        heat=m.empty_heat()
        result["dielectrics"]=[dict(material=name,mm=thick,model=info.matched,assumed=info.assumed,
            k_xy=info.k_w_mk,k_z=info.k_through) for name,thick,info in m.dielectrics]
        for h in t["sources"]:
            p=pad(h["pin"])
            check(len(p.layers)==1 and board_geometry(s).covers(Point(*p.position)),"Use an on-board single-layer pad")
            m.deposit(heat,np.array([p.position]),np.array([positive(h["watts"])]),p.layers[0])
        if coupled:
            from electrothermal import iterate
            temp,heat,feedback=iterate(s,m,problems,heat,cfg["coupling"])
            result["coupling"]=feedback
            result["dc"]=feedback["nets"][cfg["dc"]["net"]]
            if not feedback["converged"]:
                result["status"]="unconverged"
        else:
            temp=m.solve(heat)
        np.save("copper_c.npy",temp)
        result["thermal"]=dict(max_c=float(np.nanmax(temp)),min_c=float(np.nanmin(temp)),heat_w=float(heat.sum()),
            model="iterated copper and barrel losses plus explicit sources" if coupled else "explicit point sources only",x_mm=m.x.tolist(),y_mm=m.y.tolist())

if engine=="doctor":
    result["executables"]={k:shutil.which(k) for k in ("ngspice","iverilog","vvp","renode","gerbv","openEMS","ElmerGrid","ElmerSolver","gmsh","gerber2ems")}
    check(all(result["executables"].values()),"Missing executable")
    result["packages"]={k:version(k) for k in ("kipi","scikit-rf","gmsh","gerber2ems")}
    run(root/"em/bin/python","-c","import CSXCAD,openEMS,numpy")
elif engine=="kipi":
    kipi()
elif engine in ("spice","resistors","circuit"):
    f=source()
    if engine=="circuit":
        from spice_models import build
        library=source("library") if "library" in cfg else None
        models=json.loads(library.read_text(encoding="utf-8-sig")) if library else {}
        report=json.loads(f.read_text(encoding="utf-8-sig"))
        result["fixture"]=bool(report.get("fixture"))
        result["page_id"]=report.get("pageId")
        deck,result["node_map"],result["models"]=build(report,cfg,models,library.parent if library else case.parent)
        f=out/"checked.cir"
        f.write_text(deck)
    if engine=="resistors":
        from passive import resistor_deck
        deck,result["node_map"]=resistor_deck(json.loads(f.read_text(encoding="utf-8-sig")),cfg)
        f=out/"resistors.cir"
        f.write_text(deck)
    log=run("ngspice","-n","-b",f)
    check(not re.search(r"(?im)^.*(?:singular matrix|no convergence|measure.*failed|out of interval|unknown subckt)",log),"Check SPICE topology, models and measures")
    checks(log)
    check("No. of Data Rows" in log,"No analysis data")
    values={}
    for key,bounds in cfg.get("measures",{}).items():
        matches=re.findall(r"(?im)^\s*"+re.escape(key)+r"\s*=\s*([-+.\deE]+)",log)
        check(len(matches)==1,"Absent/ambiguous measurement "+key)
        values[key]=num(float(matches[0]))
        check(num(bounds[0])<=values[key]<=num(bounds[1]),"Out of spec "+key)
    result["measures"]=values
elif engine=="verilog":
    run("iverilog","-g2012","-o","test.vvp",*[str((case.parent/f).resolve(strict=True)) for f in cfg["files"]])
    checks(run("vvp","test.vvp"))
elif engine=="stm32":
    from firmware import stm32
    result.update(stm32(root,source(),cfg,run,checks))
    if result["warnings"]:
        result["status"]="limited"
elif engine=="renode":
    f=source()
    checks(run("renode","--disable-gui","--plain","--console",f))
elif engine=="mesh_compare":
    from mesh_compare import compare
    result.update(compare(source(),source("other"),positive(cfg["max_absolute_delta"])))
elif engine=="rf":
    import skrf as rf, numpy as np
    f=source()
    n=rf.Network(str(f))
    check(n.f.size and np.all(np.isfinite(n.s)) and np.all(np.diff(n.f)>0),"Invalid network")
    result.update(ports=n.nports,points=len(n.f),f_hz=[float(n.f[0]),float(n.f[-1])],peak_abs_s=np.max(np.abs(n.s),axis=0).tolist())
    if cfg.get("passive") is True:
        check(np.allclose(n.z0.imag,0) and np.all(n.z0.real>0),"Check reference impedances")
        sigma=np.linalg.svd(n.s,compute_uv=False)[:,0]
        result.update(max_singular_value=float(sigma.max()),nonpassive_points=int(np.sum(sigma>1.000001)))
        if result["nonpassive_points"]:
            result["status"]="nonpassive"
    if f.parent.parts[-2:]==("ems","results"):
        upstream=f.parents[2]/"result.json"
        result["upstream_status"]=json.loads(upstream.read_text())["status"] if upstream.is_file() else "unknown"
        if result["upstream_status"]!="computed":
            result["status"]="unverified"
elif engine=="elmer":
    shutil.copyfile(source(),"body.geo")
    shutil.copyfile(source("sif"),"heat.sif")
    run("gmsh","body.geo","-3","-format","msh2","-o","body.msh")
    run("ElmerGrid","14","2","body.msh","-out","mesh")
    check(Path("mesh/mesh.nodes").stat().st_size>0,"No mesh")
    log=run("ElmerSolver","heat.sif")
    checks(log)
    check("ELMER SOLVER FINISHED" in log and any(p.stat().st_size for p in Path("mesh").glob("*.result")),"No solution")
    if cfg.get("scalar_heat"):
        import numpy as np
        lines=Path("mesh/heat.result").read_text().splitlines()
        count=len(Path("mesh/mesh.nodes").read_text().splitlines())
        check(any(line.strip()=="temperature" for line in lines),"Missing temperature")
        values=np.array([float(line.strip()) for line in lines[-count:]])
        result.update(nodes=count,min_k=float(values.min()),max_k=float(values.max()))
elif engine=="gerber":
    folder=source()
    shutil.copytree(folder/"fab","fab")
    shutil.copyfile(folder/"simulation.json","simulation.json")
    if (folder/"netinfo.json").exists():
        shutil.copyfile(folder/"netinfo.json","netinfo.json")
    if "loss_reference_hz" in cfg:
        hz=positive(cfg["loss_reference_hz"])
        band=json.loads(Path("simulation.json").read_text(encoding="utf-8-sig"))["frequency"]
        check(band["start"]<=hz<=band["stop"],"Loss reference outside band")
        Path("loss.json").write_text(json.dumps({"reference_hz":hz}))
    flags={"geometry":["-g"],"solve":["-g","-s","-p"],"replay":["--read-probes"]}[cfg["mode"]]
    if cfg["mode"]=="replay":
        check("loss_reference_hz" not in cfg,"Cannot change losses in replay")
        original=json.loads((folder/"result.json").read_text())
        check(original["engine"]=="gerber" and original.get("boundary")=="PML_4" and original.get("full_matrix"),"Need original complete 5.1 port run")
        if (folder/"loss.json").exists():
            shutil.copyfile(folder/"loss.json","loss.json")
        for sub in ("geometry","simulation"):
            shutil.copytree(folder/"ems"/sub,Path("ems")/sub)
        for p in Path("ems/simulation").glob("Sx*.csv"):
            p.rename(p.with_suffix(".original"))
        shutil.copyfile(folder/("solver.log" if original["case"]["mode"]=="replay" else "engine.log"),"solver.log")
    log=run(root/"em/bin/python",Path(__file__).with_name("em_compat.py"),*flags)
    checks(log)
    check(Path("ems/geometry/geometry.xml").stat().st_size>0,"No EM geometry")
    if cfg["mode"] in ("solve","replay"):
        from em_review import review
        result.update(review(out,Path("solver.log").read_text() if cfg["mode"]=="replay" else log))
elif engine=="openems":
    shutil.copyfile(source(),"model.xml")
    log=run("openEMS","model.xml","--numThreads=2")
    checks(log)
    check("Time for" in log or "Time needed" in log,"Missing final timing")
    result["step_limit_reached"]="reached before the end-criteria" in log
    if result["step_limit_reached"]:
        result["status"]="unconverged"
    if "probe" in cfg:
        import numpy as np
        p=Path(cfg["probe"])
        check(p.name==str(p),"Expected probe basename")
        v=np.loadtxt(p,comments="%")
        check(v.ndim==2 and v.shape[1]>=2 and np.isfinite(v).all() and np.all(np.diff(v[:,0])>0) and np.any(v[:,1]),"Invalid probe data")
        result.update(samples=len(v),peak_abs=float(np.max(np.abs(v[:,1]))))
else:
    raise ValueError(engine)
result["case"]=cfg
Path("result.json").write_text(json.dumps(result,indent=2,allow_nan=False),encoding="utf-8")
