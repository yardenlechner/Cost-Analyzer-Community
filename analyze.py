"""Hourly raw LAC analysis and optional, explicitly scoped, illustrative pricing."""
import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

import exclude89
from smf70 import matches_nominal_seconds


def rows(path, fields, optional=(), *, strict=False):
    with open(path, newline="", encoding="utf-8-sig") as stream:
        try:
            reader = csv.DictReader(stream, strict=strict)
            if not set(fields).issubset(reader.fieldnames or []) or (strict and len(reader.fieldnames) != len(fields)):
                raise ValueError(f"{path}: expected columns {fields}")
            for line, row in enumerate(reader, 2):
                if None in row or any(not (row[f] or "").strip() for f in fields):
                    raise ValueError(f"{path}:{line}: incomplete or ambiguous row")
                yield {f: (row[f] or "").strip() for f in (*fields, *optional) if f in row}
        except csv.Error as exc:
            raise ValueError(f"{path}: malformed CSV: {exc}") from exc


def amount(value):
    number = Decimal(str(value))
    if not number.is_finite() or number < 0:
        raise ValueError(f"invalid nonnegative quantity: {value}")
    return number


def tariff(msu, bands, *, details=None):
    if not bands:
        raise ValueError("empty tariff")
    total = lower = Decimal(0)
    for i, band in enumerate(bands):
        rate = amount(band["rate"])
        upper = None if band["up_to"] is None else amount(band["up_to"])
        if upper is None:
            if i != len(bands) - 1:
                raise ValueError("unbounded band must be last")
        elif upper <= lower:
            raise ValueError("tariff bounds must increase")
        quantity = max((msu if upper is None else min(msu, upper)) - lower, 0)
        charge = quantity * rate
        total += charge
        if details is not None:
            details.append(dict(lower=str(lower), upper=None if upper is None else str(upper),
                                quantity=str(quantity), rate=str(rate), charge=str(charge)))
        if upper is None:
            return total
        lower = upper
    raise ValueError("final band must be unbounded")


