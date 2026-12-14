"""Compare hourly raw LAC to site-calculated, disjoint reduction MSUs with explicit eligibility."""
import argparse
from collections import defaultdict
import csv
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import analyze
import exclude89
from licensing import ACTIVITY_FIELDS, local_time, member
from tfp_production_plan import exact

HOUR = timedelta(hours=1)
FIELDS = ("cpc", "lpar", "hour", "component", "reduction_msu")


def component_list(value, valid=None):
    if not isinstance(value, list) or any(not isinstance(s,str) or not s.strip() or s != s.strip() for s in value):
        raise ValueError("a reduction policy component list must contain exact names")
    if len(value) != len(set(value)) or (valid is not None and not set(value) <= valid):
        raise ValueError("duplicate or unknown reduction policy component")
    return tuple(sorted(value))


def exact_decimal(value):
    """Decimal input sums and differences are terminating and need no context rounding."""
    return Decimal(exact(value))


def component_evidence(policy, components, start, end):
    """A single site reference covers a component over the entire modeled period."""
    if "evidence" not in policy:
        return {name: {"status": "unattested"} for name in components}
    rules = policy["evidence"]
    if not isinstance(rules, dict) or set(rules) != set(components):
        raise ValueError("reduction evidence must cover exactly the declared components")
    fields = {"source", "population_id", "valid_from", "end_exclusive", "approval_ref"}
    populations = {}
    result = {}
    for name in components:
        rule = rules[name]
        if not isinstance(rule, dict) or set(rule) != fields:
            raise ValueError(f"reduction evidence for {name} requires exactly {sorted(fields)}")
        for key, value in rule.items():
            if not isinstance(value, str) or not value or value.strip() != value or not value.isprintable():
                raise ValueError(f"invalid reduction evidence {key} for {name}")
        population = rule["population_id"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]*", population):
            raise ValueError(f"invalid reduction evidence population_id for {name}")
        if population.lower() in populations:
            raise ValueError(f"duplicate reduction population_id for {name} and {populations[population.lower()]}")
        populations[population.lower()] = name
        for key in ("valid_from", "end_exclusive"):
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:00:00", rule[key]):
                raise ValueError(f"reduction evidence {key} for {name} requires a local whole hour")
        if local_time(rule["valid_from"]) > start or local_time(rule["end_exclusive"]) < end:
            raise ValueError(f"reduction evidence for {name} does not cover the entire model period")
        result[name] = dict(rule, status="site_reference_unverified")
    return result


