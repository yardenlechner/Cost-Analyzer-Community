"""Copy captured LPAR GP service into a distinct hypothetical LPAR."""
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

SCHEMA = "workbench-lpar-clone-v1"
FIELDS = ("schema", "clone", "licensing")
BINDING_KEYS = ("model_sha256", "logical_rdw_sha256", "map_sha256", "activity_sha256")
METRICS = ("source_million_su", "source_modeled_million_su", "known_source_million_su",
           "additional_million_su", "known_additional_million_su", "target_baseline_million_su",
           "target_modeled_million_su", "affected_cpcs_baseline_million_su",
           "affected_cpcs_modeled_million_su", "affected_cpcs_delta_million_su")
CSV_COLUMNS = ("hour_utc", "phase", "source_cpc", "source_lpar", "target_cpc", "target_lpar",
               "source_status", "target_resident_status", *METRICS)


def _object(value, required, label):
    if not isinstance(value, dict) or set(value) != set(required):
        raise ValueError(f"LPAR clone {label} requires " + ", ".join(required))
    return value


def _name(value, label):
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"LPAR clone requires a valid {label}")
    return value


def read_plan(data, model, sid_map=None):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate LPAR clone JSON key")
        return result

    plan = json.loads(data, object_pairs_hook=unique)
    if not isinstance(plan, dict):
        raise ValueError("LPAR clone plan must be a JSON object")
    _object(plan, (*FIELDS, "binding") if "binding" in plan else FIELDS, "plan")
    if plan["schema"] != SCHEMA:
        raise ValueError(f"LPAR clone requires schema {SCHEMA}")
    operation = _object(plan["clone"], ("source", "target", "effective_hour_utc"), "clone")
    source, target = (_object(operation[side], ("cpc", "lpar"), side) for side in ("source", "target"))
    for member in (source, target):
        for key in ("cpc", "lpar"):
            _name(member[key], key)
    roster = model["cpcs"]
    if source["lpar"] not in roster.get(source["cpc"], ()) or target["cpc"] not in roster:
        raise ValueError("LPAR clone requires an identified source LPAR and a configured target CPC")
    new_name = target["lpar"]
    if not re.fullmatch(r"[A-Z0-9@#$]{1,8}", new_name):
        raise ValueError("LPAR clone name must be 1 to 8 uppercase letters, digits, @, # or $")
    existing = {name.upper() for names in roster.values() for name in names}
    if sid_map is not None:
        existing.update(lpar.upper() for _, lpar in sid_map.values())
    if new_name in existing:
        raise ValueError("LPAR clone name already exists in the model or SID map")
    effective = parse_hour(_name(operation["effective_hour_utc"], "effective UTC hour"))
    lo, hi = bounds_from_model(model)
    if not lo <= effective < hi:
        raise ValueError("LPAR clone effective hour is outside the UTC planning horizon")
    operation["effective_hour_utc"] = effective.isoformat()
    products = _object(plan["licensing"], ("target_products",), "licensing")["target_products"]
    if (not isinstance(products, list)
            or any(not isinstance(p, str) or p not in model.get("products", {}) for p in products)
            or len(set(products)) != len(products)):
        raise ValueError("LPAR clone requires an exhaustive list of distinct configured target products")
    plan["licensing"]["target_products"] = sorted(products)
    if "binding" in plan and (not isinstance(plan["binding"], dict) or not plan["binding"]
                              or any(not isinstance(v, str) for v in plan["binding"].values())):
        raise ValueError("invalid LPAR clone input binding")
    return plan


def bind(plan, provenance):
    inputs = {key: plan[key] for key in FIELDS}
    fingerprint = {key: provenance[key] for key in BINDING_KEYS if key in provenance}
    fingerprint["scenario_sha256"] = sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if "binding" in plan and fingerprint != plan["binding"]:
        raise ValueError("LPAR clone replay does not match the original plan, model, SMF, SID map or activity")
    return {**inputs, "binding": fingerprint}


def _complete_sum(values):
    terms = list(values)
    return None if None in terms else sum(terms, Fraction())


