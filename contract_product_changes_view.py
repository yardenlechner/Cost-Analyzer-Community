"""Interactive Software Cost by Product change table for priced contract reports."""
from collections import defaultdict
from decimal import Decimal
from html import escape
import json

from contract_product_changes import csv_fields, csv_line, csv_row, wire


def render(report):
    result = {k:v for k,v in report.items() if k != "rows"}
    result["rows"] = [dict(row,csv=csv_row(report,row)) for row in report["rows"]]
    groups = defaultdict(list)
    for row in result["rows"]:
        if row["comparison_status"] == "compared":
            groups[row["current"]["billing_month"], row["cpc"], row["window"]].append(row)
    # Keep the existing product order for ties. copy_abs avoids context rounding.
    for rows in groups.values():
        rows.sort(key=lambda r: Decimal(r["currency_change"]).copy_abs(), reverse=True)
        for rank, row in enumerate(rows, 1):
            row["rank"] = rank
    result["csv_header"] = csv_line(csv_fields(report))
    data = json.dumps(result,default=wire,ensure_ascii=False,separators=(",", ":")).replace("<", "\\u003c")
    return f'''<section id="product-cost-changes">
<h2>Product cost changes by billing month</h2>
<p>{escape(report["basis"])}</p>
<p class="legend">{escape(report["percentage_basis"])}</p>
<p class="scope">Site <strong>{escape(report["site_id"])}</strong> · Contract <strong>{escape(report["contract_id"])}</strong> ·
Currency <strong>{escape(report["currency"])}</strong></p>
<div id="product-changes-audit" hidden>
<h3>Tariff checks across the contract term</h3>
<p>Known actuals for linked CPC products across all billing months. Select a billing month to inspect its charge below.
Missing amounts and projections are excluded. A match does not verify the invoice.</p>
<p id="product-changes-audit-count"></p>
<div class="scroll"><table><thead><tr><th scope="col">Billing month</th><th scope="col">CPC</th>
<th scope="col">Product</th><th scope="col">Usage month</th><th scope="col">Cost table</th>
<th scope="col">Actual</th><th scope="col">Modeled</th><th scope="col">Actual minus model</th>
<th scope="col">Result</th></tr></thead><tbody id="product-changes-audit-rows"></tbody></table></div>
</div>
<div class="actions">
<label>Billing month <select id="product-changes-month"></select></label>
<label>Billed scope <select id="product-changes-scope"></select></label>
<label>Comparison <select id="product-changes-window"><option>MoM</option><option>QoQ</option><option>YoY</option></select></label>
</div>
<h3>Largest changes by product</h3>
<p>Sorted by absolute currency change, then product ID. Select a product to inspect both charges and the explanation.</p>
<p id="product-changes-count" role="status"></p>
<div class="scroll"><table><thead><tr><th scope="col">Rank</th><th scope="col">Product</th>
<th scope="col">Prior actual</th><th scope="col">Current actual</th><th scope="col">Signed currency change</th>
<th scope="col">Percent change</th></tr></thead><tbody id="product-changes-ranking"></tbody></table></div>
<h3>Product details</h3>
<div class="actions">
<label>Product <select id="product-changes-product"></select></label>
<button id="product-changes-export" type="button">Export selected changes CSV</button>
</div>
<p id="product-changes-current" role="status"></p>
<p id="product-changes-tariff" role="status" hidden></p>
<div class="scroll"><table><thead><tr><th scope="col">Comparison</th><th scope="col">Prior billing month</th>
<th scope="col">Prior product evidence</th><th scope="col">Signed currency change</th><th scope="col">Percent change</th>
<th scope="col">Exact percent ratio</th><th scope="col">Status</th></tr></thead><tbody id="product-changes-rows"></tbody></table></div>
<h3>Quantity and tariff changes</h3>
<div id="product-changes-explanation" role="status"></div>
<details><summary>Submitted sources and limits</summary>
<p>History CSV SHA-256 <code>{report["history_sha256"]}</code>.</p>
{f'<p>Product detail CSV SHA-256 <code>{report["product_costs_sha256"]}</code>.</p>' if report["product_costs_sha256"] else ""}
<p>History rows show their CSV line. Current-term contract-wide rows can also come from the separate product detail CSV,
identified by the same product and billing month. Their control reconciliation is displayed for context only. A contract total or its
unallocated residual never supplies a product or CPC value. These are supplied amounts, not independently verified invoices or usage contributors.</p>
</details>
<div id="product-changes-check" hidden>
<h3>Contract-wide product actuals and billed CPCs</h3>
<p id="product-changes-check-label"></p>
<p>All products submitted for this billing month across all configured CPCs, independent of the scope and product filters.
The difference is the contract-wide actual minus the CPC subtotal. It requires a known actual for every configured CPC
and the product overall. The scopes may differ in coverage. No difference is allocated.</p>
<div class="scroll"><table><thead><tr><th scope="col">Product</th><th scope="col">Contract-wide actual</th>
<th scope="col">CPC actuals and missing evidence</th><th scope="col">Known CPCs</th>
<th scope="col">Known CPC subtotal</th><th scope="col">Difference</th></tr></thead>
<tbody id="product-changes-check-rows"></tbody></table></div>
</div></section>
<script type="application/json" id="product-changes-data">{data}</script>
<script>
{SCRIPT}
</script>'''

