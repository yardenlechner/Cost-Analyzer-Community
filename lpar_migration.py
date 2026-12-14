"""Evaluate a whole-LPAR reassignment of captured WLM GP demand, without pricing."""
from collections import Counter
from datetime import datetime
from fractions import Fraction
from hashlib import sha256
import csv
from io import StringIO
import json
import re

from job_group_plan import quantity, validate_rosters, writer_clocks
from scenario import amount, parse_hour
from scenario_pricing import read_activity
from usage_period import Policy, site_hour
from workload_rollup import ONE_HOUR, bounds_from_model

SCHEMA = "workbench-lpar-migration-v1"
CEILING = "destination_hourly_ceiling_million_su"
RATES = ("known_source_million_su", "source_demand_million_su", "known_destination_residents_million_su",
         "destination_residents_million_su", "destination_headroom_million_su", "admitted_million_su",
         "unplaced_million_su", "known_unresolved_million_su", "known_accounting_residual_million_su",
         "affected_cpcs_baseline_million_su", "affected_cpcs_modeled_million_su",
         "affected_cpcs_residual_million_su")
CSV_COLUMNS = ("hour_utc", "phase", "source_cpc", "lpar", "destination_cpc", "placement_status",
               "source_demand_status", "destination_resident_status", *RATES)


def _object(value, fields, label):
    if not isinstance(value, dict) or value.keys() != set(fields):
        raise ValueError(f"LPAR migration {label} requires " + ", ".join(fields))
    return value


def _name(value, label):
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"LPAR migration requires a valid {label}")
    return value


