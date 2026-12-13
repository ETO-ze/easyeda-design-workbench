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
// importChanges can restore the footprint's default font even when XY survives.
const targetStyle = [72, 7, 6]; // fontSize, lineWidth (mil), CENTER_BOTTOM
const style = a => [a.fontSize, a.lineWidth, a.alignMode];
async function readInk() {
    const parts = JSON.parse(JSON.stringify(await eda.pcb_PrimitiveComponent.getAll()));
    const rows = JSON.parse(JSON.stringify(await eda.pcb_PrimitiveAttribute.getAll()))
        .filter(a => a.key === "Designator");
    must(parts.length === 3 && rows.length === 3 &&
        new Set(parts.map(p => p.primitiveId)).size === 3 &&
        new Set(rows.map(a => a.primitiveId)).size === 3, "ink count or duplicate");
    return ["J1", "R1", "D1"].map((ref, i) => {
        const p = parts.find(v => v.designator === ref);
        const a = rows.find(v => v.value === ref);
        must(a?.primitiveId && p?.primitiveId && a.parentPrimitiveId === p.primitiveId &&
            a.valueVisible === true && a.keyVisible === false && a.layer === 3 &&
            a.primitiveLock === false && !p.primitiveLock && a.rotation === 0 &&
            a.mirror === false && a.reverse === false && a.x === 100 + 180*i && a.y === 60 &&
            (equal(style(a), targetStyle) || equal(style(a), [45, 6, 3])), "ink precondition " + ref);
        return a;
    });
}
const signature = rows => rows.map(a => [a.value, a.x, a.y, ...style(a)]);
async function restoreInk(tab) {
    let rows = await readInk();
    for (const [i, a] of rows.entries()) {
        if (equal(style(a), targetStyle)) continue;
        await guard(args.pcb, tab);
        await eda.pcb_PrimitiveAttribute.modify(a.primitiveId, {fontSize:72, lineWidth:7, alignMode:6});
        await guard(args.pcb, tab);
        const next = await readInk();
        must(next.every((b, j) => b.primitiveId === rows[j].primitiveId &&
            b.parentPrimitiveId === rows[j].parentPrimitiveId &&
            equal(style(b), j === i ? targetStyle : style(rows[j]))), "ink readback changed");
        rows = next;
    }
    return signature(rows);
}
const pageTab = await open(args.page);
const settled = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs: 12000});
must(settled?.ok === true && !settled.timeout, "schematic not consistent");
await guard(args.page, pageTab);
const schematic = await netlist(eda.sch_ManufactureData);
const schDrc = await drc(eda.sch_Drc);
await guard(args.page, pageTab);
const tab = await open(args.pcb);
const initial = await geometry();
const ink = signature(await readInk());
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
    return {geometry: initial, ink, schematic, pcb: before, schDrc, pcbDrc: preDrc,
        cam: {size: blob.length, base64: btoa(binary)}};
}
if (args.phase !== "sync") {
    return {geometry: initial, ink, schematic, pcb: before, schDrc, pcbDrc: preDrc};
}
// Recheck the inspected state before the one permitted netlist import.
must(equal(initial, args.expected.geometry) && equal(ink, args.expected.ink) && equal(schematic, args.expected.schematic) &&
    equal(before, args.expected.pcb) && equal(preDrc, args.expected.pcbDrc), "fixture changed");
must(schDrc.gate && !schDrc.details.length && !preDrc.gate &&
    equal(preDrc.details, ["Netlist Error"]), "unexpected preflight");
must(await eda.pcb_Document.importChanges(args.sch, true) === true, "import failed");
await guard(args.pcb, tab);
const after = await geometry();
const pcb = await netlist(eda.pcb_ManufactureData);
must(equal(initial, after), "unexpected import delta");
must(Object.keys(pcb).length === 3 && Object.keys(schematic).every(ref => {
    const a = schematic[ref], b = pcb[ref];
    return b && ["uid","name","footprint","device","channel"].every(k => a[k] === b[k]) &&
        a.nets["1"] === b.nets["1"] && a.nets["2"] === b.nets["2"] && Object.keys(b.nets).length === 2;
}), "linked device or pin mismatch");
await guard(args.pcb, tab);
const updatedInk = await restoreInk(tab);
await guard(args.pcb, tab);
const pcbDrc = await drc(eda.pcb_Drc);
must(pcbDrc.gate && !pcbDrc.details.length && equal(after, await geometry()) &&
    equal(pcb, await netlist(eda.pcb_ManufactureData)) && equal(updatedInk, signature(await readInk())),
    "unexpected delta before save");
await guard(args.pcb, tab);
must(await eda.pcb_Document.save() === true, "save not acknowledged");
await guard(args.pcb, tab);
return {geometry: after, ink: updatedInk, schematic, pcb, schDrc, pcbDrc, saved: true};
