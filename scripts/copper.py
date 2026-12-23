"""Convert confirmed 4.1.128 POURED paths and rectangular SMDs to planar copper in mil."""
import math
from collections import defaultdict
import shapely as sh
from shapely.affinity import rotate
from power import number, require, fields


def path_points(path):
    pts=[complex(path[0],path[1])]
    i=2
    while i<len(path):
        if path[i]=="L":
            i+=1
        if path[i]=="ARC":
            angle=math.radians(path[i+1])
            require(0<abs(angle)<2*math.pi,"unsupported arc sweep")
            end=complex(path[i+2],path[i+3])
            start=pts[-1]
            center=(start+end)/2+1j*(end-start)/(2*math.tan(angle/2))
            radius=abs(start-center)
            require(0<radius<1e6,"bad arc")
            step=min(.08,math.sqrt(.008/radius))
            count=math.ceil(abs(angle)/step)
            require(count<50000,"arc too large")
            for j in range(1,count):
                a=angle*j/count
                pts.append(center+(start-center)*complex(math.cos(a),math.sin(a)))
            pts.append(end)
            i+=4
        else:
            require(type(path[i]) in (int,float),"unsupported POURED command")
            pts.append(complex(path[i],path[i+1]))
            i+=2
    return [(p.real*10,p.imag*10) for p in pts]


def plane(board,net,layer):
    require(board["stackupConsistent"] is True and board["units"]=="mil" and
            layer in board["copperLayers"] and net in board["nets"],"wrong layer, net or stackup")
    selected={p["id"] for p in board["pours"] if p["net"]==net and p["layer"]==layer}
    shapes=[]
    for f in board["filled"]:
        if f["source"] not in selected:
            continue
        require(f["net"]==net and f["layer"]==layer and type(f["fill"]) is bool,"wrong poured association")
        width=number(f["width"],"stroke",False)*10
        require(width>=0 and f["paths"],"invalid filled geometry")
        poly=sh.Polygon()
        for p in f["paths"]:
            pts=path_points(p)
            bbox=board["outline"]["bbox"]
            require(all(bbox["minX"]-1<=x<=bbox["maxX"]+1 and bbox["minY"]-1<=y<=bbox["maxY"]+1 for x,y in pts),
                    "POURED coordinates outside outline bounds; verify client units")
            if f["fill"]:
                require(math.dist(pts[0],pts[-1])<.01,"unclosed filled contour")
                ring=sh.Polygon(pts[:-1])
                require(ring.is_valid and ring.area>0,"invalid contour")
                poly=poly.symmetric_difference(ring)
            else:
                require(width>0,"zero stroke")
                shapes.append(sh.LineString(pts).buffer(width/2))
        if f["fill"]:
            shapes.append(poly.buffer(width/2) if width else poly)
    return sh.union_all(shapes)


def artwork(board,net):
    require(net not in board["nonLinearNets"],"unmodeled arc/polyline")
    shapes=defaultdict(list)
    pads={}
    for layer in board["copperLayers"]:
        p=plane(board,net,layer)
        if not p.is_empty:
            shapes[layer].append(p)
    for t in board["tracks"]:
        if t["net"]==net:
            seg=sh.LineString([(t["startX"],t["startY"]),(t["endX"],t["endY"])])
            shapes[t["layer"]].append(seg.buffer(number(t["lineWidth"],"width")/2))
    for c in board["components"]:
        for pad in c["pads"]:
            if pad["net"]!=net:
                continue
            name=c["ref"]+"."+str(pad["pin"])
            require(name not in pads and not pad["hole"] and pad["layer"] in (1,2),"unsupported or duplicate pad "+name)
            kind,w,h,*extra=pad["shape"]
            require(kind=="RECT" and not any(extra) and min(w,h)>0,"only plain rectangular SMD pads supported")
            x,y=pad["x"],pad["y"]
            poly=rotate(sh.box(x-w/2,y-h/2,x+w/2,y+h/2),pad["rotation"],origin=(x,y))
            pads[name]=(pad["layer"],poly)
            shapes[pad["layer"]].append(poly)
    vias=[]
    for v in board["vias"]:
        if v["net"]!=net:
            continue
        require(v["viaType"]==0 and v["diameter"]>v["holeDiameter"]>0,"unsupported via")
        pos=sh.Point(v["x"],v["y"])
        for layer in board["copperLayers"]:
            shapes[layer].append(pos.buffer(v["diameter"]/2))
        vias.append(v)
    holes=sh.union_all([sh.Point(v["x"],v["y"]).buffer(v["holeDiameter"]/2) for v in vias])
    copper={k:sh.union_all(items).difference(holes) for k,items in shapes.items()}
    require(copper and set(copper)<=set(board["copperLayers"]),"no valid copper")
    return copper,pads,vias


def coverage(board,rules):
    require(isinstance(rules,list) and rules,"empty coverage rules")
    issues,segments=[],[]
    for rule in rules:
        fields(rule,("signal","layer","reference","plane","marginMil"))
        net,layer,ref,other=map(rule.get,("signal","layer","reference","plane"))
        ids=board["copperLayers"]
        require(abs(ids.index(layer)-ids.index(other))==1 and net!=ref and net not in board["nonLinearNets"],
                "need adjacent plane and linear signal")
        require(net in board["nets"] and board["stackupConsistent"] is True,"unknown signal")
        copper=plane(board,ref,other)
        require(not copper.is_empty,"missing actual filled reference plane")
        margin=number(rule["marginMil"],"margin",False)
        require(margin>=0,"negative margin")
        ts=[t for t in board["tracks"] if t["layer"]==layer and t["net"]==net]
        require(ts,"no matching traces")
        for t in ts:
            strip=sh.LineString([(t["startX"],t["startY"]),(t["endX"],t["endY"])]).buffer(t["lineWidth"]/2+margin)
            uncovered=strip.difference(copper)
            segments.append(dict(id=t["id"],missingAreaMil2=uncovered.area,
                                 boundsMil=None if uncovered.is_empty else uncovered.bounds))
            if not uncovered.is_empty:
                issues.append(f"{net}/{t['id']}: incomplete reference coverage")
    return {"pass":not issues,"issues":issues,"segments":segments}
