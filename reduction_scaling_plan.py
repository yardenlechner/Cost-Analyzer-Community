"""Scale one explicitly supplied Mobile or zCAP reduction series without changing its raw workload."""
from collections import defaultdict
import csv
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import reductions
from monthly import ranked
from tfp_production_plan import exact
from usage_period import Policy, site_hour

FIELDS = {"cpc", "lpar", "component", "start", "end_exclusive", "percent"}
BASIS = ("Local modeled change to one supplied disjoint R4HA reduction component. No measured workload, "
         "raw LAC, dates, product activity, pricing, or site eligibility are changed.")
CSV_FIELDS = (
    "row_kind", "usage_month", "usage_period", "cpc", "product", "lpar", "hour", "component",
    "gross_msu", "baseline_adjusted_msu", "modeled_adjusted_msu", "modeled_minus_baseline_msu",
    "baseline_component_msu", "modeled_component_msu", "component_evidence",
    "baseline_status", "modeled_status", "applied_components", "missing_components",
    "gross_peak_hours", "baseline_peak_hours", "modeled_peak_hours",
    "expected_hours", "modeled_hours", "gross_rankable_hours", "baseline_rankable_hours", "modeled_rankable_hours",
    "excluded_hours", "outside_model_hours", "recorded_clock_conflict", "full_usage_month",
)


def object_fields(pairs):
    items = dict(pairs)
    if len(items) != len(pairs):
        raise ValueError("duplicate JSON key in reduction scaling plan")
    return items


