// lceda-pro invoke --code-file (async function body). See references/schematic.md.
const a = __CLI__.args || {};
const assert = (ok, message) => { if (!ok) throw new Error(message); };
const str = v => typeof v === 'string' && v.trim().length > 0;
const obj = v => v && typeof v === 'object' && !Array.isArray(v);
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
function result(r, operation) {
  assert(r?.ok === true, operation + ' failed: ' + JSON.stringify(r?.error || r));
  return r.value;
}
function requireWrite() {
  assert(a.write === true, 'Mutation requires write:true');
}
async function activate(id) {
  const e = eda.dmt_EditorControl;
  const t = await e.openDocument(id);
  assert(t && await e.waitForDocumentReady(t, 25000) && await e.activateDocument(t),
    'Document unavailable: ' + id);
  const active = a.action === 'sync' ? await eda.dmt_Pcb.getCurrentPcbInfo() :
    await eda.dmt_Schematic.getCurrentSchematicPageInfo();
  assert(active?.uuid === id, 'Active document mismatch');
}
async function consistent() {
  const r = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs: 20000});
  assert(r?.ok, 'Schematic not consistent: ' + JSON.stringify(r));
}
if (a.action === 'geometry') {
  assert(str(a.symbolUuid) && str(a.libraryUuid), 'Need symbolUuid and its libraryUuid');
  const g = await eda.lib_Symbol.getGeometry(a.symbolUuid, a.libraryUuid, a.subPartName);
  assert(g, 'Symbol geometry unavailable');
  return g;
}
if (a.action === 'search' || a.action === 'libraries') {
  const lib = eda.lib_LibrariesList;
  for (let i = 0; i < 8 && await lib.getLibrariesReadyState() !== 'ready'; i++) await delay(300);
  const system = await lib.getSystemLibraryUuid();
  const listTeams = !(a.library === 'system' && a.action === 'search');
  let teams = listTeams ? await lib.getAllLibrariesList() : [];
  // System-library readiness can precede the cloud library index.
  for (let i = 0; listTeams && !teams.length && i < 5; i++) {
    await delay(700);
    teams = await lib.getAllLibrariesList();
  }
  if (a.action === 'libraries') return {system, libraries:teams.map(({uuid, name}) => ({uuid, name})),
    warning:teams.length ? undefined : 'No team libraries visible in this session. Check login and library context.'};
  assert(str(a.library) && str(a.keyword), 'Need exact library name or UUID or system, and keyword');
  const matched = teams.filter(lib => a.library === lib.uuid || a.library === lib.name);
  const direct = !matched.length && /^[a-f0-9]{32}$/i.test(a.library) && a.library !== system;
  const libraryUuid = a.library === 'system' || a.library === system ? system :
    matched.length === 1 ? matched[0].uuid : direct ? a.library : null;
  assert(str(libraryUuid), 'Library unavailable or ambiguous. Run libraries and verify mode/permissions.');
  const key = a.keyword.trim(), exact = /^C\d+$/i.test(key), limit = a.limit ?? 10, page = a.page ?? 1;
  assert(Number.isInteger(limit) && limit >= 1 && limit <= 100 && Number.isInteger(page) && page >= 1,
    'Expected limit 1..100 and positive page');
  const candidates = exact
    ? await eda.lib_Device.searchByProperties({supplierId:key.toUpperCase()}, libraryUuid, undefined, undefined, limit, page)
    : await eda.lib_Device.search(key, libraryUuid, undefined, undefined, limit, page);
  assert(Array.isArray(candidates), 'Invalid library response');
  const devices = candidates.map(d => ({
    name:d.name, uuid:d.uuid, libraryUuid:d.libraryUuid || (direct ? undefined : libraryUuid),
    symbol:d.symbol && {...d.symbol, libraryUuid:d.symbol.libraryUuid || d.libraryUuid || libraryUuid},
    footprint:d.footprint && {...d.footprint, libraryUuid:d.footprint.libraryUuid || d.libraryUuid || libraryUuid},
    description:d.description,
    supplierPart:d.otherProperty?.['Supplier Part'] || d.supplierId,
    manufacturerPart:d.otherProperty?.['Manufacturer Part']
  })).filter(d => d.libraryUuid === libraryUuid &&
    (!exact || String(d.supplierPart).toUpperCase() === key.toUpperCase()));
  return {libraryUuid, devices, exact, rejected:candidates.length - devices.length};
}
assert(['draw', 'read', 'sync', 'assembly'].includes(a.action), 'Unknown schematic action');
if (a.action !== 'read') requireWrite();
assert(await eda.dmt_Project.waitForReady(undefined, 25000), 'Project tree unavailable');
if (a.action === 'sync') {
  assert(str(a.pcbId) && Array.isArray(a.expectRefs) && a.expectRefs.length && a.expectRefs.every(str),
    'Specify pcbId and expected designators in expectRefs');
  const pcb = await eda.dmt_Pcb.getPcbInfo(a.pcbId);
  assert(pcb?.uuid === a.pcbId, 'Target PCB missing');
  if (a.schematicId !== undefined) {
    assert(str(a.schematicId), 'Invalid schematicId');
    const sch = await eda.dmt_Schematic.getSchematicInfo(a.schematicId);
    assert(sch?.uuid === a.schematicId && sch.parentProjectUuid === pcb.parentProjectUuid,
      'Schematic outside target project');
  } else assert(str(pcb.parentBoardName), 'Detached PCB requires schematicId');
  await activate(a.pcbId);
  assert(await eda.pcb_Document.importChanges(a.schematicId, true), 'Import failed. Inspect before retrying.');
  let refs, nets, missing;
  for (let i = 0; i < 10; i++) {
    if (i) await delay(350);
    refs = (await eda.pcb_PrimitiveComponent.getAll()).map(p => p.getState_Designator());
    const nl = JSON.parse(await eda.pcb_Net.getNetlist());
    const entries = Object.values(nl?.components || {});
    nets = entries.map(c => ({ref:c.props?.Designator,
      pins:Object.entries(c.pinInfoMap || {}).map(([id,p]) => ({id,net:p.net}))}));
    missing = a.expectRefs.filter(ref => !refs.includes(ref) || !nets.some(c => c.ref === ref));
    if (!missing.length) break;
  }
  assert(!missing.length, 'Import unverified for ' + missing.join(', ') + '. Read back before retrying.');
  assert(await eda.pcb_Document.save(), 'Could not save PCB');
  return {pcbId:a.pcbId, refs, nets, saved:true, independentReadRequired:true};
}
assert(str(a.pageId), 'Need pageId');
const page = await eda.dmt_Schematic.getSchematicPageInfo(a.pageId);
assert(page?.uuid === a.pageId, 'Page missing');
const sch = await eda.dmt_Schematic.getSchematicInfo(page.parentSchematicUuid);
const target = {projectId:sch?.parentProjectUuid, schematicName:sch?.name, pageName:page.name};
assert(Object.values(target).every(str) && sch.page.some(p => p.uuid === a.pageId), 'Invalid page identity');
await activate(a.pageId);
await consistent();
const listParts = async () => (await eda.sch_PrimitiveComponent.getAll('part', false)).map(c => ({
  designator:c.getState_Designator(), primitiveId:c.getState_PrimitiveId(),
  addIntoBom:c.getState_AddIntoBom(), addIntoPcb:c.getState_AddIntoPcb()
}));
const listWires = async () => (await eda.sch_PrimitiveWire.getAll()).map(w => ({
  primitiveId:w.getState_PrimitiveId(), line:w.getState_Line(), net:w.getState_Net()
}));
const parts = await listParts();
const byRef = ref => {
  const matches = parts.filter(p => p.designator === ref);
  assert(matches.length === 1, 'Expected one component for ' + ref);
  return matches[0];
};
const geometry = async primitiveId => result(
  await eda.sch_SourcePin.getGeometry({...target, primitiveId}), 'Pin geometry ' + primitiveId);