def read_plan(data, model):
    def unique(pairs):
        result = dict(pairs)
        if len(pairs) != len(result):
            raise ValueError("duplicate LPAR migration JSON key")
        return result

    plan = json.loads(data, object_pairs_hook=unique)
    if not isinstance(plan, dict):
        raise ValueError("LPAR migration plan must be a JSON object")
    fields = ("schema", "move", "placement", "licensing")
    _object(plan, (*fields, "binding") if "binding" in plan else fields, "plan")
    if plan["schema"] != SCHEMA:
        raise ValueError(f"LPAR migration requires schema {SCHEMA}")
    move = _object(plan["move"], ("source", "destination_cpc", "effective_hour_utc"), "move")
    source = _object(move["source"], ("cpc", "lpar"), "source")
    cpc, lpar = _name(source["cpc"], "source CPC"), _name(source["lpar"], "source LPAR")
    target = _name(move["destination_cpc"], "destination CPC")
    roster = model["cpcs"]
    if target == cpc or target not in roster or lpar not in roster.get(cpc, ()):
        raise ValueError("LPAR migration requires an identified source LPAR and a different configured CPC")
    if lpar in roster[target]:
        raise ValueError("LPAR migration destination already contains that LPAR name")
    effective = parse_hour(_name(move["effective_hour_utc"], "effective UTC hour"))
    lo, hi = bounds_from_model(model)
    if not lo <= effective < hi:
        raise ValueError("LPAR migration effective hour is outside the UTC planning horizon")
    move["effective_hour_utc"] = effective.isoformat()

    limit = _object(plan["placement"], (CEILING,), "placement")[CEILING]
    if not isinstance(limit, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", limit):
        raise ValueError("LPAR migration destination ceiling requires a nonnegative decimal string")
    plan["placement"][CEILING] = quantity(amount(limit))
    products = _object(plan["licensing"], ("destination_products",), "licensing")["destination_products"]
    if (not isinstance(products, list) or any(not isinstance(p, str) or p not in model.get("products", {}) for p in products)
            or len(set(products)) != len(products)):
        raise ValueError("LPAR migration licensing requires an exhaustive list of distinct configured destination products")
    plan["licensing"]["destination_products"] = sorted(products)
    if "binding" in plan and (not isinstance(plan["binding"], dict) or not plan["binding"]
                             or any(not isinstance(v, str) for v in plan["binding"].values())):
        raise ValueError("invalid LPAR migration input binding")
    return plan


def bind(plan, provenance):
    fingerprint = {key: provenance[key] for key in ("model_sha256", "logical_rdw_sha256", "map_sha256", "activity_sha256")
                   if key in provenance}
    inputs = {key: plan[key] for key in ("schema", "move", "placement", "licensing")}
    fingerprint["scenario_sha256"] = sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if "binding" in plan and fingerprint != plan["binding"]:
        raise ValueError("LPAR migration replay does not match the original scenario, model, SMF, SID map or activity")
    return {**inputs, "binding": fingerprint}


def evidence(observed):
    """Guard a whole-LPAR total; independently retain its supported known subtotal."""
    if observed["status"] != "measured":
        return None, None, observed["status"], ()
    workloads = observed["workloads"]
    known = [value for value in workloads.values() if value is not None]
    subtotal = sum(known, Fraction()) if known else None
    missing = observed["missing_workloads"]
    issues = "missing_service_periods" if missing else "unmeasured_workload" if None in workloads.values() else "measured"
    labels = tuple((key, workloads.get(key)) for key in sorted(workloads.keys() | missing))
    return subtotal if issues == "measured" else None, subtotal, issues, labels


def rank(windows, key, *, product_members_key=None):
    observed = [row for row in windows if row[key] is not None]
    if not observed:
        return None
    eligible = observed if product_members_key is None else [row for row in observed if row[product_members_key]]
    if not eligible:
        return dict(msu_per_hour="0", end_exclusive_utc=[])
    peak = max(row[key] for row in eligible)
    return dict(msu_per_hour=quantity(peak), end_exclusive_utc=[row["end_exclusive_utc"] for row in eligible if row[key] == peak])


def evaluate(model, plan, exact, activity=None):
    move = plan["move"]
    source, lpar = move["source"]["cpc"], move["source"]["lpar"]
    destination = move["destination_cpc"]
    effective = parse_hour(move["effective_hour_utc"])
    limit = amount(plan["placement"][CEILING])
    destination_products = set(plan["licensing"]["destination_products"])
    begin, end = bounds_from_model(model)
    hours = [begin + i * ONE_HOUR for i in range((end-begin)//ONE_HOUR)]
    roster = {cpc: sorted(model["cpcs"][cpc]) for cpc in (source, destination)}
    after_roster = {source:[name for name in roster[source] if name != lpar],
                    destination:sorted([*roster[destination], lpar])}
    source_key, destination_key = (source, lpar), (destination, lpar)
    validate_rosters(exact)
    clocks = writer_clocks(exact)
    local_start, local_end = site_hour(model["start"]), site_hour(model["end"])
    ordinal = {hour: i for i, hour in enumerate(hours)}
    policy = Policy(model)
    activities = read_activity(activity, model.get("products", {}), local_start, local_end) if activity else {}
    captured, after, decisions = {}, {}, []
    complete_after = True
    demand_totals = Counter()
    any_moved_value_known = False
    for hour in hours:
        all_evidence = {(cpc, name): evidence(exact[cpc, name, hour])
                        for cpc, names in roster.items() for name in names}
        for member, (full, _, _, _) in all_evidence.items():
            captured[(*member, hour)] = after[(*member, hour)] = full
        after[(*destination_key, hour)] = Fraction()  # Not present here before the move.
        moving = hour >= effective
        full_source, known_source, status, _ = all_evidence[source_key]
        residents = [all_evidence[destination, name] for name in roster[destination]]
        known_resident_values = [known for _, known, _, _ in residents if known is not None]
        known_residents = sum(known_resident_values, Fraction()) if known_resident_values else None
        resident_total = known_residents if all(full is not None for full, _, _, _ in residents) else None
        spare = max(Fraction(), limit - resident_total) if resident_total is not None else None
        admitted = unplaced = unresolved = residual = None
        outcomes = []
        if moving:
            after[(*source_key, hour)] = Fraction()  # The LPAR departs even if landing is unresolved.
            if full_source is None:
                outcomes.append("source_demand_incomplete")
            if resident_total is None:
                outcomes.append("destination_resident_demand_incomplete")
            if resident_total is not None and resident_total > limit:
                outcomes.append("resident_over_ceiling")
            if full_source is not None and spare is not None:
                admitted = min(full_source, spare)
                unplaced = full_source - admitted
                unresolved = Fraction()
                outcomes.append("capacity_shortfall" if unplaced else "placed")
            else:
                complete_after = False
                unresolved = known_source
            after[(*destination_key, hour)] = admitted
            if known_source is not None:
                values = (known_source, admitted or Fraction(), unplaced or Fraction(), unresolved or Fraction())
                residual = values[0] - sum(values[1:], Fraction())
                if residual:
                    raise AssertionError("known migration demand was not conserved")
                any_moved_value_known = True
                for label, value in zip(("known_demand", "admitted", "unplaced", "unresolved"), values):
                    demand_totals[label] += value
        baseline_terms = [full for full, _, _, _ in all_evidence.values()]
        modeled_terms = [after[cpc,name,hour] for cpc,names in
                         (after_roster if moving else roster).items() for name in names]
        baseline_total = sum(baseline_terms, Fraction()) if None not in baseline_terms else None
        modeled_total = sum(modeled_terms, Fraction()) if None not in modeled_terms else None
        system_delta = (baseline_total - modeled_total - (unplaced or Fraction())
                        if baseline_total is not None and modeled_total is not None else None)
        if system_delta not in (None, Fraction()):
            raise AssertionError("affected CPC demand was not conserved")
        decisions.append(dict(hour_utc=hour.isoformat(), phase="move" if moving else "before_move",
                              placement_status=outcomes or ["not_yet_effective"], source_demand_status=status,
                              destination_resident_status="measured" if resident_total is not None else "incomplete",
                              **dict(zip(RATES, map(quantity, (known_source, full_source, known_residents, resident_total,
                                                             spare, admitted, unplaced, unresolved, residual,
                                                             baseline_total, modeled_total, system_delta)))),
                              captured_members=[
                                  dict(cpc=cpc,lpar=name,status=state,known_million_su=quantity(known),
                                       measured_million_su=quantity(full),writer=exact[cpc,name,hour]["writer"],
                                       workloads=[dict(sysplex=s,policy=p,workload=w,million_su=quantity(value))
                                                  for (s,p,w), value in labels])
                                  for (cpc,name),(full,known,state,labels) in all_evidence.items()]))

    def onsite_hour(hour):
        local = local_start + ordinal[hour] * ONE_HOUR
        return local if end-begin == local_end-local_start else None

    def product_members(cpc, names, hour, product, scenario):
        local = onsite_hour(hour)
        if local is None:
            return None
        members = []
        for name in names:
            if scenario and (cpc,name) == destination_key and hour >= effective:
                if product in destination_products:
                    members.append(name)
                continue
            if clocks.get((cpc,name,hour)) != local.isoformat():
                return None
            flag = activities.get((cpc,name,local,product))
            if flag is None:
                return None
            if flag == "1":
                members.append(name)
        return members

    def window_average(data, cpc, members, extent):
        if members is None:
            return None
        values = [data[cpc,name,hour] for name in members for hour in extent]
        return None if None in values else sum(values, Fraction()) / 4

    comparisons = []
    for cpc in roster:
        for product in (None, *model.get("products", {})):
            windows = []
            for i, hour in enumerate(hours[3:], 3):
                extent = hours[i-3:i+1]
                previous = roster[cpc]
                next_roster = after_roster[cpc] if hour >= effective else previous
                bm = previous if product is None else product_members(cpc, previous, hour, product, False)
                am = next_roster if product is None else product_members(cpc, next_roster, hour, product, True)
                # Physical CPC windows retain both sides of a cutover. Product
                # windows use endpoint eligibility, but never move prior service
                # across machines. Structurally absent member-hours hold zero.
                modeled_contributors = (sorted({name for bucket in extent for name in
                                                (after_roster[cpc] if bucket >= effective else previous)})
                                        if product is None else am)
                candidate = onsite_hour(hour)
                corroborated = candidate is not None and all(
                    clocks.get((cpc,name,hour)) == candidate.isoformat() for name in previous)
                local = candidate.isoformat() if corroborated else None
                windows.append(dict(end_exclusive_utc=(hour+ONE_HOUR).isoformat(),
                                    endpoint_hour_local=local,
                                    endpoint_usage_month=policy.key(local) if local is not None else None,
                                    endpoint_clock_status="corroborated" if corroborated else "unverified",
                                    baseline_members=bm, modeled_members=am,
                                    modeled_contributors_in_window=modeled_contributors,
                                    baseline_msu_per_hour=window_average(captured,cpc,bm,extent),
                                    modeled_msu_per_hour=window_average(after,cpc,modeled_contributors,extent)))
            metric_keys = ("baseline_msu_per_hour", "modeled_msu_per_hour")
            coverage = {name:sum(window[key] is not None for window in windows)
                        for name,key in zip(("baseline_rankable_windows","modeled_rankable_windows"),metric_keys)}
            comparisons.append(dict(cpc=cpc, product=product, expected_windows=len(windows), **coverage,
                                    baseline_observed_peak=rank(windows, metric_keys[0],
                                                                product_members_key="baseline_members" if product else None),
                                    modeled_observed_peak=rank(windows, metric_keys[1],
                                                               product_members_key="modeled_members" if product else None),
                                    windows=[{**row, **{key: quantity(row[key]) for key in metric_keys}} for row in windows]))
    totals = ({key:quantity(demand_totals[key]) for key in ("known_demand","admitted","unplaced","unresolved")}
              if any_moved_value_known else dict.fromkeys(("known_demand","admitted","unplaced","unresolved")))
    return dict(schema=SCHEMA, binding=plan["binding"], move=move, placement=plan["placement"], licensing=plan["licensing"],
                basis="Counterfactual relocation of all observable WLM GP service on one LPAR, in original writer million SU. "
                      "This is not an inventory of all physical demand, licensed MSU, execution feasibility or a bill.",
                physical_limit="An explicit synthetic destination ceiling reserves existing residents first. "
                               "No rerouting, queue, processor conversion, actual DC/group-cap transfer or priority scheduling is inferred.",
                product_basis="Existing residents keep captured raw activity (before EXCLUDE89). The moved LPAR uses the "
                              "exhaustive destination declaration only after migration. Each product window uses endpoint "
                              "contributors and only their service assigned to that CPC during those hours.",
                baseline_rosters=roster, modeled_rosters_after_effective=after_roster,
                start_utc=begin.isoformat(), end_exclusive_utc=end.isoformat(),
                placement_evidence_complete=complete_after,
                all_moved_demand_admitted=(not demand_totals["unplaced"] if complete_after else None),
                known_moved_million_su=totals, hours=decisions, comparisons=comparisons)


def csv_bytes(report):
    move = report["move"]
    context = dict(source_cpc=move["source"]["cpc"], lpar=move["source"]["lpar"], destination_cpc=move["destination_cpc"])
    out = StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    for row in report["hours"]:
        values = {**row, **context, "placement_status":" ".join(row["placement_status"])}
        for label in context:
            if re.match(r"^[\s\ufeff]*[=+@-]", values[label]):
                values[label] = "'" + values[label]
        writer.writerow(values[key] for key in CSV_COLUMNS)
    return out.getvalue().encode("utf-8-sig")
