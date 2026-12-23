"""Quasi-static 2D rectangular conductor finite-volume solver. Dimensions in mil."""
import math
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve
from power import require, number, fields


def layers(board):
    stack = board["stackup"]
    scale = {"mil":1, "mm":1/.0254, "um":1/25.4}[stack["unit"].lower()]
    rows = sorted((r for r in stack["layers"] if r["kind"] in ("copper","dielectric")),
                  key=lambda r:r["zIndex"])
    require(board["stackupConsistent"] is True and board["units"]=="mil" and
            [r["layerId"] for r in rows if r["kind"]=="copper"]==board["copperLayers"], "invalid stackup")
    return [dict(r, mil=number(r["thickness"],"thickness")*scale) for r in rows]


def line_impedance(w,t,h,er,gap=None,upper=None,upper_er=None,n=14):
    # Nodal grid. Each edge sums the two half-cell dielectric conductances.
    top = t + (upper if upper else 10*h)
    left = -w/2 if gap is None else gap/2
    right = left+w
    span = right+10*max(h,upper or h)
    def grid(a,b,count):
        return np.linspace(a,b,count+1)
    def outward(a,b):
        d = min(h,w,upper or h)/n
        return a+np.geomspace(d,b-a,1+int(n*3.5))
    xs = np.unique(np.r_[grid(left,right,n),outward(right,span),
                         (-outward(right,span) if gap is None else grid(0,left,n))])
    ys = np.unique(np.r_[grid(-h,0,n),grid(0,t,max(3,n//3)),
                         grid(t,top,n) if upper else outward(t,top)])
    X,Y=np.meshgrid(xs,ys)
    # For odd excitation symmetry, x=0 is a grounded virtual wall.
    metal=(X>=left)&(X<=right)&(Y>=0)&(Y<=t)
    fixed=metal|(Y==-h)|(Y==top)|(X==xs[0])|(X==xs[-1])
    ids=np.arange(X.size).reshape(X.shape)
    a=np.r_[ids[:,:-1].ravel(),ids[:-1].ravel()]
    b=np.r_[ids[:,1:].ravel(),ids[1:].ravel()]
    dx,dy=np.diff(xs),np.diff(ys)
    free=np.flatnonzero(~fixed.ravel())
    def capacitance(vacuum):
        eps=np.where(ys[:-1]<0,er,upper_er or 1.)
        if vacuum: eps[:]=1
        def halves(x):
            return (np.r_[0.,x]+np.r_[x,0.])/2
        weights=np.r_[(halves(eps*dy)[:,None]/dx).ravel(),
                      ((eps/dy)[:,None]*halves(dx)).ravel()]
        matrix=coo_matrix((np.r_[weights,weights,-weights,-weights],
                           (np.r_[a,b,a,b],np.r_[a,b,b,a])),shape=(X.size,X.size)).tocsr()
        u=metal.ravel().astype(float)
        u[free]=spsolve(matrix[free][:,free],-(matrix@u)[free])
        return float(np.dot(weights,(u[a]-u[b])**2))*8.8541878128e-12
    c0,c=capacitance(True),capacitance(False)
    require(math.isfinite(c) and c>=c0*.999999 and c0>0,"field solution invalid")
    return (2 if gap is not None else 1)/(299792458*math.sqrt(c*c0))


def audit(board,rules):
    from shapely.geometry import LineString
    require(isinstance(rules,list) and rules,"missing field rules")
    rows=layers(board)
    issues,results=[],[]
    for spec in rules:
        fields(spec,("nets","layer","targetOhm","tolerancePct","referenceLayers"))
        names=spec["nets"]
        require(isinstance(names,list) and len(names) in (1,2) and len(set(names))==len(names),"expected one net or a pair")
        idx=next((i for i,r in enumerate(rows) if r["kind"]=="copper" and r["layerId"]==spec["layer"]),None)
        require(idx is not None,"signal layer missing")
        dirs=([1] if idx==0 else [-1] if idx==len(rows)-1 else [-1,1])
        refs,media=[],[]
        for d in dirs:
            require(0<=idx+2*d<len(rows) and rows[idx+d]["kind"]=="dielectric" and
                    rows[idx+2*d]["kind"]=="copper","expected a single dielectric between adjacent planes")
            refs.append(rows[idx+2*d]["layerId"])
            medium=rows[idx+d]
            media.append((medium["mil"],number(medium["permittivity"],"Dk")))
        require(spec["referenceLayers"]==refs,"incorrect adjacent reference layer order")
        paths=[]
        for name in names:
            ts=[r for r in board["tracks"] if r["net"]==name]
            require(ts and all(r["layer"]==spec["layer"] for r in ts) and name not in board["nonLinearNets"]
                    and not any(v["net"]==name for v in board["vias"]), "need single-layer straight traces without vias")
            paths.append(ts)
        widths={number(r["lineWidth"],"width") for ts in paths for r in ts}
        require(len(widths)==1,"nonuniform widths")
        w=widths.pop()
        gap=None
        if len(names)==2:
            require(all(len(ts)==1 for ts in paths),"pair requires two straight segments")
            lines=[LineString([(r["startX"],r["startY"]),(r["endX"],r["endY"])]) for r, in paths]
            u,v=[np.diff(np.asarray(l.coords),axis=0)[0] for l in lines]
            require(np.linalg.norm(u)>0 and (np.allclose(u,v,rtol=0,atol=.001) or
                    np.allclose(u,-v,rtol=0,atol=.001)), "pair must be parallel with equal length")
            delta=np.array(lines[1].centroid.coords[0])-np.array(lines[0].centroid.coords[0])
            require(abs(delta@u)/np.linalg.norm(u)<.001,"pair ends not aligned")
            gap=number(lines[0].distance(lines[1])-w,"pair gap")
        h,er=media[0]
        upper,ue=media[1] if len(media)==2 else (None,None)
        require(min(er,ue or er)>=1,"invalid Dk")
        values=[line_impedance(w,rows[idx]["mil"],h,er,gap,upper,ue,n) for n in (12,24)]
        change=100*abs(values[0]/values[1]-1)
        if change>2:
            values=[values[1],line_impedance(w,rows[idx]["mil"],h,er,gap,upper,ue,48)]
            change=100*abs(values[0]/values[1]-1)
        target=number(spec["targetOhm"],"target")
        limit=number(spec["tolerancePct"],"tolerance")
        require(limit<100,"invalid tolerance")
        error=100*abs(values[1]/target-1)
        if change>2 or error+change>limit: issues.append(f"{names}: impedance outside tolerance or insufficient convergence")
        results.append(dict(nets=names,estimatedOhm=values[1],meshDeltaPct=change,errorPct=error,
                            targetOhm=target,widthMil=w,gapMil=gap,referenceLayers=refs))
    return {"pass":not issues,"issues":issues,"sections":results,
            "assumption":"Ideal continuous planes, rectangular copper, no mask, no nearby conductors, quasi-TEM"}
