"""Apply explicitly dated named tariffs to an independent billing forecast overlay."""
from collections import defaultdict
import csv
from decimal import Decimal, localcontext
from fractions import Fraction
from hashlib import sha256
from io import StringIO
import json

import contract
import cost_tables
import monthly
from tfp_production_plan import exact
from usage_period import Policy

BASIS = ("Local modeled forecasts from complete gross eligible product CPC peaks, using a named contract table and "
         "explicit usage-to-billing labels. The operator ledger, actual charges, and budget do not change.")
FIELDS = {"default_cost_table", "events", "target_billing_months", "scopes"}
CSV_MONTH_FIELDS = (
    "billing_month", "mapped_usage_month", "usage_period", "period_start", "period_end_exclusive",
    "currency", "forecast_status", "selected_cost_table", "effective_event_billing_month", "budget",
    "supplied_actual_charge", "supplied_projected_charge", "modeled_projected_charge",
    "effective_charge", "effective_charge_source", "effective_variance_to_budget",
    "effective_cumulative_budget", "effective_cumulative_charge", "effective_cumulative_variance",
    "effective_cumulative_charge_status",
)
CSV_SCOPE_FIELDS = ("cpc", "product", "basis_status", "eligible_activity", "peak_msu", "peak_hours",
                    "rankable_hours", "excluded_hours", "expected_hours", "outside_model_hours",
                    "missing_capacity_hours", "unknown_activity_hours", "tariff_basis", "modeled_scope_charge")


def money(value):
    return format(value,"f") if isinstance(value,Decimal) else value


def json_bytes(value):
    return (json.dumps(value,default=money,allow_nan=False,indent=2)+"\n").encode("utf-8")


def billing_mapping(model):
    raw = model.get("billing_months", {})
    if not isinstance(raw,dict):
        raise ValueError("billing_months must map usage months to billing months")
    mapped = {}
    for usage, billing in raw.items():
        cost_tables.check_month(usage)
        cost_tables.check_month(billing)
        if billing in mapped:
            raise ValueError(f"contract forecast billing month {billing} maps to more than one usage month")
        mapped[billing] = usage
    return mapped


def source_binding(provenance, activity, sid_map):
    bounds = {key:provenance[key] for key in ("model_sha256","logical_rdw_sha256","budget_sha256")}
    bounds["map_sha256"] = provenance.get("map_sha256")
    bounds["effective_sid_map_sha256"] = (sha256(json.dumps(sid_map,sort_keys=True,separators=(",",":")).encode()).hexdigest()
                                          if sid_map is not None else None)
    bounds["resolved_activity_sha256"] = sha256(activity.read_bytes()).hexdigest() if activity is not None else None
    return bounds


