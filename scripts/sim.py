"""Windows CLI for local simulation jobs. Only run trusted cases."""
import argparse, json, os, subprocess, sys, tarfile
from pathlib import Path
import jlc

HERE = Path(__file__).resolve().parent

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("job", help="case JSON, doctor, odb or spice-export")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--project", type=Path)
    p.add_argument("--id")
    p.add_argument("--design",type=Path,help="Checked circuit only: independent design.json for a live page")
    p.add_argument("--timeout", type=int, help="Seconds, defaults to 3600 for full Gerber solve, otherwise 300")
    p.add_argument("--strict",action="store_true",help="Exit 3 for incomplete, limited or unverified results and inferred dielectrics")
    a = p.parse_args()
    if a.timeout is None:
        spec={} if a.job in ("doctor","odb","spice-export") else jlc.read(Path(a.job))
        a.timeout=3600 if spec.get("engine")=="gerber" and spec.get("mode")=="solve" else 300
    if a.timeout<1:
        p.error("Timeout must be positive")
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    if a.job in ("odb","spice-export"):
        if not a.project or not a.id:
            p.error("Supply --project and --id")
        odb = a.job == "odb"
        file = out / ("board.tgz" if odb else "circuit.cir")
        res = jlc.session(a.project.resolve(strict=True), None, HERE/"sim_export.js",
                          dict(kind=a.job, id=a.id, dest=file.as_posix()), a.timeout)
        if file.stat().st_size != res["bytes"]:
            raise ValueError("Incomplete export")
        if odb:
            with tarfile.open(file) as tf:
                names = [m.name for m in tf if m.isfile() and m.size]
                for suffix in ("matrix/matrix","/features","/eda/data"):
                    if not any(n.endswith(suffix) for n in names):
                        raise ValueError("Missing "+suffix)
        elif not any(line.strip().lower()==".end" for line in file.read_text().splitlines()):
            raise ValueError("Incomplete SPICE netlist")
        jlc.emit(res,out/"result.json")
    else:
        w = ["wsl.exe","-d",os.getenv("JLC_SIM_DISTRO","Ubuntu-22.04"),"--exec"]
        def path(f):
            return subprocess.check_output(w+["wslpath","-a",Path(f).resolve(strict=True).as_posix()],encoding="utf-8").strip()
        case = "doctor" if a.job=="doctor" else path(a.job)
        if a.project or a.design or a.id:
            if not (a.project and a.design and a.id) or a.job=="doctor":
                p.error("Live circuit needs --project, --id and --design")
            data=jlc.read(Path(a.job))
            if data.get("engine")!="circuit" or "input" in data:
                p.error("Live circuit requires engine=circuit without a cached input")
            design=a.design.resolve(strict=True)
            subprocess.run([sys.executable,"-B",HERE/"jlc.py","check","--project",a.project.resolve(strict=True),
                            "--page",a.id,"--design",design,"--report",out/"check.json"],check=True)
            if "library" in data:
                data["library"]=path(Path(a.job).resolve().parent/data["library"])
            data["input"]="check.json"
            jlc.emit(data,out/"live.json")
            case=path(out/"live.json")
        runner = path(HERE/"sim_worker.py")
        cmd = w+["timeout","-k","5",str(max(1,a.timeout)),"bash","-c",
                 'exec "$HOME/.local/share/jlc-sim5/venv/bin/python" -B "$1" "$2" "$3"', "sim",runner,case,path(out)]
        with (out/"run.log").open("wb") as log:
            rc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT).returncode
        if rc or not (out/"result.json").is_file():
            raise RuntimeError(f"Simulation failed ({rc}). See {out/'run.log'} and engine.log if present")
    data=jlc.read(out/"result.json")
    print(json.dumps(data,ensure_ascii=False,indent=2))
    if a.strict and (data.get("status","computed")!="computed" or data.get("assumptions") or
                     any(d["assumed"] for d in data.get("dielectrics",[]))):
        raise SystemExit(3)

if __name__=="__main__":
    main()

