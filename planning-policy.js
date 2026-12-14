// The baseline policy changes candidate membership, not workload values or plan activity.
function gpWindowsByLpar(series,exact){
 const byLpar=new Map();
 for(const source of series){
  const key=destKey(source);
  if(!byLpar.has(key))byLpar.set(key,Array(h.length-3).fill(exact?zeroDecimal:0));
  const values=byLpar.get(key);
  for(let i=0;i<values.length;i++){
   const window=source.values.slice(i,i+4);
   values[i]=exact?decimalAdd(values[i],decimalProduct(window.reduce((a,b)=>decimalAdd(a,b),zeroDecimal),quarterDecimal)):
                   values[i]+window.reduce((a,b)=>a+b,0)/4;
  }
 }
 return byLpar;
}
function scopedWindow(windows,cpc,members,index,exact){
 if(members===null)return {status:'unknown_activity',value:null};
 if(!members.length)return {status:'inactive',value:0};
 const parts=members.map(lpar=>windows.get(JSON.stringify([cpc,lpar]))?.[index]);
 if(exact){
  if(parts.some(value=>value===undefined))return {status:'missing_workload',value:null};
  return {status:'active',value:decimalText(parts.reduce((a,b)=>decimalAdd(a,b),zeroDecimal))};
 }
 if(parts.some(value=>!Number.isFinite(value)))return {status:'missing_workload',value:null};
 const value=parts.reduce((a,b)=>a+b,0);
 return Number.isFinite(value)?{status:'active',value}:{status:'missing_workload',value:null};
}
function planWindow(group,index,referenceWindows,scenarioWindows,exact){
 const raw=group.membership[index+3], rule=group.baseline[index];
 if(raw===null||rule.status==='unknown_clock'){
  const unresolved={status:rule.status,value:null};
  return {index,raw,rule,reference:unresolved,baseline:unresolved,scenario:unresolved};
 }
 const reference=scopedWindow(referenceWindows,group.cpc,raw,index,exact);
 const scenario=scopedWindow(scenarioWindows,group.cpc,raw,index,exact);
 const baseline=reference.status==='missing_workload'?reference:
    rule.status==='excluded'?{status:'excluded',value:null}:scopedWindow(referenceWindows,group.cpc,rule.members,index,exact);
 return {index,raw,rule,reference,baseline,scenario};
}
function policyPeak(rows,key,exact){
 let peak=null, ties=[];
 const counts={};
 for(const {index,[key]:entry} of rows){
  const {status,value}=entry;
  counts[status]=(counts[status]??0)+1;
  if(status!=='active')continue;
  if(peak===null||(exact?decimalLess(decimal(peak),decimal(value)):value>peak)){peak=value;ties=[index]}
  else if(value===peak)ties.push(index);
 }
 const unresolved=['unknown_activity','unknown_clock','missing_workload'].filter(status=>counts[status]);
 if(unresolved.length)return {state:'unknown',msu:null,ties:[],counts};
 if(peak!==null)return {state:'active',msu:peak,ties,first:ties[0],counts};
 if(counts.inactive)return {state:'inactive',msu:0,ties:[],first:null,counts};
 return {state:counts.excluded?'excluded':'no_window',msu:null,ties:[],counts};
}
const policyStatus={
 unknown_activity:'Unknown activity',unknown_clock:'Unverified site/UTC clock',
 missing_workload:'Missing GP workload',excluded:'Fully excluded',inactive:'Known inactive',
 active:'Active',unknown:'Unknown',no_window:'No complete window',
 partial:'Partially excluded',no_active_match:'No active LPAR matched',unchanged:'Unchanged',
};
const policyFormat=value=>typeof value==='string'?value:fmt(value);
const estimateText=peak=>peak.msu===null?policyStatus[peak.state]:policyFormat(peak.msu);
const recordText=entry=>entry.value===null?policyStatus[entry.status]:
   entry.status==='inactive'?'0 · known inactive':policyFormat(entry.value);
