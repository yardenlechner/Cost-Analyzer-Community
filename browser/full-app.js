const reportNames={
 "monthly-evidence-readiness.html":"Evidence coverage by month, CPC and partition",
 "native-scrt-comparison.html":"Unified native SCRT comparison",
 "native-scrt-n5.html":"Native SCRT N5 peak comparison",
 "native-scrt-n7.html":"Native SCRT N7 consumption comparison",
 "native-scrt-e5.html":"Native SCRT E5 product comparison",
 "contract-period-comparison.html":"Contract period comparison",
 "cost-coefficients.html":"Edit scenario pricing",
 "svc-audit.html":"Single Version Charging (SVC) declarations",
 "container-declarations.html":"Container declarations by LPAR",
 "monthly-container-activity-max.html":"Monthly maximum R4HA for container activity",
 "job-stc-suites.html":"Job/STC suites",
 "monthly-job-peak-comparison.html":"Job/STC comparison at monthly peaks",
 "monthly-wlm-contributors.html":"WLM workload contributors at monthly peaks",
 "lpar-migration.html":"LPAR migration plan between machines",
 "lpar-clone.html":"LPAR cloning plan",
 "wlm-workload-removal.html":"WLM workload removal plan for a partition",
 "lpar-removal.html":"LPAR removal plan",
 "job-group-plan.html":"Job/STC group plan",
 "workload-rollup.html":"WLM workloads across partitions",
 "summary.html":"Capacity and workload overview","tfp-monthly.html":"Monthly usage by TFP solution","tfp-production-plan.html":"Annual TFP Production plan","monthly-reference.html":"Monthly reference comparison","contract-cpc-summary.html":"CPC summary by billing month","monthly-usage-efficiency.html":"Monthly usage-to-R4HA ratio","hourly-msu.html":"Hourly MSU vs. R4HA","planning.html":"Planning and scenarios","historical-caps.html":"Historical capacity",
 "capacity-groups.html":"Capacity groups","peak-jobs.html":"Peak-hour jobs","gp-control.html":"GP capture and workload breakdown",
 "cap.html":"Defined Capacity scenario","reduction-scaling.html":"Percentage change in reductions","adjustments.html":"Reductions","contract.html":"Contract and budget",
};
if(!env){
  $("advanced-env").textContent="This local HTML file supports quick analysis. For full analysis, open the hosted app or run cost_analyzer.py from the Workbench directory.";
  $("run-full").disabled=true;$("demo-full").disabled=true;
}
function cancelFull(){
  if(worker){worker.terminate();worker=null;workerJob++;}
  $("run-full").disabled=!env;$("demo-full").disabled=!env;
}
function renderFull(archive,pages){
  resetFull();const links=$("full-links");links.hidden=false;
  const bar=node("div",undefined,"actions"),url=URL.createObjectURL(new Blob([archive],{type:"application/zip"}));
  reportUrls.push(url);
  const save=node("a","Download report.zip","primary");save.download="report.zip";save.href=url;
  const select=node("select");select.setAttribute("aria-label","Report page");
  const keys=Object.keys(pages).sort((a,b)=>a==="summary.html"?-1:b==="summary.html"?1:
    Number(b in reportNames)-Number(a in reportNames)||a.localeCompare(b));
  for(const key of keys)select.append(new Option(reportNames[key]||key,key));
  const frame=node("iframe",undefined,"report-preview");
  frame.title="Cost Analyzer report";
  // Keep local exports native to the sandbox while routing report-page links through the host.
  const navScript="document.addEventListener('click',function(e){const a=e.target.closest('a[href]');if(!a)return;const h=a.getAttribute('href');if(!h||h.charAt(0)==='#')return;if(a.hasAttribute('download')&&(h.startsWith('blob:')||h.startsWith('data:')))return;e.preventDefault();parent.postMessage({kind:'smf-report-nav',href:h},'*');},true);";
  const csp="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'";
  function openPage(fragment){
    frame.setAttribute("sandbox","allow-scripts allow-downloads"+(select.value==="summary.html"?" allow-modals":""));
    const d=new DOMParser().parseFromString(pages[select.value],"text/html");
    const meta=d.createElement("meta");meta.httpEquiv="Content-Security-Policy";meta.content=csp;d.head.prepend(meta);
    const script=d.createElement("script");script.textContent=navScript;d.body.append(script);
    if(select.value==='summary.html' && typeof fragment==='string' && fragment.startsWith('monthly?')){
      script.dataset.monthly=fragment;
      script.textContent+='location.hash=document.currentScript.dataset.monthly;';
    }
    frame.srcdoc="<!doctype html>"+d.documentElement.outerHTML;
  }
  frame.addEventListener("load",()=>{frame.setAttribute("data-loaded",select.value);});
  const listener=e=>{
    if(!frame.isConnected){window.removeEventListener("message",listener);return;}
    if(e.source!==frame.contentWindow||e.data?.kind!=="smf-report-nav"||typeof e.data.href!=="string")return;
    const [path,fragment]=e.data.href.split("#");
    if(Object.hasOwn(pages,path)){select.value=path;openPage(fragment);}
  };
  window.addEventListener("message",listener);
  select.onchange=openPage;bar.append(save,select);links.append(bar,frame);openPage();
}
function runFull(files,parameters,options,label){
  if(!env)return;
  if(!files.length)throw new Error("Choose an SMF file before running the full analysis.");
  if(!parameters.model)throw new Error("Choose a JSON model before running the full analysis, or run the full example.");
  resetFull();cancelFull();
  const id=++workerJob;
  const runtimeUrl=new URL("./browser-workbench-worker.js",location.href);
  if(runtimeUrl.origin!==location.origin)throw new Error("The runtime URL must use the same origin as the app.");
  worker=new Worker(runtimeUrl);
  $("run-full").disabled=$("demo-full").disabled=true;
  say("full-status","Loading the local Workbench engine… The first load may take a moment.");
  worker.onmessage=({data:msg})=>{
    if(id!==workerJob||msg.id!==id)return;
    if(msg.phase==="analyzing")say("full-status","Python is analyzing files on this device…");
    if(msg.phase==="complete"){
      renderFull(msg.archive,msg.pages);
      const check=msg.counts.scrt_evidence_recheck;
      if(check?.status==="verified"){
        const values=check.measure.toUpperCase()+" · "+check.locator+" · IBM "+check.ibm+" "+check.unit+
          " · Workbench "+check.workbench+" "+check.unit+" · "+check.direction+" "+check.delta+" "+check.unit;
        say("full-status","The saved metric matches the new run. "+values+". "+
          "This check covers a sample of "+msg.modeledHours+" hours. Missing CPC hours per H6: "+msg.missingCpcHours+
          ". A match does not verify monthly charges.");
      }else say("full-status","The report is ready on this device. Preview it here or download all files.");
      cancelFull();
    }
    if(msg.phase==="error"){say("full-status",msg.message,true);cancelFull();}
  };
  worker.onerror=()=>{if(id===workerJob){say("full-status","The Workbench engine is unavailable at this address. Use quick analysis or run the code locally.",true);cancelFull();}};
  worker.postMessage({id,files,parameters,options,label,intake:files===raw?studioIntake:undefined});
}
// Invalidate the receipt and its ZIP even while reading files or running Python.
let fullRequest=0;
function invalidateRecheck(event){
  if(event.target.name!=="recheck_scrt_evidence"&&!$("full-form").elements.recheck_scrt_evidence.files.length)return;
  ++fullRequest;
  cancelFull();resetFull();say("full-status","");
}
$("full-form").addEventListener("input",invalidateRecheck);
$("mapping").addEventListener("input",invalidateRecheck);
$("full-form").addEventListener("submit",async e=>{
  e.preventDefault(); if(!env)return;
  const sourceVersion=stateRun,request=++fullRequest;
  resetFull();say("full-status","");
  try{
    if(current?.demo)throw new Error("To run a full analysis with your own model, choose your own SMF file.");
    const parameters={},options={},inputs={};
    for(const field of e.target.elements){
      if(field.type==="file"&&field.name&&field.files.length)inputs[field.name]=field.files[0];
      if(field.type==="checkbox"&&field.name)options[field.name]=field.checked;
    }
    const sections=["p5","n5","n7","e5"];
    const shared=inputs.native_scrt_shared;
    if(shared){
      delete inputs.native_scrt_shared;
      if(sections.some(key=>inputs["native_scrt_"+key]))
        throw new Error("You cannot combine a shared SCRT report with individual reports. Clear one of the selections.");
      const missing=sections.filter(key=>!inputs["native_scrt_"+key+"_scope"]);
      if(missing.length)throw new Error("Missing scope files for the shared report: "+missing.join(", ").toUpperCase());
      if(!options.historical)throw new Error("Select Historical capacity for a shared SCRT report.");
    }
    for(const [name,file] of Object.entries(inputs))parameters[name]=new Uint8Array(await file.arrayBuffer());
    if(shared){
      const bytes=new Uint8Array(await shared.arrayBuffer());
      for(const key of sections)parameters["native_scrt_"+key]=bytes;
    }
    const hours=$("job-hours").value.trim().split(/[\s,]+/).filter(Boolean);
    if(hours.length)options.job_hours=hours;
    for(const name of ["no89","exclude89"]){
      const commandText=$(name+"-text").value,key=name+"_commands";
      if(commandText.trim()){
        if(parameters[key])throw new Error("Choose the "+name.toUpperCase()+" file or paste commands, but do not use both.");
        parameters[key]=new TextEncoder().encode(commandText);
      }
    }
    if(!parameters.mapping&&$("mapping").files.length)parameters.mapping=new Uint8Array(await $("mapping").files[0].arrayBuffer());
    if(sourceVersion!==stateRun||request!==fullRequest)return;
    runFull(raw,parameters,options,current?.name||"Uploaded SMF");
  }catch(error){
    if(sourceVersion===stateRun&&request===fullRequest)say("full-status",error.message,true);
  }
});
$("demo-full").onclick=async ()=>{
  if(!env)return;
  const sourceVersion=stateRun,request=++fullRequest;
  resetFull();
  try{
    $("run-full").disabled=$("demo-full").disabled=true;
    say("full-status","Loading synthetic Workbench files…");
    const fetchSample=async name=>{
      const url=new URL("./samples/"+name,location.href);
      if(url.origin!==location.origin)throw new Error("The example URL must use the same origin as the app.");
      const response=await fetch(url,{credentials:"same-origin"});
      if(!response.ok)throw new Error("Example file unavailable: "+name);
      return new Uint8Array(await response.arrayBuffer());
    };
    const bundle={
      model:"committee-model.json",mapping:"committee-job-map.csv",cap:"defined-capacity.json",
      budget:"demo-budget.csv",contract_config:"demo-contract.json"
    };
    const [file,...params]=await Promise.all([fetchSample("gp-control.rdw"),...Object.values(bundle).map(fetchSample)]);
    if(sourceVersion!==stateRun||request!==fullRequest)return;
    runFull([{data:file,format:"rdw"}],Object.fromEntries(Object.keys(bundle).map((key,i)=>[key,params[i]])),{
      derive_profiles:true,show_prices:true,historical:true,job_windows:true},"Synthetic Workbench demonstration");
  }catch(error){if(sourceVersion===stateRun&&request===fullRequest){$("run-full").disabled=$("demo-full").disabled=false;say("full-status",error.message,true);}}
};
