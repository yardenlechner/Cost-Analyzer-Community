/* Same-origin, in-browser Workbench execution. Uploaded data is never fetched or sent. */
"use strict";
let runtimePromise;
function runtime() {
  if(!runtimePromise) runtimePromise=(async()=>{
    const indexURL=new URL("runtime-assets/",self.location.href);
    if(indexURL.origin!==self.location.origin)throw new Error("Runtime must be same-origin");
    importScripts(new URL("pyodide.js",indexURL).href);
    const py=await loadPyodide({indexURL:indexURL.href});
    const archive=await fetch(new URL("workbench-python.zip",indexURL),{credentials:"same-origin",cache:"default"});
    if(!archive.ok)throw new Error("The Workbench Python package is unavailable on this site ("+archive.status+")");
    py.unpackArchive(await archive.arrayBuffer(),"zip",{extractDir:"/workbench-src"});
    py.runPython("import sys; sys.path.insert(0, '/workbench-src'); import cost_analyzer");
    return py;
  })().catch(error=>{runtimePromise=null;throw error;});
  return runtimePromise;
}
// Reuse the report decoder and its fixed-grid semantics. Keep only this
// hour's records and verify the entire ordered input before returning any.
const TRACE=`
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import smf70

def trace_hour(query):
    root = Path('/workbench-run')
    identity = None
    if query.get('map_sha256'):
        data = (root / 'mapping.data').read_bytes()
        if sha256(data).hexdigest() != query['map_sha256']:
            raise ValueError("The SID map no longer matches this report.")
        identity = smf70.read_mapping_bytes(data)
    start = datetime.fromisoformat(query['hour'])
    stop = start + timedelta(hours=1)
    step = query['step']
    digest = sha256()
    rows, slots = [], {}
    for i in range(len(req['formats'])):
        on_progress("input", i + 1)
        path = Path(req['input_dir']) / f'in-{i}.bin'
        offset = 0
        with smf70.open_capture(path, lambda n: on_progress("reading", i + 1, n)) as stream:
            for record in smf70.iter_records(stream):
                digest.update(record)
                pos = offset
                offset += len(record)
                if record[5] != 70:
                    continue
                s = smf70.parse_record(record, identity)
                if not s or (s.cpc.strip(), s.lpar.strip()) != (query['cpc'], query['lpar']) or not start <= s.start < stop:
                    continue
                if len(rows) >= 4096:
                    raise ValueError("More than 4,096 source records for this hour. No partial result shown.")
                duration = s.duration.total_seconds()
                if s.start.minute % step or s.start.second or not smf70.matches_nominal_seconds(duration, step * 60):
                    raise ValueError("Measurement outside the report grid.")
                duplicate = s.start in slots
                value = (s.r4ha, duration)
                if duplicate and slots[s.start] != value:
                    raise ValueError("Conflicting records for the same start.")
                slots[s.start] = value
                rows.append([i, pos, s.sid, s.start.isoformat(), duration, s.r4ha, duplicate])
    on_progress("processing")
    if digest.hexdigest() != query['logical_rdw_sha256']:
        raise ValueError("Source records no longer match this report.")
    if len(slots) != 60 // step:
        raise ValueError("Missing measurements for this hour.")
    mean = Decimal(sum(value for value, _ in slots.values())) / len(slots)
    if mean != Decimal(query['mean']):
        raise ValueError("Mean does not match this report.")
    return dict(rows=rows, starts=len(slots), mean=str(mean))

result_json = json.dumps(trace_hour(req['trace']))
`;
const MAIN=`
import contextlib, io, json, shutil
from pathlib import Path
from zipfile import ZipFile
import cost_analyzer, framing
root = Path('/workbench-run')
inputs = []
for i, fmt in enumerate(req['formats']):
    source = Path(req['input_dir']) / f'in-{i}.bin'
    if not req['direct'] and fmt in ('bdw', 'sdw'):
        dest = root / f'normalized-{i}.rdw'
        if on_progress is not None:
            on_progress("input", i + 1)
        framing.normalize(source, dest, blocked=(fmt == 'bdw'))
        if on_progress is not None:
            on_progress("input", None)
        inputs.append(dest)
    else:
        inputs.append(source)
kwargs = {name: root / (name + '.data') for name in req['files'] if name != 'model'}
kwargs.update(req['options'])
if req['direct']:
    kwargs['input_format'] = req['formats'][0]
report = root / 'report.zip'
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    counts = cost_analyzer.build(inputs, report, root / 'model.data', label=req['label'], on_progress=on_progress, **kwargs)
if on_progress is not None:
    on_progress("opening")
with ZipFile(report) as z:
    pages = {name: z.read(name).decode('utf-8') for name in z.namelist() if name.endswith('.html')}
result = {'counts': dict(counts), 'pages': pages}
if req['bindTrace']:
    with ZipFile(report) as z:
        digests = json.loads(z.read('input-digests.json'))
    result['trace'] = dict(step=json.loads((root / 'model.data').read_bytes())['interval_minutes'],
                           logical_rdw_sha256=digests['logical_rdw_sha256'], map_sha256=digests.get('map_sha256'))
if 'scrt_evidence_recheck' in counts:
    # build verified every field in this exact file against the new run.
    scope = json.loads(kwargs['recheck_scrt_evidence'].read_bytes())['scope']
    result['modeledHours'] = scope['modeled_hours']
    result['missingCpcHours'] = scope['h6_missing_cpc_hours']
result_json = json.dumps(result, ensure_ascii=False)
`;
self.onmessage=async ({data:payload})=>{
  const {id,files,parameters,options,label}=payload;
  // A fatal WORKERFS read can reject outside runPythonAsync and invalidate
  // the runtime, including cleanup. The source reader is a single-use worker.
  if(payload.trace)self.onunhandledrejection=event=>{
    event.preventDefault();
    self.postMessage({id,phase:"error",message:"Cannot read the original files. Re-select them and rerun the analysis."});
  };
  const progress=phase=>self.postMessage({id,phase});
  const mount="/workbench-captures";
  let py, mounted=false, current, pending;
  const flush=()=>{
    if(pending)self.postMessage(pending);
    pending=null;
  };
  try{
    const direct=files.some(file=>file.data instanceof Blob);
    if(direct){
      const format=files[0].format;
      if((!parameters.model && !payload.trace) || !["rdw","bdw","sdw"].includes(format) ||
          !files.every(file=>file.format===format && file.data instanceof Blob))
        throw new Error("Direct reading requires a site model and one explicit framing for all files.");
      // These options cause cost_analyzer.build to stage a full normalized RDW copy.
      if(format!=="rdw" && ["historical","derive_profiles","job_windows","native_scrt_n5","monthly_wlm_contributors"]
          .some(name=>options?.[name] || parameters[name]))
        throw new Error("These reports require a full RDW copy. Use unblocked RDW or run the CLI.");
    }
    progress("loading");
    py=await runtime();
    py.runPython("import shutil; shutil.rmtree('/workbench-run',ignore_errors=True)");
    py.FS.mkdir("/workbench-run");
    if(direct){
      if(!py.FS.filesystems.WORKERFS || typeof FileReaderSync==="undefined")
        throw new Error("This browser cannot read files directly. Use the CLI or turn off direct reading for inputs up to 128 MiB.");
      // Use internal names even when different directories contain identical filenames.
      const blobs=files.map(({data},i)=>({name:"in-"+i+".bin",data}));
      py.FS.mkdir(mount);
      py.FS.mount(py.FS.filesystems.WORKERFS,{blobs},mount);
      mounted=true;
    }else{
      for(let i=0;i<files.length;i++)py.FS.writeFile("/workbench-run/in-"+i+".bin",files[i].data);
    }
    for(const [name,bytes] of Object.entries(parameters))py.FS.writeFile("/workbench-run/"+name+".data",bytes);
    py.globals.set("req_json",JSON.stringify({direct,trace:payload.trace,bindTrace:Boolean(payload.bindTrace),input_dir:mounted?mount:"/workbench-run",formats:files.map(f=>f.format),files:Object.keys(parameters),options,label}));
    py.runPython("import json; req = json.loads(req_json)");
    // Only extraction owns this callback. Later passes over the same inputs
    // cannot inflate the byte count. Keep just one pending reading per run.
    let read=0, last=-Infinity;
    const update=(phase,index,size)=>{
      if(phase==="input"){
        // Keep the index even when opening or the first read fails.
        flush();
        current=index;
        last=-Infinity;
        return;
      }
      if(phase==="reading"){
        read+=size;
        pending={id,phase,index,read};
        const now=performance.now();
        if(now-last<250)return;
        last=now;
      }
      flush();
      if(phase!=="reading"){
        current=undefined;
        progress(phase);
      }
    };
    py.globals.set("on_progress",payload.trackProgress?update:undefined);
    progress("analyzing");
    await py.runPythonAsync(payload.trace?TRACE:MAIN);
    const result=JSON.parse(py.globals.get("result_json"));
    if(payload.trace)return self.postMessage({id,phase:"complete",...result});
    const archive=py.FS.readFile("/workbench-run/report.zip");
    self.postMessage({id,phase:"complete",...result,archive},[archive.buffer]);
  }catch(error){
    const message=String(error?.message||error).trim();
    flush();
    self.postMessage({id,phase:"error",index:current,message:message.split("\n").filter(Boolean).slice(-1)[0]||message});
  }finally{
    if(py){
      if(mounted){
        py.FS.unmount(mount);
        py.FS.rmdir(mount);
      }
      py.runPython("import shutil; shutil.rmtree('/workbench-run',ignore_errors=True)");
      py.runPython("for _key in ('on_progress', 'req_json', 'req', 'pages', 'result', 'scope', 'result_json'):\n    globals().pop(_key, None)");
    }
  }
};