def configuration(config, model, ledger, binding):
    plan = config.get("cost_table_forecast")
    optional = {"replace_supplied_projections", "source_binding"}
    if not isinstance(plan,dict) or not FIELDS <= plan.keys() or plan.keys() - FIELDS - optional:
        raise ValueError("cost_table_forecast requires default_cost_table, events, target_billing_months and scopes")
    if "source_binding" in plan and plan["source_binding"] != binding:
        raise ValueError("contract forecast replay requires the original model, capture, SID map, activity and billing CSV")
    replace = plan.get("replace_supplied_projections", False)
    if type(replace) is not bool:
        raise ValueError("replace_supplied_projections must be a boolean")
    currency = ledger["currency"]
    if (not isinstance(currency,str) or not currency.strip() or currency!=currency.strip()
            or not currency.isprintable() or currency!=model.get("currency")):
        raise ValueError("contract forecast requires the same explicit currency in contract and pricing model")
    tables, _ = cost_tables.catalog(model)
    named = set(tables) - {cost_tables.DEFAULT}

    def table_name(name):
        if not isinstance(name,str) or name not in named:
            raise ValueError("contract forecast requires an exact named evaluation cost table")
        return name

    default = table_name(plan["default_cost_table"])
    term = {row["month"] for row in ledger["months"]}
    targets = plan["target_billing_months"]
    if not isinstance(targets,list) or not targets:
        raise ValueError("contract forecast requires at least one explicit target billing month")
    for target in targets:
        cost_tables.check_month(target)
        if target not in term:
            raise ValueError(f"contract forecast target billing month {target} is outside the contract term")
    if len(set(targets)) != len(targets):
        raise ValueError("duplicate target billing month in contract forecast")
    raw_events = plan["events"]
    events = {}
    if not isinstance(raw_events,list) or not raw_events:
        raise ValueError("contract forecast requires at least one dated billing-month cost table event")
    for item in raw_events:
        if not isinstance(item,dict) or item.keys() != {"effective_billing_month","cost_table"}:
            raise ValueError("contract forecast event requires effective_billing_month and cost_table")
        month = item["effective_billing_month"]
        cost_tables.check_month(month)
        if month not in term:
            raise ValueError(f"contract forecast event billing month {month} is outside the contract term")
        if month in events:
            raise ValueError(f"duplicate contract forecast event for billing month {month}")
        events[month] = table_name(item["cost_table"])
    scopes = plan["scopes"]
    if not isinstance(scopes,list) or not scopes:
        raise ValueError("contract forecast requires explicitly selected CPC/product scopes")
    pairs = set()
    for scope in scopes:
        if not isinstance(scope,dict) or scope.keys() != {"cpc","product"}:
            raise ValueError("each contract forecast scope needs an exact cpc and product")
        cpc,product = scope["cpc"],scope["product"]
        if not isinstance(cpc,str) or not isinstance(product,str) or cpc not in model["cpcs"] or product not in model.get("products",{}):
            raise ValueError("contract forecast scope must identify a configured CPC and product")
        if (cpc,product) in pairs:
            raise ValueError("duplicate CPC/product contract forecast scope")
        pairs.add((cpc,product))
    # The legacy monthly option may accept binary floats; exact contract forecasts do not.
    for name in sorted({default,*events.values()}):
        for product in sorted({product for _,product in pairs}):
            rule = tables[name].get(product, {})
            values = [rule[key] for key in ("flat_if_active",cost_tables.BASE) if key in rule]
            bands = rule.get("bands",())
            if any(not isinstance(band,dict) or band.keys() != {"up_to","rate"} for band in bands):
                raise ValueError(f"contract forecast {name}/{product}: each tariff tier requires exactly up_to and rate")
            values.extend(band[key] for band in bands for key in ("rate","up_to") if band[key] is not None)
            try:
                for value in values:
                    cost_tables.site_decimal(value)
            except ValueError as exc:
                raise ValueError(f"contract forecast {name}/{product}: use exact plain decimal strings or integers for tariff values") from exc
    normalized = dict(default_cost_table=default,
                      events=[dict(effective_billing_month=month,cost_table=events[month]) for month in sorted(events)],
                      target_billing_months=sorted(targets),scopes=[dict(cpc=cpc,product=product) for cpc,product in sorted(pairs)],
                      replace_supplied_projections=replace,source_binding=binding)
    return normalized,tables,events


def native_scope_conflicts(identities):
    """Known contradictory machine/partition evidence, not guessed continuity for missing data."""
    machines_by_scope = defaultdict(set)
    scopes_by_machine = defaultdict(set)
    partition_numbers = defaultdict(dict)
    partition_names = defaultdict(dict)
    conflicts = set()
    for usage,cpc,lpar,machines,partitions,_ in identities:
        scope = cpc,usage
        for machine in machines:
            machines_by_scope[scope].add(machine)
            scopes_by_machine[usage,machine].add(scope)
        numbers = {number for _,number,_ in partitions}
        names = {name for _,_,name in partitions}
        if len(numbers)>1 or len(names)>1:
            conflicts.add(scope)
        for observed,owners in ((numbers,partition_numbers[scope]),(names,partition_names[scope])):
            for value in observed:
                if owners.setdefault(value,lpar)!=lpar:
                    conflicts.add(scope)
    conflicts.update(scope for scope,machines in machines_by_scope.items() if len(machines)>1)
    for scopes in scopes_by_machine.values():
        if len(scopes)>1:
            conflicts.update(scopes)
    return conflicts