def compare(gross_report, model, reductions_csv, activity_csv=None, *, exact_arithmetic=False):
    """Recalculate raw and adjusted hourly peaks on identical per-product presence; never compute a price."""
    policy = model["reduction_policy"]
    components = component_list(policy["components"])
    if not components:
        raise ValueError("list at least one reduction component")
    products = model.get("products", {})
    if set(products) != set(policy["product_components"]):
        raise ValueError("declare eligible components for every modeled product")
    valid = set(components)
    scopes = {None: component_list(policy["cpc_components"], valid)}
    scopes.update({p: component_list(v, valid) for p, v in policy["product_components"].items()})
    start, end = (local_time(model[k]) for k in ("start","end"))
    if start >= end or any(t.minute or t.second or t.microsecond for t in (start,end)):
        raise ValueError("require a whole-hour model period")
    evidence = component_evidence(policy, components, start, end)
    referenced = "evidence" in policy
    exact_arithmetic = exact_arithmetic or referenced
    roster = model["cpcs"]
    expected = {(c, start + n*HOUR) for n in range((end-start)//HOUR) for c in roster}
    gross = {}
    for row in gross_report["hours"]:
        c,h = row["cpc"], local_time(row["hour"])
        if (c,h) not in expected:
            raise ValueError("gross report hour absent from roster/period or duplicated")
        expected.remove((c,h))
        if not set(row["lpar_means"]) <= set(roster[c]):
            raise ValueError("gross report has unexpected member")
        for l in roster[c]:
            value = row["lpar_means"].get(l)
            gross[c,l,h] = None if value is None else analyze.amount(value)
    if expected:
        raise ValueError("gross report and model have different hourly coverage")
    amounts = {}
    for row in analyze.rows(reductions_csv,FIELDS,strict=referenced):
        c,l,h,r = row["cpc"],row["lpar"],local_time(row["hour"]),row["component"]
        if referenced and row["hour"] != h.isoformat():
            raise ValueError("referenced reductions require local YYYY-MM-DDTHH:00:00 hours")
        if (c,l,h) not in gross or r not in valid:
            raise ValueError(f"unexpected reduction scope or timestamp: {c}/{l}/{h}/{r}")
        per_hour = amounts.setdefault((c,l,h), {})
        if r in per_hour:
            raise ValueError(f"duplicate reduction for {c}/{l}/{h}/{r}")
        if referenced and not re.fullmatch(r"[+-]?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)(?:[eE][+-]?[0-9]+)?",
                                           row["reduction_msu"]):
            raise ValueError(f"invalid reduction decimal for {c}/{l}/{h}/{r}")
        value = analyze.amount(row["reduction_msu"])
        if exact_arithmetic and (abs(value.as_tuple().exponent) > 1000 or len(value.as_tuple().digits) > 1000
                                 or abs(value.adjusted()) > 1000):
            raise ValueError(f"reduction precision exceeds the supported exact range for {c}/{l}/{h}/{r}")
        per_hour[r] = value
    audit = []
    for (c,l,h), before in gross.items():
        values = amounts.get((c,l,h),{})
        known_sum = (sum((Fraction(v) for v in values.values()), Fraction())
                     if exact_arithmetic else sum(values.values()))
        if before is not None and known_sum > before:
            raise ValueError(f"combined reductions exceed raw LAC for {c}/{l}/{h}")
        audit.append({"cpc":c,"lpar":l,"hour":h.isoformat(),"gross_msu":before,
                      "components":{s:values.get(s) for s in components}})
    # Replay the unadjusted model once to verify scope (also for archives that
    # did not export contributor lists). Adjustment gaps must never change raw
    # activity, EXCLUDE89 decisions, or observed CPC coverage.
    hourly_model = {"start":model["start"],"end":model["end"],"interval_minutes":60,
                    "cpcs":roster,"products":{p:{} for p in products}}
    if "exclude89" in model:
        hourly_model["exclude89"] = model["exclude89"]
    base_peaks = {(r["cpc"],r["product"]):r for r in gross_report["peaks"]}
    source_hours = {(r["cpc"],r["hour"]):r for r in gross_report["hours"]}
    result = {"basis":"Operator-supplied disjoint hourly reductions in R4HA MSUs, with explicit scope and coverage.",
              "component_evidence": evidence, "lpar_hours":audit, "hours":[], "peaks":[]}
    if gross_report.get("exclude89"):
        result["basis"] += " Product values use the modeled EXCLUDE89 scope when the evidence resolves."
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"gross.csv"
        with path.open("w",newline="",encoding="utf-8") as out:
            writer=csv.writer(out)
            writer.writerow(("cpc","lpar","timestamp","r4ha"))
            for (c,l,h), before in gross.items():
                if before is not None:
                    writer.writerow((c,l,h.isoformat(),before))
        replay = analyze.run(path,hourly_model,activity_csv,allow_unknown_activity=True,
                             include_job_scope=True)
    for baseline in replay["hours"]:
        orig = source_hours[baseline["cpc"],baseline["hour"]]
        if any(not same_baseline(orig,baseline,p) for p in scopes):
            raise ValueError("gross product activity differs from supplied presence")

    for subset in dict.fromkeys([(), *scopes.values()]):
        targets = [scope for scope, selected in scopes.items() if selected == subset]
        series = defaultdict(list)
        for baseline in replay["hours"]:
            c, stamp = baseline["cpc"], baseline["hour"]
            h = local_time(stamp)
            for p in targets:
                before = hourly_value(baseline,p)
                decision = exclude89.for_product(baseline,p)
                after, missing = None, []
                reduction = None
                members = None
                if before is None:
                    if not baseline["complete"]:
                        gross_status = "missing_capacity"
                    elif decision and decision["status"] == "excluded":
                        gross_status = "excluded"
                    else:
                        gross_status = "unknown_activity"
                else:
                    gross_status = "rankable"
                    members = roster[c] if p is None else exclude89.eligible_members(baseline,p)
                    if not subset:
                        after = before
                        reduction = Decimal(0) if exact_arithmetic else before-after
                    else:
                        missing = [{"lpar":l,"component":component} for l in members for component in subset
                                   if component not in amounts.get((c,l,h), {})]
                        if not missing:
                            if exact_arithmetic:
                                credit = sum((Fraction(amounts[c,l,h][r]) for l in members for r in subset), Fraction())
                                reduction = exact_decimal(credit)
                                after = (exact_decimal(sum((Fraction(gross[c,l,h]) for l in members), Fraction()) - credit)
                                         if credit else before)
                            else:
                                after = sum((gross[c,l,h] - sum(amounts[c,l,h][r] for r in subset)
                                             for l in members), Decimal(0))
                                reduction = before-after
                adjusted_status = "missing_component" if missing else gross_status
                detail = {"cpc":c,"hour":stamp,"product":p,"applied_components":list(subset),
                          "gross_msu":before,"adjusted_msu":after,"reduction_msu":reduction,
                          "contributing_lpars": members, "gross_status":gross_status,"adjusted_status":adjusted_status}
                if missing:
                    detail["missing_components"] = missing
                if decision:
                    detail.update(gross_exclusion_status=decision["status"], adjusted_exclusion_status=decision["status"])
                result["hours"].append(detail)
                series[c,p].append(detail)
        for c,p in base_peaks:
            if p not in targets:
                continue
            original = base_peaks[c,p]
            observations = series[c,p]
            levels = sorted({r["adjusted_msu"] for r in observations if r["adjusted_msu"] is not None}, reverse=True)
            peak, second = (levels + [None,None])[:2]
            peak_hours = [r["hour"] for r in observations if peak is not None and r["adjusted_msu"] == peak]
            second_hours = [r["hour"] for r in observations if second is not None and r["adjusted_msu"] == second]
            complete = all(r["adjusted_status"] in ("rankable","excluded") for r in observations)
            known = (original["coverage_complete"] and complete
                     and original["peak_msu"] is not None and peak is not None)
            detail = {"cpc":c,"product":p,"applied_components":list(subset),
                      "gross_observed_peak_msu":original["peak_msu"],"gross_peak_hours":original["hours"],
                      "gross_coverage_complete":original["coverage_complete"],"adjusted_coverage_complete":complete,
                      "adjusted_observed_peak_msu":peak,"adjusted_peak_hours":peak_hours,
                      "adjusted_second_distinct_msu":second,"adjusted_second_hours":second_hours,
                      "period_peak_reduction_msu":None if not known else
                          exact_decimal(Fraction(analyze.amount(original["peak_msu"]))-Fraction(peak))
                          if exact_arithmetic else analyze.amount(original["peak_msu"])-peak}
            if p is not None and gross_report.get("exclude89"):
                detail.update(gross_excluded_hours=original.get("excluded_hours", []),
                              adjusted_excluded_hours=[r["hour"] for r in observations if r["adjusted_status"]=="excluded"])
            result["peaks"].append(detail)
    return result


def same_baseline(original, replay, product):
    if hourly_value(original,product) != hourly_value(replay,product):
        return False
    if product is None:
        return True

    # A withheld candidate can compare blank-to-blank even if the activity
    # changed or became unknown. Verify the underlying evidence separately.
    members = original.get("active_product_lpars", {})
    if product in members and sorted(members[product]) != replay["active_product_lpars"].get(product):
        return False

    def decision_signature(row):
        decision = exclude89.for_product(row,product)
        if decision is None:
            return None
        raw = decision["raw_product_msu"]
        # External CLI inputs were serialized as JSON. Normalize the original
        # Decimal value and integer rule keys before comparing to the replay.
        return dict(decision, raw_product_msu=analyze.amount(raw) if raw is not None else None,
                    matches={str(number): scoped for number, scoped in decision["matches"].items()})

    return decision_signature(original) == decision_signature(replay)


def hourly_value(row, product):
    if not row["complete"]:
        return None
    if product is None:
        return sum((analyze.amount(v) for v in row["lpar_means"].values()),Decimal(0))
    value = row.get("product_means", {}).get(product)
    return None if value is None else analyze.amount(value)


def verify_imported_no89(activity, lines):
    if activity is None:
        raise ValueError("NO89 reductions replay requires the original report's resolved --activity CSV")
    selected={}
    for line in lines:
        members=line["activity"]["members"]
        selected[line["product"]]=None if members=="ALL" else {member(row) for row in members}
    # The archive never writes rows for unknown presence. Verify only the
    # resolved evidence, and let the usual gross replay validate the CSV scope.
    for row in analyze.rows(activity,ACTIVITY_FIELDS):
        product=row["product"]
        if product in selected:
            scope=selected[product]
            expected="1" if scope is None or member(row) in scope else "0"
            if row["active"]!=expected:
                raise ValueError(f"supplied NO89 scope contradicts resolved activity for "
                                 f"{row['cpc']}/{row['lpar']}/{row['hour']}/{product}")


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("capacity",type=Path)
    cli.add_argument("model",type=Path)
    cli.add_argument("reductions",type=Path)
    cli.add_argument("--activity",type=Path)
    cli.add_argument("--exclude89-commands",type=Path,help="same Model Builder EXCLUDE89 input used by the gross report")
    cli.add_argument("--no89-commands",type=Path,help="same Model Builder NO89 input used by the gross report")
    args=cli.parse_args()
    try:
        from model_commands import load as load_model
        _, model, commands = load_model(args.model,exclude89=args.exclude89_commands,no89=args.no89_commands)
        if "no89" in commands:
            verify_imported_no89(args.activity,commands["no89"][1]["source_lines"])
        print(json.dumps(compare(json.loads(args.capacity.read_text()),model,
                                 args.reductions,args.activity),default=str,indent=2))
    except (KeyError, TypeError, OSError, ArithmeticError, ValueError) as e:
        cli.exit(2,f"error: {e}\n")
