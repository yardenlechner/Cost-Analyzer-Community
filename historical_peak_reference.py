"""Compare an independent P5 row to historical evidence at its reported hour."""
from fractions import Fraction
from hashlib import sha256
import json
import re

from historical_caps import fraction_parts, string_amount
from usage_period import site_hour

FORMAT = "workbench-historical-p5-example-v1"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
STAGES = ("raw", "individual_candidate", "group_candidate")


def fields(item, keys, context):
    if not isinstance(item, dict) or item.keys() != set(keys.split()):
        raise ValueError(f"{context}: expected exactly {keys}")
    return item


def unique(pairs):
    result = {}
    for key, val in pairs:
        if key in result:
            raise ValueError(f"duplicate historical reference field: {key}")
        result[key] = val
    return result


def label(item, context):
    if not isinstance(item, str) or not item or item.strip() != item:
        raise ValueError(f"{context}: expected a nonempty string without surrounding whitespace")
    return item


def printed_amount(item, context):
    if type(item) is not int or item < 0:
        raise ValueError(f"{context}: expected a nonnegative integer P5 MSU")
    return item


def column_map(item, context):
    if not isinstance(item, dict):
        raise ValueError(f"{context}: expected a mapping of printed contributor columns")
    return {label(name, context): printed_amount(value, context) for name, value in item.items()}


