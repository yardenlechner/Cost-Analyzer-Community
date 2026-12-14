// Exercise the rendered report's interaction handlers with the Node DOM test double.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const pages=new Map();
class Element{
 constructor(){this.children=[];this._value='';this.style={};}
 get value(){return this._value;} set value(v){this._value=String(v);}
 get valueAsNumber(){return this.value===''?NaN:Number(this.value);}
 add(opt){if(!this.children.length)this.value=opt.value;this.children.push(opt);}
 insertRow(){const e=new Element;this.children.push(e);return e}
 insertCell(){return this.insertRow();}
 append(e){this.children.push(e);}
 replaceChildren(){this.children=[];this._value='';}
}
const el=id=>{if(!pages.has(id))pages.set(id,new Element);return pages.get(id)};
el('op').value='shift';
const context=vm.createContext({document:{getElementById:el,createElement:()=>new Element},Option:class{constructor(name,value){this.value=value}},Date,console,Number,Math,JSON});
const html=fs.readFileSync(process.argv[2],'utf8');
vm.runInContext(html.split('<script>')[1].split('</script>')[0],context);
const measure=()=>el('peaks').children[0].children.map(c=>c.textContent);
const product=id=>el('product-peaks').children.map(r=>r.children.map(c=>c.textContent)).find(r=>r[0].endsWith(' / '+id));
const priced=process.argv[3]!=='hidden';
assert.equal(measure()[1],'80');
assert.deepEqual(measure().slice(4),['2025-01-10 10:00','2025-01-10 10:00']);
assert.deepEqual(product('DEMO-REGISTERED').slice(1),['80','80','0','2025-01-10 10:00','2025-01-10 10:00','Complete']);
assert.deepEqual(product('DEMO-DECLARED').slice(1),['80','80','0','2025-01-10 10:00','2025-01-10 10:00','Complete']);
if(priced)assert.equal(el('money').children[0].children[1].textContent,'80 DEMO');
else{assert.equal(el('pricing').hidden,true);assert.equal(el('money').children.length,0);}
const batch=el('source').children.find(o=>JSON.parse(o.value)[2]==='BATCH');
el('source').value=batch.value;el('n').value='3';el('apply').onclick();
assert.equal(measure()[2],'57.5');
assert.deepEqual(measure().slice(4),['2025-01-10 10:00','2025-01-10 13:00']);assert.equal(measure()[3],'22.5');
assert.deepEqual(product('DEMO-REGISTERED').slice(1),['80','40','40','2025-01-10 10:00','2025-01-10 10:00','Complete']);
assert.deepEqual(product('DEMO-DECLARED').slice(1),['80','57.5','22.5','2025-01-10 10:00','2025-01-10 13:00','Complete']);
if(priced){assert.equal(el('money').children.length,1);assert.equal(el('money').children[0].children[3].textContent,'40 DEMO');}
el('undo').onclick();assert.equal(measure()[2],'80');
assert.equal(product('DEMO-REGISTERED')[2],'80');assert.equal(product('DEMO-DECLARED')[2],'80');
el('op').value='shift';el('source').value=batch.value;el('n').value='30';el('apply').onclick();
assert.match(el('error').textContent,/leave/);assert.equal(measure()[2],'80');
el('op').value='scale';el('op').onchange();el('source').value=batch.value;el('n').value='0';el('apply').onclick();
assert.equal(measure()[2],'40');
console.log('Planning UI shift, undo, out-of-bounds and scale passed.');
const state=()=>vm.runInContext('JSON.stringify({source:data.label,model_digest:data.model_digest,hours:h,steps:plan})',context);
const restore=saved=>vm.runInContext('openSavedPlan('+JSON.stringify(saved)+')',context);
const saved=JSON.parse(state());
el('resetplan').onclick();
assert.equal(measure()[2],'80');
restore(saved);
assert.equal(measure()[2],'40');
const invalid={...saved,steps:[...saved.steps,{...saved.steps[0],op:'invalid'}]};
restore(invalid);
assert.match(el('error').textContent,/Unknown operation/);
assert.equal(measure()[2],'40');
assert.throws(()=>restore({...saved,model_digest:'different'}),/different model/);
delete saved.model_digest;
restore(saved);
assert.match(el('planstatus').textContent,/Legacy/);
el('steps').children[0].children.at(-1).onclick();
assert.equal(measure()[2],'80');

if(priced){
 el('evaluation-table').value='Alternative';el('evaluation-table').onchange();
 assert.equal(el('money').children[0].children[1].textContent,'31 DEMO');
 restore({...saved,evaluation_table:'Alternative'});
 assert.equal(el('evaluation-table').value,'Alternative');
 assert.equal(el('money').children[0].children[1].textContent,'31 DEMO');
}
