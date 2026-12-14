"""Remove one explicitly identified LPAR from a counterfactual GP scenario."""
import csv
from fractions import Fraction
from hashlib import sha256
from io import StringIO
import json
import re

from job_group_plan import quantity, validate_rosters, writer_clocks
from lpar_migration import evidence, rank
from scenario import parse_hour
from scenario_pricing import read_activity
from usage_period import Policy, site_hour
from workload_rollup import ONE_HOUR, bounds_from_model

SCHEMA = "workbench-lpar-removal-v1"
BINDING_KEYS = ("model_sha256", "logical_rdw_sha256", "map_sha256", "activity_sha256")
AMOUNTS = ("selected_source_million_su", "known_selected_source_million_su", "removed_million_su",
           "known_removed_million_su", "retained_million_su", "baseline_cpc_million_su",
           "modeled_cpc_million_su", "baseline_less_modeled_million_su")
CSV_COLUMNS = ("hour_utc", "phase", "cpc", "lpar", "selected_source_status", "retained_status", *AMOUNTS)


def _object(value, fields, label):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise ValueError(f"LPAR removal {label} requires " + ", ".join(fields))
    return value


def _label(value, label):
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"LPAR removal requires a valid {label}")
    return value


def read_plan(data, model, mapping):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate LPAR removal JSON key")
        return result

    plan = json.loads(data, object_pairs_hook=unique)
    if not isinstance(plan, dict):
        raise ValueError("LPAR removal plan must be a JSON object")
    fields = ("schema", "removal", "binding") if "binding" in plan else ("schema", "removal")
    _object(plan, fields, "plan")
    if plan["schema"] != SCHEMA:
        raise ValueError(f"LPAR removal requires schema {SCHEMA}")
    rule = _object(plan["removal"], ("source", "effective_hour_utc"), "removal")
    identity = _object(rule["source"], ("cpc", "lpar"), "source")
    cpc, lpar = (_label(identity[field], field) for field in ("cpc", "lpar"))
    roster = model["cpcs"].get(cpc, ())
    if lpar not in roster:
        raise ValueError("LPAR removal requires an exact configured CPC and LPAR")
    if len(set(roster)) != len(roster):
        raise ValueError("LPAR removal requires a CPC roster without duplicate LPARs")
    if (cpc, lpar) not in mapping.values():
        raise ValueError("LPAR removal source is not identified in the explicit SID map")
    effective = parse_hour(_label(rule["effective_hour_utc"], "effective UTC hour"))
    begin, end = bounds_from_model(model)
    if not begin <= effective < end:
        raise ValueError("LPAR removal effective hour is outside the UTC planning horizon")
    rule["effective_hour_utc"] = effective.isoformat()
    if "binding" in plan and (not isinstance(plan["binding"], dict) or not plan["binding"]
                              or any(not isinstance(value, str) for value in plan["binding"].values())):
        raise ValueError("invalid LPAR removal input binding")
    return plan


def bind(plan, provenance):
    inputs = {field: plan[field] for field in ("schema", "removal")}
    fingerprint = {field: provenance[field] for field in BINDING_KEYS if field in provenance}
    fingerprint["scenario_sha256"] = sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if "binding" in plan and fingerprint != plan["binding"]:
        raise ValueError("LPAR removal replay does not match the original plan, model, SMF, SID map or activity")
    return {**inputs, "binding": fingerprint}


def _sum(values):
    terms = list(values)
    return None if None in terms else sum(terms, Fraction())


