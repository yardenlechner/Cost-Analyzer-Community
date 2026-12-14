"""Opt-in product-charge panel in the ordinary contract report."""
from base64 import b64encode
from html import escape
import json

from contract_products import fixed_decimal

STATUSES = {
    "reconciled": "Submitted amounts match control",
    "partial": "Partially itemized",
    "over_itemized": "Known subtotal exceeds control",
    "missing_control": "Missing control",
    "missing_itemization": "No product detail submitted",
    "unknown_components": "Submitted amount unknown",
    "reported": "Reported",
    "reported_zero": "Reported zero",
    "reported_credit": "Reported credit",
    "unknown_amount": "Unknown amount",
    "not_itemized": "Not itemized",
}


def show(value):
    return "—" if value is None else escape(str(fixed_decimal(value)))


def cells(values):
    return "".join(f"<td>{show(value)}</td>" for value in values)


def actual_comparison(report, choices):
    actuals = {
        month["billing_month"]: dict(
            control=month["control_total"],
            products=[[row["amount"], STATUSES[row["status"]]] for row in month["products"]])
        for month in report["months"]
        if month["control_source"] == "actual" and month["control_total"] is not None
    }
    heading = "<h3>Change in actual billing controls</h3>"
    if len(actuals) < 2:
        return heading + "<p>Two billing months with actual control totals are required.</p>"
    months = "".join(f"<option>{key}</option>" for key in actuals)
    data = json.dumps(actuals, default=fixed_decimal)
    return heading + f'''
<p>Compare the second month with the first in {show(report["currency"])}. Only products with an actual amount
in both months contribute. The unexplained balance is the control change less all comparable changes.
It stays unallocated even when just one product amount is missing.</p>
<div class="actions">
<label>From billing month <select id="control-from">{months}</select></label>
<label>To billing month <select id="control-to">{months}</select></label>
<label>Show product <select id="control-product"><option value="">All products</option>{choices}</select></label>
</div>
<p id="control-summary" role="status"></p>
<div class="scroll"><table id="control-comparison"><thead><tr>
<th scope="col">Product</th><th scope="col">From actual</th><th scope="col">To actual</th>
<th scope="col">Change ({show(report["currency"])})</th></tr></thead><tbody></tbody></table></div>
<p>Filtering changes only the product rows. A zero balance can hide offsetting differences.</p>
<script type="application/json" id="control-actuals">{data}</script>
<script>{CONTROL_SCRIPT}</script>'''


CONTROL_SCRIPT = r"""
(()=>{
 const get=id=>document.getElementById('control-'+id);
 const actuals=JSON.parse(get('actuals').textContent);
 const from=get('from'), to=get('to'), product=get('product');
 const body=get('comparison').tBodies[0];
 from.selectedIndex=from.length-2;
 to.selectedIndex=to.length-1;

 function compare(){
   body.replaceChildren();
   if(from.value===to.value){
     get('summary').textContent='Choose two distinct billing months.';
     return;
   }
   const a=actuals[from.value], b=actuals[to.value];
   // Align every fixed-decimal string to one scale before any subtraction.
   let places=0;
   const measure=value=>{if(value!==null)places=Math.max(places,(value.split('.')[1]||'').length)};
   for(const month of [a,b]){
     measure(month.control);
     for(const [amount] of month.products)measure(amount);
   }
   function units(value){
     const [whole,fraction='']=value.split('.');
     return BigInt(whole+fraction.padEnd(places,'0'));
   }
   function signed(value){
     if(value===0n)return '0';
     const digits=(value<0n?-value:value).toString().padStart(places+1,'0');
     const amount=places ? (digits.slice(0,-places)+'.'+digits.slice(-places)).replace(/0+$/,'').replace(/\.$/,'') : digits;
     return (value<0n?'-':'+')+amount;
   }
   const change=units(b.control)-units(a.control);
   let paired=0n,count=0;
   a.products.forEach(([first,firstStatus],i)=>{
     const [last,lastStatus]=b.products[i];
     let result='Unavailable';
     if(first!==null&&last!==null){
       const delta=units(last)-units(first);
       paired+=delta;
       count++;
       result=signed(delta);
     }
     if(product.value!==''&&product.value!==String(i))return;
     const row=body.insertRow();
     for(const text of [product.options[i+1].textContent,first??firstStatus,last??lastStatus,result]){
       row.insertCell().textContent=text;
     }
   });
   get('summary').textContent='Control '+a.control+' → '+b.control+' ('+signed(change)+') · '+
     'Comparable products ('+count+' of '+a.products.length+') '+(count?signed(paired):'none')+
     ' · Unexplained '+signed(change-paired);
 }
 for(const select of [from,to,product])select.addEventListener('change',compare);
 compare();
})();
"""


