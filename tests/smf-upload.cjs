/* Node exercises the exact browser parser and ZIP code used by the HTML. */
const assert=require("node:assert/strict");
const {readFileSync}=require("node:fs");
const path=require("node:path");
const {test}=require("node:test");
const smf=require("../browser/smf-engine.js");
const root=path.resolve(__dirname,"..");
const file=name=>readFileSync(path.join(root,name));
test("synthetic binary populates all four decoded families",()=>{
  const r=smf.decode(file("examples/gp-control.rdw"));
  assert.equal(r.format,"rdw");
  assert.equal(r.records,200);
  assert.equal(r.capacity.length,32);
  assert.equal(r.workload.length,96);
  assert.equal(r.products.length,8);
  assert.equal(r.jobs.length,64);
  assert.equal(r.errorCount,0);
  assert(smf.rankJobs(r.jobs).length>0);
  assert(smf.rankWlm(r.workload).length>0);
});

test("bad transport fails instead of presenting a synthetic or partial success",()=>{
  const raw=file("examples/gp-control.rdw");
  assert.throws(()=>smf.decode(raw.subarray(0,raw.length-1)));
  assert.throws(()=>smf.decode(new TextEncoder().encode("this is not a binary SMF export")));
});
