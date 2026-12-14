"""Evaluate one Production solution over twelve site-local usage months."""
import csv
from fractions import Fraction
from io import StringIO
import re

from contract import literal_cell
from tfp_usage import QUANTITY_UNIT, fields, label
from usage_period import BMC, CALENDAR, Policy

NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")
DEFAULT_ENTITLEMENT_PERCENT = (8, 8, 9) * 4


def quantity(value, name):
    """Input decimals are strings so JSON float decoding never discards MSUs."""
    if not isinstance(value, str) or len(value) > 128 or not NUMBER.fullmatch(value):
        raise ValueError(f"TFP {name} requires a nonnegative decimal string (up to 128 characters)")
    return Fraction(value)


def exact(value):
    """Emit exact decimal strings, or numerator/denominator for repeating fractions."""
    if value is None:
        return None
    denominator = value.denominator
    twos = fives = 0
    while denominator % 2 == 0:
        twos += 1
        denominator //= 2
    while denominator % 5 == 0:
        fives += 1
        denominator //= 5
    if denominator != 1:
        return str(value)
    places = max(twos, fives)
    if not places:
        return str(value.numerator)
    coefficient = abs(value.numerator) * 2**(places - twos) * 5**(places - fives)
    digits = str(coefficient).zfill(places + 1)
    return ("-" if value < 0 else "") + digits[:-places] + "." + digits[-places:]


def entitlement_percentages(values):
    if not isinstance(values, list) or len(values) != 12:
        raise ValueError("TFP monthly entitlement distribution requires twelve percentages in usage-month order")
    percentages = tuple(quantity(value, "monthly entitlement percentage") for value in values)
    if sum(percentages) != 100:
        raise ValueError("TFP monthly entitlement percentages must sum to exactly 100")
    return percentages


def annual_terms(terms, policy, start, end, solution_id, show_prices):
    if terms is None:
        return None, "not supplied", None, "not supplied", None
    if not fields(terms, ("solution_id", "usage_period", "first_usage_month", "end_usage_month_exclusive", "unit"),
                  ("entitlement_msu", "pricing", "monthly_entitlement_percent")):
        raise ValueError("TFP annual terms require a scoped solution, usage basis, bounds and unit")
    label(terms["solution_id"], "annual terms solution ID")
    if terms["usage_period"] not in (CALENDAR, BMC):
        raise ValueError("TFP annual terms require a calendar or bmc usage period")
    scoped = Policy({"usage_period": terms["usage_period"]})
    first, stop = (scoped.window(terms[key]).usage for key in ("first_usage_month", "end_usage_month_exclusive"))
    if first >= stop:
        raise ValueError("TFP annual terms require increasing usage-month bounds")
    entitlement = quantity(terms["entitlement_msu"], "annual entitlement") if "entitlement_msu" in terms else None
    distribution = ("default", DEFAULT_ENTITLEMENT_PERCENT)
    if "monthly_entitlement_percent" in terms:
        distribution = "supplied", entitlement_percentages(terms["monthly_entitlement_percent"])
    pricing = None
    if show_prices and "pricing" in terms:
        item = terms["pricing"]
        if not fields(item, ("currency", "overage_per_msu")) or not isinstance(item["currency"], str) or not re.fullmatch(r"[A-Z]{3}", item["currency"]):
            raise ValueError("TFP pricing requires a three-letter currency and overage_per_msu")
        pricing = item["currency"], quantity(item["overage_per_msu"], "overage rate")
    if terms["solution_id"] != solution_id or terms["unit"] != QUANTITY_UNIT or terms["usage_period"] != policy.mode:
        return None, "wrong solution, usage basis or unit", None, "no applicable annual entitlement", None
    if (first, stop) != (start, end):
        return None, "does not cover the exact plan year", None, "no applicable annual entitlement", None
    if entitlement is None:
        return None, "not supplied", None, "no applicable annual entitlement", None
    return entitlement, "applicable", pricing, "available" if pricing is not None else "not supplied", distribution


