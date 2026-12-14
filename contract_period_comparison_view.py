"""Priced grouped and stacked billing terms with exact visible evidence."""
from base64 import b64encode
from decimal import Decimal
from fractions import Fraction
from html import escape

from contract_period_comparison import fixed


def text(value):
    return "—" if value is None else escape(str(fixed(value)))


def cells(*values):
    return "".join(f"<td>{text(value)}</td>" for value in values)


def status(value, *, prefix=False):
    if value == "projected":
        return "Includes supplied projection" if prefix else "Supplied projection"
    return "Actual" if value == "actual" else "Unavailable"


def event(row):
    month = row["budget_event_effective_billing_month"]
    label = row["budget_event_label"]
    return None if month is None else f"{month} · {label}" if label else month


def chart(report, metric, label, *, first=False):
    rows = report["months"]
    values = [Fraction(row[side][metric]) for row in rows for side in ("reference","comparison") if row[side][metric] is not None]
    ceiling = max((abs(value) for value in values), default=0) or 1
    body = []
    for row in rows:
        measures = []
        for side in ("reference", "comparison"):
            ledger = row[side]
            original = ledger[metric]
            kind = ledger["charge_source"]
            when = ledger["billing_month"]
            if original is None:
                mark = '<span class="missing">×</span>'
            else:
                value = Fraction(original)
                width = round(abs(value) / ceiling * 5000)
                position = 5000 if value >= 0 else 5000 - width
                # 5000 maps to 50%; positions are bounded integers, not prices.
                mark = (f'<span class="{side} {kind}{" zero" if value == 0 else ""}" '
                        f'style="left:{position/100:.2f}%;width:{width/100:.2f}%"></span>')
            measures.append(f'<div class="measure"><span>{text(report[side]["label"])} · {when}</span>'
                            f'<div class="axis" aria-hidden="true">{mark}</div><span>{text(original)} · {status(kind)}</span></div>')
        body.append(f'<li><b>{row["ordinal_month"]:02}</b>{"".join(measures)}</li>')
    hidden = "" if first else " hidden"
    return (f'<section id="comparison-chart-{metric}" data-view="grouped" data-metric="{metric}"{hidden}><h3>{label} ({text(report["delta_currency"])})</h3>'
            '<p>Zero is the center mark. Credits or negative variances extend to the left. Stripes indicate supplied '
            'projections and × marks unavailable data. Amounts shown next to the bars are exact.</p>'
            f'<ol class="grouped">{"".join(body)}</ol></section>')


STACK_DETAIL = (("month", "Billing month"), ("ordinal", "Billing month ordinal"),
                ("budget", "Effective budget"), ("charge", "Charge"), ("variance", "Variance"),
                ("source", "Charge source"), ("event", "Active budget event"))


def budget_month_detail(row):
    return dict(month=row["billing_month"],budget=row["budget"],charge=row["charge"],
                variance=row["variance"],source=status(row["charge_source"]),event=event(row))


def scale_limit(rows, sides, metric):
    """Use an input amount's exact magnitude, keeping proper decimal precision."""
    return max((Decimal(str(row[side][metric])).copy_abs() for row in rows for side in sides if row[side][metric] is not None),
               default=None)


def stacked_mark(original, limit, side, source):
    if original is None:
        return '<span class="stack-missing" data-mark="missing">×</span>'
    if not original:
        return '<span class="stack-zero" data-mark="zero"></span>'
    value = Fraction(original)
    half_height = round(abs(value) / Fraction(limit) * 5000)
    anchor = "top" if value < 0 else "bottom"
    mark = "negative" if value < 0 else "positive"
    return (f'<span class="stack-bar {side} {source}" data-mark="{mark}" '
            f'style="{anchor}:50%;height:{half_height/100:.2f}%"></span>')


