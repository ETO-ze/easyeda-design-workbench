// V4.1.128: read the focused tab only. No document activation, creation or export.
const args = __CLI__.args;
const requireState = (ok, msg) => { if (!ok) throw new Error(msg); };
requireState(await eda.dmt_Project.waitForReady(args.path, 8000) === true, "project path not confirmed");
const project = await eda.dmt_Project.getCurrentProjectInfo();
const current = () => eda.dmt_SelectControl.getCurrentDocumentInfo();
const doc = await current();
requireState(project?.uuid && doc?.uuid && doc.tabId && doc.parentProjectUuid === project.uuid, "no project tab");
const unchanged = async () => {
    const d = await current();
    requireState(d?.uuid === doc.uuid && d.tabId === doc.tabId && d.documentType === doc.documentType
        && d.parentProjectUuid === project.uuid, "focused document changed");
};
const result = {project:project.uuid, document:doc.uuid, type:doc.documentType, tab:doc.tabId};
if (args.document !== undefined || args.type !== undefined) {
    requireState(args.document === doc.uuid && args.type === doc.documentType && [1,3].includes(args.type),
        "document or editor type mismatch");
    if (args.type === 1) {
        const s = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:12000});
        requireState(s?.ok === true && !s.timeout, "schematic not settled");
    }
    const checker = args.type === 3 ? eda.pcb_Drc : eda.sch_Drc;
    await unchanged();
    const gate = await checker.check(true, false, false);
    await unchanged();
    const details = await checker.check(true, false, true);
    requireState(typeof gate === "boolean" && Array.isArray(details), "ambiguous DRC");
    result.drc = {gate, details:details.map(g => g.name || g.errorType || "unclassified")};
}
await unchanged();
return result;
