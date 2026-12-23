// lceda-pro invoke --code-file, async body. All coordinates and lengths are native PCB mil.
const a = __CLI__.args || {};
const check = (ok, msg) => { if (!ok) throw new Error(msg); };
const number = Number.isFinite;
const positive = n => number(n) && n > 0;
const string = s => typeof s === 'string' && s.trim().length > 0;
const list = xs => Array.isArray(xs) && xs.length > 0;
const id = o => o?.getState_PrimitiveId();
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const doc = eda.pcb_Document, parts = eda.pcb_PrimitiveComponent;
const lines = eda.pcb_PrimitiveLine, vias = eda.pcb_PrimitiveVia, pours = eda.pcb_PrimitivePour;
const poly = eda.pcb_PrimitivePolyline;
const { pcbId, action = 'inspect' } = a;
check(string(pcbId), 'pcbId is required');
check(a.units === undefined || a.units === 'mil', 'Expected native PCB coordinates in mil');
check(['inspect','layers','constraints','outline','place','route','pour','refill','autoroute'].includes(action), 'Unknown PCB action');
check(action === 'inspect' || a.write === true, 'Mutation requires write:true');
const tab = await eda.dmt_EditorControl.openDocument(pcbId);
check(tab && await eda.dmt_EditorControl.waitForDocumentReady(tab, 30000), 'PCB did not become ready');
async function current() {
  const info = await eda.dmt_Pcb.getCurrentPcbInfo();
  check(info?.uuid === pcbId && info.itemType === 'PCB', 'Target PCB is not active');
}
await current();
const result = { pcbId, action, units:'mil' };
const state = (o, ...keys) => Object.fromEntries(keys.map(k => [k[0].toLowerCase()+k.slice(1), o['getState_'+k]()]));
const names = await eda.pcb_Net.getAllNetsName();
const net = n => check(string(n) && names.includes(n), 'Unknown PCB net: ' + n);
const copper = async () => (await eda.pcb_Layer.getAllLayers())
  .filter(x=>x.type==='SIGNAL' && x.layerStatus===1).map(x=>x.id);