def evaluate(model, plan, exact, activity=None):
    operation = plan["clone"]
    original = (operation["source"]["cpc"], operation["source"]["lpar"])
    clone = (operation["target"]["cpc"], operation["target"]["lpar"])
    source, target = original[0], clone[0]
    effective = parse_hour(operation["effective_hour_utc"])
    selected = set(plan["licensing"]["target_products"])
    begin, end = bounds_from_model(model)
    hours = [begin + i * ONE_HOUR for i in range((end - begin) // ONE_HOUR)]
    roster = {cpc: sorted(model["cpcs"][cpc]) for cpc in dict.fromkeys((source, target))}
    after = {**roster, target: sorted([*roster[target], clone[1]])}
    validate_rosters(exact)
    clocks = writer_clocks(exact)
    local_start, local_end = site_hour(model["start"]), site_hour(model["end"])
    policy = Policy(model)
    activities = read_activity(activity, model.get("products", {}), local_start, local_end) if activity else {}
    baseline, copied, known_copied = {}, [], []
    hourly = []
    for hour in hours:
        active = hour >= effective
        states = {(cpc, name): evidence(exact[cpc, name, hour])
                  for cpc, names in roster.items() for name in names}
        for (cpc, name), (full, _, _, _) in states.items():
            baseline[cpc, name, hour] = full
        full, known, status, labels = states[original]
        additional = full if active else Fraction()
        known_additional = known if active else Fraction()
        baseline[(*clone, hour)] = additional  # Only referenced by modeled roster. Structurally absent before cutoff.
        if active:
            copied.append(additional)
            known_copied.append(known_additional)
        residents = _complete_sum(states[target, name][0] for name in roster[target])
        both = _complete_sum(value[0] for value in states.values())
        both_after = _complete_sum((both, additional))
        change = both_after - both if both_after is not None else None
        source_row = exact[(*original, hour)]
        def workload(key, value):
            s, p, w = key
            missing = key in source_row["missing_workloads"]
            measured = value if not missing else None
            return dict(sysplex=s, policy=p, workload=w, status="missing_service_period" if missing else
                        "unmeasured" if value is None else "measured", source_million_su=quantity(measured),
                        known_source_million_su=quantity(value),
                        clone_million_su=quantity(measured if active else Fraction()),
                        known_clone_million_su=quantity(value if active else Fraction()))
        hourly.append(dict(hour_utc=hour.isoformat(), phase="clone_active" if active else "before_clone",
                           source_status=status, target_resident_status="measured" if residents is not None else "incomplete",
                           **dict(zip(METRICS, map(quantity, (full, full, known, additional, known_additional,
                                                              residents, _complete_sum((residents, additional)),
                                                              both, both_after, change)))),
                           source_writer=source_row["writer"],
                           source_workloads=[workload(key, value) for key, value in labels]))

    def compare(cpc, product):
        def resident_members(hour, local):
            if product is None:
                return roster[cpc]
            if local is None:
                return None
            flags = [activities.get((cpc, name, local, product)) for name in roster[cpc]]
            return None if None in flags else [name for name, flag in zip(roster[cpc], flags) if flag == "1"]

        def average(members, extent):
            if members is None:
                return None
            total = _complete_sum(baseline[cpc, name, hour] for name in members for hour in extent)
            return None if total is None else total / 4

        windows = []
        for index, hour in enumerate(hours[3:], 3):
            local = local_start + (hour - begin)
            if end - begin != local_end - local_start or not all(
                    clocks.get((cpc, name, hour)) == local.isoformat() for name in roster[cpc]):
                local = None
            before = resident_members(hour, local)
            after_members = before
            if (before is not None and cpc == target and hour >= effective
                    and (product is None or product in selected)):
                after_members = sorted([*before, clone[1]])
            extent = hours[index-3:index+1]
            site = local.isoformat() if local is not None else None
            windows.append(dict(end_exclusive_utc=(hour + ONE_HOUR).isoformat(), endpoint_hour_local=site,
                                endpoint_usage_month=policy.key(site) if site is not None else None,
                                baseline_members=before, modeled_members=after_members,
                                baseline_msu_per_hour=average(before, extent),
                                modeled_msu_per_hour=average(after_members, extent)))
        peaks = {}
        for side in ("baseline", "modeled"):
            metric = f"{side}_msu_per_hour"
            peaks[f"{side}_rankable_windows"] = sum(row[metric] is not None for row in windows)
            peaks[f"{side}_observed_peak"] = rank(windows, metric, product_members_key=f"{side}_members" if product else None)
            for row in windows:
                row[metric] = quantity(row[metric])
        return dict(cpc=cpc, product=product, expected_windows=len(windows), **peaks, windows=windows)

    known_values = [value for value in known_copied if value is not None]
    return dict(schema=SCHEMA, binding=plan["binding"], clone=operation, licensing=plan["licensing"],
                start_utc=begin.isoformat(), end_exclusive_utc=end.isoformat(), baseline_rosters=roster,
                modeled_rosters_after_effective=after, source_preserved=True,
                basis="Counterfactual copy of captured WLM GP service periods, in original writer million SU at the same UTC "
                      "hour. No source work is removed. No target processor re-rating, capacity or dispatch assumptions, "
                      "group inheritance, physical inventory changes or monetary conclusions are modeled.",
                product_basis="Existing LPARs retain corroborated raw endpoint activity (before EXCLUDE89). The new LPAR's "
                              "membership comes only from the explicit target product list, not inherited license evidence. "
                              "A window uses endpoint membership. Earlier hours of the new LPAR contribute structural zero.",
                complete_clone_hours=sum(value is not None for value in copied), expected_clone_hours=len(copied),
                additional_million_su=quantity(_complete_sum(copied)),
                known_additional_million_su=quantity(sum(known_values, Fraction()) if known_values else None),
                hours=hourly, comparisons=[compare(cpc, product) for cpc in roster
                                           for product in (None, *model.get("products", {}))])


def csv_bytes(report):
    context = {f"{side}_{key}": report["clone"][side][key] for side in ("source", "target") for key in ("cpc", "lpar")}
    for key, value in context.items():
        if re.match(r"^[\s\ufeff]*[=+@-]", value):
            context[key] = "'" + value
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(CSV_COLUMNS)
    for row in report["hours"]:
        values = {**row, **context}
        writer.writerow(values[key] for key in CSV_COLUMNS)
    return stream.getvalue().encode("utf-8-sig")
