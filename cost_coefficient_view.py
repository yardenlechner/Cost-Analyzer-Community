"""Portable review and downloads for the named coefficient edit used in a report."""
from base64 import b64encode
from html import escape

from cost_coefficient_adjustment import CLEAR_OPERATION, COPY_OPERATION, OPERATION_TITLES
from tfp_production_plan_view import STYLE, table


def link(name, data, label):
    encoded = b64encode(data).decode('ascii')
    return f'<a download="{name}" href="data:application/json;base64,{encoded}">{escape(label)}</a>'


def render(report, edited, replay):
    if report.get('operation') == COPY_OPERATION:
        return render_copy(report, edited, replay)
    if report.get('operation') == CLEAR_OPERATION:
        return render_clear(report, edited, replay)
    currency = str(report['currency'])
    months = ', '.join(report['activation_months']) or 'None (explicit planning selection only)'
    labels = {'base_if_active': 'Fixed base', 'flat_if_active': 'Flat amount', 'rate': 'Tier rate'}
    changes = []
    for row in report['changes']:
        field = row['coefficient']
        units = currency + (' per MSU' if field == 'rate' else '')
        threshold = row['up_to'] or 'Unbounded final tier' if field == 'rate' else None
        changes.append((False, (row['product'], labels[field], threshold, row['before'], row['after'], units)))
    evidence = table('Selected coefficients', ('Product', 'Coefficient', 'Upper tier bound (MSU)', 'Before', 'After', 'Units'), changes)
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Scenario cost coefficient adjustment</title><style>{STYLE}</style>
<p><a href="summary.html">Capacity report</a></p><h1>Scenario cost coefficient adjustment</h1>
<p><strong>{escape(report['table'])}</strong> · {escape(report['percentage'])}% change · multiplier {escape(report['factor'])}</p>
<p>Original usage-month activation start(s) · {escape(months)}. Each activation applies until the next model event.</p>
{evidence}
<p>Only these selected monetary coefficients were multiplied. Currency, tier thresholds, activation dates, unselected fields,
other tables and legacy default tariffs were not changed. These are site-supplied scenario rates, not BMC or IBM billing terms.</p>
<p>{link('adjusted-cost-model.json', edited, 'Download adjusted model')} · {link('cost-coefficients-input.json', replay, 'Download bound adjustment input')}</p>
<p>Use the adjusted model without an adjustment input to build again. Or use the bound adjustment with the original source model.
Reuse the same SMF capture and any separate product-activity or Model Builder command inputs when reproducing the full report.</p></html>'''


def rule_table(caption, rule, currency):
    rows = []
    for field, title in (('flat_if_active', 'Flat amount'), ('base_if_active', 'Fixed base')):
        if field in rule:
            rows.append((False, (title, None, rule[field], currency)))
    for band in rule.get('bands', ()):
        upper = 'Unbounded final tier' if band['up_to'] is None else band['up_to']
        rows.append((False, ('Tier rate', upper, band['rate'], currency + ' per MSU')))
    return table(caption, ('Coefficient', 'Upper tier bound (MSU)', 'Amount', 'Units'), rows, numeric=(2,))


def render_copy(report, edited, replay):
    currency = str(report['currency'])
    months = ', '.join(report['activation_months']) or 'None (explicit planning selection only)'
    before = rule_table('Target before copy', report['target_before'], currency)
    after = rule_table('Source and target after copy', report['target_after'], currency)
    changed = 'The selected target rule was replaced.' if report['changed'] else 'The selected target already has this rule.'
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Copy product pricing</title><style>{STYLE}</style>
<p><a href="summary.html">Capacity report</a></p><h1>Copy product pricing</h1>
<p>Table <strong>{escape(report['table'])}</strong> · Source <strong>{escape(report['source_product'])}</strong> ·
 Target <strong>{escape(report['target_product'])}</strong></p>
<p>{changed} Usage-month activation start(s) for this table · {escape(months)}.</p>
{before}{after}
<p>The copy preserves the source and the target's product identity and eligibility. It does not copy another table,
 change the currency, dates, or usage, or calculate vendor charges. If the target has different measured usage,
 its scenario charge can differ even though the pricing rule now matches the source.</p>
<p>{link('adjusted-cost-model.json', edited, 'Download adjusted model')} · {link('cost-coefficients-input.json', replay, 'Download bound copy input')}</p>
<p>Build with the adjusted model and no edit input, or reuse the bound copy with the original model.
Reuse the same SMF capture and separate activity or Model Builder command inputs for full reproduction.</p></html>'''


def render_clear(report, edited, replay):
    title = OPERATION_TITLES[CLEAR_OPERATION]
    months = ', '.join(report['activation_months']) or 'None (explicit planning selection only)'
    currency = str(report['currency'])
    labels = {'base_if_active':'Fixed base', 'flat_if_active':'Flat amount', 'rate':'Tier rate'}
    evidence = table('Cleared pricing metrics', ('Product', 'Metric', 'Upper tier bound (MSU)', 'Before', 'After', 'Units'), [
        (False, (row['product'], labels[row['coefficient']],
                 (row['up_to'] or 'Unbounded final tier') if row['coefficient'] == 'rate' else None,
                 row['before'], 'Cleared (not zero)', currency + (' per MSU' if row['coefficient'] == 'rate' else '')))
        for row in report['changes']], numeric=(3,))
    outcomes = table('Pricing basis after clear', ('Product', 'Tariff source', 'Result'), [
        (False, (row['product'], row['tariff_source'] or 'None',
                 'Remaining named tier rates' if row['tariff_status'] == 'remaining_tiers' else 'Charge withheld'))
        for row in report['outcomes']])
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>{STYLE}</style>
<p><a href="summary.html">Capacity report</a></p><h1>{title}</h1>
<p>Table <strong>{escape(report['table'])}</strong> · Usage-month activation starts · {escape(months)}.</p>
{evidence}{outcomes}
<p>Removing a fixed base leaves the remaining complete named tier schedule. A missing tier rate or flat amount withholds the
scenario charge. There is no fallback to another table or to the default model tariffs. Supplied contract amounts are not cleared.</p>
<p>{link('adjusted-cost-model.json', edited, 'Download adjusted model')} · {link('cost-coefficients-input.json', replay, 'Download bound clear input')}</p>
<p>Build with the adjusted model and no edit input, or reuse the bound request with the original model and the same evidence inputs.</p></html>'''