def recipe(data, model, binding):
    plan = json.loads(data, object_pairs_hook=object_fields)
    if not isinstance(plan, dict) or plan.keys() not in (FIELDS, FIELDS | {"source_binding"}):
        raise ValueError("reduction scaling plan requires cpc, lpar, component, start, end_exclusive and percent")
    if "source_binding" in plan and plan["source_binding"] != binding:
        raise ValueError("reduction scaling replay requires the original model, capture, SID map, reductions and resolved activity")
    cpc, lpar, component = (plan[name] for name in ("cpc", "lpar", "component"))
    if not all(isinstance(name, str) and name for name in (cpc, lpar, component)):
        raise ValueError("reduction scaling plan requires exact CPC, LPAR and component names")
    if lpar not in model["cpcs"].get(cpc, ()):
        raise ValueError("reduction scaling target must be one configured CPC/LPAR")
    if component.casefold() not in {"mobile", "zcap"}:
        raise ValueError("reduction scaling supports only Mobile or zCAP components")
    policy = model.get("reduction_policy")
    if not isinstance(policy,dict) or not isinstance(policy.get("components"),list) or component not in policy["components"]:
        raise ValueError("reduction scaling component must match an exact declared reduction_policy name")
    dates = (plan["start"], plan["end_exclusive"])
    if any(not isinstance(value,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:00(?::00)?", value)
           for value in dates):
        raise ValueError("reduction scaling dates must include an explicit whole site-local ISO hour")
    start, end = (site_hour(value) for value in dates)
    first, last = (site_hour(model[key]) for key in ("start", "end"))
    if not first <= start < end <= last:
        raise ValueError("reduction scaling window must be nonempty and inside the modeled site-local hour grid")
    raw = plan["percent"]
    if type(raw) is int:
        raw = str(raw)
    if not isinstance(raw, str) or len(raw) > 128 or not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", raw):
        raise ValueError("reduction scaling percent must be a signed plain decimal string or integer")
    percent = Decimal(raw)
    if percent < -100:
        raise ValueError("reduction scaling cannot reduce a component by more than 100 percent")
    return dict(cpc=cpc,lpar=lpar,component=component,start=start.isoformat(),end_exclusive=end.isoformat(),
                percent=format(percent.copy_abs() if not percent else percent,"f"), source_binding=binding), (
                    Fraction(percent) + 100) / 100


def effective_input(baseline, plan, factor, policy):
    """Transform one component, retaining exact zero and absent rows as distinct evidence."""
    stream = StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(reductions.FIELDS)
    selected = []
    known = 0
    for row in baseline["lpar_hours"]:
        cpc, lpar, hour = (row[key] for key in ("cpc", "lpar", "hour"))
        in_scope = ((cpc, lpar) == (plan["cpc"], plan["lpar"])
                    and plan["start"] <= hour < plan["end_exclusive"])
        components = dict(row["components"])
        raw = row["gross_msu"]
        if in_scope:
            key = plan["component"]
            original = components[key]
            modeled = None
            if original is not None:
                known += 1
                modeled = reductions.exact_decimal(Fraction(original) * factor)
                components[key] = modeled
            status = ("missing_component" if original is None else "gross_unavailable" if raw is None else
                      "known_zero" if not original else "scaled")
            selected.append(dict(cpc=cpc, lpar=lpar, hour=hour, usage_month=policy.key(hour), component=key,
                                 gross_msu=raw, baseline_component_msu=original, modeled_component_msu=modeled,
                                 component_evidence=status))
        if raw is not None and sum((Fraction(v) for v in components.values() if v is not None), Fraction()) > raw:
            raise ValueError(f"modeled combined reductions exceed raw LAC for {cpc}/{lpar}/{hour}")
        writer.writerows((cpc,lpar,hour,key,format(value,"f")) for key,value in components.items() if value is not None)
    if not known:
        raise ValueError("no supplied target component evidence inside the reduction scaling window")
    return stream.getvalue().encode("utf-8"), selected


def difference(after, before):
    return reductions.exact_decimal(Fraction(after)-Fraction(before)) if after is not None and before is not None else None


def compare_hours(baseline, scenario, policy):
    after = {(row["cpc"], row["product"], row["hour"]):row for row in scenario["hours"]}
    hours = []
    for source in baseline["hours"]:
        cpc, product, hour = (source[key] for key in ("cpc", "product", "hour"))
        modeled = after[cpc, product, hour]
        hours.append(dict(cpc=cpc,product=product,hour=hour,usage_month=policy.key(hour),gross_msu=source["gross_msu"],
                          baseline_adjusted_msu=source["adjusted_msu"],modeled_adjusted_msu=modeled["adjusted_msu"],
                          modeled_minus_baseline_msu=difference(modeled["adjusted_msu"],source["adjusted_msu"]),
                          gross_status=source["gross_status"],baseline_status=source["adjusted_status"],
                          modeled_status=modeled["adjusted_status"],applied_components=source["applied_components"],
                          missing_components=modeled.get("missing_components",[])))
    return sorted(hours,key=lambda row:(row["usage_month"],row["cpc"],row["product"] is not None,row["product"] or "",row["hour"]))


def peak_rows(hours, policy, conflicts):
    groups = defaultdict(list)
    for row in hours:
        groups[row["usage_month"],row["cpc"],row["product"]].append(row)

    def peak(items, key):
        levels = ranked((item["hour"],item[key]) for item in items)
        return (Decimal(levels[0][0]),levels[0][1]) if levels else (None,[])

    peaks = []
    for (usage,cpc,product), rows in groups.items():
        window = policy.window(usage)
        count = len(rows)
        gross,gross_hours = peak(rows,"gross_msu")
        baseline,baseline_hours = peak(rows,"baseline_adjusted_msu")
        modeled,modeled_hours = peak(rows,"modeled_adjusted_msu")
        excluded = sum(row["gross_status"]=="excluded" for row in rows)
        gross_known = sum(row["gross_msu"] is not None for row in rows)
        baseline_known = sum(row["baseline_adjusted_msu"] is not None for row in rows)
        modeled_known = sum(row["modeled_adjusted_msu"] is not None for row in rows)
        clock_conflict = (cpc, usage) in conflicts
        complete = not clock_conflict and gross_known == baseline_known == modeled_known == window.expected-excluded
        change = difference(modeled,baseline)
        peaks.append(dict(usage_month=usage,cpc=cpc,product=product,**window.metadata(),gross_msu=gross,
                          baseline_adjusted_msu=baseline,modeled_adjusted_msu=modeled,modeled_minus_baseline_msu=change,
                          full_month_peak_change_msu=change if complete else None,
                          gross_peak_hours=gross_hours,baseline_peak_hours=baseline_hours,modeled_peak_hours=modeled_hours,
                          modeled_hours=count,excluded_hours=excluded,outside_model_hours=window.expected-count,
                          gross_rankable_hours=gross_known,baseline_rankable_hours=baseline_known,
                          modeled_rankable_hours=modeled_known,recorded_clock_conflict=clock_conflict,full_usage_month=complete))
    return peaks


def evaluate(gross, model, original, activity, plan_bytes, source_digests, *, clock_conflicts=(), sid_map=None):
    binding = {key:source_digests[key] for key in ("model_sha256","logical_rdw_sha256","credits_sha256")}
    binding["map_sha256"] = source_digests.get("map_sha256")
    binding["effective_sid_map_sha256"] = (sha256(json.dumps(sid_map,sort_keys=True,separators=(",",":")).encode()).hexdigest()
                                          if sid_map is not None else None)
    if sha256(original).hexdigest() != binding["credits_sha256"]:
        raise ValueError("original reductions CSV changed during the build")
    activity_bytes = Path(activity).read_bytes() if activity is not None else None
    binding["resolved_activity_sha256"] = sha256(activity_bytes).hexdigest() if activity_bytes is not None else None
    plan, factor = recipe(plan_bytes, model, binding)
    policy = Policy(model)
    recorded = [dict(cpc=cpc,hour=hour.isoformat(),usage_month=policy.key(hour.isoformat()))
                for cpc,hour in sorted(clock_conflicts)]
    for entry in recorded:
        if entry["cpc"] == plan["cpc"] and plan["start"] <= entry["hour"] < plan["end_exclusive"]:
            raise ValueError(f'conflicting recorded writer clocks inside reduction scaling window: {entry["cpc"]}/{entry["hour"]}')
    with TemporaryDirectory() as temp:
        source,modeled_path = (Path(temp)/name for name in ("baseline.csv","modeled.csv"))
        source.write_bytes(original)
        resolved = Path(temp)/"activity.csv" if activity_bytes is not None else None
        if resolved is not None:
            resolved.write_bytes(activity_bytes)
        baseline = reductions.compare(gross,model,source,resolved,exact_arithmetic=True)
        effective, components = effective_input(baseline,plan,factor,policy)
        modeled_path.write_bytes(effective)
        scenario = reductions.compare(gross,model,modeled_path,resolved,exact_arithmetic=True)
    hours = compare_hours(baseline,scenario,policy)
    return dict(basis=BASIS,plan=plan,factor=exact(factor),usage_period=policy.mode,component_hours=components,
                hours=hours, recorded_clock_conflicts=recorded,
                peaks=peak_rows(hours,policy,{(item["cpc"],item["usage_month"]) for item in recorded})), effective


def fixed(value):
    return format(value,"f") if isinstance(value,Decimal) else value


def json_bytes(value):
    return (json.dumps(value,default=fixed,indent=2)+"\n").encode("utf-8")


def csv_bytes(report):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(CSV_FIELDS)
    for kind, items in [("peak", report["peaks"]), ("hour",report["hours"]), ("component",report["component_hours"])]:
        for row in items:
            record=dict(row,row_kind=kind,usage_period=report["usage_period"])
            cells=[]
            for key in CSV_FIELDS:
                value = record.get(key)
                if key=="missing_components" and value:
                    value = [f'{v["lpar"]}/{v["component"]}' for v in value]
                if isinstance(value,list):
                    value=" · ".join(value)
                if key in {"cpc","product","lpar","component","applied_components","missing_components"} and isinstance(value,str) and re.match(r"^[\s\ufeff]*[=+@-]",value):
                    value="'"+value
                cells.append(fixed(value))
            writer.writerow(cells)
    return stream.getvalue().encode("utf-8-sig")