const active=await copper();
check(active.includes(1) && active.includes(2), 'Copper layers unavailable');
const drc=eda.pcb_Drc;
const layer = n => check(active.includes(n), 'Inactive copper layer: '+n);
const component = o => ({
  id:id(o), ref:o.getState_Designator(), locked:o.getState_PrimitiveLock(),
  x:o.getState_X(), y:o.getState_Y(), ...state(o,'Layer','Rotation')
});
async function outlineIds() {
  const edges = [];
  for (const api of [poly, lines, eda.pcb_PrimitiveArc])
    edges.push(...(await api.getAll(undefined,11)).map(id));
  return edges;
}
function rectangle(r) {
  check(Array.isArray(r) && r.length === 4 && r.every(number) && positive(r[2]) && positive(r[3]),
    'Expected rect:[left,top,width,height] in mil');
  const polygon = eda.pcb_MathPolygon.createPolygon(['R',...r,0,0]);
  check(polygon, 'Invalid rectangle');
  return polygon;
}
async function grouped(task) {
  await current();
  const {groupId} = await doc.beginCommandGroup('jlceda-pcb-workflow ' + action);
  check(groupId, 'No command group returned');
  try {
    await task();
    await current();
    check(await doc.commitCommandGroup(groupId), 'Command group commit failed');
  } catch (e) {
    let undone = false;
    try { undone = await doc.rollbackCommandGroup(groupId); } catch (_) {}
    throw new Error(String(e) + '; rollback=' + undone + '. Reopen and inspect before retrying.');
  }
}
if (action === 'inspect') {
  result.stackup=await eda.pcb_Layer.getStackup();
  const stack=result.stackup.layers.filter(x=>x.kind==='copper').sort((x,y)=>x.zIndex-y.zIndex).map(x=>x.layerId);
  result.stackupConsistent=stack.length===active.length && new Set(stack).size===active.length && active.every(x=>stack.includes(x));
  result.copperLayers=result.stackupConsistent ? stack : active;
  result.diffPairs=await drc.getAllDifferentialPairs();
  result.equalGroups=await drc.getAllEqualLengthNetGroups();
  result.netClasses=await drc.getAllNetClasses();
  const edges = await outlineIds();
  result.outline = {ids:edges, bbox:edges.length ? await eda.pcb_Primitive.getPrimitivesBBox(edges) : null};
  result.nets = names;
  result.components = [];
  for (const obj of await parts.getAll()) {
    const c = component(obj);
    if (a.bbox !== false) c.bbox = await eda.pcb_Primitive.getPrimitivesBBox([c.id]);
    if (a.pads === true) c.pads = (await parts.getAllPinsByPrimitiveId(c.id)).map(p =>
      ({id:id(p),pin:p.getState_PadNumber(),x:p.getState_X(),y:p.getState_Y(),...state(p,'Layer','Net'),
        ...(a.geometry===true?{shape:p.getState_Pad(),rotation:p.getState_Rotation(),hole:p.getState_Hole()}: {})}));
    result.components.push(c);
  }
  result.pours = (await pours.getAll()).map(p => ({id:id(p), ...state(p,'Net','Layer','PourName','PourPriority')}));
  if (a.geometry===true) {
    check(a.pads===true && a.copper===true,'Geometry needs pads and copper');
    result.filled=[];
    for (const region of await eda.pcb_PrimitivePoured.getAll()) {
      const source=region.getState_PourPrimitiveId();
      const pour=result.pours.find(p=>p.id===source);
      check(pour && pour.layer===region.getState_Layer(),'Unknown copper source '+source);
      for(const f of region.getState_PourFills()){
        const raw=f.path.getSource();
        // 4.1.128 exposes raw POURED paths in 10 mil units, unlike tracks.
        const paths=Array.isArray(raw[0])?raw:[raw];
        result.filled.push({source,net:pour.net,layer:pour.layer,fill:f.fill,width:f.lineWidth,paths});
      }
    }
  }
  if (a.copper === true) {
    result.nonLinearNets=[...new Set((await eda.pcb_PrimitiveArc.getAll()).concat(await poly.getAll())
      .filter(t=>active.includes(t.getState_Layer())).map(t=>t.getState_Net()).filter(Boolean))];
    result.netLengths=Object.create(null);
    for (const n of names) if(n) result.netLengths[n]=(await eda.pcb_Net.getNetLength(n)) ?? null;
    result.tracks = (await lines.getAll()).filter(t => active.includes(t.getState_Layer()))
      .map(t => ({id:id(t), ...state(t,'Net','Layer','StartX','StartY','EndX','EndY','LineWidth','PrimitiveLock')}));
    result.vias = (await vias.getAll()).map(v =>
      ({id:id(v),x:v.getState_X(),y:v.getState_Y(),...state(v,'Net','HoleDiameter','Diameter','ViaType','PrimitiveLock')}));
    const summary = Object.create(null);
    const metrics = n => summary[n] ??= {straightMil:0, segments:0, vias:0, minWidthMil:null};
    for (const t of result.tracks) if (t.net) {
      const m=metrics(t.net);
      m.straightMil += Math.hypot(t.endX-t.startX,t.endY-t.startY);
      m.segments++;
      m.minWidthMil = Math.min(m.minWidthMil ?? Infinity, t.lineWidth);
    }
    for (const v of result.vias) if (v.net) metrics(v.net).vias++;
    result.routingSummary = summary;
  }
  return result;
}
if (action === 'layers') {
  check(a.from===active.length && Number.isInteger(a.to) && a.to>active.length &&
        a.to<=32 && a.to%2===0, 'Only increase the confirmed copper layer count to an even number <=32');
  check(await eda.pcb_Layer.setTheNumberOfCopperLayers(a.to), 'Layer change failed');
  result.activeAfter=await copper();
  check(result.activeAfter.length===a.to, 'Layer count mismatch. Reopen before retrying');
}
if (action === 'constraints') {
  const pairs=a.diffPairs??[], groups=a.equalGroups??[], classes=a.netClasses??[];
  check([pairs,groups,classes].every(Array.isArray) && pairs.length+groups.length+classes.length,'Missing groups');
  const existing=await drc.getAllDifferentialPairs();
  check(Array.isArray(existing),'Unrecognized pair format');
  const used=new Set(existing.flatMap(x=>[x.positiveNet,x.negativeNet]));
  const jobs=[];
  for(const [requests, prior, kind] of [[pairs,existing,'pair'],[groups,await drc.getAllEqualLengthNetGroups(),'group'],[classes,await drc.getAllNetClasses(),'class']]){
    const taken=new Set(prior.map(x=>x.name.toUpperCase()));
    for(const x of requests){
      check(string(x.name)&&!taken.has(x.name.toUpperCase()),'Name missing or already present: '+x.name);
      taken.add(x.name.toUpperCase());
      const ns=kind==='pair'?[x.positiveNet,x.negativeNet]:x.nets;
      check(list(ns)&&ns.length>=(kind==='class'?1:2)&&new Set(ns).size===ns.length,'Invalid nets');
      ns.forEach(net);
      if(kind==='pair') for(const n of ns){check(!used.has(n),'Already paired: '+n);used.add(n)}
      jobs.push({kind,name:x.name,ns});
    }
  }
  for(const {kind,name,ns} of jobs){
    await current();
    const ok=kind==='pair'?await drc.createDifferentialPair(name,...ns):
      kind==='group'?await drc.createEqualLengthNetGroup(name,ns,null):await drc.createNetClass(name,ns,null);
    check(ok===true,'Partial operation possible. Inspect before retrying: '+name);
  }
  result.created=jobs;
}
if (action === 'outline') {
  check(!(await outlineIds()).length, 'Outline geometry already exists. Inspect it before editing.');
  const shape = rectangle(a.rect);
  const width = a.width ?? 4;
  check(positive(width), 'Invalid outline stroke width');
  await grouped(async () => {
    result.id = id(await poly.create('',11,shape,width,false));
    check(result.id && (await outlineIds()).includes(result.id), 'Board outline readback failed');
  });
}
if (action === 'place') {
  check(list(a.placements), 'Expected placements');
  const all = (await parts.getAll()).map(component), used = new Set();
  if (a.baseline!==undefined) {
    check(list(a.baseline) && a.baseline.length===all.length &&
      new Set(a.baseline.map(x=>x.ref)).size===all.length &&
      a.baseline.every(x=>all.some(c=>['ref','x','y','rotation','layer','locked'].every(k=>c[k]===x[k]))),
      'Placement baseline changed. Inspect and replan.');
  }
  const moves = a.placements.map(p => {
    const matches = all.filter(c => c.ref === p.ref);
    check(string(p.ref) && matches.length === 1 && !used.has(p.ref), 'Missing or ambiguous ref: '+p.ref);
    used.add(p.ref);
    const c = matches[0];
    check(!c.locked, 'Locked component: '+p.ref);
    check(number(p.x) && number(p.y) && (p.rotation === undefined || number(p.rotation)), 'Invalid placement: '+p.ref);
    check(p.layer === undefined || p.layer === c.layer, 'Side changes are not supported');
    return {before:c, change:{x:p.x,y:p.y,rotation:p.rotation ?? c.rotation}};
  });
  result.moved = [];
  await grouped(async () => {
    for (const {before,change} of moves) {
      await parts.modify(before.id, change);
      const after = component(await parts.get(before.id));
      const delta = (after.rotation-change.rotation) % 360;
      check(after.ref === before.ref && Math.abs(after.x-change.x)<0.001 && Math.abs(after.y-change.y)<0.001 &&
        Math.min(Math.abs(delta),360-Math.abs(delta))<0.001, 'Placement mismatch: '+before.ref);
      result.moved.push({before,after});
    }
  });
}
if (action === 'route') {
  const tracks = a.tracks ?? [], holes = a.vias ?? [];
  check(Array.isArray(tracks) && Array.isArray(holes) && tracks.length + holes.length > 0, 'Expected tracks or vias');
  const key = (l,p,q) => JSON.stringify([l,...[p,q].sort()]);
  const segs = new Set((await lines.getAll()).map(t => key(t.getState_Layer(),
    [t.getState_StartX(),t.getState_StartY()],[t.getState_EndX(),t.getState_EndY()])));
  const coords = new Set((await vias.getAll()).map(v => [v.getState_X(), v.getState_Y()].join(',')));
  const todo = [];
  for (const t of tracks) {
    net(t.net); layer(t.layer);
    check(positive(t.width) && list(t.points) && t.points.length >= 2 &&
      t.points.every(p => Array.isArray(p) && p.length === 2 && p.every(number)), 'Invalid track');
    for (let i=1; i<t.points.length; i++) {
      const p=t.points[i-1], q=t.points[i], k=key(t.layer,p,q);
      check((p[0]!==q[0] || p[1]!==q[1]) && !segs.has(k), 'Zero-length or duplicate segment '+k);
      segs.add(k);
      todo.push([lines,t.net,[t.net,t.layer,...p,...q,t.width,t.locked===true]]);
    }
  }
  for (const v of holes) {
    net(v.net);
    const k = [v.x,v.y].join(',');
    check(number(v.x) && number(v.y) && positive(v.hole) && positive(v.diameter) &&
      v.diameter > v.hole && !coords.has(k), 'Invalid or duplicate via '+k);
    coords.add(k);
    todo.push([vias,v.net,[v.net,v.x,v.y,v.hole,v.diameter,0,null,null,v.locked===true]]);
  }
  result.created = [];
  await grouped(async () => {
    for (const [api,n,args] of todo) {
      const uid = id(await api.create(...args));
      check(uid, 'No route ID for '+n);
      if ((await api.get(uid))?.getState_Net() !== n) {
        check(api===lines,'Via readback failed on '+n);
        const [,l,x,y,u,v,w]=args, dx=u-x,dy=v-y,len=Math.hypot(dx,dy);
        const spans=[];
        for(const t of await lines.getAll()){
          if(t.getState_Net()!==n||t.getState_Layer()!==l||Math.abs(t.getState_LineWidth()-w)>.001)continue;
          const ax=t.getState_StartX()-x,ay=t.getState_StartY()-y;
          const bx=t.getState_EndX()-x,by=t.getState_EndY()-y;
          if(Math.max(Math.abs(ax*dy-ay*dx),Math.abs(bx*dy-by*dx))>.02*len)continue;
          spans.push([(ax*dx+ay*dy)/len,(bx*dx+by*dy)/len].sort((a,b)=>a-b));
        }
        let end=0;
        for(const [lo,hi] of spans.sort((a,b)=>a[0]-b[0]))if(lo<=end+.02)end=Math.max(end,hi);
        check(end>=len-.02 && end>0,'Missing route '+JSON.stringify(args));
        (result.normalized??=[]).push(args);
      }
      result.created.push(uid);
    }
  });
}
if (action === 'pour' || action === 'refill') {
  if (action === 'pour') {
    check(list(a.pours), 'Expected pours');
    const used = new Set((await pours.getAll()).map(p => (p.getState_PourName() ?? '').trim().toUpperCase()));
    const plans = a.pours.map(p => {
      net(p.net); layer(p.layer);
      check(string(p.name) && !used.has(p.name.trim().toUpperCase()), 'Missing or duplicate pour name');
      check(Number.isInteger(p.priority) && p.priority >= 0 && positive(p.width ?? 10), 'Invalid pour priority or width');
      used.add(p.name.trim().toUpperCase());
      return [p,rectangle(p.rect)];
    });
    result.created = [];
    await grouped(async () => {
      for (const [p,shape] of plans) {
        const uid = id(await pours.create(p.net,p.layer,shape,'solid',false,p.name,p.priority,p.width ?? 10,false));
        const found = uid && await pours.get(uid);
        check(found && found.getState_Net() === p.net && found.getState_Layer() === p.layer, 'Pour readback failed');
        result.created.push({id:uid,...state(found,'Net','Layer','PourName','PourPriority')});
      }
    });
  }
  await current();
  result.refilledGroups = (await pours.rebuildAllCopperRegions()).length;
  check(result.refilledGroups > 0, 'No copper regions rebuilt. Inspect existing boundaries before retrying.');
}
if (action === 'autoroute') {
  check(list(a.nets) && new Set(a.nets).size === a.nets.length, 'Specify distinct nets');
  a.nets.forEach(net);
  const pairs=await drc.getAllDifferentialPairs();
  check(Array.isArray(pairs) && !pairs.some(x=>a.nets.includes(x.positiveNet)||a.nets.includes(x.negativeNet)),
    'Differential networks require a dedicated routing plan');
  const budget = a.timeoutMs ?? 120000;
  check(Number.isInteger(budget) && budget >= 1000 && budget <= 3600000, 'Invalid routing budget');
  check((await outlineIds()).length, 'Missing board outline');
  await current();
  // Ultra-fast mode ignores RoutingNets. Keep the explicitly scoped standard engine.
  const job = await doc.startAutoRouting({RoutingNets:a.nets,existingPrimitiveMode:'keep',optimization:1,cornerStyle:0});
  check(job?.jobId, 'Auto-router returned no job ID');
  const end = Date.now()+budget;
  try {
    while (true) {
      const status = await doc.getAutoJobStatus(job.jobId);
      check(status && ['queued','running','completed','canceled','failed'].includes(status.state), 'Missing job status');
      if (!['queued','running'].includes(status.state)) { result.job=status; break; }
      check(Date.now()<end, 'Routing budget exhausted');
      await sleep(500);
    }
  } catch (e) {
    let sent=false;
    try { sent=await doc.cancelAutoJob(job.jobId); } catch (_) {}
    throw new Error(String(e)+' jobId='+job.jobId+' cancellationRequested='+sent+'. Check board before retry.');
  }
  check(result.job.state==='completed' && !result.job.partial && !result.job.error, JSON.stringify(result.job));
}
await current();
check(await doc.save(), 'PCB save failed. Inspect in a fresh session before retry.');
return {...result,saved:true,needsIndependentCheck:true};
