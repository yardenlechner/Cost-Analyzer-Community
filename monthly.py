"""Prepare independently ranked usage periods for the offline report selector."""
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import groupby

from analyze import amount
import exclude89
from mvm import Scope as MvmScope
from cost_tables import MAX_DECIMAL_CHARS, BASE, COMPOSITE_BASIS, catalog, check_month, composite_metrics, DEFAULT, precise_tiers, pricing_clear_status
from usage_period import Policy


def ranked(values):
    by_value = defaultdict(list)
    for hour, value in values:
        if value is not None:
            by_value[Decimal(str(value))].append(hour)
    levels = sorted(by_value, reverse=True)[:2]
    return [(str(value), sorted(by_value[value])) for value in levels]


def price_metrics(levels, spec, observations, product, *, details=None):
    peak = Decimal(levels[0][0])
    if "bands" in spec:
        _, charge, delta = precise_tiers(peak, spec["bands"], details=details)
    elif "flat_if_active" in spec:
        active = any(exclude89.eligible_members(h, product) for h in observations)
        charge = amount(spec["flat_if_active"]) if active else Decimal(0)
        delta = Decimal(0)
    else:
        return {}
    return dict(charge=str(charge), marginal=str(delta),
                average=str(charge / peak) if peak else None)


def comparison_charge(peak, active, spec, cleared):
    """Price a single measured peak, without inheriting missing rules from another table."""
    if cleared == "withheld":
        return {"status": "Metric cleared"}
    if not spec:
        return {"status": "No tariff"}
    if active is None:
        return {"status": "Unknown eligible activity"}
    if not active:
        return {"charge": "0", "status": "Known inactive"}
    details = []
    if "bands" in spec:
        try:
            base = amount(spec.get(BASE, 0))
            charge, _, _ = precise_tiers(peak, spec["bands"], base=base, require_exact=True, details=details)
        except ValueError:
            return {"status": "Outside exact tariff range"}
    else:
        charge = amount(spec["flat_if_active"])
        if abs(charge.as_tuple().exponent) + len(charge.as_tuple().digits) > 3 * MAX_DECIMAL_CHARS:
            return {"status": "Outside exact tariff range"}
    result = {"charge": format(charge.copy_abs(), "f")}
    if details:
        # Only priced reports need the exact coefficients for lower peaks.
        result.update(base_charge=str(base), tier_details=[
            {key: band[key] for key in ("lower", "upper", "rate")} for band in details])
    if cleared == "remaining_tiers":
        result["status"] = "Fixed base cleared, tiers only"
    return result


def reduction_summary(entries):
    """Rank the already computed adjusted pairs, without subtracting a second time."""
    levels = ranked((r["hour"], r["adjusted_msu"]) for r in entries)
    counts = Counter(r["adjusted_status"] for r in entries)
    measures = {r["hour"]:r["reduction_msu"] for r in entries if r["reduction_msu"] is not None}
    return dict(
        components=entries[0]["applied_components"], levels=levels,
        rankable=counts["rankable"], excluded=counts["excluded"],
        missing_component=counts["missing_component"], missing_capacity=counts["missing_capacity"],
        unknown_activity=counts["unknown_activity"],
        at_adjusted_peak=[dict(hour=h, reduction_msu=measures[h]) for h in levels[0][1]] if levels else [])