def evaluate(model, plan, exact, activity=None):
    rule = plan["removal"]
    cpc, selected = rule["source"]["cpc"], rule["source"]["lpar"]
    roster = sorted(model["cpcs"][cpc])
    retained = [member for member in roster if member != selected]
    effective = parse_hour(rule["effective_hour_utc"])
    begin, end = bounds_from_model(model)
    hours = [begin + i * ONE_HOUR for i in range((end - begin)//ONE_HOUR)]
    validate_rosters(exact)
    clocks = writer_clocks(exact)
    local_start, local_end = site_hour(model["start"]), site_hour(model["end"])
    policy = Policy(model)
    activities = read_activity(activity, model.get("products", {}), local_start, local_end) if activity else {}
    captured = {}
    removed, known_removed, hourly = [], [], []
    for hour in hours:
        active = hour >= effective
        observations = {member: evidence(exact[cpc, member, hour]) for member in roster}
        for member, (full, _, _, _) in observations.items():
            captured[member, hour] = full
        source, known_source, source_status, workloads = observations[selected]
        source_removed = source if active else Fraction()
        known_excluded = known_source if active else Fraction()
        if active:
            removed.append(source_removed)
            if known_excluded is not None:
                known_removed.append(known_excluded)
        retained_total = _sum(observations[member][0] for member in retained)
        baseline = _sum(item[0] for item in observations.values())
        modeled = retained_total if active else baseline
        delta = baseline - modeled if baseline is not None and modeled is not None else None
        # Where both totals are available, removal is the only difference.
        if delta is not None and delta != source_removed:
            raise AssertionError("LPAR removal counted work outside the selected source")
        hourly.append(dict(hour_utc=hour.isoformat(), phase="removed" if active else "before_removal",
                           selected_source_status=source_status,
                           retained_status="empty_roster" if not retained else "measured" if retained_total is not None else "incomplete",
                           **dict(zip(AMOUNTS, map(quantity, (source, known_source, source_removed, known_excluded,
                                                            retained_total, baseline, modeled, delta)))),
                           captured_members=[
                               dict(lpar=member, status=state, measured_million_su=quantity(full), known_million_su=quantity(known))
                               for member,(full,known,state,_) in observations.items()],
                           selected_writer=exact[cpc, selected, hour]["writer"],
                           selected_workloads=[
                               dict(sysplex=s, policy=p, workload=w, known_million_su=quantity(value),
                                    amount_status="missing_service_period" if (s,p,w) in exact[cpc, selected, hour]["missing_workloads"]
                                    else "unmeasured" if value is None else "measured")
                               for (s,p,w), value in workloads]))

    def local_clock(hour, expected):
        local = local_start + (hour - begin)
        if (not expected or end - begin != local_end - local_start
                or any(clocks.get((cpc, member, hour)) != local.isoformat() for member in expected)):
            return None
        return local

    def members_for(expected, product, local):
        if product is None or not expected:
            return expected
        if local is None:
            return None
        flags = [activities.get((cpc, member, local, product)) for member in expected]
        return None if None in flags else [member for member, flag in zip(expected, flags) if flag == "1"]

    def average(contributors, extent, modeled=False):
        if contributors is None:
            return None
        value = _sum(captured[member, hour] for member in contributors for hour in extent
                     if not (modeled and member == selected and hour >= effective))
        return None if value is None else value / 4

    def iso(stamp):
        return stamp.isoformat() if stamp is not None else None

    def compare(product):
        windows = []
        for index, endpoint in enumerate(hours[3:],3):
            extent = hours[index-3:index+1]
            active = endpoint >= effective
            original_clock = local_clock(endpoint, roster)
            modeled_roster = retained if active else roster
            modeled_clock = local_clock(endpoint, modeled_roster)
            original = members_for(roster, product, original_clock)
            endpoint_members = original if not active else members_for(modeled_roster, product, modeled_clock)
            contributors = endpoint_members
            history, historical_activity = None, "not_needed"
            if active and extent[0] < effective:
                history = effective - ONE_HOUR
                historical_clock = local_clock(history, [selected])
                eligibility = members_for([selected], product, historical_clock)
                historical_activity = "unknown" if eligibility is None else "included" if eligibility else "not_eligible"
                # A crossing window keeps pre-removal activity if supported. The
                # selected member is never eligible at a modeled endpoint after cutoff.
                contributors = (None if endpoint_members is None or eligibility is None
                                else sorted([*endpoint_members,*eligibility]))
            local = iso(original_clock)
            modeled_local = iso(modeled_clock)
            windows.append(dict(end_exclusive_utc=iso(endpoint+ONE_HOUR), baseline_endpoint_local=local,
                                modeled_endpoint_local=modeled_local,
                                baseline_usage_month=policy.key(local) if local is not None else None,
                                modeled_usage_month=policy.key(modeled_local) if modeled_local is not None else None,
                                baseline_members=original, modeled_endpoint_members=endpoint_members,
                                modeled_contributors_in_window=contributors, selected_history_hour_utc=iso(history),
                                selected_history_status=historical_activity,
                                baseline_msu_per_hour=average(original,extent),
                                modeled_msu_per_hour=average(contributors,extent,modeled=True)))
        peak = {}
        for side, members in (("baseline","baseline_members"),("modeled","modeled_contributors_in_window")):
            value_key = f"{side}_msu_per_hour"
            peak[f"{side}_rankable_windows"] = sum(w[value_key] is not None for w in windows)
            peak[f"{side}_observed_peak"] = rank(windows, value_key, product_members_key=members)
            for window in windows:
                window[value_key] = quantity(window[value_key])
        return dict(cpc=cpc,product=product,expected_windows=len(windows),**peak,windows=windows)

    return dict(schema=SCHEMA,binding=plan["binding"],removal=rule,basis=(
                "Counterfactual exclusion of one captured LPAR's WLM GP service from its CPC starting at the UTC cutoff. "
                "Other LPARs and CPCs and the observed report are unchanged. Values use original writer million SU. "
                "No workload is moved or replaced, and no physical shutdown, licensed entitlement or charge is modeled."),
                product_basis=("Baseline and retained members use corroborated raw endpoint product activity before EXCLUDE89. "
                               "For a crossing window only, the removed LPAR uses its last pre-removal hour's corroborated "
                               "raw activity and contributes only its earlier in-window service. Unknown membership withholds "
                               "the amount. The removed LPAR is not modeled as a product member at or after the cutoff."),
                baseline_roster=roster,modeled_roster_after_effective=retained,
                unaffected_cpcs=sorted(key for key in model["cpcs"] if key != cpc),
                start_utc=iso(begin),end_exclusive_utc=iso(end),expected_removal_hours=len(removed),
                complete_removal_hours=sum(value is not None for value in removed),
                known_removed_million_su=quantity(sum(known_removed,Fraction()) if known_removed else None),
                total_removed_million_su=quantity(_sum(removed)),
                hours=hourly,comparisons=[compare(product) for product in (None,*model.get("products",{}))])


def csv_bytes(report):
    source = report["removal"]["source"]
    context = {key:("'" + value if re.match(r"^[\s\ufeff]*[=+@-]",value) else value) for key,value in source.items()}
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(CSV_COLUMNS)
    for row in report["hours"]:
        values = {**row,**context}
        writer.writerow(values[key] for key in CSV_COLUMNS)
    return stream.getvalue().encode("utf-8-sig")
