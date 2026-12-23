"""Offline physics and approved-part checks on a saved JLCEDA snapshot."""
import argparse
import json
from pathlib import Path
import sys
from power import fields, require, label, unique


def candidates(check):
    parts=check["schematic"]["parts"]
    require(parts,"missing schematic parts")
    result=[]
    for ref,p in sorted(parts.items()):
        if p.get("bom")=="no":
            continue
        result.append(dict(ref=ref,manufacturer=p.get("manufacturer"),mpn=p.get("mpn"),
                           supplierPart=p.get("supplierPart"),footprint=p.get("footprint"),status="pending"))
    require(result,"no BOM candidates")
    return {"revision":"pending","items":result}


def approved(check,policy):
    fields(policy,("revision","items"))
    rev=label(policy["revision"])
    lookup={}
    for row in policy["items"]:
        fields(row,("ref","manufacturer","mpn","supplierPart","footprint","status"))
        key=tuple(label(row[k]) for k in ("ref","manufacturer","mpn","supplierPart","footprint"))
        require(key not in lookup and row["status"] in ("approved","blocked","pending"),"duplicate or invalid approval")
        lookup[key]=row["status"]
    missing=["No approved revision"] if rev.lower()=="pending" else []
    for row in candidates(check)["items"]:
        key=tuple(row[k] for k in ("ref","manufacturer","mpn","supplierPart","footprint"))
        if check["schematic"]["parts"][row["ref"]].get("bom")!="yes" or lookup.get(key)!="approved":
            missing.append(f"{key[0]}: missing approval or manufacturer, MPN, supplier part or footprint mismatch")
        if "pcb" in check:
            part=check["pcb"]["parts"].get(row["ref"],{})
            if any(part.get(k)!=row[k] for k in ("manufacturer","mpn","supplierPart","footprint")):
                missing.append(f"{key[0]}: PCB and schematic material fields differ")
    return {"pass":not missing,"issues":missing,"revision":policy["revision"]}


def analyze(board,key,rules,out=None):
    try:
        if key=="impedance":
            from field import audit
            return audit(board,rules)
        if key=="coverage":
            from copper import coverage
            return coverage(board,rules)
        if key=="mesh":
            from mesh import audit
            return audit(board,rules,out)
        raise ValueError("Unknown analysis")
    except (ImportError,KeyError,TypeError,ArithmeticError,ValueError,IndexError,AttributeError,RuntimeError) as exc:
        return {"pass":False,"incomplete":True,"issues":[str(exc)]}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode",choices=["impedance","coverage","mesh","candidates","avl"])
    ap.add_argument("snapshot",type=Path)
    ap.add_argument("rules",type=Path,nargs="?")
    ap.add_argument("--out",type=Path,required=True)
    ns=ap.parse_args()
    def read(p):
        return json.loads(p.read_text(encoding="utf-8-sig"),object_pairs_hook=unique)
    data=read(ns.snapshot)
    require((ns.mode=="candidates")== (ns.rules is None),"rules required except for candidates")
    cfg=read(ns.rules) if ns.rules else None
    ns.out.mkdir(parents=True,exist_ok=False)
    if ns.mode=="candidates":
        result=candidates(data)
    elif ns.mode=="avl":
        result=approved(data,cfg)
    else:
        result=analyze(data,ns.mode,cfg,ns.out)
        result.update(pcbId=data["pcbId"],analysis=ns.mode)
    with (ns.out/"result.json").open("x",encoding="utf8") as stream:
        json.dump(result,stream,ensure_ascii=False,indent=2,allow_nan=False)
    print(ns.out/"result.json",result.get("issues",[]))
    return 2 if result.get("incomplete") else int(result.get("pass") is False)


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError,TypeError,KeyError,OSError,AttributeError) as exc:
        print(str(exc),file=sys.stderr)
        sys.exit(2)
