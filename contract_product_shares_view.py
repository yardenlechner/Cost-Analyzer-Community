"""Fixed-denominator Product Summary in the normal priced contract report."""
from html import escape
import json

from contract_product_shares import CSV_FIELDS, csv_line, csv_row
from contract_products import fixed_decimal


def render(report):
    wire = {k:v for k,v in report.items() if k not in ("actual", "full_term")}

    def scope(entry):
        return dict(entry, control_csv=csv_row(report["currency"],entry),
                    products=[dict(row,csv=csv_row(report["currency"],entry,row)) for row in entry["products"]])

    wire.update(actual=[scope(r) for r in report["actual"]],full_term=scope(report["full_term"]),csv_header=csv_line(CSV_FIELDS))
    payload=json.dumps(wire,default=fixed_decimal,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    return f'''<section id="product-cost-shares">
<h2>Product Summary: shares of contract cost</h2>
<p>{escape(report["basis"])}</p>
<p class="legend">{escape(report["percentage_basis"])}</p>
<div class="actions">
<label>Actual through billing month <select id="product-shares-month"></select></label>
<button id="product-shares-all" type="button">Select all products</button>
<button id="product-shares-none" type="button">Clear products</button>
<button id="product-shares-export" type="button">Export selected shares CSV</button>
</div>
<fieldset id="product-shares-filter"><legend>Products shown, without changing contract controls</legend></fieldset>
<p class="scope">Amounts in <strong>{escape(report["currency"])}</strong>. The default month is the end of the initial contiguous
run of actual control months, or the first term month if none. Full-term totals always use the same term end.</p>
<h3>Contract controls (before product filtering)</h3>
<div class="scroll"><table><thead><tr>
<th scope="col">Span</th><th scope="col">Complete denominator</th><th scope="col">Known control subtotal</th>
<th scope="col">Known actual</th><th scope="col">Known supplied projection</th><th scope="col">Control source coverage</th>
<th scope="col">Known itemized products</th><th scope="col">Unallocated residual</th><th scope="col">Monthly reconciliation</th>
</tr></thead><tbody id="product-shares-controls"></tbody></table></div>
<h3>Individual product contributions</h3>
<p id="product-shares-status" role="status"></p>
<div class="scroll"><table><thead id="product-shares-head"></thead><tbody id="product-shares-products"></tbody></table></div>
<p class="legend">A dash is unavailable or not applicable, never a zero charge. The full-term amount is not a scenario forecast
and does not use future costs from a cost-table overlay. No charge or share is assigned to unitemized products.</p>
</section>
<script id="product-shares-data" type="application/json">{payload}</script>
<script>{SCRIPT}</script>'''


def page(report):
    """Compact portable example uses exactly the same controls and export."""
    return """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Product Summary</title>
<style>body{font:16px system-ui;max-width:86rem;margin:2rem auto;padding:0 1rem;color:#19343f}
p{line-height:1.5}.legend,.scope{color:#415b69}.actions{display:flex;gap:.7rem;flex-wrap:wrap;align-items:center}
button{font:inherit;padding:.4rem}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:.55rem;border-bottom:1px solid #ccd8d5}thead{background:#edf2f4}td{white-space:nowrap}
fieldset label{display:inline-block;margin-right:.7rem}</style>""" + render(report) + "</html>"


SCRIPT = r"""
(()=>{
 const $=id=>document.getElementById('product-shares-'+id);
 const d=JSON.parse($('data').textContent), picker=$('month'), filter=$('filter');
 const text=(value)=>value==null?'—':value;
 const select=new Set(d.products);
 const states={complete:'Complete',partial:'Partial',unavailable:'Unavailable',
     incomplete_control:'Incomplete contract control',zero_control:'Zero contract control',
     incomplete_product:'Incomplete product amount',calculated:'Calculated'};
 const block=(a,txt)=>a.length?a.length+' '+txt+' ('+a.join(', ')+')':null;
 const label=(r)=>r.scope==='actual_to_selected'?'Actual through selected month':'Full term (actual + supplied projection)';
 const scopeLabel=(r)=>label(r)+' · '+r.first_billing_month+' to '+r.through_billing_month;
 const shareText=(row)=>{
   if(row.share_percent==null)return '—';
   return (row.share_precision==='rounded_to_4_places'?'≈ ':'')+row.share_percent+'%';
 };
 function append(tr,cells){
   for(const value of cells)tr.insertCell().textContent=text(value);
 }
 for(const r of d.actual)picker.append(new Option(r.through_billing_month,r.through_billing_month));
 picker.value=d.default_billing_month;
 const toggles=d.products.map(product=>{
   const box=document.createElement('input'), label=document.createElement('label');
   box.type='checkbox';box.checked=true;
   label.style.marginRight='.65em';label.style.display='inline-block';
   label.append(box,document.createTextNode(' '+product));filter.append(label);
   box.onchange=()=>{if(box.checked)select.add(product);else select.delete(product);paint();};
   return [product,box];
 });
 for(const [id,checked] of [['all',true],['none',false]]){
   $(id).onclick=()=>{
     for(const [product,box] of toggles){box.checked=checked;if(checked)select.add(product);else select.delete(product);}
     paint();
   };
 }
 const tre=$('head').insertRow();
 for(const field of ['Product','Actual through selected month','Actual cost share','Actual evidence',
      'Full-term total','Full-term cost share','Full-term evidence']){
   const th=document.createElement('th');th.textContent=field;th.scope='col';tre.append(th);
 }
 function paint(){
   const actual=d.actual.find(r=>r.through_billing_month===picker.value), term=d.full_term;
   $('controls').replaceChildren();
   for(const r of [actual,term]){
     const c=r.control, tr=$('controls').insertRow();
     tr.dataset.scope=r.scope;
     append(tr,[scopeLabel(r),c.denominator_amount,c.control_known_subtotal,c.control_known_actual,c.control_known_projected,
       [states[c.control_status],block(c.actual_control_months,'actual'),block(c.projected_control_months,'projected'),
        block(c.missing_control_months,'unknown')].filter(Boolean).join(' · '),c.known_itemized_subtotal,c.unallocated_residual,
       Object.entries(c.monthly_reconciliation).map(([key,n])=>key.replaceAll('_',' ')+': '+n).join(' · ')||null]);
   }
   const visible=d.products.filter(p=>select.has(p));
   $('products').replaceChildren();
   $('status').textContent=!d.products.length?'No product charge detail was supplied.':
      visible.length+' of '+d.products.length+' products shown. Contract controls remain unchanged.';
   const money=row=>row.complete_amount==null?row.known_subtotal==null?'—':row.known_subtotal+' (known only)':row.complete_amount;
   const note=(row,r)=>[states[row.amount_status],row.known_amount_months.length+'/'+r.scheduled_months+' amounts',
      block(row.not_itemized_months,'not itemized'),block(row.unknown_amount_months,'unknown amount'),
      block(row.outside_actual_scope_months,'not a known actual month'),states[row.share_status],
      (r.scope==='full_term_actual_plus_projected'&&row.known_actual!=null?'Known actual '+row.known_actual:null),
      (r.scope==='full_term_actual_plus_projected'&&row.known_projected!=null?'Known supplied projection '+row.known_projected:null),
      (row.share_precision==='rounded_to_4_places'?'Exact share '+row.share_exact+'%':null)].filter(Boolean).join(' · ');
   for(const product of visible){
     const i=d.products.indexOf(product), left=actual.products[i], right=term.products[i];
     const tr=$('products').insertRow();
     append(tr,[product,money(left),shareText(left),note(left,actual),money(right),shareText(right),note(right,term)]);
   }
   $('export').onclick=()=>{
     const csv=[actual,term].map(r=>r.control_csv+r.products.filter(p=>select.has(p.product)).map(p=>p.csv).join('')).join('');
     const url=URL.createObjectURL(new Blob(['\uFEFF'+d.csv_header+csv],{type:'text/csv;charset=utf-8'}));
     const link=document.createElement('a');link.href=url;link.download='contract-product-cost-shares-'+actual.through_billing_month+'.csv';
     document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
   };
 }
 picker.onchange=paint;paint();
})();
"""
