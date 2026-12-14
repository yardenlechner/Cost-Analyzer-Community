"""Attach fixed hourly product activity and optional baseline scope to captured GP."""
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cost_tables import BASE, DEFAULT, catalog, pricing_clear_status
from exclude89 import Rules, endpoint_scope
from mvm import Scope as MvmScope
from usage_period import Policy as UsagePeriodPolicy

HOUR = timedelta(hours=1)


def read_activity(activity, products, start, end):
    rows = {}
    with Path(activity).open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            time = datetime.fromisoformat(row["hour"])
            if start <= time < end and row["product"] in products:
                key = (row["cpc"], row["lpar"], time, row["product"])
                if row["active"] not in ("0", "1") or (key in rows and rows[key] != row["active"]):
                    raise ValueError("invalid scenario activity")
                rows[key] = row["active"]
    return rows


def baseline_scope(rules, cpc, product, roster, active, time):
    matches = rules.matches(cpc, product, time)
    if active is None:
        entry = dict(status="unknown_activity", members=None)
    elif matches:
        status, withheld, eligible = endpoint_scope(matches, roster, active)
        entry = dict(status=status, members=None if status == "excluded" else eligible, withheld=withheld)
    else:
        entry = dict(status="unchanged", members=active)
    if matches:
        entry["rules"] = list(matches)
    return entry


def product_context(model, activity, *, include_prices=False, control=None):
    products = model.get("products", {})
    bounds = model.get("planning_bounds_utc")
    if not activity or not products or not bounds:
        return None
    start, end = (datetime.fromisoformat(model[key]) for key in ("start", "end"))
    u, v = (datetime.fromisoformat(bounds[key].replace("Z", "+00:00")) for key in ("start", "end"))
    if u.utcoffset() is None or v.utcoffset() is None:
        raise ValueError("scenario period requires UTC offsets")
    u, v = u.astimezone(timezone.utc), v.astimezone(timezone.utc)
    expected = [start + i * HOUR for i in range((v-u)//HOUR)]
    clock_hours = [(u + i * HOUR).isoformat() for i in range(len(expected))]
    writer_hours = {(r["cpc"], r["lpar"], r["hour_utc"]): r["hour_local"] for r in control["hours"]} if control else None
    exclusions = Rules(model)
    mvm = MvmScope(model)
    tables, events = catalog(model)
    stored_tables = model.get('evaluation_cost_tables', {})
    # A clear does not disable the dated planner or change its GP arithmetic.
    composite = len(expected) > 3 and any(BASE in rule for table in stored_tables.values() for rule in table.values())
    consider_rules = len(expected)>3 and any(
        rule["active"] and datetime.fromisoformat(rule["start"]) <= expected[-1]
        and expected[3] < datetime.fromisoformat(rule["resume"])
        for rule in exclusions.rules
    )
    usage = UsagePeriodPolicy(model) if consider_rules or mvm.versions or composite else None
    usage_labels = [usage.key(time.isoformat()) for time in expected[3:]] if usage else []
    usage_keys = list(dict.fromkeys(usage_labels))
    opted_cpcs = {cpc for cpc in mvm.cpc_months if any(mvm.applies(cpc, month) for month in usage_keys)}
    audit_windows = consider_rules or bool(opted_cpcs) or composite
    rows = read_activity(activity, products, start, end)
    groups = []
    has_scoped_rules = False
    for cpc, lpars in model["cpcs"].items():
        # Prove the same four hours in both clocks before evaluating membership
        # or a baseline rule. CPC planning still uses the original GP series.
        clock_ok = [
            v-u == end-start and
            (writer_hours is None or all(writer_hours.get((cpc,lpar,utc)) == time.isoformat() for lpar in lpars))
            for time, utc in zip(expected, clock_hours)
        ]
        hours_unaligned = "Local product hours cannot be aligned to the captured GP clock."
        activity_unresolved = "Product presence is unknown at one or more eligible window endpoints."
        for product in products:
            membership, baseline = [], []
            reasons = set()
            for i, time in enumerate(expected):
                if not all(clock_ok[max(0, i-3):i+1]):
                    membership.append(None)
                    if i >= 3:
                        reasons.add(hours_unaligned)
                        if audit_windows:
                            baseline.append(dict(status="unknown_clock", members=None))
                            if exclusions.matches(cpc, product, time):
                                # The configured rule may target this endpoint.
                                # Retain uncertainty, but never report a match
                                # as applied until the writer clock is verified.
                                has_scoped_rules = True
                    continue
                members = [rows.get((cpc,lpar,time,product)) for lpar in lpars]
                active = None if None in members else [lpar for lpar, flag in zip(lpars,members) if flag=="1"]
                membership.append(active)
                if i < 3:
                    continue
                if active is None:
                    reasons.add(activity_unresolved)
                if audit_windows:
                    if writer_hours is None:
                        # Keep the legacy raw membership fallback for a caller
                        # without control evidence, but do not rate the window.
                        scope = dict(status="unknown_clock", members=None)
                    else:
                        scope = baseline_scope(exclusions, cpc, product, lpars, active, time)
                    if scope.get("rules") and scope["status"] != "no_active_match":
                        has_scoped_rules = True
                    baseline.append(scope)
            entry = dict(cpc=cpc, product=product, membership=membership, coverage_issues=sorted(reasons))
            if audit_windows:
                entry.update(baseline=baseline, mvm_months=[month for month in usage_keys
                    if mvm.includes(cpc, month, product)])
            groups.append(entry)

    context = dict(hours=clock_hours, groups=groups)
    if has_scoped_rules or opted_cpcs or composite:
        context["planning_policy"] = dict(clock_basis=usage.clock_basis, exclude89=has_scoped_rules,
            months=[dict(usage=month, **usage.window(month).metadata()) for month in usage_keys],
            endpoint_months=usage_labels, endpoint_hours_local=[time.isoformat() for time in expected[3:]])
        if composite:
            context["exact_profiles"] = True
        if include_prices and model.get("currency"):
            if stored_tables or any(rule for table in tables.values() for rule in table.values()):
                context.update(cost_tables=tables, currency=model["currency"])
                cleared_bases = {name:[p for p, rule in rules.items() if pricing_clear_status(rule) == 'remaining_tiers']
                                 for name,rules in stored_tables.items()}
                if any(cleared_bases.values()):
                    context['cleared_tier_bases'] = cleared_bases
                for month in context["planning_policy"]["months"]:
                    month["cost_table"] = next((name for period, name in reversed(events) if period <= month["usage"]), DEFAULT)
        return context

    # A disabled, out-of-horizon or nonmatching rule, or nonapplicable MVM
    # configuration, does not change the old context or saved-plan identity.
    for group in groups:
        group.pop("baseline", None)
        group.pop("mvm_months", None)
        if include_prices and model.get("currency"):
            spec = products[group["product"]]
            tariff = {key: spec[key] for key in ("bands", "flat_if_active") if key in spec}
            if tariff:
                group["tariff"] = tariff
    if include_prices and model.get("evaluation_cost_tables"):
        context["cost_tables"] = tables
    if any("tariff" in group for group in groups) or "cost_tables" in context:
        context["currency"] = model["currency"]
    return context