def cumulative_checkpoints(rows, values, allocations, default):
    """Compare the same inclusive prefix without counting forecasts as observed use."""
    observed, allocated = Fraction(0), Fraction(0)
    observed_count = 0
    forecast, missing = [], []
    checkpoints = []
    for row, actual, allocation in zip(rows, values, allocations):
        usage = row['usage_month']
        if row['state'] == 'observed':
            observed += actual
            observed_count += 1
        elif row['state'] == 'forecast':
            forecast.append(usage)
        else:
            missing.append(usage)
        if allocation is not None and allocated is not None:
            allocated += allocation
        else:
            allocated = None
        observed_prefix = observed if not forecast and not missing else None
        difference = None if observed_prefix is None or allocated is None else observed_prefix - allocated
        checkpoints.append(dict(through_usage_month=usage, period_start=rows[0]['period_start'],
                                period_end_exclusive=row['period_end_exclusive'], observed_months=observed_count,
                                forecast_usage_months=list(forecast), missing_usage_months=list(missing),
                                observed_msu=exact(observed_prefix), allocated_entitlement_msu=exact(allocated),
                                observed_minus_entitlement_msu=exact(difference)))
    return dict(default_through_usage_month=default, rows=checkpoints)


def remaining_plan(rows, values, entitlement, annual_baseline, annual_modeled):
    """Subtract only the uninterrupted observed prefix from annual entitlement."""
    count = next((i for i, row in enumerate(rows) if row["state"] != "observed"), len(rows))
    observed = sum(values[:count], Fraction(0))
    later = sum((amount for row, amount in zip(rows[count:], values[count:])
                 if row["state"] == "observed"), Fraction(0))
    return dict(observed_through=rows[count - 1]["usage_month"] if count else None,
                observed_msu=exact(observed) if count else None,
                remaining_entitlement_msu=exact(entitlement - observed) if entitlement is not None else None,
                remaining_months=len(rows) - count,
                later_observed_msu=exact(later) if annual_baseline is not None else None,
                baseline_forecast_msu=exact(annual_baseline - observed - later) if annual_baseline is not None else None,
                modeled_forecast_msu=exact(annual_modeled - observed - later) if annual_modeled is not None else None)


def first_crossing(rows, values, entitlement):
    """Stop at the first unknown month or strict excess, whichever comes first."""
    if entitlement is None:
        return dict(status="unavailable")
    total = Fraction(0)
    forecast = False
    previous = None
    for row, amount in zip(rows, values):
        month = row["usage_month"]
        if amount is None:
            return dict(status="incomplete", missing_usage_month=month)
        forecast |= row["state"] == "forecast"
        if total + amount > entitlement:
            return dict(status="crossed", usage_month=month, state=row["state"],
                        includes_forecast=forecast, cumulative_msu=exact(total + amount),
                        previous_usage_month=previous, previous_msu=exact(total) if previous else None)
        total += amount
        previous = month
    return dict(status="within", cumulative_msu=exact(total))


def forecast_resets(rows, baseline, modeled, total, entitlement, price):
    """Restore one forecast at a time, leaving every other month modeled."""
    results = []
    if total is None:
        return results
    for row, original, current in zip(rows, baseline, modeled):
        if row["state"] != "forecast":
            continue
        revised = total - current + original
        excess = revised - entitlement if entitlement is not None else None
        item = dict(usage_month=row["usage_month"], modeled_msu=exact(current), baseline_msu=exact(original),
                    annual_msu=exact(revised), annual_over_under_msu=exact(excess))
        if price is not None:
            item["annual_overage_charge"] = exact(max(0, excess) * price[1])
        results.append(item)
    return results


def forecast_limits(rows, modeled, total, entitlement):
    """Find the maximum nonnegative usage compatible with all other modeled months."""
    limits = []
    if total is None or entitlement is None:
        return limits
    for row, current in zip(rows, modeled):
        if row["state"] != "forecast":
            continue
        other = total - current
        available = entitlement - other
        limits.append(dict(usage_month=row["usage_month"], modeled_msu=exact(current),
                           other_months_msu=exact(other), feasible=available >= 0,
                           maximum_msu=exact(available) if available >= 0 else None))
    return limits