def render(report, download):
    currency = show(report["currency"])
    choices = "".join(f'<option value="{idx}">{show(product)}</option>'
                      for idx, product in enumerate(report["products"]))
    months = "".join(f'<option>{month["billing_month"]}</option>' for month in report["months"])
    controls, detail = [], []
    for month in report["months"]:
        key = month["billing_month"]
        residual = month["unallocated_residual"]
        controls.append(f'<tr data-month="{key}"><th scope="row">{key}</th>'
                        + cells([month["control_source"].capitalize(), month["control_total"],
                                 month["itemization_source"].capitalize() if month["itemization_source"] else None,
                                 month["known_itemized_total"], residual, STATUSES[month["reconciliation_status"]],
                                 month["known_product_count"], month["unknown_product_count"],
                                 month["not_itemized_product_count"]]) + "</tr>")
        for idx, row in enumerate(month["products"]):
            source = row["charge_source"]
            detail.append(f'<tr data-month="{key}" data-product="{idx}"><th scope="row">{key}</th>'
                          + cells([row["product"], source.capitalize() if source else None,
                                   row["amount"], STATUSES[row["status"]]]) + "</tr>")
    encoded = b64encode(download).decode("ascii")
    return f'''<section id="software-product-costs">
<h2>Software cost by product</h2>
<p>Operator-submitted charges by billing month in {currency}. Actuals and supplied projections remain separate.
The control total comes from the billing ledger. It is not affected by the product filter.</p>
<div class="actions">
<a class="download" id="product-cost-download" download="contract-product-costs.csv" href="data:text/csv;charset=utf-8;base64,{encoded}">Export all product costs and controls CSV</a>
</div>
<h3>Billing-month controls</h3>
<div class="scroll"><table id="product-cost-controls"><thead><tr>
<th scope="col">Billing month</th><th scope="col">Control source</th><th scope="col">Control total</th>
<th scope="col">Product source</th><th scope="col">Known product subtotal</th>
<th scope="col">Residual (control minus known product subtotal)</th><th scope="col">Reconciliation</th>
<th scope="col">Known amounts</th><th scope="col">Unknown amounts</th><th scope="col">Not itemized</th>
</tr></thead><tbody>{"".join(controls)}</tbody></table></div>
<p>The residual is unallocated when positive and over-itemized when negative. If no known components were submitted,
the subtotal stays blank and any known control remains unallocated. A zero residual does not establish amounts
for unlisted products. No amount is inferred from usage, scenario pricing, or an invoice.</p>
{actual_comparison(report, choices)}
<h3>Submitted product charges</h3>
<p class="actions"><label>Billing month <select id="product-cost-month"><option value="">All billing months</option>{months}</select></label>
<label>Product <select id="product-cost-product"><option value="">All products</option>{choices}</select></label></p>
<div class="scroll"><table id="product-cost-details"><thead><tr><th scope="col">Billing month</th><th scope="col">Product</th>
<th scope="col">Charge source</th><th scope="col">Amount ({currency})</th><th scope="col">Evidence</th>
</tr></thead><tbody>{"".join(detail)}</tbody></table></div>
<p id="product-cost-empty" hidden>No product codes are available for this selection.</p>
<script>
(()=>{{
 const month=document.getElementById('product-cost-month'), product=document.getElementById('product-cost-product');
 const rows=[...document.querySelectorAll('#product-cost-details tbody tr')];
 const paint=()=>{{
   let shown=0;
   for(const row of rows){{
     row.hidden=(month.value!==''&&row.dataset.month!==month.value)||(product.value!==''&&row.dataset.product!==product.value);
     if(!row.hidden)shown++;
   }}
   document.getElementById('product-cost-empty').hidden=!!shown;
 }};
 month.value=month.options[1]?.value??'';
 month.addEventListener('change',paint);product.addEventListener('change',paint);paint();
}})();
</script>
</section>
'''


TO_DATE_STATES = {
    "not_applicable": "No applicable months",
    "unavailable": "Unavailable",
    "partial": "Partial",
    "complete": "Complete",
    "reconciled": "Submitted amounts match each monthly control",
}


