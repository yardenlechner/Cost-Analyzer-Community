/* Compare ordinary monthly MSU candidates; do not recompute or aggregate the peaks. */
const contributorIdentity = new Map((d.contributor_evidence?.identities ?? []).map(
 ([month,cpc,lpar,machines,partitions,unnamed])=>[JSON.stringify([month,cpc,lpar]),{machines,partitions,unnamed}]));
const contributorMachineAliases = new Map();
for(const [month,cpc,,machines] of d.contributor_evidence?.identities ?? []){
 for(const machine of machines){
   const key=JSON.stringify([month,machine]);
   if(!contributorMachineAliases.has(key))contributorMachineAliases.set(key,new Set());
   contributorMachineAliases.get(key).add(cpc);
 }
}
const contributorClockConflicts = new Map((d.contributor_evidence?.clock_conflicts ?? []).map(
 ([month,cpc,times])=>[JSON.stringify([month,cpc]),times]));
const contributorHours = new Map(d.hours.map(point=>[JSON.stringify([point.cpc,point.hour]),point]));
const contributorHeaders = ['LPAR','Reference evidence','Reference MSU','Reference rank',
 'Compared evidence','Compared MSU','Compared rank','MSU change','Rank move','Reference native evidence','Compared native evidence'];
const contributorStatus = {observed:'Measured eligible',inactive:'Known inactive',excluded:'Modeled excluded',
 noPeak:'No observed product peak',unknown:'Unavailable'};

