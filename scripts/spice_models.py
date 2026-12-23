"""Conservative JLC check report -> ngspice. Trusted local subcircuits only."""
import hashlib, math, re
from pathlib import Path

def require(ok, message):
    if not ok:
        raise ValueError(message)

def number(x):
    require(type(x) in (int,float) and math.isfinite(x),"Finite number required")
    return x

def value(text,kind):
    units={"R":("Ω","ohm"),"L":("H",),"C":("F",)}
    text=text.strip().replace("μ","u").replace("µ","u")
    for suffix in units[kind]:
        if text.endswith(suffix):
            text=text[:-len(suffix)].strip()
            break
    m=re.fullmatch(r"(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*([pnumkKMG]?)",text)
    require(m,"Unrecognized SI value "+text)
    v=number(float(m[1])*{"":1,"p":1e-12,"n":1e-9,"u":1e-6,"m":1e-3,"k":1e3,"K":1e3,"M":1e6,"G":1e9}[m[2]])
    require(v>0,"Zero or negative value needs explicit model")
    return v

def build(report,cfg,library,base):
    s=report["schematic"]
    require(report.get("pass") is True and report.get("designChecked") is True and s.get("pass") is True and
            not s.get("omitted") and s["parts"],"Need complete passing --design report")
    pins=s["pins"]
    parts=s["parts"]
    require(set(k.split(".")[0] for k in pins)==set(parts),"Pin coverage mismatch")
    require(all(isinstance(n,str) and n.strip() for n in pins.values()),"Unnamed nets")
    names=sorted(set(pins.values()))
    require(cfg["ground"] in names,"Unknown ground")
    nodes={n:("0" if n==cfg["ground"] else "n"+str(i+1)) for i,n in enumerate(names)}
    lines=["JLCEDA checked circuit"]
    manifest={}
    models={}
    for ref,part in parts.items():
        require(re.fullmatch("[A-Za-z][A-Za-z0-9_]*",ref) and part.get("bom")=="yes","Unverified part "+ref)
        pp={k[len(ref)+1:]:nodes[n] for k,n in pins.items() if k.startswith(ref+".")}
        mpn=part.get("mpn")
        if mpn and mpn in library:
            model=library[mpn]
            name=model["subckt"]
            order=model["pins"]
            require(re.fullmatch("[A-Za-z_0-9][A-Za-z_0-9.+-]*",name) and set(order)==set(pp) and len(order)==len(pp),"Pin map "+ref)
            where=Path.home()/".local/share/jlc-sim5/models" if model.get("installed") else base
            file=(where/model["file"]).resolve(strict=True)
            raw=file.read_bytes()
            sha=hashlib.sha256(raw).hexdigest()
            require(sha==model["sha256"],"Model digest mismatch "+mpn)
            text=raw.decode("utf-8-sig")
            declarations=re.findall(r"(?im)^[ \t]*\.subckt[ \t]+(\S+)[ \t]+([^\r\n]+)",text)
            require(len(declarations)==1 and declarations[0][0].lower()==name.lower() and
                    declarations[0][1].split()==model["terminals"] and len(order)==len(model["terminals"]),"Subcircuit pin order "+mpn)
            require(not re.search(r"(?im)^\s*\.(?:control|end|include|lib|shell)\b",text) and
                    len(re.findall(r"(?im)^\s*\.ends\b",text))==1,"Expected self-contained model")
            require(name.lower() not in models or models[name.lower()]==text,"Conflicting model "+name)
            models[name.lower()]=text
            lines.append("X"+ref+" "+" ".join(pp[k] for k in order)+" "+name)
            manifest[ref]=dict(mpn=mpn,sha256=sha,pins=order,terminals=model["terminals"])
        else:
            kind=ref[0]
            require(kind in "RLC" and ref[1:].isdigit() and set(pp)=={"1","2"} and pp["1"]!=pp["2"],"Missing verified model "+ref)
            val=value(part["value"],kind)
            lines.append(f"{ref} {pp['1']} {pp['2']} {val:.15g}")
            manifest[ref]={"ideal":kind,"SI":val}
    require(len({r.lower() for r in parts})==len(parts),"Ambiguous reference")
    lines.extend(models.values())
    require(cfg["sources"],"Need explicit stimulus")
    for i,source in enumerate(cfg["sources"]):
        a,b=nodes[source["positive"]],nodes[source["negative"]]
        require(a!=b,"Shorted stimulus")
        mode=source["type"]
        args=list(map(number,source["values"]))
        require(mode in ("dc","pulse","ac") and len(args)=={"dc":1,"pulse":7,"ac":1}[mode],"Invalid voltage source")
        if mode=="pulse":
            require(args[2]>=0 and min(args[3:])>0 and sum(args[3:6])<=args[6],"Pulse timing")
        stim=mode.upper()+" "+" ".join(map(str,args))
        if mode=="ac":
            stim="DC 0 "+stim
        if "series_ohm" in source:
            resistance=number(source["series_ohm"])
            require(resistance>0,"Invalid source impedance")
            lines.append(f"Rstim{i} stim{i} {a} {resistance}")
            a=f"stim{i}"
        lines.append(f"Vstim{i} {a} {b} {stim}")
    analysis=cfg["analysis"]
    mode=analysis["type"]
    x,y=map(number,analysis["range"])
    if mode=="tran":
        require(0<x<y,"Invalid time range")
        lines.append(f".tran {x} {y}")
    elif mode=="ac":
        require(0<x<y,"Invalid AC range")
        lines.append(".save all")
        lines.append(f".ac dec 100 {x} {y}")
    else:
        require(mode=="dc" and x<y,"Expected DC, AC or transient")
        lines.append(f".dc Vstim0 {x} {y} {(y-x)/100}")
    require(cfg["measures"] and set(cfg["measures"])==set(analysis["probes"]),"Need limits for every probe")
    lines.extend([".control","set numdgt=14","run"])
    for key,probe in analysis["probes"].items():
        require(re.fullmatch("[a-z][a-z0-9_]*",key),"Invalid measurement name")
        net=nodes[probe["net"]]
        at=number(probe["at"])
        require((0 if mode=="tran" else x)<=at<=y,"Probe outside sweep")
        expr=f"v({net})"
        if mode=="dc" and at in (x,y):
            idx="0" if at==x else f"length({expr})-1"
            lines.extend([f"let {key} = {expr}[{idx}]",f"print {key}"])
        elif mode=="ac":
            lines.extend([f"let amplitude_{key} = mag({expr})",f"meas ac {key} FIND amplitude_{key} AT={at}"])
        else:
            lines.append(f"meas {mode} {key} FIND {expr} AT={at}")
    lines.extend(["quit",".endc",".end"])
    return "\n".join(lines)+"\n",nodes,manifest

