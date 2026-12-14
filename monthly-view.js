$('monthExclusionNote').hidden=!hasExclusions;
const monthlyReports=d.monthly ?? [];
const hasAdjustments=Boolean(d.monthly_adjustment_basis);
$('monthGrossNote').hidden=!hasAdjustments;
const monthlyLocales=['en-US','fr-FR'];
let monthlyLocation='monthly';
const monthlyLocale=()=>$('monthLocale').value;
function monthNumber(value){
 const locale=monthlyLocale();
 if(!locale||value==null)return value;
 // Group decimal strings without converting an amount to a binary float or rounding its scale.
 const match=/^([+-]?)(\d+)(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/.exec(String(value));
 if(!match)return value;
 const [,sign,whole,fraction='',exponent='0']=match;
 const french=locale==='fr-FR', group=french?'\u202f':',', decimal=french?',':'.';
 const grouping=text=>text.replace(/\B(?=(?:\d{3})+(?!\d))/g,group);
 const shift=Number(exponent), digits=whole+fraction, point=whole.length+shift;
 // Preserve unusual scientific amounts without expanding arbitrarily many zeroes.
 if(Math.abs(shift)+digits.length>10000)return sign+grouping(whole)+(fraction?decimal+fraction:'')+'E'+exponent;
 const integer=point<=0?'0':digits.slice(0,point).padEnd(point,'0').replace(/^0+(?=\d)/,'');
 const rest=point<0?'0'.repeat(-point)+digits:digits.slice(point);
 return sign+grouping(integer)+(rest?decimal+rest:'');
}
function monthMoney(value,currency){
 if(!monthlyLocale()||value==null)return value;
 const amount=monthNumber(value);
 return monthlyLocale()==='fr-FR'?amount+'\u00a0'+currency:currency+'\u00a0'+amount;
}
function monthStamp(value,{utc=false}={}){
 if(value==null)return null;
 const locale=monthlyLocale();
 if(!locale)return utc?String(value):stamp(value);
 // These are recorded clock components, not dates in the browser's host time zone.
 const parts=/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(Z|[+-]\d{2}:\d{2})?$/.exec(value);
 if(!parts)return stamp(value);
 const [,year,month,day,hour,minute,second,offset]=parts;
 const clock=offset==='Z'||offset==='+00:00'?'UTC':offset??(utc?'UTC':'site local');
 return locale==='fr-FR'
   ? day+'/'+month+'/'+year+' '+hour+':'+minute+':'+second+' '+clock
   : month+'/'+day+'/'+year+' '+String(Number(hour)%12||12)+':'+minute+':'+second+(Number(hour)<12?' AM ':' PM ')+clock;
}
function monthlyParams(){return new URLSearchParams(location.hash.split('?')[1] ?? '')}
function restoreMonth(){
 const params=monthlyParams();
 const month=monthlyReports.find(m=>m.usage===params.get('usage')) ?? monthlyReports[0];
 if(!month)return;
 monthlyLocation=location.hash.slice(1)||'monthly';
 $('monthLocale').value=monthlyLocales.includes(params.get('locale'))?params.get('locale'):'';
 options('usageMonth',monthlyReports.map(m=>[m.usage,m.usage]));
 $('usageMonth').value=month.usage;
 const choices=$('monthCpcs');
 choices.replaceChildren(element('legend','Included CPCs'));
 for(const cpc of new Set(month.rows.map(r=>r.cpc))){
   const box=element('input');box.type='checkbox';box.value=cpc;
   box.checked=!params.has('usage') || (!params.has('cpc') && !params.has('empty')) || params.getAll('cpc').includes(cpc);
   const label=element('label');label.append(box,document.createTextNode(cpc));choices.append(label);
 }
 drawMonth();
 if(params.has('product') && month.usage===params.get('usage') && selectedCpcs().length===1){
   const row=month.rows.find(r=>r.cpc===params.get('cpc') && r.product===params.get('product'));
   if(!row)return;
   const key=monthSeriesKey(row);
   for(const id of ['monthPricingScope','monthChartScope','contributorScope','monthSeriesScope']){
     const picker=$(id);
     if(!picker || !Array.from(picker.options).some(option=>option.value===key))continue;
     picker.value=key;
     picker.onchange();
   }
   const peak=row.levels[0]?.[1][0];
   if(peak){
     $('monthSeriesHour').value=peak;
     $('monthSeriesHour').onchange();
   }
   const heading=$(peak?'monthSeriesDetailTitle':'monthPricingBasis');
   heading.tabIndex=-1;
   heading.focus();
   heading.scrollIntoView({block:'center'});
 }
}
function selectedCpcs(){return Array.from($('monthCpcs').querySelectorAll(':checked'),b=>b.value)}
function setMonthlyScope(){
 const params=new URLSearchParams({usage:$('usageMonth').value});
 const choices=selectedCpcs();
 for(const cpc of choices)params.append('cpc',cpc);
 if(!choices.length)params.set('empty','1');
 if(monthlyLocale())params.set('locale',monthlyLocale());
 location.hash='monthly?'+params;
}
function monthSelection(){
 const month=monthlyReports.find(m=>m.usage===$('usageMonth').value);
 const cpcs=selectedCpcs();
 return {month,cpcs,rows:month.rows.filter(r=>cpcs.includes(r.cpc))};
}
function peakFields(r,present){
 const number=present?monthNumber:x=>x;
 return [r.cpc,r.product??'All LPARs',...peakPair(r.levels,0,present),...peakPair(r.levels,1,present),
         number(r.observed)+' / '+number(r.expected),...(hasExclusions?[r.product==null?null:number(r.excluded)]:[])];
}
const peakHeaders=['CPC','Scope','Peak MSU','Peak hour(s)','Second distinct MSU','Second hour(s)',hasExclusions?'Rankable hours':'Resolved hours',...(hasExclusions?['Excluded hours']:[])];
function monthTable(selection,present=false){
 const {month,rows}=selection;
 if(!month.currency)return {headers:peakHeaders,records:rows.map(row=>peakFields(row,present))};
 const composite=rows.some(row=>row.tariff_basis);
 const pricingFields=['Scenario charge ('+month.currency+')','Average cost/MSU','Incremental cost/MSU','Share of CPC cost (%)','Share of selected cost (%)'];
 const componentFields=composite?['Applied base charge ('+month.currency+')','Tiered usage charge ('+month.currency+')','Tariff basis','Tariff status']:[];
 const headers=[...peakHeaders,...pricingFields,...componentFields];
 const emptyComponents=componentFields.map(()=>null);
 const products=rows.filter(r=>r.product!=null);
 const total=rs=>rs.length && rs.every(r=>r.charge!=null) ? sumValues(rs.map(r=>r.charge)) : null;
 const percent=(charge,denom)=>charge!=null && Number(denom)>0 ? (100*Number(charge)/Number(denom)).toFixed(2) : null;
 const overall=total(products);
 const byCpc=new Map(selection.cpcs.map(c=>[c,total(products.filter(r=>r.cpc===c))]));
 const totalScope=product=>['Selected CPCs',product,...Array(peakHeaders.length-2).fill(null)];
 const money=value=>present?monthMoney(value,month.currency):value;
 const share=(value,denom)=>present?monthNumber(percent(value,denom)):percent(value,denom);
 const records=rows.map(r=>[...peakFields(r,present),money(r.charge),money(r.average),money(r.marginal),
                            share(r.charge,byCpc.get(r.cpc)),null,
                            ...(composite?[money(r.base_charge),money(r.usage_charge),r.tariff_basis,r.tariff_status]:[])]);
 for(const product of new Set(products.map(r=>r.product))){
   const charge=total(products.filter(r=>r.product===product));
   records.push([...totalScope(product),money(charge),null,null,null,share(charge,overall),...emptyComponents]);
 }
 if(products.length)records.push([...totalScope('Total'),money(overall),null,null,null,null,...emptyComponents]);
 return {headers,records};
}
const usagePeriodHeaders=['Usage period basis','Period start (inclusive)','Period end (exclusive)'];
const usageBasis=month=>month.usage_period==='bmc'?'BMC/SCRT usage period (site local)':'Calendar month (site local)';
const usagePeriodFields=month=>[usageBasis(month),month.period_start,month.period_end_exclusive];
const usagePeriodText=month=>usageBasis(month)+' · '+monthStamp(month.period_start)+' inclusive to '+monthStamp(month.period_end_exclusive)+' exclusive';
const gapHeaders=['Missing capacity hours','Unknown activity hours','Outside model hours'];
const gapFields=row=>row?[row.missing_capacity,row.unknown_activity,row.outside_model]:[null,null,null];
function gapNote(row){
 if(!row)return null;
 return gapFields(row).map((count,i)=>count?monthNumber(count)+' '+['missing capacity','unknown activity','outside model'][i]:null)
   .filter(Boolean).join(' · ')||'None';
}
const reductionScope=row=>row.product==null?'CPC total':row.mvm_version?'MVM version (not family)':'Product';
const reductionParts=row=>row.adjustment.components.join(', ')||'None eligible';
function peakPair(levels,i=0,present=false){
 if(!levels[i])return [null,null];
 const [amount,times]=levels[i];
 return [present?monthNumber(amount)+' ['+monthNumber(times.length)+']':amount+' ['+times.length+']',
         times.map(time=>present?monthStamp(time):stamp(time)).join(present&&monthlyLocale()?'; ':', ')];
}
const reductionAtPeak=(row,present)=>row.adjustment.at_adjusted_peak.map(x=>(present?monthStamp(x.hour):stamp(x.hour))+' → '+
                       (present?monthNumber(x.reduction_msu):x.reduction_msu)+' MSU').join(present&&monthlyLocale()?'; ':', ')||null;
const adjustedGapLabels=['missing components','missing capacity','unknown activity','excluded','outside model'];
const adjustedGapCounts=row=>[row.adjustment.missing_component,row.adjustment.missing_capacity,
                               row.adjustment.unknown_activity,row.adjustment.excluded,row.outside_model];
const adjustedGapNote=row=>adjustedGapCounts(row).map((n,i)=>n?monthNumber(n)+' '+adjustedGapLabels[i]:null).filter(Boolean).join(' · ')||'None';
const adjustmentPeakHeaders=['Gross peak MSU','Gross peak hour(s)','Adjusted peak MSU','Adjusted peak hour(s)',
                             'Second distinct adjusted MSU','Second adjusted hour(s)','Same-hour reductions at adjusted peak (MSU)'];
const adjustmentPeakFields=(row,present=false)=>[...peakPair(row.levels,0,present),...peakPair(row.adjustment.levels,0,present),
                                             ...peakPair(row.adjustment.levels,1,present),reductionAtPeak(row,present)];
const adjustmentCsvHeaders=['Imported reduction basis','Reduction scope','Eligible reduction components',...adjustmentPeakHeaders,
 'Adjusted rankable hours','Adjusted expected hours','Adjusted missing component hours','Adjusted missing capacity hours',
 'Adjusted unknown activity hours','Adjusted excluded hours','Adjusted outside model hours'];
function adjustmentCsvFields(row){
 if(!row?.adjustment)return Array(adjustmentCsvHeaders.length).fill(null);
 return [d.monthly_adjustment_basis,reductionScope(row),reductionParts(row),...adjustmentPeakFields(row),
         row.adjustment.rankable,row.expected,...adjustedGapCounts(row)];
}
function drawMonthlyAdjustments(rows){
 const panel=$('monthAdjustmentPanel');
 panel.hidden=!hasAdjustments||!rows.length;
 if(panel.hidden)return;
 $('monthAdjustmentBasis').textContent=d.monthly_adjustment_basis;
 $('monthAdjustmentMvmNote').hidden=!rows.some(row=>row.mvm_version);
 const grid=element('table'),head=grid.createTHead().insertRow(),body=grid.createTBody();
 for(const title of ['CPC','Scope','Reduction scope','Eligible components',...adjustmentPeakHeaders,'Adjusted rankable hours','Adjusted coverage gaps']){
   const cell=element('th',title);cell.scope='col';head.append(cell);
 }
 for(const row of rows){
   const record=[row.cpc,row.product??'All LPARs',reductionScope(row),reductionParts(row),...adjustmentPeakFields(row,true),
                 monthNumber(row.adjustment.rankable)+' / '+monthNumber(row.expected),adjustedGapNote(row)];
   const tr=body.insertRow();
   for(const cell of record)tr.insertCell().textContent=fmt(cell);
 }
 $('monthAdjustmentTable').replaceChildren(grid);
}
function monthlyDecimal(value){
 const [whole, exp='0']=String(value).toLowerCase().split('e');
 const [i,f='']=whole.split('.');
 return [BigInt(i+f), f.length-Number(exp)];
}
function monthlyDifference(after,before){
 const [a,as]=monthlyDecimal(after),[b,bs]=monthlyDecimal(before);
 const scale=Math.max(0,as,bs);
 return [a*10n**BigInt(scale-as)-b*10n**BigInt(scale-bs),scale];
}
function monthlySigned(value,scale=0){
 if(value===0n)return '0';
 const digits=String(value<0n?-value:value).padStart(scale+1,'0');
 const amount=scale?digits.slice(0,-scale)+'.'+digits.slice(-scale).replace(/0+$/,''):digits;
 return (value<0n?'-':'+')+amount.replace(/\.$/,'');
}
function prepareMonthlyComparison(month){
 const names=d.monthly_comparison?.tables??[];
 const prices=d.monthly_comparison?.prices[month.usage];
 const currency=month.currency;
 const selectors=[$('monthPriceA'),$('monthPriceB')];
 $('monthComparison').hidden=!names.length;
 $('monthComparisonResult').replaceChildren();
 const savings=$('monthSavingsResult'),scope=$('monthSavingsScope');
 function reset(){savings.replaceChildren();scope.textContent=''}
 reset();
 selectors.forEach((select,index)=>{
   const previous=select.value;
   options(select.id,names.map(name=>[name,name]));
   select.value=names.includes(previous)?previous:names[index]??'';
   select.onchange=null;
 });
 return row=>{
   if(!names.length)return;
   let scenario=null;
   function compare(){
     reset();
     const [a,b]=selectors.map(select=>select.value);
     const output=$('monthComparisonResult');
     if(a===b){output.textContent='Choose two different tables.';return}
     const charges=prices?.[row.cpc]?.[row.product];
     if(!charges||!Object.hasOwn(charges,a)||!Object.hasOwn(charges,b)){
       output.textContent='Comparison unavailable · '+(row.mvm_version?'Modeled MVM':
         gapNote(row)!=='None'?gapNote(row):'Fully excluded');
       return;
     }
     const left=charges[a],right=charges[b];
     const difference=left.charge!=null&&right.charge!=null?
       monthlySigned(...monthlyDifference(right.charge,left.charge)):null;
     const side=(name,price)=>[name,monthNumber(price.charge??null),price.status??''];
     table(output.id,['Table','Charge ('+currency+')','Status'],
       [side(a,left),side(b,right),['B minus A',monthNumber(difference),difference==null?'Unavailable':'']]);
     if(!scenario)return;
     const {lpar,limit,peak}=scenario;
     if(peak==null){scope.textContent='Missing LPAR evidence';return}
     scope.textContent=[month.usage,row.cpc,row.product,lpar+' ≤ '+monthNumber(limit)+' MSU',
       monthNumber(row.levels[0][0])+' → '+monthNumber(peak)+' MSU',currency].join(' · ');
     function savingsRow(name,price){
       const before=price.charge??null;
       const after=monthlyLimitedCharge({...price,levels:row.levels},peak,true);
       const saved=after==null?null:monthlySigned(...monthlyDifference(before,after)).replace(/^\+/,'');
       return [name,...[before,after,saved].map(monthNumber),price.status??(after==null?'Exact price unavailable':'')];
     }
     table(savings.id,['Table','Observed charge','Limited charge','Savings','Status'],
       [savingsRow(a,left),savingsRow(b,right)]);
   }
   for(const select of selectors)select.onchange=compare;
   compare();
   return value=>{
     scenario=value;
     if(value)compare();else reset();
   };
 };
}
// Use a common decimal scale for MSU and rates. Their product has twice that scale.
function monthlyTariff(row,additional){
 const tiers=row.tier_details??[];
 const peak=row.levels[0][0],fixed=tiers.length?row.base_charge??'0':row.charge;
 const values=[peak,fixed,additional,...tiers.flatMap(t=>[t.lower,t.upper??peak,t.rate])];
 let scale=0;
 for(const value of values){
   const [amount,places]=monthlyDecimal(value);
   if(amount<0n)return null;
   scale=Math.max(scale,places);
 }
 const unit=10n**BigInt(scale);
 const scaled=value=>{
   const [amount,places]=monthlyDecimal(value);
   return amount*10n**BigInt(scale-places);
 };
 const base=scaled(fixed)*unit;
 const bands=tiers.map(t=>({lower:scaled(t.lower),upper:t.upper==null?null:scaled(t.upper),rate:scaled(t.rate)}));
 function charge(usage){
   let total=base;
   for(const {lower,upper,rate} of bands){
     if(usage<=lower)break;
     total+=((upper==null||usage<upper?usage:upper)-lower)*rate;
   }
   return total;
 }
 return {unit,scale,scaled,charge,base};
}
function monthlyTarget(row,ceiling,currency){
 const tariff=monthlyTariff(row,ceiling);
 if(!tariff)return 'Target unavailable for this tariff range.';
 const {unit,scale,scaled,charge,base}=tariff;
 const display=(amount,places)=>monthNumber(monthlySigned(amount,places).replace(/^\+/,''));
 const budget=scaled(ceiling)*unit;
 if(base>budget)return 'No feasible target. Even at 0 MSU the active product costs '+display(base,2*scale)+' '+currency+'.';
 // Nonnegative rates make charge nondecreasing, including flat and zero-rate spans.
 const observed=scaled(row.levels[0][0]);
 let low=0n,high=observed/unit;
 while(low<high){
   const mid=(low+high+1n)/2n;
   if(charge(mid*unit)<=budget)low=mid;
   else high=mid-1n;
 }
 return 'Maximum whole peak '+monthNumber(String(low))+' MSU · Reduction from observed peak '+
   display(observed-low*unit,scale)+' MSU · Scenario charge '+display(charge(low*unit),2*scale)+' '+currency;
}
function prepareMonthlyTarget(month,row){
 const input=$('monthCeiling'),output=$('monthTargetResult');
 $('monthTargetCurrency').textContent=month.currency;
 input.disabled=!row.target_available;
 input.oninput=()=>{
   const value=input.value.trim();
   output.textContent=input.disabled?'Target unavailable. Select an active product with complete measured usage and an exact effective price.':
     !value?'':value.length>128||!/^\d+(?:\.\d+)?$/.test(value)?'Enter a nonnegative decimal using a point (up to 128 characters).':
     monthlyTarget(row,value,month.currency);
 };
 input.oninput();
}
// Match analyze.py's ordered Decimal sums. The published product mean may
// already be rounded, so subtracting a contribution can cross a tier boundary.
function monthlyLimitedSum(h,members,lpar,limit){
 const terms=[];
 let scale=0;
 for(const name of members){
   const reading=name===lpar?limit:monthSeriesOwn(h.lpar_means,name);
   if(reading==null)return null;
   const term=monthlyDecimal(reading);
   terms.push(term);
   scale=Math.max(scale,term[1]);
 }
 let total=0n;
 for(const [amount,places] of terms){
   const sum=total+amount*10n**BigInt(scale-places);
   const unit=10n**BigInt(Math.max(0,String(sum).length-28));
   const remainder=sum%unit,lower=sum-remainder;
   const up=2n*remainder>unit||(2n*remainder===unit&&lower/unit%2n===1n);
   total=up?lower+unit:lower;
 }
 return monthlySigned(total,scale).replace(/^\+/,'');
}
function monthlyLimitedPeak(hours,product,lpar,limit){
 let peak=null;
 for(const h of hours){
   const measured=monthSeriesOwn(h.product_means,product);
   if(!h.complete||measured==null)continue;
   const members=eligibleMembers(h,product);
   if(!members)return null;
   let value=measured;
   if(members.includes(lpar)){
     const contribution=monthSeriesOwn(h.lpar_means,lpar);
     if(contribution==null)return null;
     if(monthlyDifference(contribution,limit)[0]>0n){
       value=monthlyLimitedSum(h,members,lpar,limit);
       if(value==null)return null;
     }
   }
   if(peak==null||monthlyDifference(value,peak)[0]>0n)peak=value;
 }
 return peak;
}
function monthlyLimitedCharge(row,peak,exact){
 const before=row.charge??null;
 let after=null;
 if(peak!=null&&before!=null){
   if(monthlyDifference(peak,row.levels[0][0])[0]===0n)after=before;
   else if(exact){
     const tariff=monthlyTariff(row,peak);
     if(tariff)after=monthlySigned(tariff.charge(tariff.scaled(peak)),2*tariff.scale).replace(/^\+/,'');
   }
 }
 return after;
}
function monthlyImpactRow(row,peak){
 const before=row.charge??null,after=monthlyLimitedCharge(row,peak,row.target_available);
 const change=after==null?null:monthlySigned(...monthlyDifference(after,before));
 const status=row.mvm_version?'Modeled MVM':gapFields(row).some(Boolean)?
   'Incomplete usage evidence':!row.levels.length?'Fully excluded':peak==null?'Missing LPAR evidence':
   before==null?row.tariff_status??'No tariff in this table':after==null?'Exact price unavailable':'';
 return [row.product,...[row.levels[0]?.[0],peak,before,after,change].map(monthNumber),status];
}
function prepareMonthlyImpact(month,products,selected,updateSavings){
 const cpc=selected?.cpc;
 const form=$('monthImpactForm'),lpar=$('monthImpactLpar'),input=$('monthImpactLimit');
 const status=$('monthImpactStatus'),output=$('monthImpactResult'),run=$('monthImpactRun');
 function clear(){status.textContent='';output.replaceChildren();updateSavings?.(null)}
 clear();
 if(!cpc){run.onclick=null;return}
 const hours=monthSeriesHours(month,cpc);
 const names=[...new Set(hours.flatMap(h=>Object.keys(h.lpar_means)))].sort();
 const previous=lpar.value;
 options(lpar.id,names.map(name=>[name,name]));
 if(form.dataset.cpc!==cpc)input.value='';
 else if(names.includes(previous))lpar.value=previous;
 form.dataset.cpc=cpc;
 form.oninput=clear;
 form.onchange=clear;
 input.onkeydown=event=>{if(event.key==='Enter')run.click()};
 run.onclick=()=>{
   clear();
   const limit=input.value.trim();
   if(!lpar.value){status.textContent='No LPAR observations for this CPC.';return}
   if(limit.length>128||!/^\d+(?:\.\d+)?$/.test(limit)||limit.replace('.','').replace(/^0+|0+$/g,'').length>28){
     status.textContent='Enter a nonnegative decimal using a point (up to 28 significant digits and 128 characters).';return;
   }
   status.textContent=[month.usage,cpc,lpar.value,monthNumber(limit)+' MSU',month.cost_table,month.currency].join(' · ');
   table(output.id,['Product','Observed peak (MSU)','Limited peak (MSU)','Current charge','Limited charge','Change','Unavailable reason'],
     products.filter(r=>r.cpc===cpc).map(r=>{
       const peak=monthlyLimitedPeak(hours,r.product,lpar.value,limit);
       if(r===selected)updateSavings?.({lpar:lpar.value,limit,peak});
       return monthlyImpactRow(r,peak);
     }));
 };
}
function drawMonthlyPricing(month,rows){
 const products=month.currency?rows.filter(r=>r.product!=null):[];
 const picker=$('monthPricingScope'),previous=picker.value;
 const key=r=>JSON.stringify([r.cpc,r.product]);
 options('monthPricingScope',products.map(r=>[key(r),r.cpc+' / '+r.product]));
 $('monthPricing').hidden=!products.length;
 $('monthPricingTiers').replaceChildren();
 $('monthPricingBasis').textContent=$('monthPricingTotal').textContent='';
 const compare=prepareMonthlyComparison(month);
 if(!products.length){picker.onchange=null;prepareMonthlyImpact(month,products,null);return}
 if(products.some(r=>key(r)===previous))picker.value=previous;
 function show(){
   const row=products[picker.selectedIndex];
   const updateSavings=compare(row);
   prepareMonthlyTarget(month,row);
   prepareMonthlyImpact(month,products,row,updateSavings);
   const {cpc,product,levels,tier_details:tiers}=row;
   const peak=levels.length?'Observed peak '+monthNumber(levels[0][0])+' MSU':'No observed peak';
   $('monthPricingBasis').textContent=[month.usage,cpc,product,month.cost_table,peak,row.tariff_status].filter(Boolean).join(' · ');
   const total=$('monthPricingTotal');
   $('monthPricingTiers').replaceChildren();
   if(row.charge==null){
     const reason=row.tariff_status?'':row.mvm_version?'Modeled MVM':
       gapNote(row)!=='None'?gapNote(row):!levels.length?'Fully excluded':'No tariff in this table';
     total.textContent='Charge unavailable'+(reason?' · '+reason:'');
     return;
   }
   const money=value=>monthlyLocale()?monthMoney(value,month.currency):value+' '+month.currency;
   const parts=[];
   if(tiers){
     table('monthPricingTiers',['From MSU (exclusive)','To MSU (inclusive)','Charged MSU','Rate per MSU ('+month.currency+')','Amount ('+month.currency+')'],
       tiers.map(t=>[monthNumber(t.lower),t.upper==null?'No limit':monthNumber(t.upper),monthNumber(t.quantity),monthNumber(t.rate),monthNumber(t.charge)]));
     if(row.base_charge!=null)parts.push('Applied base '+money(row.base_charge));
     parts.push('Tiered usage '+money(row.usage_charge??row.charge));
   }else parts.push('Flat fee');
   parts.push('Total '+money(row.charge));
   total.textContent=parts.join(' · ');
 }
 picker.onchange=show;
 show();
}
function drawMonth(){
 const {month,cpcs,rows}=monthSelection();
 monthChartOptions(rows);@@CONTAINER_PEAK_REFRESH@@
 drawMonthlyCpcSeries(month,rows);
 drawMonthlySeries(month,rows);
 if(typeof drawMonthlyContributors==="function")drawMonthlyContributors(month,rows);
 drawMonthlyAdjustments(rows);
 drawMonthlyPricing(month,rows);
 $('monthTitle').textContent='Usage month '+month.usage;
 $('monthPeriod').textContent=usagePeriodText(month);
 const composite=Boolean(month.currency&&rows.some(row=>row.tariff_basis));
 $('monthCompositeNote').hidden=!month.currency||!rows.some(row=>row.tariff_basis==='Fixed base plus tiered usage');
 $('monthFormatNote').hidden=!monthlyLocale();
 $('monthFormatNote').textContent='Reporting format '+monthlyLocale()+' · same site clock, currency and amounts · summary CSV stays canonical.';
 if(typeof drawMvm==='function')drawMvm(month,cpcs,rows);
 if(typeof drawPricingPlex==='function')drawPricingPlex(month,cpcs);
 $('monthScope').textContent='Billing month '+(month.billing??'unspecified')+' · CPCs: '+(cpcs.join(', ')||'none')+(month.cost_table?' · Cost table: '+month.cost_table:'');
 const root=$('monthReport');root.replaceChildren();
 if(!rows.length){root.append(element('p','Select at least one CPC.'));return}
 const grid=element('table'),head=grid.createTHead().insertRow(),body=grid.createTBody();
 const {headers,records}=monthTable({month,cpcs,rows},true);
 grid.classList.toggle('monthlyComposite',composite);
 for(const title of [...headers,'Unresolved or outside model']){
   const cell=element('th',title);cell.scope='col';
   if(/^(Scenario charge|Average cost|Incremental cost|Applied base charge|Tiered usage charge)/.test(title))cell.className='printMonthMoney';
   if(title===peakHeaders[3]||title===peakHeaders[5])cell.className='printMonthTime';
   head.append(cell);
 }
 records.forEach((fields,index)=>{
   const row=body.insertRow();
   for(const cell of [...fields,gapNote(rows[index])])row.insertCell().textContent=fmt(cell);
 });
 root.append(grid);
}
$('usageMonth').onchange=setMonthlyScope;
$('monthCpcs').onchange=setMonthlyScope;
$('monthLocale').onchange=setMonthlyScope;
function monthCsv(){
 const selection=monthSelection();
 const {month}=selection;
 const {headers,records}=monthTable(selection);
 const prefix=['Usage month','Billing month','Clock basis',...(hasExclusions?['Peak basis']:[])];
 if(month.cost_table)prefix.push('Cost table');
 const hasGrossPrices=Boolean(hasAdjustments&&month.currency);
 const priceBasis='Gross before imported reductions; no adjusted pricing';
 downloadCsv([...prefix,...headers,...usagePeriodHeaders,...gapHeaders,...(hasAdjustments?adjustmentCsvHeaders:[]),
              ...(hasGrossPrices?['Scenario charge basis']:[])],
   records.map((fields,index)=>[month.usage,month.billing,'Site local',
      ...(hasExclusions?[fields[6]==null?null:(fields[7]==null?'Raw CPC mean LAC':'Product R4HA with modeled EXCLUDE89')]:[]),
      ...(month.cost_table?[month.cost_table]:[]),...fields,...usagePeriodFields(month),...gapFields(selection.rows[index]),
      ...(hasAdjustments?adjustmentCsvFields(selection.rows[index]):[]),...(hasGrossPrices?[priceBasis]:[])]),
             'mlc-summary-'+month.usage+'.csv');
}
function monthChartOptions(rows){
 const available=rows.filter(r=>r.product!=null && r.levels.length);
 $('monthCsv').disabled=$('monthPdf').disabled=!rows.length;
 $('monthChartPanel').hidden=!available.length;
 if(!available.length)return;
 const select=$('monthChartScope'), saved=select.value;
 const key=r=>JSON.stringify([r.cpc,r.product]);
 options('monthChartScope',available.map(r=>[key(r),r.cpc+' · '+r.product]));
 if(available.some(r=>key(r)===saved))select.value=saved;
 const paint=()=>{
   const r=available.find(r=>key(r)===select.value);
   const [total,times]=r.levels[0];
   const h=d.hours.find(h=>h.cpc===r.cpc && h.hour===times[0]);
   const members=eligibleMembers(h,r.product) ?? [];
   const title=r.cpc+' · '+r.product+' · '+monthStamp(times[0])+' · '+monthNumber(total)+(hasExclusions?' eligible MSU':' MSU');
   $('monthChartTitle').textContent=title;
   const canvas=$('monthChart');canvas.height=96+32*members.length;
   const ctx=canvas.getContext('2d');
   ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,canvas.height);
   ctx.fillStyle='#122b3b';ctx.font='18px system-ui';ctx.fillText(title,16,30,928);
   ctx.font='15px system-ui';
   if(!members.length)ctx.fillText('No observed contributors',16,65);
   members.forEach((lpar,i)=>{
     const value=h.lpar_means[lpar],share=Number(total)>0 ? Number(value)/Number(total) : null;
     const y=62+32*i;
     ctx.fillStyle='#122b3b';ctx.fillText(lpar,16,y,160);
     ctx.fillStyle='#00746c';ctx.fillRect(180,y-15,480*(share??0),17);
     ctx.fillStyle='#122b3b';ctx.fillText(monthNumber(value)+' MSU · '+(share==null?'—':monthNumber((100*share).toFixed(2))+'%'),680,y,250);
   });
 };
 $('monthChartScope').onchange=paint;paint();
}
$('monthCsv').onclick=monthCsv;
$('monthPdf').onclick=()=>{document.body.classList.add('printMonthly');window.print()};
window.addEventListener('afterprint',()=>document.body.classList.remove('printMonthly'));
for(const [id,format] of [['monthPng','png'],['monthJpeg','jpeg']]){
 $(id).onclick=()=>{
   const link=element('a');
   link.href=$('monthChart').toDataURL('image/'+format);
   link.download='first-peak-'+$('usageMonth').value+'.'+format;
   link.click();
 };
}
