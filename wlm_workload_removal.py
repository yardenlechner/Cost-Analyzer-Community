"""Evaluate the timed removal of one captured WLM workload from one LPAR."""
import csv
from collections import defaultdict, deque
from fractions import Fraction
from hashlib import sha256
from io import StringIO
import json

from job_group_plan import csv_safe, evidence_status, quantity, validate_rosters
from scenario import parse_hour
from workload_rollup import ONE_HOUR, bounds_from_model

SCHEMA = "workbench-wlm-workload-removal-v1"
IDENTITY = ("cpc", "lpar", "sysplex", "policy", "workload")
BINDING = ("model_sha256", "logical_rdw_sha256", "map_sha256")
HOURLY = ("hour_utc", "phase", "selected_status", "selected_captured_million_su", "removed_million_su",
          "retained_lpar_million_su", "baseline_lpar_million_su", "modeled_lpar_million_su",
          "baseline_cpc_million_su", "modeled_cpc_million_su")
WINDOW = ("start_utc", "end_exclusive_utc", "pre_cutoff_hours", "post_cutoff_hours",
          "baseline_lpar_measured_hours", "modeled_lpar_measured_hours",
          "baseline_cpc_measured_hours", "modeled_cpc_measured_hours",
          "baseline_lpar_million_su_per_hour", "modeled_lpar_million_su_per_hour",
          "baseline_cpc_million_su_per_hour", "modeled_cpc_million_su_per_hour")


def _object(value, required, label, *, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() <= set(required) | set(optional):
        raise ValueError(f"WLM workload removal {label} requires " + ", ".join(required))
    return value


def _label(value, field):
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"WLM workload removal requires a nonblank {field}")
    return value


def read_plan(data, model, mapping):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate WLM workload removal JSON key")
        return result

    plan = _object(json.loads(data, object_pairs_hook=unique), ("schema", "removal"), "plan",
                   optional=("binding",))
    if plan["schema"] != SCHEMA:
        raise ValueError(f"WLM workload removal requires schema {SCHEMA}")
    rule = _object(plan["removal"], ("source", "effective_hour_utc"), "removal")
    source = _object(rule["source"], IDENTITY, "source")
    cpc, lpar, *_ = (_label(source[field], field) for field in IDENTITY)
    if lpar not in model["cpcs"].get(cpc, ()) or (cpc, lpar) not in mapping.values():
        raise ValueError("WLM workload removal requires an exact configured CPC and LPAR in the explicit SID map")
    start, end = bounds_from_model(model)
    effective = parse_hour(_label(rule["effective_hour_utc"], "effective UTC hour"))
    if not start <= effective < end:
        raise ValueError("WLM workload removal effective hour is outside the UTC planning horizon")
    rule["effective_hour_utc"] = effective.isoformat()
    return plan


def bind(plan, provenance):
    inputs = {key: plan[key] for key in ("schema", "removal")}
    binding = {key: provenance[key] for key in BINDING}
    binding["scenario_sha256"] = sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if "binding" in plan and binding != plan["binding"]:
        raise ValueError("WLM workload removal replay does not match the original scenario, model, SMF or SID map")
    return {**inputs, "binding": binding}


def _sum(values):
    terms = list(values)
    return None if None in terms else sum(terms, Fraction())


def _amounts(observed):
    """Unavailable periods remain unknown, including previously seen periods absent this hour."""
    if observed["status"] != "measured":
        return None
    values = observed["workloads"]
    return {label: (None if label in observed["missing_workloads"] else values[label])
            for label in sorted(values.keys() | observed["missing_workloads"])}


def _window(ring):
    fields = {}
    for side in ("baseline", "modeled"):
        for scope in ("lpar", "cpc"):
            prefix = f"{side}_{scope}"
            values = [h[f"{prefix}_million_su"] for _, h in ring]
            count = sum(v is not None for v in values)
            fields[f"{prefix}_measured_hours"] = count
            fields[f"{prefix}_million_su_per_hour"] = sum(values, Fraction()) / 4 if count == 4 else None
    pre = sum(h["phase"] == "before_removal" for _, h in ring)
    return dict(start_utc=ring[0][0].isoformat(), end_exclusive_utc=(ring[-1][0]+ONE_HOUR).isoformat(),
                pre_cutoff_hours=pre, post_cutoff_hours=4-pre, **fields)


def _serialize(record):
    return {k: quantity(v) if isinstance(v, Fraction) else v for k, v in record.items()}


