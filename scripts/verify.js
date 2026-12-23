// Async CLI body. Keep both checks and export in one session, on the same board.
const a=__CLI__.args, editor=eda.dmt_EditorControl;
const must=(x,msg)=>{if(!x) throw Error(msg)};
const out={pageId:a.pageId,pcbId:a.pcbId,issues:[],files:[]};
const fail=msg=>out.issues.push(msg);
async function open(id,sch) {
  const tab=await editor.openDocument(id);
  must(tab && await editor.waitForDocumentReady(tab,45000) && await editor.activateDocument(tab),"Document not ready: "+id);
  const info=sch?await eda.dmt_Schematic.getCurrentSchematicPageInfo():await eda.dmt_Pcb.getCurrentPcbInfo();
  must(info?.uuid===id,"Wrong active document");
  if(sch) must((await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000}))?.ok,"Schematic not consistent");
  return info;
}
async function save(file,name){
  must(file?.size>0 && await eda.sys_FileSystem.saveFileToFileSystem(a.output+"/"+name,file),"Empty or failed export: "+name);
  out.files.push({name,bytes:file.size});
}
const fab=eda.pcb_ManufactureData;
if(a.action==="dsn"||a.action==="ses"){
  await open(a.pcbId,false);
  if(a.action==="dsn") await save(await fab.getDsnFile("board"),"board.dsn");
  else {
    must(a.write===true && a.file,"SES import requires write:true and session file");
    const f=await eda.sys_FileSystem.readFileFromFileSystem(a.file);
    must(f?.size>0 && await eda.pcb_Document.importAutoRouteSesFile(f),"SES import failed");
    must(await eda.pcb_Document.save(),"Could not save SES changes");
    out.needsIndependentCheck=true;
  }
  return out;
}
must(["check","export"].includes(a.action) && (a.pageId||a.pcbId),"Select a page and/or PCB");
async function audit(sch){
  const api=sch?eda.sch_ManufactureData:fab;
  const drc=sch?eda.sch_Drc:eda.pcb_Drc;
  const side=sch?"schematic":"pcb";
  const pass=await drc.check(true,false,false);
  must(typeof pass==="boolean","Invalid DRC response");
  const details=pass?[]:await drc.check(true,false,true);
  if(!pass) fail(side+" strict DRC failed");
  const file=await api.getNetlistFile("netlist","JLCEDA");
  must(file?.size,"Missing "+side+" netlist");
  const raw=JSON.parse(await file.text());
  must(raw.components && typeof raw.components==="object","Unknown netlist schema");
  const parts=Object.create(null), pins=Object.create(null), omitted=[];
  for(const c of Object.values(raw.components)){
    const ref=c.props?.Designator;
    if(sch && c.props?.["Convert to PCB"]==="no"){omitted.push(ref);continue}
    must(typeof ref==="string" && ref.trim() && !ref.includes("?"),"Unannotated component");
    must(!Object.hasOwn(parts,ref),"Duplicate designator "+ref);
    parts[ref]={footprint:c.props.Footprint,mpn:c.props["Manufacturer Part"],bom:c.props["Add into BOM"],
      value:c.props.Value,manufacturer:c.props.Manufacturer,supplierPart:c.props["Supplier Part"]};
    const map=c.pinInfoMap??c.pins;
    must(map && typeof map==="object","Missing pin data for "+ref);
    for(const [k,p] of Object.entries(map)){
      const key=ref+"."+(p.number??k);
      must(typeof p.net==="string","Invalid pin net for "+key);
      must(!Object.hasOwn(pins,key)||pins[key]===p.net,"Conflicting pin "+key);
      pins[key]=p.net;
    }
  }
  if(!Object.keys(parts).length || !Object.keys(pins).length) fail(side+" contains no verifiable parts or pins");
  function count(xs){return xs.reduce((n,x)=>n+(Array.isArray(x.list)?count(x.list):1),0)}
  must(Array.isArray(details),"Missing DRC details");
  return {pass,count:count(details),details,parts,pins,omitted};
}
function compare(label,want,got){
  for(const key of new Set([...Object.keys(want),...Object.keys(got)])){
    if(want[key]!==got[key])fail(label+" "+key+": expected "+JSON.stringify(want[key])+", got "+JSON.stringify(got[key]));
  }
}
let page;
if(a.pageId){
  page=await open(a.pageId,true);
  out.schematic=await audit(true);
}
if(a.pcbId){
  const pcb=await open(a.pcbId,false);
  if(page){
    const boards=await eda.dmt_Board.getAllBoardsInfo();
    must(boards.some(b=>b.pcb?.uuid===pcb.uuid && b.schematic?.uuid===page.parentSchematicUuid),"Page and PCB belong to different boards");
  }
  out.pcb=await audit(false);
  if(await eda.pcb_Document.getCalculatingRatlineStatus()!=="active") fail("Ratline calculation inactive");
  const rats=await eda.pcb_Document.getRatlines({limit:20});
  must(Array.isArray(rats?.items),"Ratline query failed");
  out.ratlines={total:rats.total??(rats.hasMore?null:rats.items.length),sample:rats.items};
  if(out.ratlines.total!==0||rats.items.length||rats.hasMore) fail("Unrouted connections or incomplete ratline result");
  let edges=0;
  for(const api of [eda.pcb_PrimitiveLine,eda.pcb_PrimitivePolyline,eda.pcb_PrimitiveArc])
    edges+=(await api.getAll(undefined,11)).length;
  out.outlinePrimitives=edges;
  if(!edges) fail("No recognized board outline");
}
if(page&&out.pcb){
  compare("PCB pin",out.schematic.pins,out.pcb.pins);
  for(const ref of new Set([...Object.keys(out.schematic.parts),...Object.keys(out.pcb.parts)])){
    const s=out.schematic.parts[ref], p=out.pcb.parts[ref];
    if(!s||!p){fail("Unpaired "+ref);continue}
    if(!s.footprint||s.footprint!==p.footprint) fail("Missing or mismatched footprint "+ref);
    if(s.mpn!==p.mpn||s.bom!==p.bom) fail("MPN/BOM mismatch "+ref);
  }
}
if(a.design){
  const want=Object.create(null);
  const add=(key,net)=>{
    must(typeof key==="string"&&/^.+[.].+$/.test(key)&&!Object.hasOwn(want,key),"Duplicate or invalid expected pin "+key);
    want[key]=net;
  };
  must(a.design.nets&&Object.keys(a.design.nets).length,"Need design.nets");
  for(const [name,pins] of Object.entries(a.design.nets)){
    must(name.trim() && Array.isArray(pins)&&pins.length,"Invalid net "+name);
    for(const p of pins) add(p,name);
  }
  for(const x of a.design.noConnects??[]) add(x.componentRef+"."+x.pinName,"");
  for(const [ref,group] of Object.entries(a.design.stacked??{})){
    for(const [pin,other] of Object.entries(group)){
      must(Object.hasOwn(want,ref+"."+other),"Unknown stacked reference");
      add(ref+"."+pin,want[ref+"."+other]);
    }
  }
  compare("Design pin",want,(out.schematic??out.pcb).pins);
  out.designedPins=Object.keys(want).length;
}
if(a.expected){
  const canonical=x=>x && typeof x==="object" ?
    (Array.isArray(x)?x.map(canonical):Object.fromEntries(Object.keys(x).sort().map(k=>[k,canonical(x[k])]))) : x;
  for(const side of ["schematic","pcb"])
    if(JSON.stringify(canonical(out[side]))!==JSON.stringify(canonical(a.expected[side])))
      fail("Design changed during audit: "+side);
}
out.pass=out.issues.length===0;
if(a.action==="export" && out.pass){
  must(out.schematic&&out.pcb&&a.output,"Export requires page, PCB and fresh output directory");
  must((await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid===a.pcbId,"PCB changed");
  await save(await fab.getGerberFile("Gerber"),"Gerber.zip");
  await save(await fab.getBomFile("BOM","xlsx"),"BOM.xlsx");
  await save(await fab.getPickAndPlaceFile("Positions.xlsx","xlsx","mm"),"Positions.xlsx");
}
return out;
