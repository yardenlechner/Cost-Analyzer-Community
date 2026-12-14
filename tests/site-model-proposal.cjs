/* Proposal validation runs against synthetic SMF records and controlled variants. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const smf = require('../browser/smf-engine.js');
const {summarize, approve} = require('../webapp/site-model.js');
const root = resolve(__dirname, '..');
const source = file => smf.decode(readFileSync(resolve(root, file)));
const demo = source("examples/gp-control.rdw");
const machine = "3931-02-0000000000000001";
const capacity = [...demo.capacity, ...demo.capacity.map(row => ({...row, sid: "DM02", lpar: "DEMOA2", rmfSystem: "SYS2", identity: "DM02/2/site"}))];
const products = [...demo.products, ...demo.products.map(row => ({...row, sid: "DM02", system: "SYS2"}))];
const choose = p => new Map(p.candidates.filter(c => !c.status).map(c => [c.key, c.suggestedName]));

test('Synthetic proposal binds observed 70 and 89 identities and requires explicit selections', () => {
  const proposed = summarize(capacity, products);
  assert.deepEqual(proposed.issues, []);
  assert.equal(proposed.modeledHours, 8);
  assert.deepEqual(proposed.registrationWriters.map(row => row.fullHours), [8, 8]);
  assert.deepEqual(proposed.missingRegistrationCoverage, []);
  const gap = summarize(capacity, products.filter(row => !(row.sid === 'DM02' && row.usageStart === Date.UTC(2025, 0, 10, 9))));
  assert.deepEqual(gap.registrationWriters.map(row => row.fullHours), [8, 7]);
  assert.deepEqual(gap.missingRegistrationCoverage, ['DM02']);
  assert.deepEqual(proposed.writers.map(r => [r.cpc, r.lpar, r.sid, r.rmfSystem, r.intervals]),
    [[machine, 'DEMOA1', 'DM01', 'SYS1', 32], [machine, 'DEMOA2', 'DM02', 'SYS2', 32]]);
  assert.deepEqual(proposed.candidates.map(r => [r.owner, r.productId]), [['DEMO', 'DM000001']]);
  assert.throws(() => approve(proposed, choose(proposed), {confirmed: false, attested: true}), /Confirm the observed/);
  assert.deepEqual(approve(proposed, new Map(), {confirmed: true}), {
    start: '2025-01-10T08:00:00', end: '2025-01-10T16:00:00', interval_minutes: 15,
    cpcs: {[machine]: ['DEMOA1', 'DEMOA2']}, products: {}
  });
  const partial = approve(proposed, choose(proposed), {confirmed: true});
  assert.equal(partial.registration_extract_complete, false);
  assert.ok(!('planning_bounds_utc' in partial));
  const approved = approve(proposed, choose(proposed), {confirmed: true, attested: true, useUtc: true});
  assert.equal(approved.registration_extract_complete, true);
  assert.deepEqual(approved.planning_bounds_utc, {start: '2025-01-10T06:00:00Z', end: '2025-01-10T14:00:00Z'});
  assert.deepEqual(approved.products.DEMOAPP.activity, {type: 'registration89', owner: 'DEMO', product_ids: ['DM000001']});
  const secondProduct = {...products.find(row => row.evidence === "registered"), productId: "DM000002", name: "OTHER"};
  const multiple = summarize(capacity, [...products, secondProduct]);
  const duplicateName = new Map(multiple.candidates.map(c => [c.key, 'Same']));
  assert.throws(() => approve(multiple, duplicateName, {confirmed: true}), /distinct names/);
});

test('conflicting native identity, alias collisions, local gaps and contradictory clock block export', () => {
  const first = capacity[0];
  const incompleteMap = new Map([['DM01', ['CPC-A', 'DEMOA1']]]);
  const variants = [
    [capacity, new Map([...incompleteMap, ['DM02', ['CPC-A', 'DEMOA1']]]), /conflicting SIDs/],
    [capacity, incompleteMap, /CPC \/ LPAR unresolved/],
    [[...capacity.slice(1), {...first, cpc: 'different'}], null, /conflicting native/],
    [capacity, new Map([['DM01', ['CPC-A', 'DEMOA1']], ['DM02', ['CPC-B', 'DEMOA2']]]), /splits or combines/],
    [[...capacity, {...first, sid: 'ALT1', identity: 'ALT1/7/site'}],
     new Map([['DM01', ['CPC-A', 'DEMOA1']], ['DM02', ['CPC-A', 'DEMOA2']], ['ALT1', ['CPC-A', 'ALT1']]]), /same observed physical partition/],
    [[...capacity.slice(1), {...first, partitionCandidates: 2}], null, /multiple native PR\/SM/],
    [capacity.filter((_, i) => i !== 3), null, /discontinuous/],
    [[...capacity, {...first, lac: first.lac + 1}], null, /conflicting RMF 70-1 records/],
    [[...capacity.slice(1), {...first, utc: first.utc + 3600000}], null, /clock offsets differ/]
  ];
  for (const [records, map, message] of variants) {
    const proposal = summarize(records, products, map);
    assert.match(proposal.issues.join(' '), message);
    assert.throws(() => approve(proposal, choose(proposal), {confirmed: true}), /Resolve the capacity/);
  }
  const unknown = summarize([...capacity.slice(1), {...first, utc: null}], products);
  assert.deepEqual(unknown.issues, []);
  assert.equal(unknown.utcBounds, null);
  assert.ok(!('planning_bounds_utc' in approve(unknown, choose(unknown), {confirmed: true, useUtc: true})));
});

test('unmappable product evidence and out-of-scope writers remain distinct from selectable rules', () => {
  const original = products.find(row => row.evidence === 'registered');
  const controlled = [...products,
    {...original, sid: 'UNKN', system: 'UNKNOWN', productId: 'MISSING', name: 'Unmapped'},
    {...original, productId: '', name: 'Blank ID'},
    {...original, productId: 'UNCERT01', flags: '80', name: 'Flag 80'}
  ];
  const proposed = summarize(capacity, controlled);
  assert.deepEqual(proposed.issues, []);
  assert.equal(proposed.registrationWriters.find(r => r.sid === 'UNKN').status, 'Missing writer mapping');
  assert.match(proposed.candidates.find(r => r.productId === 'MISSING').status, /writer mapping/);
  assert.match(proposed.candidates.find(r => r.productId === '').status, /Missing exact owner or product ID/);
  assert.match(proposed.candidates.find(r => r.productId === 'UNCERT01').status, /supported 00 flag/);
  assert.equal(choose(proposed).size, 1);
  assert.equal(proposed.unidentifiedRegistrations, 1);
  assert.throws(() => approve(proposed, choose(proposed), {confirmed: true, attested: true}), /unidentified owners or product IDs/);
  assert.equal(approve(proposed, choose(proposed), {confirmed: true}).registration_extract_complete, false);
  const rmfConflict = summarize(capacity, products.map(r => r.sid === 'DM01' ? {...r, system: 'DIFFER'} : r));
  assert.equal(rmfConflict.registrationWriters.find(r => r.sid === 'DM01').status, 'Recording system differs from RMF');
  assert.equal(choose(rmfConflict).size, 0);
  const contradictory = summarize(capacity, [...products, {...original, system: 'DIFFER'}]);
  assert.ok(contradictory.registrationWriters.filter(r => r.sid === 'DM01').every(r => r.status === 'Conflicting systems for this SID'));
  assert.equal(choose(contradictory).size, 0);
  const without89 = summarize(capacity, []);
  assert.deepEqual(approve(without89, choose(without89), {confirmed: true, attested: true}).products, {});
  assert.ok(!('registration_extract_complete' in approve(without89, choose(without89), {confirmed: true, attested: true})));
});