async function details(p) {
  const source = result(await eda.sch_SourcePrimitiveComponent.get({...target, primitiveId:p.primitiveId}),
    'Component ' + p.designator);
  return {...p, source, pins:await geometry(p.primitiveId)};
}
if (a.action === 'read') {
  assert(a.refs === undefined || (Array.isArray(a.refs) && a.refs.every(str)), 'Invalid refs');
  const components = [];
  for (const p of a.refs ? a.refs.map(byRef) : parts) components.push(await details(p));
  return {target, pageId:a.pageId, components, wires:await listWires()};
}
if (a.action === 'assembly') {
  assert(Array.isArray(a.items) && a.items.length, 'Need assembly items');
  const changes = a.items.map(i => {
    assert(obj(i) && str(i.designator) &&
      Object.keys(i).every(k => ['designator','addIntoBom','addIntoPcb'].includes(k)), 'Invalid assembly item');
    const p = byRef(i.designator), change = {};
    for (const k of ['addIntoBom','addIntoPcb']) if (k in i) {
      assert(typeof i[k] === 'boolean', 'Invalid ' + k);
      change[k] = i[k];
    }
    assert(Object.keys(change).length, 'Specify addIntoBom or addIntoPcb');
    return {p, change};
  });
  assert(new Set(changes.map(i => i.p.primitiveId)).size === changes.length, 'Duplicate assembly item');
  for (const {p, change} of changes) assert(await eda.sch_PrimitiveComponent.modify(p.primitiveId, change),
    'Could not update ' + p.designator);
  await consistent();
  const reread = await listParts();
  for (const {p, change} of changes) {
    const now = reread.find(c => c.primitiveId === p.primitiveId);
    assert(Object.keys(change).every(k => now?.[k] === change[k]), 'Assembly mismatch: ' + p.designator);
  }
  assert(await eda.sch_Document.save(), 'Could not save assembly attributes');
  return {target, components:reread, independentReadRequired:true};
}
const components = a.components ?? [], wires = a.wires ?? [], nc = a.noConnect ?? [];
assert([components, wires, nc].every(Array.isArray) && components.length + wires.length + nc.length,
  'Need components, wires or noConnect');
