// Monthly projection of the existing hourly evidence. Visibility does not form a new product scope.
const monthSeriesChoices=new Map();
const monthCpcSeriesChoices=new Map();
const monthSeriesColors=['#00746c','#a63d00','#6046a1','#852e4f','#235baf','#675611'];
const monthSeriesStatus={missing_capacity:'Missing capacity',fully_excluded:'Fully excluded',
 unknown_activity:'Unknown activity',partially_excluded:'Partially excluded',known_inactive:'Known inactive',observed:'Observed',
 inactive:'Inactive',active_eligible:'Active and eligible',excluded:'Active, excluded'};
const monthSeriesKey=row=>JSON.stringify([row.cpc,row.product]);
const monthSeriesOwn=(record,key)=>record && Object.hasOwn(record,key)?record[key]:null;
const monthSeriesSvg=(tag,attrs={},value=null)=>{
 const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
 for(const [key,v] of Object.entries(attrs))node.setAttribute(key,v);
 if(value!==null)node.textContent=value;
 return node;
};
function monthSeriesPoint(h,product){
 const decision=decisionFor(h,product);
 const eligible=monthSeriesOwn(h.product_means,product);
 const raw=decision?decision.raw_product_msu:eligible;
 const active=monthSeriesOwn(h.active_product_lpars,product);
 const members=eligibleMembers(h,product);
 const status=!h.complete?'missing_capacity':decision?.status==='excluded'?'fully_excluded':
   eligible==null?'unknown_activity':decision?.status==='partial'?'partially_excluded':
   active?.length===0?'known_inactive':'observed';
 return {h,raw,eligible,active,members,status};
}
const monthSeriesHours=(month,cpc)=>d.hours.filter(h=>h.cpc===cpc && h.hour>=month.period_start && h.hour<month.period_end_exclusive)
 .sort((a,b)=>a.hour.localeCompare(b.hour));