def evaluate(model, plan, exact):
    rule = plan["removal"]
    cpc, selected_lpar, *labels = (rule["source"][key] for key in IDENTITY)
    target = tuple(labels)
    selected = (cpc, selected_lpar)
    effective = parse_hour(rule["effective_hour_utc"])
    start, end = bounds_from_model(model)
    members = sorted((cpu, lpar) for cpu, roster in model["cpcs"].items() for lpar in set(roster))
    validate_rosters(exact)
    hours, windows, removed = [], [], []
    ring = deque(maxlen=4)
    measured = False
    for i in range((end-start)//ONE_HOUR):
        hour = start + i*ONE_HOUR
        active = hour >= effective
        observed = exact[cpc, selected_lpar, hour]
        selected_issue = evidence_status(observed, target)
        captured = observed["workloads"][target] if selected_issue is None else None
        measured |= captured is not None
        taken = captured if active else Fraction()
        if active:
            removed.append(taken)

        detail, baseline_cpc, modeled_cpc = [], [], []
        for cpu, lpar in members:
            member = (cpu, lpar)
            record = exact[cpu, lpar, hour]
            amounts = _amounts(record)
            baseline = _sum(amounts.values()) if amounts is not None else None
            is_selected = member == selected
            modeled = retained = baseline
            if is_selected:
                retained = _sum(value for name, value in amounts.items() if name != target) if amounts is not None else None
                modeled = retained if active else baseline
                if baseline is not None and modeled is not None and taken is not None and baseline-modeled != taken:
                    raise AssertionError("WLM workload removal changed retained work")
                selected_baseline = baseline
                selected_modeled = modeled
                selected_retained = retained
            if cpu == cpc:
                baseline_cpc.append(baseline)
                modeled_cpc.append(modeled)
            periods = defaultdict(list)
            for (policy, service_class, period), workload in sorted(record.get("service_periods", {}).items()):
                label = (record["writer"]["sysplex"], policy, workload)
                periods[label].append(dict(service_class=service_class, period=period))
            workloads = []
            names = set(amounts or {})
            if is_selected:
                names.add(target)
            for name in sorted(names):
                amount = (amounts or {}).get(name)
                omitted = is_selected and active and name == target
                workloads.append(dict(zip(IDENTITY[2:], name),
                                      evidence=evidence_status(record, name) or "measured", service_periods=periods[name],
                                      modeled_status="removed_by_plan" if omitted else "retained",
                                      baseline_million_su=quantity(amount),
                                      modeled_million_su=quantity(Fraction() if omitted else amount)))
            detail.append(dict(cpc=cpu, lpar=lpar, writer=record["writer"], capture_status=record["status"],
                               matched_intervals=record["matched_intervals"],
                               baseline_million_su=quantity(baseline), modeled_million_su=quantity(modeled),
                               workloads=workloads))

        row = dict(hour_utc=hour.isoformat(), phase="at_or_after_removal" if active else "before_removal",
                   selected_status=selected_issue or "measured", selected_captured_million_su=captured,
                   removed_million_su=taken, retained_lpar_million_su=selected_retained,
                   baseline_lpar_million_su=selected_baseline, modeled_lpar_million_su=selected_modeled,
                   baseline_cpc_million_su=_sum(baseline_cpc), modeled_cpc_million_su=_sum(modeled_cpc),
                   members=detail)
        hours.append(_serialize(row))
        ring.append((hour, row))
        if len(ring) == 4:
            windows.append(_window(ring))

    if not measured:
        raise ValueError("WLM workload removal source has no complete measured workload hour in the planning horizon")
    known = [amount for amount in removed if amount is not None]
    peaks = {}
    for scope in ("lpar", "cpc"):
        peaks[scope] = {}
        for side in ("baseline", "modeled"):
            key = f"{side}_{scope}_million_su_per_hour"
            comparable = [w for w in windows if w[key] is not None]
            peak = max((w[key] for w in comparable), default=None)
            peaks[scope][side] = dict(complete_windows=len(comparable), peak_million_su_per_hour=quantity(peak),
                                      peak_end_exclusive_utc=[w["end_exclusive_utc"] for w in comparable if w[key] == peak])
    return dict(schema=SCHEMA, binding=plan["binding"], removal=rule,
                start_utc=start.isoformat(), end_exclusive_utc=end.isoformat(),
                expected_removal_hours=len(removed), complete_removal_hours=len(known),
                known_removed_million_su=quantity(sum(known, Fraction())) if known else None,
                total_removed_million_su=quantity(_sum(removed)), hours=hours,
                windows=[_serialize(row) for row in windows], peaks=peaks)


def csv_bytes(report):
    """One CSV carries both hourly accounting and four-hour coverage, with typed rows."""
    stream = StringIO(newline="")
    fields = ("row_type", *IDENTITY, *HOURLY, *WINDOW)
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    source = {key: csv_safe(report["removal"]["source"][key]) for key in IDENTITY}
    for kind, rows, keys in (("hour", report["hours"], HOURLY), ("window", report["windows"], WINDOW)):
        for row in rows:
            writer.writerow(dict(row_type=kind, **source, **{key: row[key] for key in keys}))
    return stream.getvalue().encode("utf-8-sig")