def published(data):
    obj = fields(json.loads(data, object_pairs_hook=unique),
                 "format source scope peak_msu lpars_msu groups_msu", "historical reference")
    if obj["format"] != FORMAT:
        raise ValueError(f"historical reference format must be {FORMAT}")
    source = fields(obj["source"], "title locator printed_hour alignment", "published reference source")
    source = {key: label(value, key) for key, value in source.items()}
    scope = fields(obj["scope"], "cpc product hour_local active_lpars", "published reference scope")
    for key in ("cpc", "product"):
        label(scope[key], key)
    if not isinstance(scope["hour_local"], str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:00:00", scope["hour_local"]):
        raise ValueError("published reference needs a whole site-local hour (YYYY-MM-DDTHH:00:00)")
    normalized_hour = site_hour(scope["hour_local"]).isoformat()
    lpars = column_map(obj["lpars_msu"], "LPAR columns")
    groups = column_map(obj["groups_msu"], "group columns")
    total = printed_amount(obj["peak_msu"], "published peak")
    if not lpars or sum(lpars.values()) + sum(groups.values()) != total:
        raise ValueError("published peak must equal the supplied P5 contributor columns")
    active = scope["active_lpars"]
    if (not isinstance(active, list) or any(not isinstance(lpar, str) or lpar not in lpars for lpar in active)
            or len(set(active)) != len(active) or any(value and lpar not in active for lpar, value in lpars.items())):
        raise ValueError("published active_lpars must include all contributing LPARs and use unique named columns")
    return dict(cpc=scope["cpc"], product=scope["product"], hour_local=normalized_hour,
                active_lpars=sorted(active), peak_msu=total, lpars_msu=lpars, groups_msu=groups,
                source=dict(kind="published_example", sha256=sha256(data).hexdigest(), **source))


def amounts(printed, raw, individual, after_group, comparable):
    delta = (Fraction(printed) - after_group if comparable and
             printed is not None and after_group is not None else None)
    return dict(reference_p5_msu=string_amount(Fraction(printed)) if printed is not None else None,
                raw_msu=string_amount(raw), individual_candidate_msu=string_amount(individual),
                group_candidate_msu=string_amount(after_group), reference_minus_group_msu=string_amount(delta),
                reference_minus_group_fraction=fraction_parts(delta))


def fraction(parts):
    return Fraction(*parts) if parts is not None else None


def compare(reference, caps, group_evidence, model):
    if reference is None:
        return None
    cpc, product, local = (reference[key] for key in ("cpc", "product", "hour_local"))
    lpars = set(reference["lpars_msu"])
    if cpc not in model["cpcs"] or product not in model.get("products", {}):
        raise ValueError("historical peak reference CPC and product must match the model")
    if lpars != set(model["cpcs"][cpc]):
        raise ValueError("historical peak reference LPAR columns must match the model CPC roster")
    if not site_hour(model["start"]) <= site_hour(local) < site_hour(model["end"]):
        raise ValueError("historical peak reference hour must be inside the modeled local period")
    [series] = [s for s in caps.get("product_period_peaks", ()) if (s["cpc"], s["product"]) == (cpc, product)]
    selected = [h for h in series["hours"] if h["hour_local"] == local]
    hour = selected[0] if len(selected) == 1 else {}
    utc = hour.get("hour_utc")
    active = hour.get("active_lpars")
    blockers = list(reference.get("scope_blockers", ()))
    if utc is None:
        blockers.append("No unique historical hour with validated local/UTC alignment for the reported label.")
    if utc is not None and active is None:
        blockers.append("Active product membership could not be resolved at the reported hour.")
    reasons = list(dict.fromkeys([*hour.get("issues", ()), *hour.get("group_issues", ())]))
    groups = {row["group"]: row for row in group_evidence["groups"]
              if (row["cpc"], row["hour_utc"]) == (cpc, utc)}
    model_group_names = set(groups)
    reference_group_names = set(reference["groups_msu"])
    if utc is not None and model_group_names != reference_group_names:
        blockers.append("Observed group names do not match the reference columns.")
    elif utc is not None and any(row["status"] != "consistent_observations" for row in groups.values()):
        blockers.append("One or more reference group columns lack resolved writer membership or limit evidence.")
    if reference["active_lpars"] is not None and active is not None and reference["active_lpars"] != active:
        blockers.append("Active product LPARs differ from the published reference scope.")
    if reference["source"]["kind"] == "supplied_native":
        if None in [*reference["lpars_msu"].values(), *reference["groups_msu"].values()]:
            blockers.append("One or more native P5 contributor cells are blank. No delta treats those as zero.")
        if active is not None and any(value and lpar not in active for lpar,value in reference["lpars_msu"].items()):
            blockers.append("A positive native P5 LPAR contribution is outside the resolved product activity.")
        for name,members in reference["source"]["u5_groups"].items():
            if name in groups and sorted(groups[name]["members"]) != members:
                blockers.append(f"Native U5 group {name} differs from the observed writer membership.")
        if active is not None and any(value and not set(active).intersection(reference["source"]["u5_groups"][name])
                                      for name,value in reference["groups_msu"].items()):
            blockers.append("A positive native P5 group contribution is outside the resolved product activity.")
    if utc is not None and hour.get("group_candidate_fraction") is None:
        blockers.append("A complete after-group allocation is not available.")
    comparable = not blockers and hour.get("group_candidate_fraction") is not None

    modeled = hour.get("group_contributor_fractions") or {}
    individual = {row["lpar"]: row for row in (hour.get("contributors") or ())}
    columns = []
    for lpar in sorted(lpars):
        default = Fraction(0) if active is not None and lpar not in active else None
        item = individual.get(lpar)
        columns.append(dict(kind="lpar", name=lpar, **amounts(
            reference["lpars_msu"][lpar], fraction(item["raw_fraction"]) if item else default,
            fraction(item["individual_candidate_fraction"]) if item else default,
            fraction(modeled.get("lpars", {}).get(lpar)), comparable)))
    for name in sorted(model_group_names | reference_group_names):
        # Even if a general report prints zero, do not treat an unresolved
        # named group as zero in this independently scoped comparison.
        supported = name in groups and groups[name]["status"] == "consistent_observations"
        columns.append(dict(kind="group", name=name, **amounts(reference["groups_msu"].get(name),
                            None, None, fraction(modeled.get("groups", {}).get(name)) if supported else None, comparable)))

    writers = {r["lpar"]: r for r in caps["rows"] if (r["cpc"], r["hour_utc"]) == (cpc, utc)}
    memberships = {r["lpar"]: r for r in group_evidence["rows"] if (r["cpc"], r["hour_utc"]) == (cpc, utc)}
    writer_notes = [dict(lpar=lpar, samples=writers[lpar]["observed_count"], capacity_issues=writers[lpar]["issues"],
                         group_status=memberships[lpar]["status"], group_issues=memberships[lpar]["issues"])
                    for lpar in sorted(writers)]
    group_effect = hour.get("group_candidate_fraction")
    group_binding = (any(h["binding"] for h in hour["group_details"]) if group_effect is not None else None)
    raw, dc = (fraction(hour.get(field)) for field in ("raw_fraction", "individual_candidate_fraction"))
    return dict(cpc=cpc, product=product, source=reference["source"], reference_hour_local=local,
                aligned_hour_utc=utc, active_lpars=active, reference_active_lpars=reference["active_lpars"],
                assessment="conditional_comparison" if comparable else "withheld",
                individual_binding=(raw > dc if raw is not None and dc is not None else None),
                group_binding=group_binding, groups_at_hour=hour.get("group_details", []),
                reference_minus_workbench="P5 minus unrounded after-group candidate, not a modeled SCRT rounding rule",
                totals=amounts(reference["peak_msu"], raw, dc, fraction(group_effect), comparable),
                contributors=columns, blockers=blockers + reasons,
                writer_evidence=writer_notes, group_evidence=list(groups.values()),
                modeled_peaks={key: {field: series[key][field] for field in
                                    ("peak_msu", "first_peak_hour_utc", "peak_hours_utc", "eligible_hours")}
                               for key in STAGES},
                expected_modeled_hours=series["expected_hours"])