const monthSeriesRanks=row=>row.levels.map(([,hours])=>new Set(hours));
function monthSeriesPeak(ranks,hour,first,second){
 return ranks[0]?.has(hour)?first:ranks[1]?.has(hour)?second:null;
}
function monthSeriesHour(id,context,points,preferred,annotate){
 const select=$(id), was=select.value;
 const times=points.map(p=>p.h.hour);
 options(id,times.map(t=>{const note=annotate(t);return [t,monthStamp(t)+(note?' · '+note:'')]}));
 const state=JSON.stringify(context);
 select.value=select.dataset.context===state && times.includes(was)?was:
   (preferred ?? points.find(p=>p.raw!=null)?.h.hour ?? times[0] ?? '');
 select.dataset.context=state;
 return select;
}
function monthSeriesChecks(fieldset,legend,items,chosen,paint){
 fieldset.replaceChildren(element('legend',legend));
 for(const name of items){
   const checkbox=element('input');checkbox.type='checkbox';checkbox.value=name;
   checkbox.checked=chosen.has(name);
   const label=element('label');label.append(checkbox,document.createTextNode(name));
   checkbox.onchange=()=>{
     if(checkbox.checked)chosen.add(name);else chosen.delete(name);
     paint();
   };
   fieldset.append(label);
 }
}
function monthSeriesDetailTotals(id,fields){
 const totals=$(id);
 totals.replaceChildren();
 for(const [title,value] of fields)totals.append(element('dt',title),element('dd',fmt(value)));
}
function monthSeriesRange(id,observed,expected){
 $(id).textContent=monthNumber(observed)+' of '+monthNumber(expected)+
   ' site hours are inside the modeled window. Missing or ineligible points leave gaps. Exact amounts appear below.';
}
const monthSeriesAffected=p=>p.status==='partially_excluded'||p.status==='fully_excluded';
function monthLparSeriesEvidence(point,lpar){
 const active=point.active?.includes(lpar), eligible=point.members?.includes(lpar);
 const raw=active?monthSeriesOwn(point.h.lpar_means,lpar):null;
 return {raw,eligible:eligible?raw:null,
   status:point.active==null?point.status:!active?'inactive':eligible?'active_eligible':'excluded'};
}
function drawMonthlyCpcSeries(month,rows){
 const panel=$('monthCpcSeriesPanel');
 const available=rows.filter(r=>r.product==null);
 panel.hidden=!available.length;
 if(panel.hidden)return;
 const scope=$('monthCpcSeriesScope'), previous=scope.value;
 options('monthCpcSeriesScope',available.map(row=>[row.cpc,row.cpc]));
 if(available.some(row=>row.cpc===previous))scope.value=previous;
 scope.onchange=()=>{
   const row=available.find(r=>r.cpc===scope.value), cpc=row.cpc;
   const products=rows.filter(r=>r.product!=null&&r.cpc===cpc);
   const names=products.map(r=>r.product);
   const points=monthSeriesHours(month,cpc).map(h=>({h,
     raw:h.complete?sumValues(Object.values(h.lpar_means)):null,
     products:new Map(names.map(name=>[name,monthSeriesPoint(h,name)]))}));
   const chosen=monthCpcSeriesChoices.get(cpc) ?? new Set(names.slice(0,2));
   monthCpcSeriesChoices.set(cpc,chosen);
   const ranks=monthSeriesRanks(row), productRanks=products.map(monthSeriesRanks);
   const hourSelect=monthSeriesHour('monthCpcSeriesHour',[month.usage,cpc],points,row.levels[0]?.[1][0],
     t=>monthSeriesPeak(ranks,t,'First raw CPC peak','Second distinct raw CPC peak'));
   monthSeriesRange('monthCpcSeriesRange',points.length,row.expected);
   const series=[{key:'cpc_raw',kind:'cpc_raw',name:'Raw CPC total',color:'#153e5a',width:4,
     value:p=>p.raw,status:p=>p.raw==null?'missing_capacity':'observed'}];
   names.forEach((product,i)=>{
     const color=monthSeriesColors[i%monthSeriesColors.length];
     const rawDashes=['8 4','14 4 3 4','4 3'], eligibleDashes=['2 4','2 3 6 3','1 3'];
     const pattern=Math.floor(i/monthSeriesColors.length)%rawDashes.length;
     const add=(basis,dash)=>{
       const kind='product_'+basis;
       series.push({key:JSON.stringify([kind,product]),kind,product,name:product+' · '+basis,color,dash,width:2,
         value:p=>p.products.get(product)[basis],status:p=>p.products.get(product).status});
     };
     add('raw',rawDashes[pattern]);
     if(points.some(p=>monthSeriesAffected(p.products.get(product))))add('eligible',eligibleDashes[pattern]);
   });
   function paint(){
     const index=hourSelect.selectedIndex;
     const visible=series.filter(s=>s.product===undefined||chosen.has(s.product));
     paintMonthSeriesChart({chart:$('monthCpcSeriesChart'),legend:$('monthCpcSeriesLegend'),points,series:visible,index,
       pick:picked=>{hourSelect.selectedIndex=picked;paint()}});
     bindMonthlyChartExport({csvButton:$('monthCpcSeriesCsv'),pngButton:$('monthCpcSeriesPng'),notice:$('monthCpcSeriesExportNotice'),
       kind:'cpc-products',title:'Hourly CPC and selected products',chart:$('monthCpcSeriesChart'),month,cpc,points,series:visible});
     const point=points[index];
     $('monthCpcSeriesDetailTitle').textContent=point?cpc+' · '+hourSelect.options[index].textContent:'No modeled hours';
     monthSeriesDetailTotals('monthCpcSeriesTotals',point?[
       ['Raw CPC MSU',monthNumber(point.raw)],['CPC status',monthSeriesStatus[series[0].status(point)]]]:[]);
     table('monthCpcSeriesDetail',['Product','Raw product MSU','Eligible product MSU','Status','Eligible peak','Series visible'],
       !point?[]:names.map((name,i)=>{
         const reading=point.products.get(name);
         return [name,monthNumber(reading.raw),monthNumber(reading.eligible),monthSeriesStatus[reading.status],
           monthSeriesPeak(productRanks[i],point.h.hour,'First','Second distinct'),chosen.has(name)?'Yes':'No'];
       }), 'No product evidence in scope.');
   }
   const choices=$('monthCpcSeriesProducts');
   monthSeriesChecks(choices,'Show product series',names,chosen,paint);
   choices.hidden=!names.length;
   hourSelect.onchange=paint;
   paint();
 };
 scope.onchange();
}
function drawMonthlySeries(month,rows){
 const panel=$('monthSeriesPanel');
 const available=rows.filter(r=>r.product!=null);
 panel.hidden=!available.length;
 if(panel.hidden)return;
 const scope=$('monthSeriesScope'), previous=scope.value;
 options('monthSeriesScope',available.map(row=>[monthSeriesKey(row),row.cpc+' · '+row.product]));
 if(available.some(row=>monthSeriesKey(row)===previous))scope.value=previous;
 scope.onchange=()=>{
   const row=available.find(r=>monthSeriesKey(r)===scope.value);
   const {cpc,product}=row;
   const hours=monthSeriesHours(month,cpc);
   const points=hours.map(h=>monthSeriesPoint(h,product));
   const roster=[...new Set(hours.flatMap(h=>Object.keys(h.lpar_means))
     .concat(d.missing.filter(gap=>gap.cpc===cpc).map(gap=>gap.lpar)))].sort();
   const chosen=monthSeriesChoices.get(scope.value) ?? new Set(roster.slice(0,2));
   monthSeriesChoices.set(scope.value,chosen);
   const ranks=monthSeriesRanks(row);
   const hourSelect=monthSeriesHour('monthSeriesHour',[month.usage,cpc,product],points,row.levels[0]?.[1][0],
     t=>monthSeriesPeak(ranks,t,'First eligible peak','Second distinct eligible peak'));
   monthSeriesRange('monthSeriesRange',hours.length,row.expected);
   $('monthSeriesCoverage').textContent=month.usage+' · '+row.observed+'/'+row.expected+
     ' rankable hours · Gaps: '+gapNote(row)+(gapNote(row)==='None'?'':' · Incomplete evidence. The observed peak cannot verify a charge.');
   const anyExcluded=points.some(monthSeriesAffected);
   const series=[
     {key:'product_raw',kind:'product_raw',product,name:'Raw product total',color:'#153e5a',width:3,value:p=>p.raw,status:p=>p.status},
     ...(anyExcluded?[{key:'product_eligible',kind:'product_eligible',product,name:'Eligible product total',color:'#bb175c',
       width:2.5,dash:'7 4',value:p=>p.eligible,status:p=>p.status}]:[]),
     ...roster.map((name,i)=>({key:JSON.stringify(['lpar_eligible',name]),kind:'lpar_eligible',product,name,lpar:name,
       color:monthSeriesColors[i%monthSeriesColors.length],
       dash:['','5 3','2 3'][Math.floor(i/monthSeriesColors.length)%3],
       width:2,value:p=>monthLparSeriesEvidence(p,name).eligible,status:p=>monthLparSeriesEvidence(p,name).status}))
   ];
   function paint(){
     const index=hourSelect.selectedIndex;
     const visible=series.filter(s=>s.lpar===undefined||chosen.has(s.lpar));
     paintMonthSeriesChart({chart:$('monthSeriesChart'),legend:$('monthSeriesLegend'),points,series:visible,index,
       pick:picked=>{hourSelect.selectedIndex=picked;paint()}});
     bindMonthlyChartExport({csvButton:$('monthSeriesCsv'),pngButton:$('monthSeriesPng'),notice:$('monthSeriesExportNotice'),
       kind:'product-lpar',title:'Hourly product and LPAR series',chart:$('monthSeriesChart'),month,cpc,product,points,series:visible});
     const point=points[index];
     $('monthSeriesDetailTitle').textContent=point?cpc+' · '+product+' · '+hourSelect.options[index].textContent:'No modeled hours';
     monthSeriesDetailTotals('monthSeriesTotals',point?[
       ['Raw product MSU',monthNumber(point.raw)],['Eligible product MSU',monthNumber(point.eligible)],
       ['Product status',monthSeriesStatus[point.status]]]:[]);
     table('monthSeriesDetail',['LPAR','Activity and eligibility','Raw active MSU','Eligible MSU','Series visible'],
       !point?[]:roster.map(lpar=>{
         const {raw,eligible,status}=monthLparSeriesEvidence(point,lpar);
         return [lpar,monthSeriesStatus[status],monthNumber(raw),monthNumber(eligible),chosen.has(lpar)?'Yes':'No'];
       }), 'No LPAR evidence in scope.');
   }
   monthSeriesChecks($('monthSeriesLpars'),'Show LPAR series',roster,chosen,paint);
   hourSelect.onchange=paint;
   paint();
 };
 scope.onchange();
}
function paintMonthSeriesChart({chart,legend,points,series,index,pick}){
 chart.replaceChildren();
 legend.replaceChildren();
 for(const item of series){
   const entry=element('li'), sample=monthSeriesSvg('svg',{viewBox:'0 0 25 12',width:25,height:12,'aria-hidden':'true'});
   sample.append(monthSeriesSvg('line',{x1:0,y1:6,x2:25,y2:6,stroke:item.color,
     'stroke-width':item.width,'stroke-dasharray':item.dash??''}));
   entry.append(sample,document.createTextNode(item.name));
   legend.append(entry);
 }
 if(!points.length){chart.onclick=null;return}
 const hourMillis=p=>Date.parse(p.h.hour+'Z'); // Use site-clock labels as a linear axis, without browser zone conversion.
 const left=64,right=930,top=29,bottom=199;
 const start=hourMillis(points[0]), span=hourMillis(points.at(-1))-start;
 const x=p=>span?left+(right-left)*(hourMillis(p)-start)/span:(left+right)/2;
 const maximum=points.reduce((max,p)=>p.raw==null?max:Math.max(max,Number(p.raw)),1);
 const y=value=>bottom-(bottom-top)*Number(value)/maximum;
 function line(x1,y1,x2,y2,stroke,extra={}){
   chart.append(monthSeriesSvg('line',{x1,y1,x2,y2,stroke,...extra}));
 }
 function label(x,y,value,align='start'){
   chart.append(monthSeriesSvg('text',{x,y,fill:'#243846','font-size':13,'text-anchor':align},value));
 }
 label(left,19,'R4HA · MSU');
 for(const value of [0,maximum/2,maximum]){
   line(left,y(value),right,y(value),'#cbd5df');
   label(left-6,y(value)+4,monthNumber(Number(value.toPrecision(3))),'end');
 }
 label(left,224,monthStamp(points[0].h.hour));
 if(span)label(right,224,monthStamp(points.at(-1).h.hour),'end');
 if(index>=0)line(x(points[index]),top,x(points[index]),bottom,'#71818d',{'stroke-dasharray':'3 3'});
 let plotted=false;
 for(const item of series){
   let path='',lastHour=null;
   const markers=[];
   points.forEach((p,i)=>{
     const value=item.value(p), clock=hourMillis(p);
     if(value==null){lastHour=null;return}
     plotted=true;
     const continues=lastHour!==null && clock-lastHour===3_600_000;
     path+=(continues?'L':'M')+x(p)+' '+y(value)+' ';
     const next=points[i+1];
     if(i===index || (!continues && (!next || hourMillis(next)-clock!==3_600_000 || item.value(next)==null)))
       markers.push(monthSeriesSvg('circle',{cx:x(p),cy:y(value),r:i===index?4:2.5,fill:'#fff',
         stroke:item.color,'stroke-width':item.width}));
     lastHour=clock;
   });
   chart.append(monthSeriesSvg('path',{'data-series-key':item.key,d:path.trim(),fill:'none',stroke:item.color,'stroke-width':item.width,
     'stroke-dasharray':item.dash??'', 'stroke-linejoin':'round'}),...markers);
 }
 if(!plotted)label((left+right)/2,(top+bottom)/2,'No resolved values in this scope','middle');
 chart.onclick=event=>{
   const ctm=chart.getScreenCTM();
   if(!ctm)return;
   const cursor=new DOMPoint(event.clientX,event.clientY).matrixTransform(ctm.inverse());
   if(cursor.y<top||cursor.y>bottom||cursor.x<left-5||cursor.x>right+5)return;
   const nearest=points.reduce((best,p,i)=>Math.abs(x(p)-cursor.x)<Math.abs(x(points[best])-cursor.x)?i:best,0);
   pick(nearest);
 };
}
