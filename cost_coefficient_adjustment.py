"""Apply one bound percentage, copy, or clear operation to a named table."""
from copy import deepcopy
from decimal import Decimal, localcontext
from hashlib import sha256
import json
import re

from analyze import amount
from cost_tables import BASE, DEFAULT, MAX_DECIMAL_CHARS, catalog, pricing_clear_status
from scrt_reference import model_digest

SCHEMA = 'workbench-cost-coefficients-v1'
COPY_SCHEMA = 'workbench-copy-product-pricing-v1'
COPY_OPERATION = 'copy_product_pricing'
CLEAR_SCHEMA = 'workbench-clear-pricing-metrics-v1'
CLEAR_OPERATION = 'clear_pricing_metrics'
OPERATION_TITLES = {COPY_OPERATION:'Copy product pricing', CLEAR_OPERATION:'Clear scenario pricing metrics'}
MAX_DIGITS = MAX_DECIMAL_CHARS  # Use the same decimal-spelling budget as dated base-plus-tier inputs.
DECIMAL = re.compile(r'[+-]?[0-9]+(?:\.[0-9]+)?')


def json_bytes(data):
    return (json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode('utf-8')


def plain(value):
    text = format(value, 'f') if value else '0'
    return text.rstrip('0').rstrip('.') if '.' in text else text


def decimal_text(value, field):
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str) or len(value) > MAX_DIGITS or DECIMAL.fullmatch(value) is None:
        raise ValueError(f'{field} must be a plain decimal string or an exact integer')
    return Decimal(value)