const step = a.gridStep;
if (step !== undefined) {
  assert(Number.isFinite(step) && step>0, 'Invalid gridStep');
  const off = x => Math.abs(x - Math.round(x/step)*step)>1e-6;
  const failures = [];
  for (const w of wires) {
    assert(Array.isArray(w.line), 'Missing wire path');
    for (const path of Array.isArray(w.line[0]) ? w.line : [w.line])
      if(path.some(off)) failures.push({net:w.net,line:path});
  }
  if(wires.length) for(const part of parts) {
    for(const p of await geometry(part.primitiveId))
      if(off(p.x)||off(p.y)) failures.push({ref:part.designator,pin:p.pinNumber,x:p.x,y:p.y,
        shiftX:Math.round(p.x/step)*step-p.x,shiftY:Math.round(p.y/step)*step-p.y});
  }
  assert(!failures.length,'Off-grid before write '+failures.length+' '+JSON.stringify(failures.slice(-10)));
}
const refs = new Set(parts.map(p => p.designator));
const reserved = new Set(['Symbol','SymbolName','Device','DeviceName','Devices','Footprint','FootprintName','Footprints','Unique ID']);
for (const c of components) {
  assert(obj(c) && str(c.name) && str(c.libraryUuid) && str(c.designator) &&
    Number.isFinite(c.x) && Number.isFinite(c.y), 'Invalid component');
  assert(!refs.has(c.designator), 'Duplicate designator: ' + c.designator);
  refs.add(c.designator);
  assert(c.rotation === undefined || Number.isFinite(c.rotation), 'Invalid rotation');
  assert(c.mirror === undefined || typeof c.mirror === 'boolean', 'Invalid mirror');
  assert(c.subPartName === undefined || str(c.subPartName), 'Invalid subPartName');
  if ('properties' in c) assert(obj(c.properties) &&
    Object.entries(c.properties).every(([k,v]) => !reserved.has(k) && typeof v === 'string'), 'Invalid properties');
  assert(Object.keys(c).every(k => ['name','libraryUuid','designator','x','y','rotation','mirror','subPartName','properties'].includes(k)),
    'Unknown component option for ' + c.designator);
}
// Canonicalize reversed endpoints as well. Existing EDA wire groups may contain multiple polylines.
const seen = new Set();
function segments(line, check) {
  assert(Array.isArray(line) && line.length >= 4 && line.length % 2 === 0 && line.every(Number.isFinite),
    'Expected a flat wire coordinate list');
  // Canvas returns packed [x1,y1,x2,y2, ...] segments in arbitrary order.
  // New Source paths are polylines, so successive segments share one endpoint.
  const stride = !check && line.length % 4 === 0 ? 4 : 2;
  for (let j = 2; j < line.length; j += stride) {
    const [x,y,u,v] = line.slice(j-2, j+2);
    const key = [[x,y].join(','),[u,v].join(',')].sort().join('|');
    if (check) {
      assert((x === u) !== (y === v), 'Zero or diagonal segment: ' + key);
      assert(!seen.has(key), 'Duplicate segment: ' + key);
    }
    seen.add(key);
  }
}
if (wires.length) for (const {line} of await listWires()) {
  for (const path of Array.isArray(line[0]) ? line : [line]) segments(path, false);
}
for (const w of wires) {
  assert(obj(w) && Object.keys(w).every(k => ['line','net'].includes(k)) &&
    (w.net === undefined || str(w.net)), 'Invalid wire');
  segments(w.line, true);
}
const ncOps = [];
for (const item of nc) {
  assert(str(item.designator) && str(item.pin) && typeof item.noConnect === 'boolean', 'Invalid noConnect item');
  const {primitiveId} = byRef(item.designator);
  const pins = (await geometry(primitiveId)).filter(p => p.pinNumber === item.pin);
  assert(pins.length === 1 && str(pins[0].pinId), 'Missing or ambiguous pin ' + item.pin);
  ncOps.push({primitiveId, pinId:pins[0].pinId, noConnect:item.noConnect});
}
assert(new Set(ncOps.map(p => p.pinId)).size === ncOps.length, 'Duplicate noConnect item');
const created = [], addedWires = [], pinChanges = [];
let persist;
try {
  for (const c of components) {
    const actual = result(await eda.sch_SourcePrimitiveComponent.add({...c,...target}), 'Add ' + c.designator);
    assert(actual.designator === c.designator && str(actual.primitiveId), 'Unexpected component identity');
    created.push(actual);
  }
  for (const w of wires) addedWires.push(result(await eda.sch_SourcePrimitiveWire.add({...w,...target}), 'Add wire'));
  for (const pin of ncOps) pinChanges.push(result(await eda.sch_SourcePin.setNoConnect({...pin,...target}), 'NC'));
} finally {
  persist = result(await eda.sch_SourceDocument.waitForPersistReady({projectId:target.projectId,timeoutMs:25000}), 'Persist');
}
await consistent();
const reloaded = [];
for (const p of created) reloaded.push(await details(p));
return {target, components:reloaded, wires:addedWires, pinChanges, persist, independentReadRequired:true};