def tariff_description(rule):
    if not rule:
        return None
    if "flat_if_active" in rule:
        return f'{money(cost_tables.site_decimal(rule["flat_if_active"]))} flat if active'
    descriptions = []
    if cost_tables.BASE in rule:
        descriptions.append(f'{money(cost_tables.site_decimal(rule[cost_tables.BASE]))} base if active')
    for band in rule["bands"]:
        rate = money(cost_tables.site_decimal(band["rate"]))
        bound = band["up_to"]
        label = "remaining MSU" if bound is None else f'through {money(cost_tables.site_decimal(bound))} MSU'
        descriptions.append(f"{label} at {rate}/MSU")
    return " · ".join(descriptions)


def basis_for_scope(scope, row, table, clock_conflict, native_conflict):
    detail = dict(scope,basis_status="usage_scope_absent",eligible_activity=None,peak_msu=None,peak_hours=[],
                  rankable_hours=0,excluded_hours=0,expected_hours=None,outside_model_hours=None,
                  missing_capacity_hours=None,unknown_activity_hours=None,tariff_basis=tariff_description(table.get(scope["product"])),
                  modeled_scope_charge=None)
    if row is None:
        return detail
    levels = row["levels"]
    activity = row["eligible_activity"]
    detail.update(eligible_activity="active" if activity is True else "inactive" if activity is False else None,
                  peak_msu=levels[0][0] if levels else None,peak_hours=levels[0][1] if levels else [],
                  rankable_hours=row["observed"],excluded_hours=row.get("excluded",0),expected_hours=row["expected"],
                  outside_model_hours=row["outside_model"],missing_capacity_hours=row["missing_capacity"],
                  unknown_activity_hours=row["unknown_activity"])
    if clock_conflict:
        detail["basis_status"] = "conflicting_recorded_clocks"
    elif native_conflict:
        detail["basis_status"] = "conflicting_native_cpc_scope"
    elif row.get("mvm_version"):
        detail["basis_status"] = "modeled_mvm_version"
    elif row["observed"] + row.get("excluded",0) != row["expected"]:
        detail["basis_status"] = "incomplete_usage_coverage"
    elif not levels:
        detail["basis_status"] = "fully_excluded"
    elif activity is None:
        detail["basis_status"] = "unknown_eligible_activity"
    elif scope["product"] not in table:
        detail["basis_status"] = "missing_named_tariff"
    else:
        detail["basis_status"] = "eligible"
    return detail


def charge(scope, spec):
    peak = Decimal(scope["peak_msu"])
    active = scope["eligible_activity"] == "active"
    if "flat_if_active" in spec:
        return cost_tables.site_decimal(spec["flat_if_active"]) if active else Decimal(0)
    if cost_tables.BASE in spec:
        if not active:
            return Decimal(0)
        return cost_tables.precise_tiers(peak,spec["bands"],base=cost_tables.site_decimal(spec[cost_tables.BASE]),
                                        parse=cost_tables.site_decimal,require_exact=True)[0]
    return cost_tables.precise_tiers(peak,spec["bands"],parse=cost_tables.site_decimal,require_exact=True)[0]


def price_month(table, scopes):
    if any(item["basis_status"] != "eligible" for item in scopes):
        return scopes, None
    for scope in scopes:
        scope["modeled_scope_charge"] = charge(scope,table[scope["product"]])
    total = sum((Fraction(scope["modeled_scope_charge"]) for scope in scopes),Fraction())
    return scopes, Decimal(exact(total))


def overlay_ledger(submitted, modeled):
    first = contract.month_key(submitted["months"][0]["month"])
    events = {contract.month_key(e["effective_billing_month"]):e for e in submitted.get("budget_change_events",())}
    rows = [(row["month"],row.get("baseline_budget",row["budget"]),row["actual_charge"],
             modeled.get(row["month"],row["projected_charge"])) for row in submitted["months"]]
    with localcontext() as ctx:
        ctx.prec = max(ctx.prec,contract.exact_ledger_precision(rows,events))
        table, _, budget, known, variance = contract.billing_ledger(rows,first,events)
    return table, dict(budget=budget,known_charge_total=known,contract_variance=variance)


