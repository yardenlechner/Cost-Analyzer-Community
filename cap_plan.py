"""Evaluate an hourly defined-capacity plan with explicit WLM priorities and conserved queues."""
import argparse
from collections import defaultdict
import csv
from fractions import Fraction
import json
import os
from pathlib import Path
import tempfile

from scenario import amount, format_msu, parse_hour, read_profiles


def cap_value(value):
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise ValueError("limits must be decimal strings or integers")
    parsed = amount(str(value))
    if parsed <= 0:
        raise ValueError("limits must be positive")
    return parsed


def check_fields(obj, allowed, label):
    if not isinstance(obj, dict) or set(obj) - set(allowed):
        raise ValueError(f"invalid or unknown {label} fields")


def validate(plan, profiles):
    check_fields(plan, ("cpc", "effective_hour", "defined_capacity", "group_capacity",
                        "importance", "max_hourly_dispatch", "max_backlog"), "plan")
    if not isinstance(plan.get("cpc"), str) or not plan["cpc"]:
        raise ValueError("a CPC is required")
    lpars = {key[0] for key in profiles}
    def by_lpar(name):
        values = plan.get(name, {})
        if not isinstance(values, dict) or set(values) - lpars:
            raise ValueError(f"{name} contains an invalid LPAR")
        return {key: cap_value(value) for key, value in values.items()}
    dc, dispatch = by_lpar("defined_capacity"), by_lpar("max_hourly_dispatch")
    groups, membership = {}, {}
    declared = plan.get("group_capacity", {})
    if not isinstance(declared, dict):
        raise ValueError("group_capacity must be an object")
    for name, rule in declared.items():
        check_fields(rule, ("members", "cap"), "group")
        members = rule.get("members")
        if not name or not isinstance(members, list) or not members or not all(isinstance(m, str) for m in members):
            raise ValueError("group requires named LPAR members")
        if not set(members) <= lpars or len(members) != len(set(members)) or set(members) & membership.keys():
            raise ValueError("group members must be known, unique and disjoint")
        groups[name] = (members, cap_value(rule["cap"]))
        membership.update({lpar: name for lpar in members})
    if not dc and not groups:
        raise ValueError("at least one defined or group capacity is required")
    importance = {}
    entries = plan.get("importance")
    if not isinstance(entries, list):
        raise ValueError("importance requires an explicit list of LPAR/workload/priority rows")
    for entry in entries:
        check_fields(entry, ("lpar", "workload", "priority"), "importance")
        key, priority = (entry.get("lpar"), entry.get("workload")), entry.get("priority")
        if key in importance or key not in profiles:
            raise ValueError("unknown or duplicate importance row")
        if priority in ("system", "discretionary"):
            priority = 0 if priority == "system" else 6
        elif type(priority) is not int or not 1 <= priority <= 5:
            raise ValueError("priority must be system, 1 through 5 or discretionary")
        importance[key] = priority
    if set(importance) != set(profiles):
        raise ValueError("supply exactly one priority for every workload in the CPC")
    backlog_limit = cap_value(plan["max_backlog"]) if "max_backlog" in plan else None
    return dc, dispatch, groups, membership, importance, backlog_limit


