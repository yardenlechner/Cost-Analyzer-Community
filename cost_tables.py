"""Named single-currency scenario tariffs for month-effective and what-if evaluation."""
from decimal import Decimal, localcontext
from fractions import Fraction
import re

from analyze import amount, tariff
from contract import month_key

DEFAULT = "Model tariffs"
BASE = "base_if_active"
COMPOSITE_BASIS = "Fixed base plus tiered usage"
MAX_DECIMAL_CHARS = 128


def pricing_clear_status(rule):
    """Explicit null means cleared, unlike zero or a product omitted from the table."""
    bands = rule.get('bands')
    if ('flat_if_active' in rule and rule['flat_if_active'] is None
            or isinstance(bands, list) and any(isinstance(b, dict) and 'rate' in b and b['rate'] is None for b in bands)):
        return 'withheld'
    if BASE in rule and rule[BASE] is None:
        return 'remaining_tiers'
    return None


def cleared_band_validation(bands):
    # Validate retained amounts and the complete original bracket geometry.
    # These probes never enter the returned catalog or a charge calculation.
    if not isinstance(bands, list):
        raise ValueError('cleared tier tariff requires a bands list')
    return [{**band, 'rate':'0'} if isinstance(band, dict) and 'rate' in band and band['rate'] is None
            else band for band in bands]


def check_month(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}", value):
        raise ValueError("expected a YYYY-MM month")
    month_key(value)


def site_decimal(value):
    """Reject binary-float tariff inputs and preserve exact decimal spellings in JSON."""
    if type(value) is int:
        value = str(value)
    if (not isinstance(value, str) or len(value) > MAX_DECIMAL_CHARS
            or re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value) is None):
        raise ValueError("base-plus-tier tariff values require nonnegative plain decimal strings or integers")
    return Decimal(value)


def normalize_composite(rule):
    bands = rule["bands"]
    if not isinstance(bands, list) or not bands:
        raise ValueError("base-plus-tier tariff requires a nonempty bands list")
    normalized = []
    for band in bands:
        if not isinstance(band, dict) or band.keys() != {"up_to", "rate"}:
            raise ValueError("base-plus-tier band requires up_to and rate")
        upper = None if band["up_to"] is None else format(site_decimal(band["up_to"]), "f")
        normalized.append(dict(up_to=upper, rate=format(site_decimal(band["rate"]), "f")))
    tariff(Decimal(0), normalized)  # Verify ordered, strictly increasing bounds and unbounded final tier.
    return {BASE:format(site_decimal(rule[BASE]), "f"), "bands":normalized}


def composite_average(charge, peak):
    if not peak:
        return None
    ratio = Fraction(charge) / Fraction(peak)
    denominator = ratio.denominator
    scale = 0
    for factor in (2, 5):
        exponent = 0
        while denominator % factor == 0:
            exponent += 1
            denominator //= factor
        scale = max(scale, exponent)
    with localcontext() as ctx:
        ctx.prec = len(str(abs(ratio.numerator))) + scale + 1 if denominator == 1 else 28
        return format(Decimal(ratio.numerator) / Decimal(ratio.denominator), "f")


def precise_tiers(peak, bands, *, base=Decimal(0), parse=amount, require_exact=False, details=None):
    """Preserve finite decimal charges and marginal rates for monthly and scenario tiers."""
    values = [peak, base, *(parse(band[key]) for band in bands for key in ("rate", "up_to") if band[key] is not None)]
    # Reserve enough decimal places and integer digits for exact differences,
    # products, carry on addition, and the one-unit sensitivity.
    whole = max(1, *(value.adjusted() + 1 for value in values))
    places = max(0, *(-value.as_tuple().exponent for value in values))
    with localcontext() as ctx:
        if whole + places <= 3 * MAX_DECIMAL_CHARS:
            ctx.prec = 2 * (whole + places) + len(str(len(bands))) + 4
        elif require_exact:
            raise ValueError("contract forecast tariff exceeds the supported exact decimal range")
        # For unusual legacy scientific magnitudes beyond the exact decimal budget,
        # retain the previously supported standard Decimal context instead of expanding.
        usage = tariff(peak, bands, details=details)
        return base + usage, usage, tariff(peak + 1, bands) - usage


def composite_metrics(peak, rule, active, *, details=None):
    """Calculate exact finite-decimal charges. Only a recurring average may round."""
    base = site_decimal(rule[BASE]) if active and BASE in rule else Decimal(0)
    if active:
        charge, usage, marginal = precise_tiers(peak, rule["bands"], base=base, parse=site_decimal, details=details)
    else:
        if details is not None:
            tariff(Decimal(0), rule["bands"], details=details)
        charge = usage = marginal = Decimal(0)
    metrics = dict(charge=format(charge, 'f'))
    if BASE in rule:
        metrics['base_charge'] = format(base, 'f')
    metrics.update(usage_charge=format(usage, 'f'), marginal=format(marginal, 'f'), average=composite_average(charge, peak))
    return metrics


def catalog(model):
    products = model.get("products", {})
    if any(BASE in spec for spec in products.values() if spec) or any(BASE in group for group in model.get("aggregate_groups", ())):
        raise ValueError("base_if_active is only supported in a dated scenario cost table")
    default = {p: {k: s[k] for k in ("bands", "flat_if_active") if k in s}
               for p, s in products.items() if s}
    tables = {DEFAULT: default}
    extra = model.get("evaluation_cost_tables", {})
    if not isinstance(extra, dict):
        raise ValueError("evaluation_cost_tables must map names to product tariffs")
    composite_tables = set()
    for name, entries in extra.items():
        if not name.strip() or name == DEFAULT or not isinstance(entries, dict) or not model.get("currency"):
            raise ValueError("invalid evaluation table name, currency or product tariffs")
        table = {}
        for product, rule in entries.items():
            if product not in products or not isinstance(rule, dict):
                raise ValueError("unknown evaluation product or invalid tariff")
            clear_status = pricing_clear_status(rule)
            if set(rule) == {"bands"}:
                bands = cleared_band_validation(rule['bands']) if clear_status == 'withheld' else rule['bands']
                tariff(amount(0), bands)
            elif set(rule) == {"flat_if_active"}:
                if clear_status is None:
                    amount(rule["flat_if_active"])
            elif rule.keys() == {BASE, "bands"}:
                if clear_status:
                    checked = normalize_composite({BASE:'0' if rule[BASE] is None else rule[BASE],
                                                   'bands':cleared_band_validation(rule['bands'])})
                    if clear_status == 'remaining_tiers':
                        rule = {'bands':checked['bands']}
                else:
                    rule = normalize_composite(rule)
                composite_tables.add(name)
            else:
                raise ValueError("choose bands, flat_if_active, or base_if_active with bands for each evaluation tariff")
            if clear_status != 'withheld':
                table[product] = rule
        tables[name] = table
    events = model.get("monthly_cost_table_events", {})
    if not isinstance(events, dict):
        raise ValueError("monthly_cost_table_events must map usage months to table names")
    for month, name in events.items():
        check_month(month)
        if name not in tables:
            raise ValueError(f"unknown evaluation table for {month}")
    if composite_tables - set(events.values()):
        raise ValueError("each base-plus-tier scenario table requires an explicit effective usage month")
    return tables, sorted(events.items())