def evaluate(config, submitted, model, capacity, binding, *, clock_conflicts=(), native_identities=()):
    mapping = billing_mapping(model)
    plan,tables,events = configuration(config,model,submitted,binding)
    usage_records = {row["usage"]:row for row in monthly.build(capacity,model,include_pricing_evidence=True)}
    policy = Policy(model)
    conflicting = {(cpc,policy.key(hour.isoformat())) for cpc,hour in clock_conflicts}
    conflicting_native = native_scope_conflicts(native_identities)
    targets = set(plan["target_billing_months"])
    table_name = plan["default_cost_table"]
    event_date = None
    delayable = {row["month"] for row, following in zip(submitted["months"], submitted["months"][1:])
                 if following["month"] not in events}
    applied = {}
    months = []
    for row in submitted["months"]:
        billing = row["month"]
        usage = mapping.get(billing)
        window = policy.window(usage) if usage else None
        if billing in events:
            previous_table = table_name
            table_name,event_date = events[billing],billing
        usage_record = usage_records.get(usage)
        detail = dict(billing_month=billing,mapped_usage_month=usage,
                      usage_period=policy.mode,period_start=window.start.isoformat() if window else None,
                      period_end_exclusive=window.end.isoformat() if window else None,currency=submitted["currency"],
                      selected_cost_table=table_name,effective_event_billing_month=event_date,budget=row["budget"],
                      supplied_actual_charge=row["actual_charge"],supplied_projected_charge=row["projected_charge"],
                      modeled_projected_charge=None,scopes=[])
        # A single delay can only extend the immediately preceding tariff.
        if event_date and billing in delayable:
            detail["prior_table_preview"] = dict(cost_table=previous_table, modeled_projected_charge=None)
        if billing not in targets:
            status = "not_selected"
        elif row["actual_charge"] is not None:
            status = "actual_protected"
        elif row["projected_charge"] is not None and not plan["replace_supplied_projections"]:
            status = "supplied_projection_protected"
        elif usage is None:
            status = "unmapped_billing_month"
        elif usage_record is None:
            status = "usage_outside_model"
        else:
            index = {(item["cpc"],item["product"]):item for item in usage_record["rows"]}
            def estimate(name):
                table = tables[name]
                scopes = [basis_for_scope(scope,index.get((scope["cpc"],scope["product"])),table,
                                          (scope["cpc"],usage) in conflicting,
                                          (scope["cpc"],usage) in conflicting_native) for scope in plan["scopes"]]
                return price_month(table, scopes)

            detail["scopes"], projection = estimate(table_name)
            if projection is None:
                status = "insufficient_pricing_basis"
            else:
                applied[billing] = detail["modeled_projected_charge"] = projection
                status = "modeled_forecast"
            if "prior_table_preview" in detail:
                _, preview = estimate(previous_table)
                detail["prior_table_preview"]["modeled_projected_charge"] = preview
        detail["forecast_status"] = status
        months.append(detail)
    effective, summary = overlay_ledger(submitted,applied)
    for detail,row in zip(months,effective):
        source = ("modeled_forecast" if detail["billing_month"] in applied else
                  f'supplied_{row["status"]}' if row["status"] in {"actual","projected"} else "unknown")
        detail.update(effective_charge=row["charge"],effective_charge_source=source,effective_variance_to_budget=row["variance"],
                      effective_cumulative_budget=row["cumulative_budget"],effective_cumulative_charge=row["cumulative_charge"],
                      effective_cumulative_variance=row["cumulative_variance"],
                      effective_cumulative_charge_status=row["cumulative_charge_status"])
    report = dict(basis=BASIS,currency=submitted["currency"],plan=plan,months=months,scenario_totals=summary)
    return report,json_bytes(dict(config,cost_table_forecast=plan))


def csv_bytes(report):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(("row_kind",*CSV_MONTH_FIELDS,*CSV_SCOPE_FIELDS))
    user_fields = {"currency","selected_cost_table","cpc","product"}

    def value(key, val):
        if isinstance(val,list):
            val = " · ".join(val)
        return contract.literal_cell(val) if key in user_fields else money(val)

    for row in report["months"]:
        writer.writerow(("billing_month",*(value(key,row[key]) for key in CSV_MONTH_FIELDS),*([None]*len(CSV_SCOPE_FIELDS))))
        for entry in row["scopes"]:
            writer.writerow(("scope",*(value(key,row[key]) if key in
                             {"billing_month","mapped_usage_month","usage_period","currency","selected_cost_table",
                              "effective_event_billing_month"} else None for key in CSV_MONTH_FIELDS),
                             *(value(key,entry[key]) for key in CSV_SCOPE_FIELDS)))
    return stream.getvalue().encode("utf-8-sig")
