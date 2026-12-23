// Trusted async body, dedicated jlc.session only.
const a=__CLI__.args, e=eda.dmt_EditorControl, pcb=a.kind==="odb";
const tab=await e.openDocument(a.id);
if(!tab || !await e.waitForDocumentReady(tab,45000) || !await e.activateDocument(tab))
  throw Error("Cannot activate selected document in headless mode. Supply an exported file.");
const d=pcb?await eda.dmt_Pcb.getCurrentPcbInfo():await eda.dmt_Schematic.getCurrentSchematicPageInfo();
if(d?.uuid!==a.id) throw Error("Document identity not verified");
const f=pcb?await eda.pcb_ManufactureData.getOpenDatabaseDoublePlusFile("board","inch"):
  await eda.sch_ManufactureData.getSimulationNetlistFile("circuit","Ngspice");
if(!(f?.size>2) || !await eda.sys_FileSystem.saveFileToFileSystem(a.dest,f)) throw Error("Invalid or missing export");
return {bytes:f.size,id:a.id,kind:a.kind};
