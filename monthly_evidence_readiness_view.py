"""Portable inspection of monthly source evidence."""
from base64 import b64encode
import json

from tfp_production_plan_view import STYLE

SCRIPT = """
const report=JSON.parse(document.getElementById('readinessData').textContent);
const monthSelect=document.getElementById('readinessMonth');
const cpcSelect=document.getElementById('readinessCpc');
const lparSelect=document.getElementById('readinessLpar');
const all='All modeled LPARs';
const shown=value=>value??'—';
const span=(row,utc=false)=>row?.[utc?'start_utc':'start_local']?
  [row[utc?'start_utc':'start_local'],row[utc?'end_utc_exclusive':'end_local_exclusive']].join(' to '):'—';
const words=key=>key.replaceAll('_',' ');
const set=(id,message)=>{document.getElementById(id).textContent=message;};
function rows(id,entries){
  const body=document.getElementById(id);
  body.replaceChildren(...entries.map(entry=>{
    const row=document.createElement('tr');
    entry.forEach(value=>{row.insertCell().textContent=shown(value);});
    return row;
  }));
}
function options(select,values,label=value=>value){
  select.replaceChildren(...values.map((value,index)=>new Option(label(value),index)));
}
function month(){return report.months[Number(monthSelect.value)];}
function cpc(){return month().cpcs[Number(cpcSelect.value)];}
function render(){
  const m=month(), c=cpc(), l=c.lpars[Number(lparSelect.value)-1], summary=(l??c).summary;
  set('readinessPeriod',span(m.usage_period)+' · '+(report.usage_basis==='bmc'?'Day-2 usage period':'Calendar month')+' · '+m.expected_usage_hours+' usage hours');
  set('readinessModel',span((l??c).model_period)+' · '+m.modeled_hours+' modeled hours');
  set('readinessUtc',span((l??c).model_period,true)+' · '+words(c.clock_status));
  set('readinessStatus',words(c.coverage_status)+(c.blockers.length?' · '+c.blockers.map(words).join(', '):''));
  set('readinessSource',report.input_smf89_records+' type 89 input records ('+
    Object.entries(report.input_smf89_by_subtype).map(([type,count])=>'89-'+type+': '+count).join(', ')+
    '). This modeled month: '+m.smf89_records_in_modeled_window+' decoded 89-1 records, '+
    m.smf89_registration_entries_in_modeled_window+' entries, '+m.unmapped_smf89_records+' unmapped, '+
    m.invalid_smf89_windows+' invalid windows. Extract declared complete: '+shown(report.registration_extract_complete)+'.');
  rows('readinessSummary',Object.entries(summary).map(([key,value])=>[words(key),value]));
  const members=l?[l]:c.lpars;
  rows('readinessWriters',members.map(item=>[item.lpar,span(item.observed_smf70_period),
    item.rmf_writers.map(w=>w.sid+'/'+w.system).join(', ')||null,
    item.registration_writer?item.registration_writer.sid+'/'+item.registration_writer.system:null,
    words(item.registration_binding),
    item.physical_smf89_writers.map(w=>[w.lpar,w.machine?.join('-')].filter(Boolean).join(' ')).join(', ')||null,
    item.no89_declarations.map(d=>d.product+': '+(d.declared_active?'active':'inactive')).join('; ')||null]));
  set('readinessDeclarations',report.manual_activity_supplied?'Manual product activity supplied separately.':'No manual product activity supplied.');
  rows('readinessHours',members.flatMap(item=>item.hours.map(h=>[item.lpar,h.hour_local,h.hour_utc,
    h.smf70_records,words(h.smf70_status),h.raw_lac_msu_per_hour,h.smf89_records,words(h.smf89_status),
    h.smf89_windows.map(w=>span(w)).join('; ')||null])));
  const n=report.native, check=c.native_assessment;
  const visible=n&&check.status!=='other_scope';
  set('readinessNativeStatus',words(check.status)+(check.issues.length?' · '+check.issues.map(words).join(', '):''));
  document.getElementById('readinessNativeDetails').hidden=!visible;
  if(!visible)return;
  set('readinessNativePeriod',n.machine_type_model+' / '+n.machine_serial+' · '+span(n.c5_period)+' site local');
  set('readinessM5',n.m5_section_present?'CPC input: '+span(n.m5_cpc):'Section absent');
  rows('readinessM5Rows',n.m5_lpars.map(item=>[item.lpar,item.sysid,span(item),words(item.status),
    item.in_model?'Modeled':'Outside model']));
  for(const section of ['h4','h6']){
    const gap=n[section], unit=section==='h4'?' LPAR-hours':' CPC-hours';
    set('readiness'+section,gap.section_present?
      (gap.reported_total===null?'Total unavailable':gap.reported_total+unit):'Section absent');
    rows('readiness'+section+'Rows',gap.gaps.map(item=>section==='h4'?[item.member,words(item.category),span(item),item.missing_hours]:
    [item.member,span(item),item.missing_hours]));
  }
}
function selectCpc(){options(lparSelect,[all,...cpc().lpars],item=>item.lpar??item);render();}
function selectMonth(){options(cpcSelect,month().cpcs,item=>item.cpc);selectCpc();}
options(monthSelect,report.months,item=>item.usage_month);
monthSelect.addEventListener('change',selectMonth);
cpcSelect.addEventListener('change',selectCpc);
lparSelect.addEventListener('change',render);
selectMonth();
"""