def evaluate(plan, config, usage, *, show_prices=False):
    """Use supplied MSUs or exact, fully covered Workbench monthly observations."""
    if not fields(plan, ("solution_id", "unit", "usage_period", "first_usage_month", "months"),
                  ("scale_forecast_percent", "annual_terms", "as_of_usage_month")):
        raise ValueError("tfp_production_plan requires a solution, unit, usage basis, first month and twelve rows")
    solution_id = label(plan["solution_id"], "plan solution ID")
    solution = config.solutions.get(solution_id)
    if solution is None or solution["kind"] != "Production" or plan["unit"] != QUANTITY_UNIT:
        raise ValueError("TFP planning requires a declared Production solution series in MSU")
    policy = config.policy
    if plan["usage_period"] != policy.mode:
        raise ValueError("TFP plan usage period must match the model's usage period")
    current = first = policy.window(plan["first_usage_month"]).usage
    if not isinstance(plan["months"], list) or len(plan["months"]) != 12:
        raise ValueError("TFP plan requires twelve consecutive usage-month rows")
    scales = plan.get("scale_forecast_percent", {})
    if not isinstance(scales, dict):
        raise ValueError("TFP forecast scale must be keyed by usage month")
    remaining_scales = set(scales)
    capture = {month["usage"]: row for month in usage["months"] for row in month["rows"]
               if row["solution_id"] == solution_id and row["complete"]}
    rows = []
    dated_values, dated_modeled = [], []
    for item in plan["months"]:
        if not fields(item, ("usage_month", "state"), ("consumed_msu", "source")) or item["usage_month"] != current:
            raise ValueError("TFP plan requires consecutive rows in usage-month order without gaps or duplicates")
        window = policy.window(current)
        state, source = item["state"], item.get("source", "supplied")
        if current in scales and state != "forecast":
            raise ValueError("TFP scale can only change explicitly forecast months")
        scale = quantity(scales[current], "forecast percent") if current in scales else None
        remaining_scales.discard(current)
        baseline = None
        if state == "observed" and source == "tfp-monthly" and "consumed_msu" not in item:
            if current in capture:
                baseline = Fraction(*capture[current]["complete_value_fraction"])
            else:
                state = "missing"
        elif state in ("observed", "forecast") and source == "supplied" and "consumed_msu" in item:
            baseline = quantity(item["consumed_msu"], "consumed MSU")
        elif state == "missing" and source == "supplied" and "consumed_msu" not in item:
            source = "none"
        else:
            raise ValueError("TFP month requires observed/forecast MSU, an observed tfp-monthly source, or no value for missing")
        modeled = baseline if scale is None else baseline * scale / 100
        dated_values.append(baseline)
        dated_modeled.append(modeled)
        rows.append(dict(usage_month=current, **window.metadata(), state=state, source=source,
                         scale_forecast_percent=exact(scale), baseline_msu=exact(baseline), modeled_msu=exact(modeled),
                         change_msu=exact(None if baseline is None else modeled - baseline)))
        current = window.end.isoformat()[:7]
    if remaining_scales:
        raise ValueError("TFP forecast scale names a month outside the plan")
    if 'as_of_usage_month' in plan:
        default_through = plan['as_of_usage_month']
        if not any(row['usage_month'] == default_through for row in rows):
            raise ValueError('TFP as_of_usage_month must identify one usage month in the plan')
    else:
        default_through = next((row['usage_month'] for row in reversed(rows) if row['state'] == 'observed'), first)
    entitlement, entitlement_status, price, price_status, distribution = annual_terms(
        plan.get("annual_terms"), policy, first, current, solution_id, show_prices)
    distribution_source, percentages = distribution if distribution is not None else (None, (None,) * 12)
    allocations = [entitlement * percent / 100 if percent is not None else None for percent in percentages]
    for row, percent, allocation in zip(rows, percentages, allocations):
        # An allocation is a share of entitlement, irrespective of observed or forecast usage.
        row.update(entitlement_percent=exact(percent),
                   allocated_entitlement_msu=exact(allocation))
    baseline_values = [v for v in dated_values if v is not None]
    modeled_values = [v for v in dated_modeled if v is not None]
    complete = len(baseline_values) == 12
    known_baseline = sum(baseline_values) if baseline_values else None
    known_modeled = sum(modeled_values) if modeled_values else None
    annual_baseline = known_baseline if complete else None
    annual_modeled = known_modeled if complete else None
    baseline_over_under = annual_baseline - entitlement if complete and entitlement is not None else None
    modeled_over_under = annual_modeled - entitlement if complete and entitlement is not None else None
    annual = dict(complete=complete, observed_months=sum(row["state"] == "observed" for row in rows),
                  forecast_months=sum(row["state"] == "forecast" for row in rows),
                  missing_usage_months=[row["usage_month"] for row in rows if row["state"] == "missing"],
                  known_baseline_msu=exact(known_baseline), known_modeled_msu=exact(known_modeled),
                  baseline_msu=exact(annual_baseline), modeled_msu=exact(annual_modeled),
                  change_msu=exact(annual_modeled - annual_baseline if complete else None),
                  entitlement_status=entitlement_status, entitlement_msu=exact(entitlement),
                  entitlement_distribution_source=distribution_source,
                  baseline_over_under_msu=exact(baseline_over_under), modeled_over_under_msu=exact(modeled_over_under))
    if show_prices:
        if price is not None and not complete:
            price_status = "incomplete usage"
        annual["overage_status"] = price_status
        if price_status == "available":
            currency, rate = price
            baseline_charge = max(0, baseline_over_under) * rate
            modeled_charge = max(0, modeled_over_under) * rate
            annual.update(currency=currency, overage_per_msu=exact(rate), baseline_overage_charge=exact(baseline_charge),
                          modeled_overage_charge=exact(modeled_charge),
                          change_in_overage_charge=exact(modeled_charge - baseline_charge))
    return dict(solution_id=solution_id, solution_name=solution["name"], kind="Production", unit=QUANTITY_UNIT,
                usage_period=policy.mode, first_usage_month=first, end_usage_month_exclusive=current,
                months=rows, annual=annual,
                forecast_limits=forecast_limits(rows, dated_modeled, annual_modeled, entitlement),
                forecast_resets=forecast_resets(rows, dated_values, dated_modeled, annual_modeled, entitlement, price),
                first_crossing=dict(baseline=first_crossing(rows, dated_values, entitlement),
                                    modeled=first_crossing(rows, dated_modeled, entitlement)),
                remaining=remaining_plan(rows, dated_values, entitlement, annual_baseline, annual_modeled),
                cumulative=cumulative_checkpoints(rows, dated_values, allocations, default_through))


