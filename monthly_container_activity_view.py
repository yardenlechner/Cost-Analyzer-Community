"""Standalone monthly LPAR activity maxima and separate gross-peak reduction context."""
from base64 import b64encode
from html import escape
import json

from monthly_container_activity import CSV_HEADER, context_lines, csv_row
from tfp_production_plan_view import STYLE

TITLE = "Monthly Container activity maxima"


def download(name, label, data, content_type):
    return f'<a download="{name}" href="data:{content_type};base64,{b64encode(data).decode("ascii")}">{escape(label)}</a>'


def render(report, original, structured, archive_csv):
    preview = {"header":CSV_HEADER,
               "maxima":[dict(**{key: value for key,value in row.items() if key != "samples"},
                              csv=csv_row(row,"activity_max")) for row in report["rows"]],
               "peaks": []}
    for scope in report["peak_scopes"]:
        occurrences = []
        for occurrence in scope["occurrences"]:
            main,*members = context_lines(scope,occurrence)
            occurrences.append(dict(occurrence,csv=main,eligible=[
                dict(row,csv=record) for row,record in zip(occurrence["eligible"],members)]))
        preview["peaks"].append(dict(scope,occurrences=occurrences,noPeakCsv=context_lines(scope,None)[0]))
    data = json.dumps(preview,ensure_ascii=True,separators=(",",":")).replace("<","\\u003c")
    links = " · ".join([download("container-activity-input.csv","Download original activity input",original,"text/csv"),
                        download("monthly-container-activity-max.json","Download complete audit JSON",structured,"application/json"),
                        download("monthly-container-activity-max.csv","Download all archive CSV rows",archive_csv,"text/csv")])
    source = (f'Hourly source SHA-256 {report["input_sha256"]}. '
              f'{len(report["outside_model_observations"])} supplied observation(s) outside the receiving model are in the audit, not ranked.')
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{TITLE}</title><style>{STYLE} .controls{{display:flex;flex-wrap:wrap;gap:1rem}} select{{max-width:22rem}}</style>
<p><a href="summary.html">Capacity report</a></p><h1>{TITLE}</h1>
<p>{escape(report["basis"])}</p>
<p>Independent maxima are of already rolling hourly readings. No total is formed from them, and reduction amounts never fill a missing activity hour.</p>
<div class="controls"><label>Usage month <select id="activity-month"></select></label>
<label>CPC <select id="activity-cpc"></select></label>
<label>Peak context <select id="activity-product"></select></label>
<label>Tied occurrence <select id="activity-tie"></select></label>
<label>LPAR <select id="activity-lpar"></select></label></div>
<h2>Container MAX R4HA by declared LPAR</h2>
<p id="activity-period" role="status"></p><div id="activity-maxima" class="scroll"></div>
<h2>Independent reduction at the selected gross occurrence</h2>
<p id="activity-context" role="status"></p><div id="activity-reductions" class="scroll"></div>
<p><a id="activity-csv" download="monthly-container-activity-max.csv">Download scoped CSV</a></p>
<p>{links}</p><p>{escape(source)}</p>
<script id="activity-data" type="application/json">{data}</script>
<script>
(() => {{
 const get=id=>document.getElementById(id), data=JSON.parse(get('activity-data').textContent);
 const selection=(el,entries)=>{{
   const previous=el.value;
   el.replaceChildren(...entries.map(([key,label])=>new Option(label,key)));
   if(entries.some(([key])=>key===previous))el.value=previous;
   el.disabled=entries.length<2;
 }};
 function drawTable(el,headers,rows){{
   el.replaceChildren();
   if(!rows.length){{el.textContent='No matching declared LPARs for this selection.';return;}}
   const table=document.createElement('table'), head=table.createTHead().insertRow(), body=table.createTBody();
   for(const label of headers){{
     const th=document.createElement('th'); th.scope='col';th.textContent=label;head.append(th);
   }}
   for(const values of rows){{
     const row=body.insertRow();
     for(const value of values)row.insertCell().textContent=value??'—';
   }}
   el.append(table);
 }}
 const unique=xs=>[...new Set(xs)];
 const key=r=>JSON.stringify(r.product);
 const month=get('activity-month'), cpc=get('activity-cpc'), product=get('activity-product'),
       tie=get('activity-tie'), lpar=get('activity-lpar');
 selection(month,unique(data.maxima.map(r=>r.usage_month)).map(m=>[m,m]));
 function draw(){{
   const period=data.maxima.filter(r=>r.usage_month===month.value);
   selection(cpc,unique(period.map(r=>r.cpc)).map(c=>[c,c]));
   const maxima=period.filter(r=>r.cpc===cpc.value);
   const choices=data.peaks.filter(r=>r.usage_month===month.value&&r.cpc===cpc.value);
   selection(product,[['all','All declared LPARs (activity only)'],...choices.map(r=>[key(r),r.product??'CPC gross peak'])]);
   const scope=choices.find(r=>key(r)===product.value);
   selection(tie,(scope?.occurrences??[]).map(r=>[r.hour,r.hour]));
   const occurrence=scope?.occurrences.find(r=>r.hour===tie.value);
   const eligible=occurrence?.eligible??[];
   const allowed=scope?maxima.filter(r=>eligible.some(s=>s.lpar===r.lpar&&s.solution_id===r.solution_id)):maxima;
   selection(lpar,[['','All in selected scope'],...allowed.map(r=>[r.lpar,r.lpar])]);
   const shown=allowed.filter(r=>!lpar.value||r.lpar===lpar.value);
   const sample=maxima[0];
   get('activity-period').textContent=sample?
     (sample.usage_period==='bmc'?'Day-2':'Calendar')+' usage '+sample.usage_month+(sample.billing_month?' · billing '+sample.billing_month:'')+
     ' · site-local '+sample.period_start+' to '+sample.period_end_exclusive+' exclusive.':'No modeled period.';
   const facts=occurrence?
     'Selected gross occurrence '+occurrence.hour+' local'+(occurrence.hour_utc?' / '+occurrence.hour_utc:'')+' · gross '+occurrence.gross_peak_r4ha_msu+
       ' MSU · '+scope.coverage_status+' raw month · '+occurrence.clock_status+
       (scope.mvm_version?' · raw MVM version, not a family result':'')+'.':
     scope?'No observed gross peak for this context.':'Activity only. Select a gross peak context to view reductions.';
   get('activity-context').textContent=facts;
   drawTable(get('activity-maxima'),['LPAR','Solution ID','Site display name','Container kind','Declared scope','Coverage',
       'Admitted / expected hours','Outside model','Missing readings','Observed MAX (R4HA MSU)','Complete MAX (R4HA MSU)',
       'Observed MAX hours (local / UTC)','Scope issues','Hour evidence'],
     shown.map(r=>[r.lpar,r.solution_id,r.solution_name,r.kind,r.declared_native_cpc?[r.declared_native_cpc,r.declared_native_image].join(' / '):
       r.declared_tenant_mappings.map(m=>m.policy+' / '+m.tenant_class).join(' · '),
       r.coverage,r.observed_hours+' / '+r.expected_hours,r.outside_model_hours,r.missing_hours,
       r.observed_max_r4ha_msu,r.complete_max_r4ha_msu,r.observed_max_hours.map(t=>t.hour_local+' / '+t.hour_utc).join(' · '),
       r.scope_issues.join(', '),Object.entries(r.hour_statuses).map(([status,count])=>status+': '+count).join(' · ')]));
   const reductions=eligible.filter(r=>!lpar.value||lpar.value===r.lpar);
   drawTable(get('activity-reductions'),['LPAR','Solution ID','Site display name','Container reduction (R4HA MSU)','Container status',
       'Combined reduction (R4HA MSU)','Combined status','Declaration identity'],
     reductions.map(r=>[r.lpar,r.solution_id,r.solution_name,r.container_r4ha_reduction_msu,r.container_status,
       r.combined_reduction_msu,r.combined_status,r.declaration_identity_status]));
   const csv=data.header+shown.map(r=>r.csv).join('')+(occurrence?occurrence.csv+reductions.map(r=>r.csv).join(''):(scope?.noPeakCsv??''));
   get('activity-csv').href='data:text/csv;charset=utf-8,'+encodeURIComponent('\ufeff'+csv);
 }}
 for(const select of [month,cpc,product,tie,lpar])select.addEventListener('change',draw);
 draw();
}})();
</script></html>"""