def run(intervals, config, activity=None, *, allow_unknown_activity=False, include_job_scope=False):
    step = config["interval_minutes"]
    if type(step) is not int or step < 1 or 60 % step:
        raise ValueError("interval_minutes must divide 60")
    start, end = (datetime.fromisoformat(config[k]) for k in ("start", "end"))
    if start >= end or any(t.tzinfo or t.minute or t.second or t.microsecond for t in (start, end)):
        raise ValueError("use increasing naive hour boundaries in a single unambiguous site clock")
    roster = config["cpcs"]
    if not roster or any(not v or len(v) != len(set(v)) for v in roster.values()):
        raise ValueError("cpcs must define unique LPAR lists")
    members = {(c,l) for c in roster for l in roster[c]}
    values = {member: {} for member in members}
    adjusted_durations = {}
    duplicates = 0
    for r in rows(intervals, ("cpc","lpar","timestamp","r4ha"), ("duration_seconds",)):
        t = datetime.fromisoformat(r["timestamp"])
        key = (r["cpc"],r["lpar"],t)
        if t.tzinfo or t.minute % step or t.second or t.microsecond or key[:2] not in members:
            raise ValueError(f"unexpected member or timestamp {key}")
        if not start <= t < end:
            continue
        member_values = values[key[:2]]
        if "duration_seconds" in r:
            duration = amount(r["duration_seconds"])
            if not matches_nominal_seconds(duration, step * 60):
                raise ValueError(f"partial or variable interval {key}")
            if t in member_values and adjusted_durations.get(key, step * 60) != duration:
                raise ValueError(f"conflicting duplicate interval duration {key}")
            if duration != step * 60:
                adjusted_durations[key] = duration
        value = amount(r["r4ha"])
        if t in member_values:
            if member_values[t] != value:
                raise ValueError(f"conflicting duplicate {key}")
            duplicates += 1
        member_values[t] = value
    products = config.get("products", {})
    for name, spec in products.items():
        if "base_if_active" in spec:
            raise ValueError(f"{name}: base_if_active is only supported in a dated scenario cost table")
        if "bands" in spec and "flat_if_active" in spec:
            raise ValueError(f"{name}: select a single scenario tariff")
        if "bands" in spec:
            tariff(Decimal(0), spec["bands"])
        if "flat_if_active" in spec:
            amount(spec["flat_if_active"])
        if ("bands" in spec or "flat_if_active" in spec) and not config.get("currency"):
            raise ValueError("currency required for priced reports")
    exclusions = exclude89.Rules(config)
    active = {}
    active_ever = set()
    if products and not activity:
        raise ValueError("product models require explicit hourly product activity CSV")
    if activity:
        for r in rows(activity, ("cpc","lpar","hour","product","active")):
            t = datetime.fromisoformat(r["hour"])
            k = (r["cpc"],r["lpar"],t,r["product"])
            if t.tzinfo or t.minute or t.second or t.microsecond or k[:2] not in members or k[3] not in products or r["active"] not in {"0","1"}:
                raise ValueError(f"invalid activity {k}")
            if k in active and active[k] != r["active"]:
                raise ValueError(f"conflicting activity {k}")
            active[k] = r["active"]
    report = {"basis":"Raw hourly mean LAC, fixed roster and intervals. Scenario prices on observed period peaks only. No IBM billing adjustments.","duplicates":duplicates,"missing":[],"unknown_product_hours":[],"hours":[],"peaks":[]}
    report["subsecond_duration_adjustments"] = len(adjusted_durations)
    if exclusions.rules:
        report["exclude89"] = exclusions.rules
        report["basis"] += " Product peak candidates honor modeled EXCLUDE89; raw LPAR observations and product activity are retained."
    series = defaultdict(list)
    excluded_hours = defaultdict(list)
    eligible_at = {}
    t = start
    while t < end:
        for c,lpars in roster.items():
            means = {}
            for l in lpars:
                member_values = values[c, l]
                samples = [(t+timedelta(minutes=m)) for m in range(0,60,step)]
                absent = [s.isoformat() for s in samples if s not in member_values]
                if absent:
                    report["missing"].append(dict(cpc=c,lpar=l,timestamps=absent))
                    continue
                means[l] = sum(member_values[s] for s in samples)/len(samples)
            product_means = {}
            product_lpars = {}
            decisions = {}
            complete = len(means) == len(lpars)
            if complete:
                series[c,None].append((sum(means.values()), t))
            for p in products:
                matches = exclusions.matches(c, p, t)
                if not complete and not matches:
                    continue
                known = {l for l in lpars if (c,l,t,p) in active}
                members_here = sorted(l for l in known if active[c,l,t,p]=="1")
                if matches:
                    decisions[p] = exclude89.decision(matches, lpars, members_here, means, known)
                if not complete:
                    continue
                if len(known) < len(lpars):
                    if not allow_unknown_activity:
                        raise ValueError(f"missing explicit product presence: {c}/{t}/{p}")
                    report["unknown_product_hours"].append(dict(cpc=c,hour=t.isoformat(),product=p))
                    continue
                if include_job_scope:
                    product_lpars[p] = members_here
                eligible = members_here
                if matches:
                    if decisions[p]["status"] == "excluded":
                        excluded_hours[c,p].append(t.isoformat())
                        continue
                    eligible = decisions[p]["eligible_lpars"]
                    eligible_at[c,p,t] = eligible
                if eligible:
                    active_ever.add((c,p))
                product_means[p] = sum((means[l] for l in eligible), Decimal(0))
                series[c,p].append((product_means[p],t))
            observation = dict(cpc=c,hour=t.isoformat(),lpar_means=means,product_means=product_means,complete=complete)
            if include_job_scope:
                observation["active_product_lpars"] = product_lpars
            if decisions:
                observation["product_exclusions"] = decisions
            report["hours"].append(observation)
        t += timedelta(hours=1)
    for c in roster:
        for p in [None,*products]:
            pairs = series[c,p]
            withheld = excluded_hours[c,p]
            partial = len(pairs) + len(withheld) != (end-start)//timedelta(hours=1)
            peak = max((x for x,_ in pairs),default=None)
            item = dict(cpc=c,product=p,peak_msu=peak,hours=[h.isoformat() for x,h in pairs if x==peak],coverage_complete=not partial)
            if withheld:
                item["excluded_hours"] = withheld
            if p is not None:
                if exclusions.rules:
                    item["peak_scope"] = "modeled_exclude89"
                first_peak = next((hour for value, hour in pairs if value == peak), None)
                item["active_lpars_at_first_peak"] = (
                    eligible_at.get((c,p,first_peak), sorted(
                        lpar for lpar in roster[c] if active[c,lpar,first_peak,p] == "1"))
                    if first_peak is not None and not partial else None
                )
            second = max((x for x,_ in pairs if x != peak),default=None)
            item.update(second_distinct_peak_msu=second,second_distinct_hours=[h.isoformat() for x,h in pairs if x==second])
            if p and ("bands" in products[p] or "flat_if_active" in products[p]):
                cost = None
                if not partial and peak is not None:
                    if "bands" in products[p]:
                        cost = tariff(peak,products[p]["bands"])
                    else:
                        cost = amount(products[p]["flat_if_active"]) if (c,p) in active_ever else Decimal(0)
                item.update(estimated_period_peak_charge=cost, currency=config["currency"])
            report["peaks"].append(item)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("intervals")
    parser.add_argument("config")
    parser.add_argument("--activity")
    args = parser.parse_args()
    try:
        result = run(args.intervals,json.loads(Path(args.config).read_text()),args.activity)
        print(json.dumps(result,default=str,indent=2))
    except (ValueError, KeyError, ArithmeticError, OSError, TypeError) as exc:
        parser.exit(2, f"error: {exc}\n")
