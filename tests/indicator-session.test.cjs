const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const AsyncFunction = Object.getPrototypeOf(async () => {}).constructor;
const run = new AsyncFunction("eda", "__CLI__",
    readFileSync(join(__dirname, "../scripts/indicator-session.js"), "utf8"));

function fixture({bad = {}, stuck = false, switched = false, drift = false} = {}) {
    const refs = ["J1", "R1", "D1"];
    const components = refs.map((ref, i) => ({designator:ref, primitiveId:"p"+i, x:100+180*i, y:i?280:230, rotation:i===2?180:0,layer:1}));
    const ink = components.map(c => ({layer:3, x:c.x, y:60, key:"Designator", value:c.designator,
        keyVisible:false, valueVisible:true, primitiveLock:false, mirror:false, reverse:false, rotation:0,
        fontSize:45, lineWidth:6, alignMode:3, primitiveId:c.primitiveId+"label", parentPrimitiveId:c.primitiveId}));
    Object.assign(ink[1], bad);
    let focused, imported = false, saved = 0;
    const modified = [];
    const drc = (pcb) => ({check:async (_a, _b, verbose) => {
        const ok = !pcb || imported;
        return verbose ? (ok ? [] : [{name:"Netlist Error"}]) : ok;
    }});
    const netlist = {getNetlistFile:async () => ({size:100, text:async () => JSON.stringify({
        projectId:"p", components:refs.map(r=>({props:{Designator:r, Name:r,Device:r,Footprint:r,"Unique ID":r,"Channel ID":r},
            pinInfoMap:[{number:"1",net:"A"},{number:"2",net:"B"}]}))
    })})};
    const empty = {getAll:async () => []};
    const eda = {
        dmt_Project:{waitForReady:async()=>true,getCurrentProjectInfo:async()=>({uuid:"p"})},
        dmt_Board:{getAllBoardsInfo:async()=>[{uuid:"b",pcb:{uuid:"pcb"},schematic:{uuid:"sch"}}]},
        dmt_SelectControl:{getCurrentDocumentInfo:async()=>({uuid:focused,
            tabId:(switched && modified.length)?"foreign":"t",parentProjectUuid:"p"})},
        dmt_EditorControl:{openDocument:async id=>{focused=id;return "t";},waitForDocumentReady:async()=>true},
        sch_Document:{waitForAllDocsConsistent:async()=>({ok:true})},
        pcb_Document:{importChanges:async()=>{imported=true;if(drift)components[1].x++;return true;},
            save:async()=>{saved++;return true;}},
        sch_ManufactureData:netlist, pcb_ManufactureData:netlist, sch_Drc:drc(false),pcb_Drc:drc(true),
        pcb_PrimitiveComponent:{getAll:async()=>components},
        pcb_PrimitivePad:empty,pcb_PrimitivePolyline:empty,pcb_PrimitiveLine:empty,pcb_PrimitiveVia:empty,
        pcb_PrimitiveAttribute:{getAll:async()=>ink, modify:async(id, fields)=>{
            assert.ok(imported);
            assert.deepEqual(Object.keys(fields).sort(),["alignMode","fontSize","lineWidth"]);
            modified.push(id);
            const row=ink.find(r=>r.primitiveId===id);
            if(!stuck) Object.assign(row, fields);
            return row;
        }}
    };
    const args={board:"b",pcb:"pcb",sch:"sch",page:"page",path:"/new"};
    async function sync() {
        const expected=await run(eda,{args:{...args,phase:"inspect"}});
        return run(eda,{args:{...args,phase:"sync",expected}});
    }
    return {sync, modified, saves:()=>saved};
}


test("post-import correction targets only three known references", async () => {
    const f=fixture(), r=await f.sync();
    assert.equal(f.saves(),1);
    assert.equal(new Set(f.modified).size,3);
    assert.equal(r.ink.length,3);
    for (const row of r.ink) assert.deepEqual(row.slice(-3),[72,7,6]);
});

test("unexpected label ownership, visibility, position or lock blocks label writes", async () => {
    for (const bad of [{parentPrimitiveId:"alien"},{value:"J1"},{x:111},{layer:4},{primitiveLock:true},
                       {valueVisible:false},{mirror:true},{primitiveId:"p0label"}]) {
        const f=fixture({bad});
        await assert.rejects(f.sync(),/ink/);
        assert.deepEqual(f.modified,[]);
        assert.equal(f.saves(),0);
    }
});

test("a successful modify return without changed readback or stable focus never saves", async () => {
    for(const option of [{stuck:true},{switched:true}]){
        const f=fixture(option);
        await assert.rejects(f.sync(),/document|ink/);
        assert.equal(f.modified.length,1);
        assert.equal(f.saves(),0);
    }
});

test("an unrelated placement change during sync stops before any cosmetic edit", async () => {
    const f=fixture({drift:true});
    await assert.rejects(f.sync(),/unexpected import delta/);
    assert.deepEqual(f.modified,[]);
    assert.equal(f.saves(),0);
});