def table(identifier, caption, *headings):
    header = ''.join(f'<th scope="col">{heading}</th>' for heading in headings)
    return (f'<div class="scroll"><table><caption>{caption}</caption><thead><tr>{header}</tr></thead>'
            f'<tbody id="{identifier}"></tbody></table></div>')


def render(report, download, structured):
    data = json.dumps(report,ensure_ascii=True,separators=(',',':')).replace('<',r'\u003c')
    csv = b64encode(download).decode()
    raw = b64encode(structured).decode()
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Monthly evidence readiness</title><style>{STYLE}
label{{display:inline-block;margin:.5rem 1rem .5rem 0}}select{{font:inherit;padding:.3rem}}
dt{{font-weight:bold}}dd{{margin:0 0 .5rem}}summary{{cursor:pointer}}[hidden]{{display:none}}
</style><body>
<a href="summary.html">Capacity dashboard</a><h1>Monthly evidence readiness</h1>
<p>Inspect the capture behind the selected usage month. Site-local windows are end exclusive.
UTC appears when the RMF clock is corroborated. Native totals apply to the full printed C5 period.</p>
<label>Usage month <select id="readinessMonth"></select></label>
<label>CPC <select id="readinessCpc"></select></label>
<label>LPAR <select id="readinessLpar"></select></label>
<p><a download="monthly-evidence-readiness.csv" href="data:text/csv;base64,{csv}">Download summary CSV</a> ·
<a download="monthly-evidence-readiness.json" href="data:application/json;base64,{raw}">Download evidence JSON</a></p>
<dl><dt>Usage period</dt><dd id="readinessPeriod"></dd><dt>Modeled window (site local)</dt><dd id="readinessModel"></dd>
<dt>Modeled window (UTC)</dt><dd id="readinessUtc"></dd><dt>CPC coverage</dt><dd id="readinessStatus" role="status"></dd></dl>
<p id="readinessSource"></p>
{table('readinessSummary','Selected local capture totals','Measure','Count')}
<h2>Writer evidence</h2><p id="readinessDeclarations"></p>
{table('readinessWriters','Writer identities and product declarations','LPAR','SMF 70 measurements within model (site local)','RMF SID/system','Mapped 89 SID/system','89 binding','Native 89 identity','NO89 declarations')}
<details><summary>Hourly local capture and 89 recording windows</summary>
{table('readinessHours','Hourly capture','LPAR','Site-local hour','UTC','SMF 70 records','70 state','LAC rate (MSU/h)','89-1 records','89 window state','Recording windows (site local)')}
</details>
<h2>Native SCRT evidence</h2><p id="readinessNativeStatus"></p>
<div id="readinessNativeDetails" hidden><p id="readinessNativePeriod"></p>
<h3>M5 input spans</h3><p id="readinessM5"></p>
{table('readinessM5Rows','Native LPAR rows','LPAR','SYSID','Input span (site local)','State','Model scope')}
<h3>H4 missing LPAR data</h3><p id="readinessh4"></p>
{table('readinessh4Rows','H4 details','LPAR','Category','Missing window (site local)','Hours')}
<h3>H6 missing CPC data</h3><p id="readinessh6"></p>
{table('readinessh6Rows','H6 details','Machine','Missing window (site local)','Hours')}
</div><script type="application/json" id="readinessData">{data}</script><script>{SCRIPT}</script>
</body></html>
"""