def stacked_chart(report, metric, label, *, first=False):
    rows = report["months"]
    comparable = report["delta_currency"] is not None
    sides = sorted(("reference","comparison"), key=lambda side:report[side]["start_billing_month"])
    shared = scale_limit(rows, sides, metric) if comparable else None
    plots, details = [], []
    initial = []
    for side in sides:
        name = report[side]["label"]
        currency = report[side]["currency"]
        limit = shared if comparable else scale_limit(rows, (side,), metric)
        scale_note = "No known amount" if limit is None else (
            "Zero line only" if not limit else f"Scale −{fixed(limit)} to +{fixed(limit)} {currency}")
        ticks = (f'<span class="stack-top">+{text(limit)}</span><span class="stack-bottom">−{text(limit)}</span>'
                 if limit else "")
        points = []
        detail_id = f"stack-{metric}-{side}-detail"
        for ordinal,pair in enumerate(rows,1):
            row = pair[side]
            amount = row[metric]
            when = row["billing_month"]
            detail = dict(budget_month_detail(row),ordinal=f"{ordinal:02}")
            data = " ".join(f'data-{key}="{text(item)}"' for key,item in detail.items())
            qualifier = status(row["charge_source"])
            description = f"{name}, {when}, month {ordinal:02}. {label} {fixed(amount)} {currency}. {qualifier}." if amount is not None else (
                f"{name}, {when}, month {ordinal:02}. {label} unavailable.")
            if ordinal == 1:
                initial.append((name,when))
                terms = "".join(f'<dt>{key}</dt><dd data-detail="{key_id}">{text(detail[key_id])}</dd>'
                                for key_id,key in STACK_DETAIL)
                details.append(f'<article class="stack-detail" id="{detail_id}"><h4>{text(name)} · {text(currency)}</h4>'
                               f'<dl>{terms}</dl></article>')
            points.append(f'<button type="button" class="stack-point" data-stack-point="{side}" {data} '
                          f'data-value="{text(amount)}" aria-label="{text(description)}" aria-controls="{detail_id}" '
                          f'aria-pressed="{str(ordinal==1).lower()}" tabindex="{0 if ordinal==1 else -1}">'
                          '<span class="stack-plot" aria-hidden="true">'
                          + stacked_mark(amount, limit, side, row["charge_source"])
                          + f'</span><span class="stack-ordinal">{ordinal:02}</span><span class="stack-date">{text(when)}</span>'
                          f'<span class="stack-amount">{text(amount)}</span></button>')
        plots.append(f'<section class="stack-period" data-stack-side="{side}" data-currency="{text(currency)}" '
                     f'data-scale-max="{text(limit)}"><h4>{text(name)} · {text(currency)}</h4>'
                     f'<p class="stack-scale">{text(scale_note)}</p><div class="stack-grid">'
                     f'<div class="stack-axis" aria-hidden="true">{ticks}<span class="stack-center">0</span></div>'
                     f'{"".join(points)}</div></section>')
    if comparable:
        scale_description = f"Shared scale in {text(report['delta_currency'])} for this metric."
    else:
        scale_description = "Independent scales for different currencies. Bar heights must not be compared between currencies."
    # The content is exact evidence from the same report object as the tables and downloads.
    current = " · ".join(f"{text(name)} {text(when)}" for name,when in initial)
    return (f'<section id="comparison-stacked-{metric}" data-view="stacked" data-metric="{metric}"'
            f'{" hidden" if not first else ""}><h3>{label} by period</h3>'
            f'<p class="stack-scale-note">{scale_description}</p>'
            '<p>Charts align by billing month position. Focus a month and use the Left or Right Arrow keys to compare that interval '
            'in both periods. The listed dates and values are the original ledger values. A dot marks zero, × marks '
            'unavailable, and striped bars indicate supplied projections.</p>'
            '<div class="stack-scroll" tabindex="0" aria-label="Horizontally scroll both stacked periods" role="region">'
            f'<div class="stack-track">{"".join(plots)}</div></div>'
            f'<p class="stack-status" role="status">Aligned month 01 · {current}</p>'
            f'<div class="stack-details">{"".join(details)}</div></section>')