const utcTies=peak=>peak.ties.length?peak.ties.map(ends).join(', '):'—';
const difference=(left,right)=>left==null||right==null?null:left-right;
function summarizeScope(reference,baseline,rows){
 const statuses=Object.entries(baseline.counts).filter(([status])=>!['active','inactive'].includes(status))
   .map(([status,count])=>count+' '+policyStatus[status].toLowerCase());
 const partial=rows.filter(x=>x.rule.status==='partial'&&x.baseline.status!=='missing_workload').length;
 if(partial)statuses.push(partial+' partially excluded');
 if(reference.state==='inactive')statuses.push('no active reference endpoints');
 if(baseline.state==='inactive')statuses.push('no active baseline endpoints');
 return statuses.length?statuses.join(' · '):'Complete';
}
function policyMoney(group,month,tableName,reference,baseline,scenario){
 const name=[group.cpc,group.product].join(' / ');
 const entries=costTables[tableName];
 const tariff=entries&&Object.hasOwn(entries,group.product)?entries[group.product]:null;
 const currency=amount=>amount===null?'—':policyFormat(amount)+' '+data.products.currency;
 if(group.mvm_months.includes(month)){
  row($('policy-money'),[name,'Withheld (modeled MVM)','Withheld (modeled MVM)','Withheld (modeled MVM)','—','—']);
 }else if(!tariff||(!tariff.bands&&!('flat_if_active' in tariff))){
  row($('policy-money'),[name,'No tariff','No tariff','No tariff','—','—']);
 }else{
  const peaks=[reference,baseline,scenario];
  const clearedBase=data.products.cleared_tier_bases?.[tableName]?.includes(group.product);
  const priced=peak=>clearedBase?exactTierCharge(peak,tariff):scenarioCharge(peak,tariff);
  const prices=peaks.map(peak=>peak.msu===null?null:priced(peak));
  const diff=(left,right)=>left===null||right===null?null:
       (clearedBase||'base_if_active' in tariff?decimalDifference(left,right):difference(left,right));
  const fields=[...prices,diff(prices[1],prices[0]),diff(prices[2],prices[0])].map(currency);
  peaks.forEach((peak,i)=>{
   if(prices[i]===null)fields[i]=policyStatus[peak.state];
  });
  row($('policy-money'),[name,...fields]);
 }
}
function drawPolicy(after){
 const months=planningPolicy.months;
 const month=months.find(entry=>entry.usage===$('policy-usage').value)??months[0];
 if(!month)return;
 $('policy-products').hidden=false;
 $('policy-period').textContent=planningPolicy.clock_basis+' Showing '
    +month.period_start.replace('T',' ')+' inclusive through '+month.period_end_exclusive.replace('T',' ')+' exclusive.';
 const priced=Boolean(data.products.currency);
 const override=selectedTable();
 const tableName=override??month.cost_table;
 $('policy-pricing').hidden=!priced;
 if(priced)$('policy-table-note').textContent=(override?'Scenario tariff override (all three columns): ':'Effective usage-month tariff table: ')+tableName;
 $('policy-peaks').replaceChildren();$('policy-money').replaceChildren();$('policy-hours').replaceChildren();
 const exact=Boolean(data.exact_values);
 const windows=gpWindowsByLpar(exact?exactSeries():initial,exact);
 const replay=gpWindowsByLpar(exact?exactSeries(plan):after,exact);
 const indices=planningPolicy.endpoint_months.flatMap((value,index)=>value===month.usage?[index]:[]);
 const selected=Number($('policy-scope').value);
 data.products.groups.forEach((g,number)=>{
  const rows=indices.map(index=>planWindow(g,index,windows,replay,exact));
  const before=policyPeak(rows,'reference',exact), baseline=policyPeak(rows,'baseline',exact), scenario=policyPeak(rows,'scenario',exact);
  const name=g.cpc+' / '+g.product;
  row($('policy-peaks'),[name,estimateText(before),estimateText(baseline),estimateText(scenario),
     utcTies(before),utcTies(baseline),utcTies(scenario),summarizeScope(before,baseline,rows)]);
  if(priced)policyMoney(g,month.usage,tableName,before,baseline,scenario);
  if(number!==selected||!$('policy-details').open)return;
  for(const {index,raw,rule,reference,baseline,scenario} of rows){
   const explain=[policyStatus[rule.status]];
   if(rule.rules)explain.push('rules '+rule.rules.join(', '));
   if(rule.withheld?.length&&baseline.status!=='missing_workload')explain.push('withheld '+rule.withheld.join(', '));
   row($('policy-hours'),[
      (rule.status==='unknown_clock'?'Unverified: ':'')+planningPolicy.endpoint_hours_local[index].replace('T',' '),
      ends(index),raw===null?'Unknown':raw.join(', ')||'None active',
      recordText(reference),recordText(baseline),recordText(scenario),explain.join(' · '),
   ]);
  }
 });
}