def page(report):
    """The portable demo carries only this view, without a duplicate contract frame."""
    return '''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Product cost changes</title>
<style>body{font:16px system-ui;max-width:76rem;margin:2rem auto;padding:0 1rem;color:#19343f}
p{line-height:1.5}.legend,.scope{color:#415b69}.actions{display:flex;gap:.7rem;flex-wrap:wrap;align-items:center}
button{font:inherit;padding:.35rem}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:.55rem;border-bottom:1px solid #ccd8d5}thead{background:#edf2f4}td{white-space:nowrap}</style>''' + render(report) + "</html>"


SCRIPT = r"""
(()=>{
 const $=id=>document.getElementById('product-changes-'+id);
 const data=JSON.parse($('data').textContent);
 const month=$('month'),scope=$('scope'),product=$('product');
 const options=(select,pairs)=>{
   const saved=select.value;
   select.replaceChildren(...pairs.map(([value,label])=>new Option(label,value)));
   if(pairs.some(pair=>pair[0]===saved))select.value=saved;
 };
 const source={history_csv:'history CSV',contract_product_costs_csv:'contract product detail CSV',both_submitted_csvs:'both submitted CSVs'};
 const state={actual:'Actual',actual_zero:'Actual zero',actual_credit:'Actual credit',unknown_actual:'Actual amount unknown',
              projected_not_actual:'Projection (not used)',missing_product_month:'Product/month not supplied',
              before_supported_calendar:'Prior month outside supported calendar'};
 const scopeLabel=cpc=>cpc==null?'Contract-wide':'CPC '+cpc;
 const changeStatus={current_actual_unavailable:'Current actual unavailable',prior_actual_unavailable:'Prior actual unavailable',
       zero_prior:'No percentage (zero prior)',credit_prior:'Compared using prior credit',available:'Compared'};
 const signed=value=>value==null?'—':value==='0'||value.startsWith('-')?value:'+'+value;
 const evidence=row=>[state[row.status],row.amount==null?null:row.amount+' '+data.currency,
   source[row.origin],row.history_line==null?null:'line '+row.history_line,
   row.submitted_reconciliation_status==null?null:'control: '+row.submitted_reconciliation_status.replaceAll('_',' ')].filter(Boolean).join(' · ');
 options(month,data.billing_months.map(m=>[m,m]));
 month.value=data.default_billing_month;
 options(scope,data.scopes.map((s,i)=>[String(i),scopeLabel(s.cpc)]));
 const periodLabel=data.usage_period==='bmc'?'Day-2':'Calendar';
 function checkTariff(row){
   const box=$('tariff'), d=row.tariff_check;
   box.hidden=!d;
   box.textContent='';
   if(!d)return;
   const result=d.actual_minus_model==null
     ?'Comparison unavailable'
     :'Modeled '+d.modeled_charge+' '+data.currency+' · Actual minus model '+signed(d.actual_minus_model)+' '+data.currency;
   box.textContent=['Current tariff check',d.usage_month&&periodLabel+' usage '+d.usage_month,
     d.peak_msu!=null&&d.peak_msu+' MSU before reductions',d.cost_table,d.tariff,result,d.status.replaceAll('_',' ')].filter(Boolean).join(' · ');
   if(!d.usage_month || d.status==='usage_month_or_scope_absent')return;
   const link=document.createElement('a');
   link.id='product-changes-peak';
   link.href='summary.html#monthly?'+new URLSearchParams({usage:d.usage_month,cpc:row.cpc,product:row.product});
   link.textContent='Inspect monthly peak and LPAR contributors';
   box.append(' · ',link);
 }
 function explain(row){
   const box=$('explanation'), change=row.explanation;
   box.replaceChildren();
   const add=text=>{const p=document.createElement('p');p.textContent=text;box.append(p)};
   const money=value=>value+' '+data.currency;
   if(row.comparison_status!=='compared')return add('Two known actual charges are required.');
   if(!change)return add('Amounts alone cannot explain this change. Link a billed CPC and product to mapped usage months and named tariffs in a full report.');
   if(!change.prior)return add('No breakdown. The model and contract must use the same currency.');
   for(const side of ['prior','current']){
     const d=change[side];
     add([row[side].billing_month+' billed '+money(row[side].amount),
       d.usage_month&&periodLabel+' usage '+d.usage_month,
       d.peak_msu!=null&&d.peak_msu+' MSU',d.cost_table,d.tariff,
       d.modeled_charge!=null&&'Modeled '+money(d.modeled_charge),d.status.replaceAll('_',' ')].filter(Boolean).join(' · '));
   }
   if(change.status==='conflicting_native_identity')return add('No breakdown. Recorded CPC or partition identities conflict across usage months.');
   if(change.status!=='quantity_first')return add('No breakdown. Both modeled charges must exactly match the supplied actuals.');
   add('Quantity-first scenario · Current peak at prior tariff '+money(change.current_at_prior_tariff)+
       ' · Quantity '+money(signed(change.quantity_effect))+' · Tariff '+money(signed(change.tariff_effect))+
       ' · Total '+money(signed(row.currency_change)));
   add('Tariff-first scenario · Prior peak at current tariff '+money(change.prior_at_current_tariff)+
       ' · Tariff '+money(signed(change.tariff_first_tariff_effect))+' · Quantity '+money(signed(change.tariff_first_quantity_effect))+
       ' · Total '+money(signed(row.currency_change)));
   add('Each order explains the same change. Use one at a time. Both use gross eligible peaks before reductions and neither verifies the invoice.');
 }
 const rate=row=>row.percentage_change==null?'—':(row.percentage_precision==='rounded_to_4_places'?'≈ ':'')+signed(row.percentage_change)+'%';
 function rankProducts(rows){
   const ranking=$('ranking');
   ranking.replaceChildren();
   const candidates=rows.filter(r=>r.window===$('window').value);
   const ranked=candidates.filter(r=>r.rank).sort((a,b)=>a.rank-b.rank);
   $('count').textContent=month.value+' vs '+(candidates[0].prior.billing_month??'outside supported calendar')+
     ' · '+ranked.length+' of '+candidates.length+' products have two known actual charges.';
   for(const row of ranked){
     const tr=ranking.insertRow();
     tr.insertCell().textContent=row.rank;
     const button=document.createElement('button');
     button.type='button';
     button.textContent=row.product;
     button.onclick=()=>{
       product.value=row.product;
       paint();
       product.focus();
       product.scrollIntoView({block:'center'});
     };
     tr.insertCell().append(button);
     for(const v of [row.prior.amount,row.current.amount,signed(row.currency_change)])tr.insertCell().textContent=v+' '+data.currency;
     tr.insertCell().textContent=rate(row);
   }
 }
 function auditTariffs(){
   // Each current charge has the same tariff check for all three reference windows.
   const checks=data.rows.filter(row=>row.window==='MoM'&&row.tariff_check);
   if(!checks.length)return;
   $('audit').hidden=false;
   let matches=0,differences=0;
   for(const row of checks){
     const check=row.tariff_check;
     const tr=$('audit-rows').insertRow();
     const button=document.createElement('button');
     button.type='button';
     button.textContent=row.current.billing_month;
     button.onclick=()=>{
       month.value=row.current.billing_month;
       scope.value=String(data.scopes.findIndex(s=>s.cpc===row.cpc));
       chooseScope(row.product);
       product.focus();
       product.scrollIntoView({block:'center'});
     };
     tr.insertCell().append(button);
     for(const value of [row.cpc,row.product,check.usage_month,check.cost_table,row.current.amount,
                         check.modeled_charge,signed(check.actual_minus_model)])tr.insertCell().textContent=value??'—';
     const result=tr.insertCell();
     if(check.status==='matched'){
       matches++;
       result.textContent='Match';
     }else if(check.status==='actual_charge_mismatch'){
       differences++;
       const flag=document.createElement('strong');
       flag.textContent='Difference';
       result.append(flag);
     }else{
       result.textContent='Unavailable · '+check.status.replaceAll('_',' ');
     }
   }
   $('audit-count').textContent=data.currency+' · Matches '+matches+' · Differences '+differences+
     ' · Unavailable '+(checks.length-matches-differences);
 }
 function checkCpcs(){
   if(!data.configured_cpcs?.length)return;
   $('check').hidden=false;
   const rows=data.cpc_comparisons[month.value];
   $('check-label').textContent=month.value+' · '+data.currency+(rows.length?'':' · No product rows supplied.');
   const body=$('check-rows');
   body.replaceChildren();
   for(const row of rows){
     const tr=body.insertRow();
     const name=document.createElement('th');
     name.scope='row';
     name.textContent=row.product;
     tr.append(name);
     tr.insertCell().textContent=row.billed_actual??state[row.billed_status];
     const details=tr.insertCell();
     for(const cpc of data.configured_cpcs){
       const entry=Object.hasOwn(row.supplied_cpcs,cpc)?row.supplied_cpcs[cpc]:null;
       const line=document.createElement('div');
       line.textContent=cpc+' · '+(entry?.charge_source==='actual'?entry.amount??state[entry.status]:
         state[entry?.status??'missing_product_month']);
       details.append(line);
     }
     tr.insertCell().textContent=row.known_cpc_count+' / '+data.configured_cpcs.length;
     tr.insertCell().textContent=row.known_cpc_subtotal??'—';
     tr.insertCell().textContent=row.difference??'—';
   }
 }
 function paint(){
   checkCpcs();
   const selected=data.scopes[Number(scope.value)];
   const rows=data.rows.filter(r=>r.cpc===selected.cpc&&r.current.billing_month===month.value);
   rankProducts(rows);
   const matches=rows.filter(r=>r.product===product.value);
   $('rows').replaceChildren();
   if(!matches.length)return;
   $('current').textContent=month.value+' · '+scopeLabel(selected.cpc)+' · '+product.value+' · '+evidence(matches[0].current);
   checkTariff(matches[0]);
   for(const row of matches){
     const tr=$('rows').insertRow();
     tr.dataset.offset=String(row.offset_months);
     for(const v of [row.window+' ('+row.offset_months+(row.offset_months===1?' month)':' months)'), row.prior.billing_month??'—', evidence(row.prior),
          row.currency_change==null?'—':signed(row.currency_change)+' '+data.currency,
          rate(row),row.percentage_change_exact??'—',row.comparison_status==='compared'
           ?changeStatus[row.percentage_status]:changeStatus[row.comparison_status]])tr.insertCell().textContent=v;
   }
   const comparison=matches.find(row=>row.window===$('window').value);
   $('rows').querySelector('[data-offset="'+comparison.offset_months+'"]').style.fontWeight='bold';
   explain(comparison);
   $('export').onclick=()=>{
     const value='\uFEFF'+data.csv_header+matches.map(r=>r.csv).join('');
     const url=URL.createObjectURL(new Blob([value],{type:'text/csv;charset=utf-8'}));
     const link=document.createElement('a');
     link.href=url;link.download='contract-product-cost-changes-'+month.value+'.csv';
     document.body.append(link);link.click();link.remove();
     setTimeout(()=>URL.revokeObjectURL(url),1000);
   };
 }
 function chooseScope(selectedProduct){
   options(product,data.scopes[Number(scope.value)].products.map(p=>[p,p]));
   if(selectedProduct!=null)product.value=selectedProduct;
   paint();
 }
 auditTariffs();
 scope.onchange=()=>chooseScope();
 product.onchange=month.onchange=$('window').onchange=paint;
 chooseScope();
})();
"""