def table(report, *, prefix=False):
    section = "cumulative" if prefix else "monthly"
    scope = "To date within each period" if prefix else "By billing month"
    field = "cumulative_" if prefix else ""
    headings = ("Billing month", "Budget", "Charge", "Variance", "Source",
                "Missing billing months" if prefix else "Active budget event")
    labels = [report[side]["label"] + " (" + report[side]["currency"] + ")" for side in ("reference", "comparison")]
    top = "".join(f'<th scope="colgroup" colspan="6">{text(label)}</th>' for label in labels)
    cols = "".join(f'<th scope="col">{label}</th>' for label in headings*2 + ("Budget", "Charge", "Variance"))
    body = []
    for row in report["months"]:
        result = []
        for side in ("reference", "comparison"):
            period = row[side]
            result.extend([period["billing_month"], *(period[field+key] for key in ("budget", "charge", "variance")),
                           status(period["cumulative_charge_source"] if prefix else period["charge_source"], prefix=prefix),
                           (", ".join(period["cumulative_missing_billing_months"]) or None) if prefix else event(period)])
        result.extend(row["delta"][field+key] for key in ("budget", "charge", "variance"))
        body.append(f'<tr><th scope="row">{row["ordinal_month"]:02}</th>{cells(*result)}</tr>')
    return (f'<div class="scroll"><table id="comparison-{section}"><caption>{scope}</caption><colgroup></colgroup>'
            '<colgroup span="6"></colgroup><colgroup span="6"></colgroup><colgroup span="3"></colgroup><thead>'
            f'<tr><th rowspan="2" scope="col">Billing month ordinal</th>{top}'
            f'<th scope="colgroup" colspan="3">Comparison minus reference</th></tr><tr>{cols}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def render(report, csv, structured):
    reference, comparison = report["reference"], report["comparison"]
    periods = "".join(f'<li><strong>{text(item["label"])}</strong> · {text(item["start_billing_month"])} to '
                      f'{text(item["end_billing_month"])} · {text(item["currency"])}</li>' for item in (reference,comparison))
    comparable = report["delta_currency"] is not None
    mode = "grouped" if comparable else "stacked"
    grouped = (chart(report,"charge","Monthly charge",first=True) + chart(report,"variance","Monthly variance")
               if comparable else '<p id="comparison-currency-mismatch">Currencies differ. No common chart, change amounts, '
                                    'or conversions are shown. Use the independent scales in Stacked.</p>')
    graphs = (f'<section id="comparison-interactive" data-default-view="{mode}"><h2>Billing-month charts</h2>'
              '<div class="actions" role="group" aria-label="Chart layout">'
              f'<button type="button" data-layout="grouped" aria-pressed="{str(comparable).lower()}"'
              f'{" disabled" if not comparable else ""}>Grouped</button> '
              f'<button type="button" data-layout="stacked" aria-pressed="{str(not comparable).lower()}">Stacked</button></div>'
              '<div class="actions" role="group" aria-label="Chart metric">'
              '<button type="button" data-chart="charge" aria-pressed="true">Monthly charge</button> '
              '<button type="button" data-chart="variance" aria-pressed="false">Monthly variance</button></div>'
              + grouped + stacked_chart(report,"charge","Monthly charge",first=not comparable)
              + stacked_chart(report,"variance","Monthly variance") + "</section>")
    downloads = " · ".join(
        f'<a download="contract-period-comparison.{suffix}" href="data:{mimetype};base64,{b64encode(data).decode("ascii")}">{label}</a>'
        for suffix,mimetype,data,label in (("csv","text/csv",csv,"Download exact CSV"),
                                           ("json","application/json",structured,"Download comparison evidence")))
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Contract period comparison</title>
<style>
body{{font:16px system-ui;max-width:1450px;margin:2rem auto;padding:0 1rem;color:#18333d}}
h1,h2,h3{{line-height:1.2}}p{{max-width:92ch;line-height:1.55}}a{{color:#08707a}}
.scroll{{overflow:auto;margin:1rem 0 1.5rem}}table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}
caption{{text-align:left;font-weight:bold;padding:.5rem 0}}th,td{{padding:.55rem;text-align:left;border:1px solid #d5e3e5;vertical-align:top}}
thead{{background:#eaf3f3}}thead th{{min-width:4rem}}td{{max-width:18rem;overflow-wrap:anywhere}}
button{{font:inherit;padding:.45rem .7rem;border:1px solid #426872;background:white;border-radius:5px;color:#18333d}}
button[aria-pressed=true]{{background:#123b48;color:#fff}}.grouped{{list-style:none;padding:0;overflow:auto}}
.grouped li{{display:grid;grid-template-columns:2rem 1fr;gap:.25rem .6rem;padding:.4rem .1rem;border-bottom:1px solid #ddd;min-width:530px}}
.grouped b{{grid-row:span 2;align-self:center;font-variant-numeric:tabular-nums}}
.measure{{display:grid;grid-template-columns:minmax(9rem,1fr) minmax(9rem,1.4fr) minmax(9rem,1fr);gap:.5rem;align-items:center}}
.measure span{{overflow-wrap:anywhere}}.axis{{position:relative;height:.85rem;background:#eef4f4}}
.axis:before{{position:absolute;content:"";left:50%;height:100%;border-left:1px solid #67787d}}
.axis span{{position:absolute;display:block;height:100%;min-width:1px}}.axis .reference{{background:#087083}}
.axis .comparison{{background:#6d487f}}.axis .projected{{background-image:repeating-linear-gradient(45deg,#ffffff00 0 3px,#ffffffa8 3px 5px)}}
.axis .zero{{min-width:3px}}.axis .missing{{left:50%;height:auto;top:-.3rem;color:#435b63}}
#comparison-interactive{{margin-bottom:1.5rem}} .actions{{margin:.5rem 0}} button:disabled{{opacity:.6}}
.stack-scroll{{overflow-x:auto;border:1px solid #d5e3e5;padding:.6rem}} .stack-track{{min-width:820px}}
.stack-period h4,.stack-scale{{margin:.25rem 0;overflow-wrap:anywhere}} .stack-period+.stack-period{{margin-top:1.4rem}}
.stack-status{{overflow-wrap:anywhere}}
.stack-grid{{display:grid;grid-template-columns:minmax(4rem,6rem) repeat(12,minmax(3.6rem,1fr));gap:.25rem}}
.stack-axis{{position:relative;height:7rem;font-size:.78rem;font-variant-numeric:tabular-nums}}
.stack-axis span{{position:absolute;right:0;max-width:100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.stack-top{{top:0}}.stack-center{{top:50%;transform:translateY(-50%)}}.stack-bottom{{bottom:0}}
.stack-point{{display:grid;grid-template-rows:7rem auto auto auto;align-content:start;min-width:0;text-align:center;
  font-size:.85rem;gap:.13rem;overflow-wrap:anywhere;padding:0 .12rem .35rem;border:0;color:inherit}}
.stack-point:focus-visible{{outline:2px solid #1d525c;outline-offset:2px}}
.stack-point[aria-pressed=true]{{background:#daeded;color:#18333d;box-shadow:inset 0 0 0 2px #23858a}}
.stack-plot{{position:relative;background:#eef4f4;width:100%;height:7rem}}
.stack-plot:before{{content:"";position:absolute;inset-inline:0;top:50%;border-bottom:1px solid #67787d}}
.stack-bar,.stack-zero,.stack-missing{{position:absolute;display:block;inset-inline:25%}}
.stack-bar.reference,.stack-zero{{background:#087083}}.stack-bar.comparison{{background:#6d487f}}
.stack-bar.projected{{background-image:repeating-linear-gradient(45deg,#ffffff00 0 2px,#ffffffa8 2px 4px)}}
.stack-bar{{min-height:1px}}.stack-zero{{top:50%;height:.3rem;width:.3rem;border-radius:50%;inset-inline:calc(50% - .15rem);
  transform:translateY(-50%)}}.stack-missing{{top:50%;transform:translateY(-50%);font-weight:bold;color:#435b63}}
.stack-date{{font-variant-numeric:tabular-nums}}.stack-ordinal{{font-size:.78rem}}
.stack-details{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,18rem),1fr));gap:1rem}}
.stack-detail{{padding:.65rem .8rem;border:1px solid #d5e3e5}}
.stack-detail h4{{margin:.25rem 0}}.stack-detail dl{{display:grid;grid-template-columns:max-content 1fr;gap:.25rem .6rem}}
.stack-detail dd{{margin:0;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}}
@media print{{.actions,[download]{{display:none}}th,td{{padding:.2rem;font-size:.7rem}}}}
</style>
<p><a href="contract.html">Contract and consumption</a></p>
<h1>Contract period comparison</h1>
<p>{text(report["contract_scope"])} · {text(report["solution"])}. The site supplied both billing ledgers as two
periods of the same contract. Rows align by position in each period, not by calendar date.</p>
<ul>{periods}</ul>
<p>{downloads}</p>
{graphs}
<h2>Period evidence</h2>
<p>Variance equals charge minus budget. A dash means unavailable, not zero. A cumulative amount starts at the
first month of its own period and is withheld after any unresolved charge. An actual can be compared with a
supplied projection only as the two declared values, not as two actual charges. No charges are inferred from SMF
or scenario prices, and the inputs are not validated against invoices.</p>
{table(report)}{table(report,prefix=True)}
<script>
(()=>{{
const root=document.getElementById('comparison-interactive');
const layouts=root.querySelectorAll('[data-layout]'), metrics=root.querySelectorAll('[data-chart]');
const panels=root.querySelectorAll('[data-view][data-metric]'), points=root.querySelectorAll('[data-stack-point]');
let view=root.dataset.defaultView, metric='charge', ordinal='01';
function updateInterval(){{
 for(const panel of root.querySelectorAll('[data-view="stacked"]')){{
  const captions=[];
  for(const point of panel.querySelectorAll('[data-stack-point]')){{
   const selected=point.dataset.ordinal===ordinal;
   point.setAttribute('aria-pressed',String(selected));
   point.tabIndex=selected?0:-1;
   if(!selected)continue;
   const detail=document.getElementById(point.getAttribute('aria-controls'));
   for(const field of detail.querySelectorAll('[data-detail]')) field.textContent=point.dataset[field.dataset.detail];
   captions.push(detail.querySelector('h4').textContent+' '+point.dataset.month+' · '+point.dataset[panel.dataset.metric]);
  }}
  const message='Aligned month '+ordinal+' · '+captions.join(' · ');
  const live=panel.querySelector('.stack-status');
  if(live.textContent!==message)live.textContent=message;
 }}
}}
function display(){{
 for(const button of layouts)button.setAttribute('aria-pressed',String(button.dataset.layout===view));
 for(const button of metrics)button.setAttribute('aria-pressed',String(button.dataset.chart===metric));
 for(const panel of panels)panel.hidden=panel.dataset.view!==view||panel.dataset.metric!==metric;
 updateInterval();
}}
for(const button of layouts)button.addEventListener('click',()=>{{view=button.dataset.layout;display()}});
for(const button of metrics)button.addEventListener('click',()=>{{metric=button.dataset.chart;display()}});
for(const point of points){{
 point.addEventListener('click',()=>{{ordinal=point.dataset.ordinal;updateInterval()}});
 point.addEventListener('keydown',event=>{{
  const siblings=[...point.parentElement.querySelectorAll('[data-stack-point]')];
  const index=siblings.indexOf(point);
  const movement={{ArrowLeft:index-1,ArrowRight:index+1,Home:0,End:siblings.length-1}};
  if(!(event.key in movement))return;
  event.preventDefault();
  const next=siblings[Math.min(siblings.length-1,Math.max(0,movement[event.key]))];
  ordinal=next.dataset.ordinal;
  updateInterval();
  next.focus();
 }});
}}
display();
}})();
</script>
</html>"""