CSV_COLUMNS = ("usage_month", "usage_period", "period_start", "period_end_exclusive", "state", "source",
               "scale_forecast_percent", "baseline_msu", "modeled_msu", "change_msu",
               "entitlement_percent", "allocated_entitlement_msu")


def csv_bytes(report):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(CSV_COLUMNS)
    writer.writerows([row[key] for key in CSV_COLUMNS] for row in report["months"])
    return stream.getvalue().encode("utf-8-sig")


CUMULATIVE_COLUMNS = ('through_usage_month', 'period_start', 'period_end_exclusive', 'observed_months',
                      'forecast_usage_months', 'missing_usage_months', 'observed_msu',
                      'allocated_entitlement_msu', 'observed_minus_entitlement_msu')


def cumulative_csv_bytes(report):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(('solution_id','kind','usage_period','unit','entitlement_status',
                     'entitlement_distribution_source',*CUMULATIVE_COLUMNS))
    context = (literal_cell(report['solution_id']),report['kind'],report['usage_period'],report['unit'],
               report['annual']['entitlement_status'],report['annual']['entitlement_distribution_source'])
    for row in report['cumulative']['rows']:
        writer.writerow((*context,*(' '.join(row[key]) if isinstance(row[key],list) else row[key]
                                    for key in CUMULATIVE_COLUMNS)))
    return stream.getvalue().encode('utf-8-sig')