def label(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be a nonblank exact model name')
    return value


def read_request(data):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError('duplicate JSON key in cost coefficient adjustment')
        return result

    raw = json.loads(data, object_pairs_hook=unique)
    if isinstance(raw, dict) and raw.get('schema') == COPY_SCHEMA:
        required = {'schema', 'table', 'source_product', 'target_product'}
        if set(raw) not in (required, required | {'binding'}):
            raise ValueError(f'pricing copy requires {COPY_SCHEMA}, table, source_product and target_product')
        request = dict(schema=COPY_SCHEMA, **{key: label(raw[key], key)
                       for key in ('table', 'source_product', 'target_product')})
        if request['source_product'] == request['target_product']:
            raise ValueError('pricing copy requires distinct source and target products')
        return request, raw.get('binding'), 'binding' in raw
    clear = isinstance(raw, dict) and raw.get('schema') == CLEAR_SCHEMA
    required = {'schema', 'table', 'targets'} if clear else {'schema', 'table', 'percentage', 'targets'}
    if (not isinstance(raw, dict) or set(raw) not in (required, required | {'binding'})
            or raw.get('schema') not in (SCHEMA, CLEAR_SCHEMA)):
        raise ValueError('pricing clear requires schema, table and targets' if clear else
                         f'cost coefficient adjustment requires {SCHEMA}, table, percentage and targets')
    table = label(raw['table'], 'table')
    request = dict(schema=raw['schema'], table=table)
    if not clear:
        percentage = decimal_text(raw['percentage'], 'percentage')
        if percentage < -100:
            raise ValueError('percentage below -100 would make a nonnegative coefficient negative')
        request['percentage'] = plain(percentage)
    targets = raw['targets']
    if not isinstance(targets, list) or not targets:
        raise ValueError('select at least one cost coefficient')
    normalized = {}
    for target in targets:
        if not isinstance(target, dict):
            raise ValueError('a target requires a product and coefficient')
        product = label(target.get('product'), 'product')
        coefficient = target.get('coefficient')
        if coefficient == 'rate' and set(target) == {'product', 'coefficient', 'up_to'}:
            boundary = target['up_to']
            if boundary is not None:
                value = decimal_text(boundary, 'up_to')
                if value <= 0:
                    raise ValueError('up_to must be a positive MSU boundary or null for the final tier')
                boundary = plain(value)
            target = dict(product=product, coefficient=coefficient, up_to=boundary)
        elif coefficient in (BASE, 'flat_if_active') and set(target) == {'product', 'coefficient'}:
            target = dict(product=product, coefficient=coefficient)
        else:
            raise ValueError('select base_if_active, flat_if_active, or rate with an exact up_to boundary')
        key = (product, coefficient, target.get('up_to') or '')
        if key in normalized:
            raise ValueError('duplicate selected cost coefficient')
        normalized[key] = target
    request['targets'] = [normalized[key] for key in sorted(normalized)]
    return request, raw.get('binding'), 'binding' in raw


def coefficient_location(rule, target):
    field = target['coefficient']
    if field == 'rate':
        boundary = target['up_to']
        for band in rule.get('bands', ()):
            upper = band['up_to']
            if ((upper is None and boundary is None)
                    or (upper is not None and boundary is not None and amount(upper) == Decimal(boundary))):
                return band, field
    elif field in rule:
        return rule, field
    raise ValueError(f"coefficient not present in the selected table for {target['product']!r}: {field} {target.get('up_to', '')}")


def copy_rule_kind(rule):
    if pricing_clear_status(rule):
        raise ValueError('pricing copy requires complete rules without cleared coefficients')
    if 'flat_if_active' in rule:
        kind = 'flat'
        scalars = [('flat amount', rule['flat_if_active'])]
    else:
        kind = 'base_plus_tier' if BASE in rule else 'tier_only'
        bands = rule['bands']
        if (not isinstance(bands, list) or not bands
                or any(not isinstance(band, dict) or band.keys() != {'up_to', 'rate'} for band in bands)):
            raise ValueError('pricing copy requires only explicit upper bounds and rates in each tier')
        scalars = [('fixed base', rule[BASE])] if BASE in rule else []
        for band in bands:
            if band['up_to'] is not None:
                scalars.append(('tier bound', band['up_to']))
            scalars.append(('tier rate', band['rate']))
    for field, value in scalars:
        if decimal_text(value, field) < 0:
            raise ValueError(f'pricing copy requires a nonnegative {field}')
    return kind


def copy_rule(table, request):
    source_id, target_id = request['source_product'], request['target_product']
    for product in (source_id, target_id):
        if product not in table:
            raise ValueError(f'product {product!r} has no tariff in the selected named table')
    source, before = table[source_id], table[target_id]
    kind = copy_rule_kind(source)
    if kind != copy_rule_kind(before):
        raise ValueError('pricing copy requires source and target with the same tariff kind')
    table[target_id] = deepcopy(source)
    return dict(operation=COPY_OPERATION, source_product=source_id, target_product=target_id,
                pricing_rule_kind=kind, target_before=before, target_after=table[target_id],
                changed=before != source)


def adjust(original, data):
    request, supplied_binding, bound = read_request(data)
    model_sha = model_digest(original)
    digest = sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
    binding = dict(source_model_sha256=model_sha, adjustment_sha256=digest)
    if bound and supplied_binding != binding:
        raise ValueError('cost coefficient replay does not match the original model or normalized adjustment')
    tables, dates = catalog(original)
    name = request['table']
    if name == DEFAULT or name not in tables:
        raise ValueError('select an existing named scenario cost table, not the default model tariffs')
    edited = deepcopy(original)
    table = edited['evaluation_cost_tables'][name]
    if request['schema'] == COPY_SCHEMA:
        details = copy_rule(table, request)
    elif request['schema'] == CLEAR_SCHEMA:
        details = clear_coefficients(table, request)
    else:
        details = edit_coefficients(table, request)
    catalog(edited)  # Validate the exported model through the normal cost table path.
    changes = details.pop('changes', None)
    report = dict(table=name, currency=original['currency'], **details,
                  activation_months=[month for month, table in dates if table == name],
                  source_model_sha256=model_sha, adjusted_model_sha256=model_digest(edited))
    if changes is not None:
        report['changes'] = changes
    return edited, {**request, 'binding': binding}, report


def edit_coefficients(table, request):
    changes = []
    with localcontext() as context:
        # Source coefficients and percentages each contribute at most 128 digits.
        # The extra precision covers dividing the percent by 100 and adding one.
        context.prec = 2 * MAX_DIGITS + 8
        multiplier = Decimal(1) + Decimal(request['percentage']).scaleb(-2)
        for target in request['targets']:
            product = target['product']
            if product not in table:
                raise ValueError(f'product {product!r} has no tariff in the selected named table')
            location, key = coefficient_location(table[product], target)
            if location[key] is None:
                raise ValueError('selected cost coefficient is already cleared')
            # Legacy named coefficients are read as their modeled decimal values, matching analyze.amount.
            value = amount(location[key])
            if (len(value.as_tuple().digits) > MAX_DIGITS or value.as_tuple().exponent < -MAX_DIGITS
                    or value.adjusted() >= MAX_DIGITS):
                raise ValueError('selected cost coefficient is outside the supported decimal range')
            result = value * multiplier
            before, after = plain(value), plain(result)
            if len(after) > MAX_DIGITS:
                raise ValueError('adjusted coefficient exceeds the supported decimal range')
            if result != value:
                location[key] = after
            changes.append(dict(**target, before=before, after=after))
    return dict(percentage=request['percentage'], factor=plain(multiplier), changes=changes)


def clear_coefficients(table, request):
    changes = []
    for target in request['targets']:
        product = target['product']
        if product not in table:
            raise ValueError(f'product {product!r} has no tariff in the selected named table')
        location, field = coefficient_location(table[product], target)
        before = location[field]
        if before is None:
            raise ValueError('selected cost coefficient is already cleared')
        location[field] = None
        changes.append(dict(**target, before=before, after=None))
    outcomes = []
    for product in dict.fromkeys(row['product'] for row in changes):
        remaining = pricing_clear_status(table[product]) == 'remaining_tiers'
        outcomes.append(dict(product=product, tariff_status='remaining_tiers' if remaining else 'withheld',
                             tariff_source=request['table'] if remaining else None))
    return dict(operation=CLEAR_OPERATION, changes=changes, outcomes=outcomes)