function contributorSort(left,right){
 const [delta]=monthlyDifference(left,right);
 return delta>0n?-1:delta<0n?1:0;
}
function contributorEndpoint(row,hour,roster){
 const point=contributorHours.get(JSON.stringify([row?.cpc,hour]));
 const active=point?.active_product_lpars?.[row?.product];
 const eligible=eligibleMembers(point,row?.product);
 const measured=new Map(eligible?.map(lpar=>[lpar,point.lpar_means[lpar]]) ?? []);
 const ranks=new Map();
 let previous,rank=0;
 [...measured].filter(([,value])=>value!=null).sort((a,b)=>contributorSort(a[1],b[1])).forEach(([lpar,value],index)=>{
   if(previous==null||contributorSort(value,previous))rank=index+1;
   ranks.set(lpar,rank);
   previous=value;
 });
 return {eligible,values:new Map(roster.map(lpar=>{
   const value=measured.get(lpar) ?? null;
   const status=!hour?'noPeak':value!=null?'observed':
       Array.isArray(eligible)&&measured.has(lpar)?'unknown':
       Array.isArray(active)?(active.includes(lpar)?'excluded':'inactive'):'unknown';
   return [lpar,{status,value,rank:ranks.get(lpar) ?? null}];
 }))};
}
function contributorScopeEvidence(ref,comp,cpc,roster){
 const monthMachines=[new Set(),new Set()], cpcMachines=new Set();
 const slots=new Map(), names=new Map();
 let missing=false, conflict=false;
 for(const lpar of roster){
   const a=contributorIdentity.get(JSON.stringify([ref,cpc,lpar]));
   const b=contributorIdentity.get(JSON.stringify([comp,cpc,lpar]));
   const fullNative=new Set(), partNumber=new Set(), partName=new Set();
   [a,b].forEach((e,i)=>{
     if(e?.machines.length!==1||e?.partitions.length!==1||e?.unnamed)missing=true;
     for(const machine of e?.machines ?? []){
       monthMachines[i].add(machine);
       cpcMachines.add(machine);
       if(contributorMachineAliases.get(JSON.stringify([[ref,comp][i],machine]))?.size>1)conflict=true;
     }
     const thisSlot=new Set(), thisName=new Set();
     for(const [machine,part,name] of e?.partitions ?? []){
       if(machine)fullNative.add(JSON.stringify([machine,part,name]));
       partNumber.add(part);partName.add(name);
       thisSlot.add(part);thisName.add(name);
     }
     for(const slot of thisSlot){
       if(slots.has(slot)&&slots.get(slot)!==lpar)conflict=true;
       slots.set(slot,lpar);
     }
     for(const name of thisName){
       if(names.has(name)&&names.get(name)!==lpar)conflict=true;
       names.set(name,lpar);
     }
   });
   if(fullNative.size>1||partNumber.size>1||partName.size>1)conflict=true;
 }
 if(cpcMachines.size>1||monthMachines.some(m=>m.size>1))conflict=true;
 if(conflict)return {conflict,label:'Conflicting native CPC/LPAR identity'};
 return {conflict,label:missing?'Model CPC/LPAR aliases only (native identity incomplete)':'Model CPC/LPAR aliases corroborated by native identity'};
}
function contributorCsvCell(value,trusted=false){
 let text=String(value??'');
 if(!trusted&&(/^[\s\uFEFF]*[=+@-]|^[\t\r\n]/).test(text))text="'"+text;
 return '"'+text.replaceAll('"','""')+'"';
}
function drawMonthlyContributors(month,rows){
 const available=rows.filter(row=>row.product!=null);
 const scope=$('contributorScope'), ref=$('contributorReferenceMonth'), comp=$('contributorComparedMonth');
 options(comp.id,monthlyReports.map(m=>[m.usage,m.usage]));
 comp.value=month.usage;
 comp.onchange=()=>{$('usageMonth').value=comp.value;setMonthlyScope();};
 const key=row=>JSON.stringify([row.cpc,row.product]);
 const previousScope=scope.value, previousRef=ref.value;
 options(scope.id,available.map(row=>[key(row),row.cpc+' · '+row.product]));
 if(available.some(row=>key(row)===previousScope))scope.value=previousScope;
 const months=monthlyReports.filter(m=>m.usage!==month.usage);
 options(ref.id,[['','Select a reference month'],...months.map(m=>[m.usage,m.usage])]);
 ref.value=months.some(m=>m.usage===previousRef)?previousRef:months.filter(m=>m.usage<month.usage).at(-1)?.usage ?? '';
 const rerender=()=>{
   const selected=available.find(row=>key(row)===scope.value);
   const referenceMonth=months.find(m=>m.usage===ref.value);
   const reference=referenceMonth?.rows.find(row=>key(row)===scope.value);
   const selections=[['contributorReferenceHour',reference],['contributorComparedHour',selected]];
   for(const [id,row] of selections){
     const select=$(id), old=select.value;
     const times=row?.levels?.[0]?.[1] ?? [];
     options(id,times.map(hour=>[hour,monthStamp(hour)]));
     if(times.includes(old))select.value=old;
     select.disabled=times.length<2;
   }
   renderMonthlyContributorPair(month,selected,referenceMonth,reference);
 };
 scope.onchange=ref.onchange=rerender;
 $('contributorReferenceHour').onchange=$('contributorComparedHour').onchange=()=>
   renderMonthlyContributorPair(month,available.find(row=>key(row)===scope.value),months.find(m=>m.usage===ref.value),
     months.find(m=>m.usage===ref.value)?.rows.find(row=>key(row)===scope.value));
 rerender();
}
function renderMonthlyContributorPair(month,selected,referenceMonth,reference){
 const csv=$('contributorCsv'), grid=$('contributorRows');
 const currHour=$('contributorComparedHour').value, refHour=$('contributorReferenceHour').value;
 const status=$('contributorStatus');
 const formatScope=(role,m,row,hour)=>{
   if(!m)return role+' usage month: not selected';
   const count=row?monthNumber(row.observed)+'/'+monthNumber(row.expected)+' rankable hours · '+
     monthNumber(row.excluded ?? 0)+' fully excluded · '+monthNumber(row.missing_capacity)+' missing capacity · '+
     monthNumber(row.unknown_activity)+' unknown activity · '+monthNumber(row.outside_model)+' outside model':'scope unavailable';
   const top=row?.levels?.[0];
   const peak=top ? monthNumber(top[0])+' MSU at '+monthStamp(hour)+' ('+top[1].length+' tied hour'+(top[1].length===1?'':'s')+')':'no observed peak';
   return role+' '+m.usage+' · '+usagePeriodText(m)+' · '+count+' · '+peak+
     (row?.mvm_version?' · Standalone MVM version, not the family':'');
 };
 $('contributorComparedScope').textContent=formatScope('Compared',month,selected,currHour);
 $('contributorReferenceScope').textContent=formatScope('Reference',referenceMonth,reference,refHour);
 csv.disabled=!selected||!referenceMonth;
 grid.replaceChildren();
 if(csv.disabled){
   status.textContent=selected?'Select a reference usage month.':'Select a CPC with a configured product.';
   return;
 }
 const {cpc,product}=selected;
 const nativeRoster=d.contributor_roster?.[cpc];
 const roster=Array.isArray(nativeRoster)?nativeRoster:
   [...new Set(d.hours.filter(point=>point.cpc===cpc).flatMap(point=>Object.keys(point.lpar_means))
     .concat(d.missing.filter(point=>point.cpc===cpc).map(point=>point.lpar)))];
 const before=contributorEndpoint(reference,refHour,roster),after=contributorEndpoint(selected,currHour,roster);
 const comparisonRoster=[...new Set([...(before.eligible ?? []),...(after.eligible ?? [])])];
 const identity=contributorScopeEvidence(referenceMonth.usage,month.usage,cpc,roster);
 const conflicts=[referenceMonth.usage,month.usage].flatMap(usage=>contributorClockConflicts.get(JSON.stringify([usage,cpc])) ?? []);
 const complete=row=>row&&row.observed+(row.excluded ?? 0)===row.expected;
 const why=[];
 if(!reference)why.push('requested CPC/product not available in both months');
 else if(!complete(reference)||!complete(selected))why.push('incomplete usage-month evidence');
 if(!currHour||!refHour)why.push('observed product peak not available in both months');
 if(before.eligible&&after.eligible){
   if(!comparisonRoster.length)why.push('both peak hours have no eligible LPARs');
   else if(before.eligible.length!==comparisonRoster.length||after.eligible.length!==comparisonRoster.length)
     why.push('selected peak hours have different eligible LPARs');
 }else if(currHour&&refHour)why.push('selected peak membership unavailable');
 if(conflicts.length)why.push('conflicting recorded writer clocks ('+conflicts.length+' affected site hours)');
 if(identity.conflict)why.push('conflicting recorded native CPC/LPAR identity');
 const comparable=why.length===0;
 const conclusion=comparable?'Comparable peak contributions':'Change withheld: '+why.join('; ')+'. Observed sides are shown separately';
 status.textContent=conclusion+' · '+identity.label+'.';
 const items=[...roster].sort((a,b)=>
   (after.values.get(a).rank ?? Infinity)-(after.values.get(b).rank ?? Infinity) ||
   (before.values.get(a).rank ?? Infinity)-(before.values.get(b).rank ?? Infinity) || a.localeCompare(b));
 const values=items.map(lpar=>{
   const a=before.values.get(lpar),b=after.values.get(lpar);
   const both=comparable&&a.value!=null&&b.value!=null;
   const native=(usage)=>{
     const e=contributorIdentity.get(JSON.stringify([usage,cpc,lpar]));
     if(!e||!e.machines.length&&!e.partitions.length)return null;
     return [...e.machines,...e.partitions.map(([,part,name])=>'partition '+part+' '+name),
           ...(e.unnamed?['incomplete native evidence']:[])].join(' · ');
   };
   return [lpar,contributorStatus[a.status],a.value,a.rank,contributorStatus[b.status],b.value,b.rank,
      both?monthlySigned(...monthlyDifference(b.value,a.value)):null,
      both?monthlySigned(BigInt(a.rank-b.rank)):null,native(referenceMonth.usage),native(month.usage)];
 });
 table(grid.id,contributorHeaders,values.map(row=>row.map((value,i)=>[2,3,5,6,7,8].includes(i)?monthNumber(value):value)),
   'No modeled LPARs in this scope.');
 csv.onclick=()=>{
   const prefix=['Product','CPC','Usage period','Reference usage month','Reference billing month',
     'Reference window start','Reference window end exclusive','Reference peak hour','Reference peak MSU','Reference tied peak hours',
     'Reference rankable hours','Reference expected hours','Reference fully excluded hours','Reference missing capacity hours',
     'Reference unknown activity hours','Reference outside model hours',
     'Compared usage month','Compared billing month','Compared window start','Compared window end exclusive',
     'Compared peak hour','Compared peak MSU','Compared tied peak hours','Compared rankable hours','Compared expected hours',
     'Compared fully excluded hours','Compared missing capacity hours','Compared unknown activity hours','Compared outside model hours',
     'Comparison status','Identity evidence','Peak basis','Reference product treatment','Compared product treatment'];
   const fields=(m,r,hour)=>[m.usage,m.billing,m.period_start,m.period_end_exclusive,hour,r?.levels?.[0]?.[0],
     r?.levels?.[0]?.[1]?.length,r?.observed,r?.expected,r?(r.excluded ?? 0):null,r?.missing_capacity,r?.unknown_activity,r?.outside_model];
   const context=[product,cpc,month.usage_period,...fields(referenceMonth,reference,refHour),
     ...fields(month,selected,currHour),conclusion,identity.label,
     'Site local gross product MSU before imported reductions; modeled EXCLUDE89 applies where configured',
     reference?.mvm_version?'Standalone MVM version, not the family':null,
     selected.mvm_version?'Standalone MVM version, not the family':null];
   const all=values.map(row=>[...context,...row].map((value,i)=>contributorCsvCell(value,i>=prefix.length&&[2,3,5,6,7,8].includes(i-prefix.length))).join(','));
   downloadCsvText([prefix.concat(contributorHeaders).map(value=>contributorCsvCell(value)).join(','),...all].join('\r\n')+'\r\n',
     'monthly-peak-contributors-'+referenceMonth.usage+'-to-'+month.usage+'.csv');
 };
}