def render_to_date(report, download):
    currency = show(report["currency"])
    choices = "".join(f'<option value="{idx}">{show(product)}</option>'
                      for idx, product in enumerate(report["products"]))
    default = next((row["through_billing_month"] for row in reversed(report["months"]) if row["billing_phase"] == "actual"),
                   report["first_billing_month"])
    months = "".join(f'<option value="{key}"{" selected" if key == default else ""}>{key}</option>'
                     for key in (record["through_billing_month"] for record in report["months"]))
    control_rows, product_rows = [], []

    def amounts(row):
        return [row["known_subtotal"], row["complete_amount"], TO_DATE_STATES[row["amount_status"]],
                f'{row["known_month_count"]} / {row["scope_month_count"]}', row["unknown_month_count"]]

    for month in report["months"]:
        for view in month["scopes"]:
            key, scope, control = month["through_billing_month"], view["scope"], view["control"]
            visible = key == default and scope == "combined"
            attributes = f'data-month="{key}" data-scope="{scope}"' + ("" if visible else " hidden")
            control_rows.append(f'<tr {attributes}><th scope="row">{key}</th>' + cells([
                *amounts(control), control["unclassified_month_count"], control["known_itemized_subtotal"],
                control["control_minus_known_itemized"], f'{control["reconciled_month_count"]} / {control["scope_month_count"]}',
                TO_DATE_STATES[control["submitted_reconciliation_status"]],
            ]) + "</tr>")
            for index, row in enumerate(view["products"]):
                product_rows.append(f'<tr {attributes} data-product="{index}"><th scope="row">{show(row["product"])}</th>'
                                    + cells([*amounts(row), row["not_itemized_month_count"],
                                             row["unclassified_month_count"]]) + "</tr>")

    encoded = b64encode(download).decode("ascii")
    amounts_headings = (
        f'<th scope="col">Known subtotal ({currency})</th><th scope="col">Complete amount ({currency})</th>'
        '<th scope="col">Coverage</th><th scope="col">Known / scoped months</th>'
        '<th scope="col">Unknown amount months</th>'
    )
    empty = "" if report["products"] else "<p>No product codes were submitted.</p>"
    return f'''<section id="software-product-cost-to-date">
<h2>Products: Cost to Date</h2>
<p>From the first billing month ({show(report["first_billing_month"])}) through the selected month, inclusive.
Combined includes actuals and supplied projections. The product filter never changes the contract control or
its known itemized subtotal. A complete amount requires every month in scope to have a numeric value.
A known subtotal can still be shown when the complete amount is unavailable.</p>
<p class="actions">
<label>Through billing month <select id="product-to-date-month">{months}</select></label>
<label>Charge scope <select id="product-to-date-scope"><option value="combined">Combined</option>
<option value="actual">Actual</option><option value="projected">Supplied projection</option></select></label>
<label>Cost-to-date product <select id="product-to-date-product"><option value="">All products</option>{choices}</select></label>
<a class="download" id="product-to-date-download" download="contract-product-cost-to-date.csv"
href="data:text/csv;charset=utf-8;base64,{encoded}">Export all cost-to-date rows CSV</a>
</p>
<h3>Contract control to date</h3>
<div class="scroll"><table id="product-to-date-controls"><thead><tr>
<th scope="col">Through billing month</th>{amounts_headings}<th scope="col">Unclassified phase months</th>
<th scope="col">Known itemized subtotal ({currency})</th><th scope="col">Complete control less known itemization ({currency})</th>
<th scope="col">Reconciled / scoped months</th><th scope="col">Submitted reconciliation</th>
</tr></thead><tbody>{"".join(control_rows)}</tbody></table></div>
<p>Unclassified months have neither a known control nor a submitted charge source. They prevent a complete
actual or projection amount because they might belong to either scope. Combined already counts them among
its scoped months. The difference is not allocated to products. Even a zero difference does not establish that
every submitted month reconciled or that all products were reported.</p>
<h3>Product amounts to date</h3>
<div class="scroll"><table id="product-to-date-details"><thead><tr><th scope="col">Product</th>{amounts_headings}
<th scope="col">Not itemized months</th><th scope="col">Unclassified phase months</th>
</tr></thead><tbody>{"".join(product_rows)}</tbody></table></div>
{empty}
<p>Blank or omitted amounts are not zero. Signed credits reduce the known subtotal. Neither the submitted
amounts nor their totals are validated against an invoice.</p>
<script>
(()=>{{
 const month=document.getElementById('product-to-date-month'), scope=document.getElementById('product-to-date-scope'),
       product=document.getElementById('product-to-date-product');
 const rows=document.querySelectorAll('#product-to-date-controls tbody tr, #product-to-date-details tbody tr');
 const paint=()=>{{
   for(const row of rows) row.hidden = row.dataset.month!==month.value || row.dataset.scope!==scope.value ||
     (row.dataset.product!==undefined && product.value!=='' && row.dataset.product!==product.value);
 }};
 for(const control of [month,scope,product]) control.addEventListener('change',paint);
 paint();
}})();
</script>
</section>
'''
