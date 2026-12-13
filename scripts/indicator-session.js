// JLCEDA Pro 4.1.128 invoke --code-file (body of an async function).
// Only for a fresh, workbench-owned, headless indicator fixture.
const args = __CLI__.args;
const must = (value, reason) => { if (!value) throw new Error(reason); };
must(args && ["inspect", "sync", "reopen"].includes(args.phase), "phase");
must(await eda.dmt_Project.waitForReady(args.path, 12000) === true, "project readiness");
const project = await eda.dmt_Project.getCurrentProjectInfo();
const boards = await eda.dmt_Board.getAllBoardsInfo();
must(project?.uuid && boards.length === 1 && boards[0].uuid === args.board &&
    boards[0].pcb?.uuid === args.pcb && boards[0].schematic?.uuid === args.sch, "project or board");
const guard = async (target, tab) => {
    const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
    must(d?.uuid === target && d?.tabId === tab && d?.parentProjectUuid === project.uuid, "active document");
};
const open = async target => {
    const tab = await eda.dmt_EditorControl.openDocument(target);
    must(tab && await eda.dmt_EditorControl.waitForDocumentReady(tab, 12000) === true, "tab readiness");
    await guard(target, tab);
    return tab;
};
async function netlist(api) {
    const file = await api.getNetlistFile("indicator-check", "JLCEDA");
    must(file && file.size > 0, "empty netlist");
    const raw = JSON.parse(await file.text());
    must(raw.projectId === project.uuid, "foreign netlist");
    const refs = Object.create(null);
    for (const part of Object.values(raw.components)) {
        const p = part.props;
        must(p.Designator && !refs[p.Designator], "missing/duplicate designator");
        const pins = Object.create(null);
        for (const pin of Object.values(part.pinInfoMap)) {
            must(pin.number && pin.net && !pins[pin.number], "invalid pin");
            pins[pin.number] = pin.net;
        }
        refs[p.Designator] = {name: p.Name, device: p.Device, footprint: p.Footprint,
            uid: p["Unique ID"], channel: p["Channel ID"], nets: pins};
    }
    return refs;
}
async function drc(api) {
    const gate = await api.check(true, false, false);
    const details = await api.check(true, false, true);
    must(typeof gate === "boolean" && Array.isArray(details), "ambiguous DRC result");
    // Do not mistake the number of top-level PCB groups for a violation count.
    return {gate, details: details.map(x => x.name || x.errorType || "unclassified")};
}
async function geometry() {
    const sources = [
        ["components", eda.pcb_PrimitiveComponent, ["designator", "x", "y", "rotation", "layer"]],
        ["pads", eda.pcb_PrimitivePad, ["padNumber", "net", "x", "y", "layer", "rotation", "hole", "pad"]],
        ["lines", eda.pcb_PrimitiveLine, ["net", "layer", "startX", "startY", "endX", "endY", "lineWidth"]],
        ["vias", eda.pcb_PrimitiveVia, ["net", "x", "y", "holeDiameter", "diameter"]],
        ["outline", eda.pcb_PrimitivePolyline, ["layer", "polygon", "lineWidth"]]
    ];
    const result = {};
    for (const [key, api, fields] of sources) {
        const raw = JSON.parse(JSON.stringify(await api.getAll()));
        result[key] = raw.map(item => fields.map(field => item[field]))
            .sort((a, b) => JSON.stringify(a).localeCompare(JSON.stringify(b)));
    }
    return result;
}
const equal = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const pageTab = await open(args.page);
const settled = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs: 12000});
must(settled?.ok === true && !settled.timeout, "schematic not consistent");
await guard(args.page, pageTab);
const schematic = await netlist(eda.sch_ManufactureData);
const schDrc = await drc(eda.sch_Drc);
await guard(args.page, pageTab);
const tab = await open(args.pcb);
const initial = await geometry();
const before = await netlist(eda.pcb_ManufactureData);
const preDrc = await drc(eda.pcb_Drc);
await guard(args.pcb, tab);
if (args.phase === "reopen" && args.exportGerber === true) {
    must(schDrc.gate && !schDrc.details.length && preDrc.gate && !preDrc.details.length, "DRC before CAM");
    const archive = await eda.pcb_ManufactureData.getGerberFile("indicator");
    must(archive && archive.size > 0 && archive.size <= 2097152, "missing or unexpected Gerber size");
    const blob = new Uint8Array(await archive.arrayBuffer());
    let binary = "";
    for (let i = 0; i < blob.length; i += 16384)
        binary += String.fromCharCode(...blob.subarray(i, i + 16384));
    await guard(args.pcb, tab);
    return {geometry: initial, schematic, pcb: before, schDrc, pcbDrc: preDrc,
        cam: {size: blob.length, base64: btoa(binary)}};
}
if (args.phase !== "sync") {
    return {geometry: initial, schematic, pcb: before, schDrc, pcbDrc: preDrc};
}
// Recheck the exact inspected state before the one permitted mutation.
must(equal(initial, args.expected.geometry) && equal(schematic, args.expected.schematic) &&
    equal(before, args.expected.pcb) && equal(preDrc, args.expected.pcbDrc), "fixture changed");
must(schDrc.gate && !schDrc.details.length && !preDrc.gate &&
    equal(preDrc.details, ["Netlist Error"]), "unexpected preflight");
must(await eda.pcb_Document.importChanges(args.sch, true) === true, "import failed");
await guard(args.pcb, tab);
const after = await geometry();
const pcb = await netlist(eda.pcb_ManufactureData);
const pcbDrc = await drc(eda.pcb_Drc);
must(equal(initial, after) && pcbDrc.gate && !pcbDrc.details.length, "unexpected import delta");
must(Object.keys(pcb).length === 3 && Object.keys(schematic).every(ref => {
    const a = schematic[ref], b = pcb[ref];
    return b && ["uid","name","footprint","device","channel"].every(k => a[k] === b[k]) &&
        a.nets["1"] === b.nets["1"] && a.nets["2"] === b.nets["2"] && Object.keys(b.nets).length === 2;
}), "linked device or pin mismatch");
await guard(args.pcb, tab);
must(await eda.pcb_Document.save() === true, "save not acknowledged");
await guard(args.pcb, tab);
return {geometry: after, schematic, pcb, schDrc, pcbDrc, saved: true};
