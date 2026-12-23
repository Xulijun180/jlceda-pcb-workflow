// Run only inside the dedicated headless session opened by jlc.py.

const sch=eda.dmt_Schematic, pcb=eda.dmt_Pcb, boards=eda.dmt_Board;
async function inventory() {
  const b=await boards.getAllBoardsInfo(), s=await sch.getAllSchematicPagesInfo(), p=await pcb.getAllPcbsInfo();
  if (![b,s,p].every(Array.isArray)) throw Error("Project tree unavailable");
  return {
    boards:b.map(x=>({name:x.name,schematicId:x.schematic?.uuid,pcbId:x.pcb?.uuid})),
    pages:s.map(x=>({name:x.name,pageId:x.uuid,schematicId:x.parentSchematicUuid})),
    pcbs:p.map(x=>({name:x.name,pcbId:x.uuid,board:x.parentBoardName}))
  };
}
return await inventory();