def build(result, model, include_prices=False, *, adjustments=None, include_pricing_evidence=False, comparison=None):
    billing = model.get("billing_months", {})
    if not isinstance(billing, dict):
        raise ValueError("billing_months must map usage months to billing months")
    for usage, invoice in billing.items():
        for month in (usage, invoice):
            check_month(month)
    products = list(model.get("products", {}))
    mvm = MvmScope(model)
    tables, events = catalog(model)
    stored = model.get("evaluation_cost_tables", {})
    compare = comparison is not None and include_prices and model.get("currency") and len(tables) > 1
    if compare:
        # Keep what-if charges separate from the effective monthly records.
        comparison.update(tables=[*stored, DEFAULT], prices={})
    months = []
    pairs = None if adjustments is None else {
        (row["cpc"], row["product"], row["hour"]):row for row in adjustments["hours"]}
    for window, month_hours in Policy(model).grouped(result["hours"]):
        usage, expected = window.usage, window.expected
        table = next((name for start,name in reversed(events) if start <= usage), DEFAULT)
        rows = []
        for cpc, group in groupby(month_hours, key=lambda h: h["cpc"]):
            observations = list(group)
            missing = sum(not h["complete"] for h in observations)
            outside = expected - len(observations)
            for product in [None, *products]:
                values = []
                for h in observations:
                    if product is None:
                        value = sum(Decimal(str(v)) for v in h["lpar_means"].values()) if h["complete"] else None
                    else:
                        value = h.get("product_means", {}).get(product) if h["complete"] else None
                    values.append((h["hour"], value))
                known = sum(v is not None for _, v in values)
                excluded = sum((exclude89.for_product(h, product) or {}).get("status") == "excluded"
                               for h in observations) if product is not None else 0
                levels = ranked(values)
                row = dict(cpc=cpc, product=product, levels=levels, observed=known, expected=expected,
                           missing_capacity=missing, outside_model=outside,
                           unknown_activity=len(observations) - missing - excluded - known if product is not None else 0)
                if result.get("exclude89"):
                    row.update(excluded=excluded)
                if mvm.includes(cpc, usage, product):
                    row["mvm_version"] = True
                if pairs is not None:
                    row["adjustment"] = reduction_summary([pairs[cpc,product,h["hour"]] for h in observations])
                if (include_pricing_evidence or include_prices) and product is not None:
                    members = [exclude89.eligible_members(h, product) for h in observations
                               if h["complete"] and h.get("product_means", {}).get(product) is not None]
                    active = None if not members or any(scope is None for scope in members) else any(members)
                    if include_pricing_evidence:
                        row["eligible_activity"] = active
                if include_prices and product is not None:
                    tariff_spec = tables[table].get(product, {})
                    details = [] if model.get("currency") and "bands" in tariff_spec else None
                    stored_rule = stored.get(table, {}).get(product, {})
                    clear_status = pricing_clear_status(stored_rule)
                    eligible = known + excluded == expected and bool(levels) and not row.get("mvm_version")
                    if compare and eligible:
                        peak = Decimal(levels[0][0])
                        by_cpc = comparison["prices"].setdefault(usage, {})
                        by_cpc.setdefault(cpc, {})[product] = {
                            name: comparison_charge(peak, active, rules.get(product),
                                                    pricing_clear_status(stored.get(name, {}).get(product, {})))
                            for name, rules in tables.items()
                        }
                    if BASE in tariff_spec or clear_status == 'remaining_tiers':
                        remaining = clear_status == 'remaining_tiers'
                        row["tariff_basis"] = 'Remaining named tier rates' if remaining else COMPOSITE_BASIS
                        if eligible:
                            if active is None:
                                row["tariff_status"] = "Unknown eligible activity"
                            else:
                                row["tariff_status"] = "Active" if active else "Known inactive"
                                row.update(composite_metrics(Decimal(levels[0][0]), tariff_spec, active, details=details))
                        elif row.get("mvm_version"):
                            row["tariff_status"] = "Withheld (modeled MVM)"
                        elif known + excluded != expected:
                            row["tariff_status"] = "Incomplete usage evidence"
                        else:
                            row["tariff_status"] = "Fully excluded"
                        if remaining:
                            row['tariff_status'] = 'Fixed base cleared; ' + row['tariff_status']
                    elif eligible:
                        row.update(price_metrics(levels, tariff_spec, observations, product, details=details))
                    if eligible and active and model.get("currency") and "charge" in row:
                        # Legacy tariffs may be displayed with Decimal context rounding.
                        # Only invert prices within the exact comparison range.
                        effective = (by_cpc[cpc][product][table] if compare else
                                     comparison_charge(Decimal(levels[0][0]), active, tariff_spec, clear_status))
                        if "charge" in effective:
                            row["target_available"] = True
                    if details:
                        row["tier_details"] = details
                    if clear_status == 'withheld':
                        row.update(tariff_basis='No usable tariff in selected table', tariff_status='Metric cleared; charge withheld')
                rows.append(row)
        month = dict(usage=usage, billing=billing.get(usage), rows=rows, **window.metadata())
        if include_prices and model.get("currency"):
            month.update(currency=model["currency"], cost_table=table)
        months.append(month)
    return months
