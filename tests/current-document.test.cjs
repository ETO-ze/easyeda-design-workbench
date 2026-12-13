const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const AsyncFunction = Object.getPrototypeOf(async () => {}).constructor;
const inspect = new AsyncFunction("eda", "__CLI__",
    readFileSync(join(__dirname, "../scripts/current-document.js"), "utf8"));
const selected = {path: "/fixture", document: "doc", type: 3};
function fixture({type=3, switched=false, ready=true, settled=true, gate=true, details=[]} = {}) {
    let reads = 0, checks = 0;
    const eda = {
        dmt_Project: {
            waitForReady: async path => ready && path === selected.path,
            getCurrentProjectInfo: async () => ({uuid: "p"})
        },
        dmt_SelectControl: {getCurrentDocumentInfo: async () => ({
            uuid:"doc", parentProjectUuid:"p", documentType:type,
            tabId:switched && ++reads > 1 ? "different" : "tab"
        })},
        sch_Document: {waitForAllDocsConsistent: async () => ({ok:settled, timeout:!settled})},
        [type === 3 ? "pcb_Drc" : "sch_Drc"]: {
            check: async (strict, ui, verbose) => {
                assert.deepEqual([strict, ui], [true,false]);
                checks++;
                return verbose ? details : gate;
            }
        }
    };
    return {read: (args=selected) => inspect(eda, {args}), count: () => checks};
}
test("identity-only probe never runs checks", async () => {
    const f = fixture();
    const info = await f.read({path:selected.path});
    assert.equal(info.document, "doc");
    assert.equal(f.count(), 0);
});
test("no DRC on another document, a preview, stale path or unsettled page", async () => {
    for (const [options, args] of [
        [{}, {...selected, document:"other"}], [{type:12}, selected],
        [{ready:false}, selected], [{type:1, settled:false}, {...selected,type:1}]
    ]) {
        const f = fixture(options);
        await assert.rejects(f.read(args));
        assert.equal(f.count(), 0);
    }
    await assert.rejects(fixture({switched:true}).read());
    await assert.rejects(fixture({details:true}).read());
});
test("do not flatten PCB categories into zero errors", async () => {
    const f = fixture({gate:false, details:[{name:"spacing",list:[{},{}]}]});
    const info = await f.read();
    assert.deepEqual(info.drc, {gate:false, details:["spacing"]});
    assert.equal(f.count(), 2);
    assert.deepEqual((await fixture({type:1}).read({...selected,type:1})).drc, {gate:true,details:[]});
});
