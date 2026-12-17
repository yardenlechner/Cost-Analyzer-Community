(function () {
"use strict";
const $=x=>document.getElementById(x), num=new Intl.NumberFormat("en-US",{maximumFractionDigits:3});
const show=(v)=>v===null||v===undefined||v===""?"—":typeof v==="number"?num.format(v):String(v);
const clock=t=>t===null||t===undefined?"—":SMF.iso(t).replace("T"," ");
const duration=t=>num.format(t/1000)+" s";
const env=location.protocol==="https:"||(location.protocol==="http:"&&["127.0.0.1","localhost","[::1]"].includes(location.hostname));
let studioIntake;
let current=null, raw=[], stateRun=0, reportUrls=[], worker=null, workerJob=0;
const issueLabels={
 crossing_hour:"Sample crosses an hour boundary",overlap:"Overlapping samples",incomplete_hour:"Incomplete coverage",
 rmf_skipped_samples:"RMF reported skipped samples",partition_activation_changed:"Partition activation changed",
 changing_writer_identity:"Writer identity changed",writer_identity_missing:"Missing writer identity",
 decoder_error:"SMF 70-1 decoding errors",defined_capacity_changed_within_interval:"Defined Capacity changed during a sample",
 undefined_capacity_flag_with_nonzero_limit:"Capacity flag and limit disagree",
 partition_processor_configuration_changed:"Partition processor configuration changed",
 dedicated_processor_seen:"Dedicated processor detected",hard_cap_or_cap_change_seen:"Hard cap or cap change detected",
 absolute_hardware_cap_seen:"Absolute hardware cap",hardware_group_limit_seen:"Hardware group limit",
 writer_defined_capacity_unavailable:"Defined Capacity unavailable",defined_capacity_changed_within_hour:"Defined Capacity changed during the hour",
 available_capacity_unavailable:"Missing available capacity"
};
const node=(tag,value,cls)=>{
  const e=document.createElement(tag);if(value!==undefined)e.textContent=value;if(cls)e.className=cls;return e;
};
const svg=(tag,a={})=>{
  const e=document.createElementNS("http://www.w3.org/2000/svg",tag);
  for(const [k,v] of Object.entries(a))e.setAttribute(k,v);
  return e;
};
function say(id,msg,error=false){const p=$(id);p.textContent=msg;p.classList.toggle("error",error);}
function empty(el,msg){el.replaceChildren(node("div",msg,"empty"));}
function setOptions(id,options){$(id).replaceChildren(...options.map(([v,label])=>new Option(label,v)));}
function table(id,headers,rows,mapper,msg,pageSize=30){
  const root=$(id);root.replaceChildren();
  if(!rows.length){empty(root,msg);return;}
  let first=0;
  function draw(){
    const t=node("table",undefined,"data-table"),head=node("thead"),hr=node("tr"), body=node("tbody");
    for(const label of headers){const th=node("th",label);th.scope="col";hr.append(th);}
    head.append(hr);
    for(const datum of rows.slice(first,first+pageSize)){
      const tr=node("tr");
      for(const cell of mapper(datum)){
        const td=node("td",show(cell));td.dir="auto";
        if(typeof cell==="string"&&cell.length>55)td.className="issues";
        tr.append(td);
      }body.append(tr);
    }
    t.append(head,body);const wrap=node("div",undefined,"table-wrapper");wrap.append(t);root.replaceChildren(wrap);
    if(rows.length>pageSize){
      const pager=node("div",undefined,"pager"), next=node("button","Next","secondary"), prev=node("button","Previous","secondary");
      next.type=prev.type="button";next.disabled=first+pageSize>=rows.length;prev.disabled=first===0;
      prev.onclick=()=>{first=Math.max(first-pageSize,0);draw();};next.onclick=()=>{first+=pageSize;draw();};
      pager.append(prev,node("span",num.format(first+1)+"–"+num.format(Math.min(first+pageSize,rows.length))+" / "+num.format(rows.length)),next);
      root.append(pager);
    }
  }draw();
}
function lineChart(id, rows){
  const root=$(id);root.replaceChildren();
  if(!rows.length){empty(root,"No SMF 70-1 samples found.");return;}
  const items=rows.slice().sort((a,b)=>a.start-b.start);
  const width=600,height=215,left=53,right=19,top=14,bottom=33,w=width-left-right,h=height-top-bottom;
  const first=items[0].start,last=items.at(-1).start;
  let largest=0;for(const s of items)largest=Math.max(largest,s.lac,s.wla);
  const base=Math.max(1,Math.ceil(largest/4)), max=4*base;
  const x=t=>left+(t-first)/(last-first||1)*w,y=v=>top+(1-v/max)*h;
  const el=svg("svg",{viewBox:"0 0 "+width+" "+height,class:"graph",role:"img","aria-label":"LAC and WLA capacity by local time",direction:"ltr"});
  for(let i=0;i<=4;i++){
    el.append(svg("line",{x1:left,x2:width-right,y1:y(i*base),y2:y(i*base),stroke:"#dae6e0"}));
    const label=svg("text",{x:left-8,y:y(i*base)+4,"text-anchor":"end","font-size":12,fill:"#4d6a63"});
    label.textContent=show(i*base);el.append(label);
  }
  for(const [i,t] of (first===last?[first]:[first,(first+last)/2,last]).entries()){
    const label=svg("text",{x:x(t),y:height-8,"text-anchor":i===0?"start":i===2?"end":"middle","font-size":12,fill:"#4d6a63"});
    label.textContent=(last-first>=86400000?SMF.iso(t).slice(5,10)+" ":"")+SMF.iso(t).slice(11,16);el.append(label);
  }
  const colors={wla:"#607d91",lac:"#068066"}, legend=node("div",undefined,"legend");
  for(const [field,color] of Object.entries(colors)){
    const key=node("span"), swatch=node("i");swatch.style.background=color;key.append(swatch,node("b",field.toUpperCase()+" (MSU)"));legend.append(key);
    for(const points of SMF.groupBy(items,r=>JSON.stringify([r.cpc,r.lpar,r.sid])).values()){
      const step=Math.max(1,Math.ceil(points.length/1200));const draw=points.filter((_,i)=>i%step===0||i===points.length-1);
      const source=draw.map(s=>[x(s.start),y(s[field])]);
      const segments=[];let segment=[];
      for(let i=0;i<draw.length;i++){
        const prev=draw[i-1], next=draw[i];
        if(prev&&(next.start>prev.start+prev.duration+999||prev.skipped||next.skipped)){
          segments.push(segment);segment=[];
        }
        segment.push(source[i]);
      }
      segments.push(segment);
      for(const points of segments)if(points.length>1)el.append(svg("polyline",{points:points.map(v=>v.join(",")).join(" "),fill:"none",stroke:color,"stroke-width":2.2,
        "stroke-dasharray":field==="wla"?"4 4":"","stroke-linecap":"round","stroke-linejoin":"round"}));
      if(draw.length<=100||segments.every(p=>p.length<2))for(const [i,[cx,cy]] of source.entries()){
        const dot=svg("circle",{cx,cy,r:3.1,fill:color}),tooltip=svg("title");
        tooltip.textContent=clock(draw[i].start)+" · "+field.toUpperCase()+" "+show(draw[i][field]);dot.append(tooltip);el.append(dot);
      }
    }
  }
  root.append(legend,el);
}
function bars(id,rows,missing){
  const root=$(id);root.replaceChildren();
  if(!rows.length){empty(root,missing);return;}
  const max=Math.max(1,rows[0].total),list=node("div",undefined,"bar-list");
  for(const row of rows){
    const entry=node("div",undefined,"bar-row"), label=node("span",row.label), track=node("div",undefined,"bar-track"),fill=node("span",undefined,"bar-fill");
    label.dir="auto";fill.style.width=100*row.total/max+"%";track.setAttribute("aria-hidden","true");track.append(fill);
    entry.append(label,track,node("b",show(row.total)));list.append(entry);
  }root.append(list);
}
function productNames(rows){
  return [...SMF.groupBy(rows.filter(r=>r.evidence==="registered"),r=>JSON.stringify([r.name,r.productId])).values()]
    .map(list=>({label:[list[0].name,list[0].productId].filter(Boolean).join(" · ")||"Unidentified product",total:list.length}))
    .sort((a,b)=>b.total-a.total||a.label.localeCompare(b.label));
}
function writerKey(r){return JSON.stringify([r.cpc,r.lpar,r.sid]);}
function writerName(r){return [r.lpar||r.sid,r.cpc].filter(Boolean).join(" · ");}
function matches(query,values){return !query||values.some(v=>String(v??"").toLowerCase().includes(query));}
function navigate(view){
  for(const el of document.querySelectorAll("[data-panel]"))el.hidden=el.dataset.panel!==view;
  for(const b of $("tabs").querySelectorAll("button")){if(b.dataset.view===view)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");}
}
function renderCapacity(){
  const r=current.data,k=$("writer").value, rows=r.capacity.filter(s=>!k||writerKey(s)===k).slice().sort((a,b)=>a.start-b.start);
  lineChart("capacity-plot",rows);
  table("capacity-table",["Local start","Duration","SID","LPAR","CPC","LAC","WLA","Defined Capacity","Group","Group limit"],rows,
  x=>[clock(x.start),duration(x.duration),x.sid,x.lpar,x.cpc,x.lac,x.wla,x.dc,x.group||({member:"Member",none:"None",unknown:"Unknown"}[x.groupState]),x.groupLimit],
  "No SMF 70-1 samples found.");
}
function renderWlm(){
  const r=current.data, system=$("wlm-system").value, query=$("workload-search").value.trim().toLowerCase();
  const rows=r.workload.filter(x=>!system||JSON.stringify([x.sysplex,x.system,x.sid])===system);
  bars("workload-plot",SMF.rankWlm(rows).slice(0,12),"No service classes have positive service units.");
  table("workload-table",["Local time","System","Class","Type","Workload","Period","TCB SU","SRB SU","zIIP SU","zAAP SU"],rows.filter(x=>matches(query,[x.className,x.system,x.sysplex,x.workload,x.sid])),
    x=>[clock(x.start),x.system,x.className,({service:"Service",report:"Report",tenant_report:"Tenant report"}[x.type]),x.workload,x.period,x.tcb,x.srb,x.ziip,x.zaap],
    "No class periods match the selection.");
}
function renderProducts(){
  const rows=current.data.products, query=$("product-search").value.trim().toLowerCase();
  bars("product-plot",productNames(rows).slice(0,12),"No product registrations found in this sample.");
  table("product-table",["Usage start","Usage end","System","Product","Product ID","Owner","Version","TCB s","SRB s","Evidence"],rows.filter(x=>matches(query,[x.name,x.productId,x.system,x.owner])),
    x=>[clock(x.usageStart),clock(x.usageEnd),x.system,x.name,x.productId,x.owner,x.version,x.tcb,x.srb,x.evidence==="registered"?"Registered":"Unregistered"],
    "No registrations match your search.");
}
function renderJobs(){
  const rows=current.jobs, query=$("job-search").value.trim().toLowerCase();
  bars("job-plot",rows.filter(x=>x.total>0).slice(0,9).map(r=>({label:[r.job,r.jesId].filter(Boolean).join(" · "),total:r.total})),
    "No supported SMF 30-2/3 processor accounting sections have positive CPU time.");
  table("job-table",["Job","JES ID","SID","Reader start","TCB s","SRB s","Intervals","Missing counters","Duplicates / overlaps"],rows.filter(x=>matches(query,[x.job,x.jesId,x.sid])),
    x=>[x.job,x.jesId,x.sid,clock(x.reader),x.cpu,x.srb,x.count,x.missing,x.duplicates+x.overlaps],"No jobs match your search.");
}
function renderCoverage(){
  const r=current.data, rows=current.coverage, eligible=rows.filter(x=>x.candidate!==null).length;
  const p=rows.length?("Observed writer-hours: "+show(rows.length)+" · Eligible for comparison: "+show(eligible)+" · "+show(rows.length-eligible)+" ineligible."):"No SMF 70-1 samples have a usable UTC timestamp.";
  $("coverage-summary").replaceChildren(node("p",p));
  table("coverage-table",["UTC hour","Writer","Samples","Actual coverage","Observed LAC","Candidate (MSU)","Reason for exclusion"],rows,
    x=>[clock(x.hour),x.writer,x.count,(100*x.covered/SMF.HOUR).toFixed(4)+"%",x.observedLac,x.candidate,x.issues.map(k=>issueLabels[k]||k).join(", ")],
    "No UTC hours available.");
  const decoded={"70-1":r.capacity.length,"72-3":r.workload.length,"89-1":r.products.length,"30-2":r.jobs.filter(x=>x.subtype===2).length,"30-3":r.jobs.filter(x=>x.subtype===3).length};
  table("inventory-table",["Type / subtype","Binary records","Decoded rows"],
    Object.entries(r.inventory).sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0])),
    ([type,cnt])=>[type,cnt,decoded[type]??null],"No inventory available.");
  const n=r.errorCount, root=$("errors");root.replaceChildren();
  if(n){
    root.append(node("p",show(n)+" records could not be decoded. Results include only the supported samples that were decoded.","status error"));
    const list=node("ul");for(const x of r.errors.slice(0,10))list.append(node("li","Record "+show(x.record)+" · "+x.key+" · "+x.message));root.append(list);
  }
}
function render(result,name,demo){
  const jobs=SMF.rankJobs(result.jobs);
  const coverage=[...SMF.groupBy(result.capacity,writerKey).values()].flatMap(rows=>SMF.hourCoverage(rows,!!result.errorTypes[70]).map(h=>({...h,writer:writerName(rows[0])})));
  current={data:result,name,demo,jobs,coverage};
  $("source-tag").textContent=demo?"Synthetic example · No customer data":"Selected file analysis";
  $("source-name").textContent=name+" · "+[...result.format].map(f=>f.toUpperCase()).join(" / ");
  const cards=[
   ["Logical records",result.records,result.blocks?show(result.blocks)+" physical blocks":""],
   ["Capacity samples",result.capacity.length,"SMF 70-1"],
   ["WLM periods",result.workload.length,show(result.workload.filter(SMF.positiveWlm).length)+" with positive service units"],
   ["Product evidence",result.products.length,show(productNames(result.products).length)+" distinct product names"],
   ["Accounting intervals",result.jobs.length,"SMF 30-2/3"]
  ];
  $("kpis").replaceChildren(...cards.map(([label,count,help])=>{
    const cell=node("div",undefined,"kpi");cell.append(node("span",label),node("strong",show(count)),node("small",help));return cell;
  }));
  const writers=[...SMF.groupBy(result.capacity,writerKey).entries()].sort((a,b)=>writerName(a[1][0]).localeCompare(writerName(b[1][0])));
  setOptions("writer",[["","All partitions"],...writers.map(([k,list])=>[k,writerName(list[0])])]);
  const systems=[...SMF.groupBy(result.workload,x=>JSON.stringify([x.sysplex,x.system,x.sid])).entries()];
  setOptions("wlm-system",[["","All systems"],...systems.map(([k,list])=>[k,[list[0].sysplex,list[0].system,list[0].sid].filter(Boolean).join(" · ")])]);
  for(const id of ["workload-search","product-search","job-search"])$(id).value="";
  lineChart("overview-capacity",result.capacity);
  bars("overview-workload",SMF.rankWlm(result.workload).slice(0,6),"No service classes have positive service units.");
  const eligible=coverage.filter(x=>x.candidate!==null).length, n=$("overview-note");
  n.replaceChildren(node("h3","How to read these results"),node("p",
    eligible?show(eligible)+" writer-hours qualify for comparison. Observed values do not establish SCRT charges.":
      "No full hour qualifies for a capacity comparison. The tables show the observed values without treating them as validated peaks."),
    node("p",result.jobs.length?"Job rankings use only the accounting intervals in the selected files.":"The selected files contain no supported job accounting records."));
  if(result.errorCount)n.append(node("p",show(result.errorCount)+" records could not be decoded. Results are partial.","status error"));
  renderCapacity();renderWlm();renderProducts();renderJobs();renderCoverage();
  $("results").hidden=false;navigate("overview");
}
function resetFull(){
  $("full-links").hidden=true;$("full-links").replaceChildren();
  for(const url of reportUrls)URL.revokeObjectURL(url);reportUrls=[];
}
function clear(){
  if(worker){worker.terminate();worker=null;workerJob++;}
  stateRun++;current=null;raw=[];resetFull();$("results").hidden=true;if($("files"))$("files").value="";$("mapping").value="";
  $("full-form").reset();$("run-full").disabled=!env;$("demo-full").disabled=!env;
  say("status","Your files stay on this device.");say("full-status","");
}
const tick=()=>new Promise(resolve=>setTimeout(resolve,25));
async function loadFiles(files,demo=false,scroll=true){
  const id=++stateRun;cancelFull();say("full-status","");raw=[];current=null;$("results").hidden=true;resetFull();
  say("status",demo?"Loading synthetic example…":"Reading and decoding files on this device…");await tick();
  try {
    if(!files.length)return;
    if(files.reduce((n,f)=>n+f.size,0)>SMF.MAX_BYTES)throw new Error("The selected files exceed the combined limit of 128 MiB.");
    const mapping=!demo&&$("mapping").files.length?SMF.readMap(await $("mapping").files[0].text()):null;
    const mode=demo?"auto":$("format").value;
    const decoded=[], opened=[];let total=0,skipped=0;
    for(const file of files){
      const packet=await SMF.importBytes(new Uint8Array(await file.arrayBuffer()),file.name);
      skipped+=packet.skipped;
      for(const entry of packet.files){
        total+=entry.data.length;
        if(total>SMF.MAX_BYTES)throw new Error("The extracted files exceed the combined limit of 128 MiB.");
        const r=SMF.decode(entry.data,mode,mapping);decoded.push(r);opened.push({...entry,format:r.format});
      }
      if(id!==stateRun)return;
    }
    if(id!==stateRun)return;
    const name=demo?"Synthetic Workbench example":files.map(x=>x.name).join(", ");
    raw=opened;const r=SMF.merge(decoded);render(r,name,demo);
    say("status",show(r.records)+" records read locally."+ (skipped?" Equivalent copies in the same ZIP were counted only once.":"")+
      (r.errorCount?" "+show(r.errorCount)+" records could not be decoded.":""),!!r.errorCount);
    if(scroll)$("results").scrollIntoView({behavior:"smooth",block:"start"});
  }catch(error){if(id===stateRun)say("status",error.message,true);}
}
function download(content,type,name){
  const url=URL.createObjectURL(new Blob([content],{type}));reportUrls.push(url);
  const a=node("a");a.href=url;a.download=name;a.click();
}
$("files").addEventListener("change",e=>{const files=[...e.target.files];e.target.value="";if(files.length)loadFiles(files);});
$("dropzone").addEventListener("dragover",e=>{e.preventDefault();$("dropzone").classList.add("drag");});
$("dropzone").addEventListener("dragleave",()=>$("dropzone").classList.remove("drag"));
$("dropzone").addEventListener("drop",e=>{e.preventDefault();$("dropzone").classList.remove("drag");loadFiles([...e.dataTransfer.files]);});
function demoFile(){
  const data=atob($("demo-binary").textContent.trim()), bytes=Uint8Array.from(data,c=>c.charCodeAt(0));
  return new File([bytes],"synthetic-workbench.rdw");
}
$("demo").onclick=()=>loadFiles([demoFile()],true);
$("clear").onclick=clear;
$("export").onclick=()=>{
  if(!current)return;
  const {data,coverage,jobs,demo,name}=current;
  download(JSON.stringify({source:name,synthetic:demo,framing:[...data.format],recordCount:data.records,physicalBlocks:data.blocks,
    inventory:data.inventory,decoded:{capacity:data.capacity,workload:data.workload,products:data.products,jobs:data.jobs},jobRanking:jobs,hourCoverage:coverage,
    decoderErrors:data.errors,decoderErrorCount:data.errorCount},null,2),"application/json","smf-findings.json");
};
for(const b of document.querySelectorAll("[data-view]"))b.onclick=()=>navigate(b.dataset.view);
for(const b of document.querySelectorAll("[data-go]"))b.onclick=()=>navigate(b.dataset.go);
$("writer").onchange=renderCapacity;$("wlm-system").onchange=renderWlm;
$("workload-search").oninput=renderWlm;$("product-search").oninput=renderProducts;$("job-search").oninput=renderJobs;
/* FULL_APP */
if(document.querySelector('meta[name="native-engine"]')){
  const link=node("a","Load SMF files in Studio");
  link.href="./#studio/history";
  $("dropzone").replaceWith(link);
  $("files").remove();
  $("format").closest("details").removeAttribute("open");
  $("format").closest("details").hidden=true;
  say("status","Open this form from Studio to use its selected files.");
  if(window.opener){
    const opener=window.opener;
    function receive(event){
      if(event.origin!==location.origin||event.source!==opener||!event.data?.files?.length)return;
      window.removeEventListener("message",receive);
      window.opener=null;
      const {files,intake}=event.data;
      studioIntake=intake;
      raw=files.map(data=>({data,format:intake.framing}));
      const name=files.map(file=>file.name).join(", ");
      const label=name+" · "+intake.framing.toUpperCase()+" · "+intake.encoding.toUpperCase();
      say("status",label+" · Preparing preview…");
      const id=++stateRun;
      const preview=new Worker("./native-worker.js");
      preview.onmessage=({data})=>{
        preview.terminate();
        if(id!==stateRun)return;
        if(data.error)return say("status",label+" · "+data.message,true);
        const result=SMF.merge([SMF.decode(data.bytes,"rdw",null,data.characters)]);
        render(result,name,false);
        say("status",label+" · "+show(result.records)+" records · "+show(result.errorCount)+" decoder errors.");
      };
      preview.onerror=()=>{if(id===stateRun)say("status",label+" · Preview unavailable.",true);};
      preview.postMessage({files:raw,intake,proposal:true});
    }
    window.addEventListener("message",receive);
    opener.postMessage("studio-selection",location.origin);
  }
}else loadFiles([demoFile()],true,false);
})();
