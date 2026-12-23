"""Multilayer sheet-resistor DC estimate, optional PNG current-density map."""
import math
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import spsolve
import shapely as sh
from copper import artwork
from field import layers
from power import require, number, fields


def solve(board,cfg,pitch,draw=False):
    rows=layers(board)
    z,t,depth={},{},0
    for row in rows:
        if row["kind"]=="copper":
            k=row["layerId"]
            z[k]=depth+row["mil"]/2
            t[k]=row["mil"]*25.4e-6
        depth+=row["mil"]
    net=cfg["net"]
    copper,pads,vias=artwork(board,net)
    require(all(t["lineWidth"]>=2*pitch for t in board["tracks"] if t["net"]==net),
            "trace narrower than two grid cells")
    source=cfg["ref"]
    loads=cfg["terminals"]
    require(source in pads and isinstance(loads,dict) and loads and source not in loads and set(loads)<=pads.keys(),
            "missing terminal pad or duplicate reference")
    rho=number(cfg.get("rhoOhmM",1.72e-8),"resistivity")
    bounds=sh.total_bounds(list(copper.values()))
    x0,y0,x1,y1=bounds
    nx,ny=math.ceil((x1-x0)/pitch),math.ceil((y1-y0)/pitch)
    require(0<nx*ny*len(copper)<=4000000,"raster too large; use a coarser pitch")
    xs=x0+(np.arange(nx)+.5)*pitch
    ys=y0+(np.arange(ny)+.5)*pitch
    grids={}
    count=0
    for k,shape in copper.items():
        mask=sh.contains_xy(shape,xs[None,:],ys[:,None])
        size=int(mask.sum())
        require(size>0,"layer lost to rasterization")
        g=np.full(mask.shape,-1,dtype=int)
        g[mask]=np.arange(size)+count
        count+=size
        grids[k]=g
    require(count<=350000,"more than 350000 copper cells; increase pitch")
    start,end,weight=[],[],[]
    def edges(a,b,w):
        valid=(a>=0)&(b>=0)
        start.append(a[valid])
        end.append(b[valid])
        weight.append(np.full(valid.sum(),w))
    for k,g in grids.items():
        edges(g[1:],g[:-1],t[k]/rho)
        edges(g[:,1:],g[:,:-1],t[k]/rho)
    via_edges=[]
    for v in vias:
        plating=number(cfg.get("platingUm"),"via plating")*1e-6
        # An equipotential barrel node per layer couples to the first ring of cells.
        radius=v["holeDiameter"]/2
        require(pitch<=min(radius,(v["diameter"]/2-radius))/1.5,"via annulus underresolved")
        ring=np.hypot(xs[None,:]-v["x"],ys[:,None]-v["y"])
        select=(ring>=radius)&(ring<=radius+pitch)
        previous=None
        for k in board["copperLayers"]:
            ids=grids[k][select]
            require((ids>=0).sum()>=4,"missing via ring")
            edges(ids,np.full_like(ids,count),2*t[k]/rho)
            if previous is not None:
                cond=math.pi*(v["holeDiameter"]*25.4e-6+plating)*plating/(rho*(z[k]-z[previous])*25.4e-6)
                via_edges.append((v["id"],previous,k,count,cond))
                edges(np.array([count-1]),np.array([count]),cond)
            previous=k
            count+=1
    a,b,w=map(np.concatenate,(start,end,weight))
    mat=coo_matrix((np.r_[w,w,-w,-w],(np.r_[a,b,a,b],np.r_[a,b,b,a])),shape=(count,count)).tocsr()
    _,group=connected_components(mat,directed=False)
    contacts={}
    for ref,(k,poly) in pads.items():
        ids=grids[k][sh.contains_xy(poly,xs[None,:],ys[:,None])]
        require(len(ids)>=4 and min(ids)>=0,"pad underresolved: "+ref)
        contacts[ref]=ids
    active=group==group[contacts[source][0]]
    require(all(active[ids].all() for ids in contacts.values()),"disconnected pads or insufficient resolution")
    currents=np.zeros(count)
    for ref,amps in loads.items():
        ids=contacts[ref]
        currents[ids]+=number(amps,"load",False)/len(ids)
    require(np.max(abs(currents))>0,"zero excitation")
    free=active.copy()
    free[contacts[source]]=False
    volts=np.zeros(count)
    volts[free]=spsolve(mat[free][:,free],currents[free])
    residual=float(np.max(np.abs((mat@volts-currents)[free])))
    require(math.isfinite(residual) and residual<1e-6*np.sum(abs(currents)),"solver residual too high")
    drop=max(abs(float(volts[contacts[r]].mean())) for r in loads)*1000
    image_layers={}
    max_density=0
    peak=None
    for k,g in grids.items():
        components=[]
        for dim in (0,1):
            u,v=(g[1:],g[:-1]) if dim==0 else (g[:,1:],g[:,:-1])
            flow=np.where((u>=0)&(v>=0),np.abs(volts[u]-volts[v])*t[k]/rho,0)
            pad=[(0,0),(0,0)]
            pad[dim]=(0,1)
            components.append(np.maximum(np.pad(flow,pad),np.pad(flow,
                                    [(1,0) if i==dim else (0,0) for i in range(2)])))
        density=np.hypot(*components)/(pitch*.0254)
        if density.max()>max_density:
            max_density=float(density.max())
            iy,ix=np.unravel_index(density.argmax(),density.shape)
            peak=dict(layer=k,xMil=float(xs[ix]),yMil=float(ys[iy]))
        if draw:
            image_layers[k]=(density,g>=0)
    result=dict(pitchMil=pitch,unknowns=int(free.sum()),isolatedCells=int((~active).sum()),dropMv=drop,
                peakLocation=peak,boundsMil=list(bounds),imageScale="sqrt(A/mm divided by peak), blue to red, Y up",
                lossW=float(np.dot(volts,currents)),residualA=residual,peakAperMm=max_density,
                barrelA=[dict(id=i,upper=u,lower=l,amps=float((volts[j-1]-volts[j])*c)) for i,u,l,j,c in via_edges])
    return result,image_layers


def audit(board,cfg,directory=None):
    fields(cfg,("net","ref","terminals","pitchMil","maxDropMv","confirmedCopper"),("rhoOhmM","platingUm"))
    require(cfg["confirmedCopper"] is True,"verify source units, refill, contacts and geometry coverage")
    step=number(cfg["pitchMil"],"pitch")
    coarse,_=solve(board,cfg,step*1.5)
    fine,images=solve(board,cfg,step,directory is not None)
    require(fine["dropMv"]>0,"invalid drop")
    delta=abs(coarse["dropMv"]/fine["dropMv"]-1)
    issues=[]
    if delta>.05: issues.append("drop changed more than 5% with refinement")
    if max(fine["dropMv"],coarse["dropMv"])>number(cfg["maxDropMv"],"drop budget"):
        issues.append("DC drop exceeds budget")
    if directory is not None:
        from PIL import Image
        for k,(values,mask) in images.items():
            f=np.sqrt(values/max(fine["peakAperMm"],1e-30))
            rgb=np.stack([255*f,200*(1-abs(2*f-1)),255*(1-f)],axis=2)
            rgb[~mask]=[242,244,247]
            with (directory/f"layer-{k}.png").open("xb") as stream:
                Image.fromarray(rgb[::-1].astype("uint8")).save(stream,format="PNG")
    return {"pass":not issues,"issues":issues,"coarse":coarse,"fine":fine,"deltaPct":100*delta,
            "net":cfg["net"],"ref":cfg["ref"],"terminals":cfg["terminals"],"budgetMv":cfg["maxDropMv"]}