def simulate(csv_path, plan):
    cpc = plan["cpc"]
    hours, series = read_profiles(csv_path, cpc)
    dc, dispatch, groups, membership, priority, backlog_limit = validate(plan, series)
    effective = parse_hour(plan["effective_hour"])
    if effective not in hours or hours.index(effective) < 3:
        raise ValueError("effective hour must be in coverage with at least three preceding observed hours")
    order = sorted(series, key=lambda key: (priority[key], key))
    lpars = sorted({key[0] for key in order})
    queue = {key: Fraction() for key in order}
    after = {key: {} for key in order}
    history = {lpar: [] for lpar in lpars}
    baseline_history = {lpar: [] for lpar in lpars}
    detail, prior_peaks, new_peaks = [], [], []
    maximum_queue = Fraction()
    preplan_peaks = []
    for hour in hours:
        arrived = {key: series[key][hour] for key in order}
        demand = {key: queue[key] + arrived[key] for key in order}
        executed = dict(arrived)
        budgets, group_budgets, carry_over_cap = {}, {}, []
        if hour >= effective:
            def headroom(label, cap, recent):
                raw = 4 * cap - recent
                if raw < 0:
                    carry_over_cap.append(label)
                return max(0, raw)
            for lpar in lpars:
                limits = []
                if lpar in dc:
                    limits.append(headroom(f"LPAR {lpar}", dc[lpar], sum(history[lpar][-3:])))
                if lpar in dispatch:
                    limits.append(dispatch[lpar])
                if limits:
                    budgets[lpar] = min(limits)
            for name, (members, cap) in groups.items():
                group_budgets[name] = headroom(f"group {name}", cap,
                    sum(sum(history[lpar][-3:]) for lpar in members))
            for key in order:
                lpar = key[0]
                group = membership.get(lpar)
                chosen = demand[key]
                if lpar in budgets:
                    chosen = min(chosen, budgets[lpar])
                if group is not None:
                    chosen = min(chosen, group_budgets[group])
                if lpar in budgets:
                    budgets[lpar] -= chosen
                if group is not None:
                    group_budgets[group] -= chosen
                executed[key] = chosen
                queue[key] = demand[key] - chosen
            queued = sum(queue.values())
            if backlog_limit is not None and queued > backlog_limit:
                raise ValueError(f"modeled queue exceeds max_backlog at {hour.isoformat()}")
            maximum_queue = max(maximum_queue, queued)
        lpar_usage = defaultdict(Fraction)
        lpar_base = defaultdict(Fraction)
        for key in order:
            after[key][hour] = executed[key]
            lpar_usage[key[0]] += executed[key]
            lpar_base[key[0]] += arrived[key]
        for lpar in lpars:
            history[lpar].append(lpar_usage[lpar])
            baseline_history[lpar].append(lpar_base[lpar])
        if hour < effective and len(next(iter(history.values()))) >= 4:
            preplan_peaks.append(sum(sum(history[l][-4:]) / 4 for l in lpars))
        if hour >= effective:
            r4 = {l: sum(history[l][-4:]) / 4 for l in lpars}
            base_r4 = sum(sum(baseline_history[l][-4:]) / 4 for l in lpars)
            prior_peaks.append(base_r4)
            new_peaks.append(sum(r4.values()))
            detail.append({"hour_utc": hour.isoformat(), "baseline_cpc_r4_msu": format_msu(base_r4),
                           "modeled_cpc_r4_msu": format_msu(sum(r4.values())),
                           "lpar_r4_msu": {l: format_msu(v) for l, v in r4.items()},
                           "group_r4_msu": {g: format_msu(sum(r4[l] for l in rule[0])) for g, rule in groups.items()},
                           "legacy_window_exceeds_new_limit": carry_over_cap,
                           "queue_million_su": format_msu(sum(queue.values())),
                           "workloads": [{"lpar": k[0], "workload": k[1],
                                "arrived_million_su": format_msu(arrived[k]),
                                "executed_million_su": format_msu(executed[k]),
                                "queued_end_million_su": format_msu(queue[k])} for k in order]})
    end_backlog = sum(queue.values())
    for key in order:
        if sum(series[key].values()) != sum(after[key].values()) + queue[key]:
            raise AssertionError("workload demand was not conserved")
    report = {"cpc": cpc, "effective_utc": effective.isoformat(), "warmup_hours_used": 3,
              "scope": "Hourly modeled execution of supplied GP workloads; pre-plan history is fixed. No WLM scheduling or invoice prediction.",
              "tie_break": "Ascending (LPAR, workload) within equal priority; queued and arriving work of a class share a pool.",
              "priority_semantics": "system is first eligible for dispatch; no hard workload protection",
              "executed_scope": "After-profile includes pre-plan input history and only the modeled CPC.",
              "quality": "Uncaptured GP activity, service goals, job dependencies, actual CPU headroom and delays are unknown unless represented in the input and configured limits.",
              "queue_cleared_at_end": not bool(end_backlog),
              "backlog_end_million_su": format_msu(end_backlog), "max_queue_million_su": format_msu(maximum_queue),
              "queued_at_end": [{"lpar": k[0], "workload": k[1], "million_su": format_msu(v)}
                                for k, v in sorted(queue.items()) if v],
              "all_complete_input_windows_before_peak_msu": format_msu(max(preplan_peaks + prior_peaks)),
              "all_complete_input_windows_after_peak_msu": format_msu(max(preplan_peaks + new_peaks)),
              "before_peak_msu": format_msu(max(prior_peaks)), "after_peak_msu": format_msu(max(new_peaks)),
              "comparable_within_window_peak_reduction_msu": None if end_backlog else format_msu(max(prior_peaks)-max(new_peaks)),
              "hours": detail}
    return after, report


def run(profiles, plan_path, destination):
    destination = Path(destination)
    if destination.exists():
        raise ValueError("use a new output directory")
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    after, report = simulate(profiles, plan)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        staged = Path(temp) / "result"
        staged.mkdir()
        with (staged / "after.csv").open("w", newline="", encoding="utf-8") as output:
            writer = csv.writer(output)
            writer.writerow(("cpc", "lpar", "hour", "workload", "msu"))
            for key, values in sorted(after.items()):
                for hour, value in sorted(values.items()):
                    writer.writerow((plan["cpc"], key[0], hour.isoformat(), key[1], format_msu(value)))
        (staged / "evaluation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        os.rename(staged, destination)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("profiles", type=Path)
    cli.add_argument("plan", type=Path)
    cli.add_argument("destination", type=Path)
    args = cli.parse_args()
    try:
        evaluation = run(args.profiles, args.plan, args.destination)
        print(json.dumps({k: v for k, v in evaluation.items() if k != "hours"}, indent=2))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        cli.exit(2, f"error: {exc}\n")
