"""Translate scoped SMF 89-1 usage registrations and NO89 declarations to scenario activity."""
import csv
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

HOUR = timedelta(hours=1)
ACTIVITY_FIELDS = ("cpc", "lpar", "hour", "product", "active")
EVIDENCE_FIELDS = {
    "sid", "system", "usage_start_local", "usage_end_local", "recording_start_local",
    "recording_end_local", "evidence", "owner", "product_id", "usage_flags_hex",
}


def member(row):
    return row["cpc"], row["lpar"]


def rules_for(model, members):
    registrations = defaultdict(list)
    overrides = {}
    for product, config in model["products"].items():
        rule = config.get("activity")
        if not isinstance(rule, dict):
            raise ValueError(f"missing activity rule for {product}")
        if rule.get("type") == "no89":
            selected = rule.get("members")
            if selected == "ALL":
                chosen = members
            elif selected == "NONE":
                chosen = set()
            elif isinstance(selected, list) and selected:
                chosen = {member(row) for row in selected}
                if not chosen <= members or len(chosen) != len(selected):
                    raise ValueError(f"{product}: duplicated or unknown NO89 member")
            else:
                raise ValueError(f"{product}: use ALL, NONE or explicit CPC/LPAR members")
            overrides[product] = chosen
        elif rule.get("type") == "registration89":
            owner = rule.get("owner")
            ids = rule.get("product_ids")
            flags = rule.get("accepted_flags", ["00"])
            if not isinstance(owner, str) or not owner.strip() or not isinstance(ids, list) or not ids:
                raise ValueError(f"{product}: owner and exact product_ids are required")
            if not isinstance(flags, list) or not flags or not all(
                isinstance(f, str) and re.fullmatch(r"[0-9a-fA-F]{2}", f) for f in flags
            ):
                raise ValueError(f"{product}: accepted_flags must list complete hexadecimal flag bytes")
            accepted = frozenset(f.lower() for f in flags)
            for pid in ids:
                if not isinstance(pid, str) or not pid.strip() or pid != pid.strip():
                    raise ValueError(f"{product}: invalid product ID")
                registrations[owner, pid].append((product, accepted))
        else:
            raise ValueError(f"{product}: unsupported activity rule")
    return registrations, overrides


def local_time(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is not None:
        raise ValueError("SMF 89 evidence and model require the same unambiguous local clock")
    return dt


def full_hour(spans, hour):
    reached = hour
    for start, end in sorted(spans):
        if start > reached:
            return False
        reached = max(reached, end)
        if reached >= hour + HOUR:
            return True
    return False


def derive_activity(registrations_csv, model_dict, activity_csv, audit_csv, *, trace=None):
    """Write resolved binary activity and a complete three-state audit, for use in a staging directory."""
    if len({Path(p).resolve() for p in (registrations_csv, activity_csv, audit_csv)}) != 3:
        raise ValueError("registration, activity and audit paths must differ")
    start, end = (local_time(model_dict[k]) for k in ("start", "end"))
    if start >= end or any(t.minute or t.second or t.microsecond for t in (start, end)):
        raise ValueError("model must have increasing whole-hour boundaries")
    members = {(c, l) for c, lpars in model_dict["cpcs"].items() for l in lpars}
    registrations, overrides = rules_for(model_dict, members)
    mapping = {}
    destinations = set()
    for row in model_dict.get("registration_systems", []):
        key = row["sid"], row["system"]
        target = member(row)
        if not all(key) or target not in members or key in mapping or target in destinations:
            raise ValueError("registration_systems must map unique SID/system pairs to unique roster members")
        mapping[key] = target
        destinations.add(target)
    complete = model_dict.get("registration_extract_complete", False)
    if type(complete) is not bool:
        raise ValueError("registration_extract_complete must be true or false")
    spans = defaultdict(set)
    # Retain one decisive registration witness per match, with accepted flags
    # taking precedence even if the recording interval is incomplete.
    positive = {}
    uncertain = {}
    if trace is not None:
        identities = {target: identity for identity, target in mapping.items()}
        timelines = {target: [] for target in members}
        decisions = {}
        trace.update(products=list(model_dict["products"]), complete=complete,
                     members=[dict(cpc=c, lpar=l, system=identities.get((c, l)), hours=timelines[c, l])
                              for c, l in sorted(members)])
    counts = Counter()
    if registrations or overrides:
        if not mapping:
            raise ValueError("automatic activity requires registration_systems for 89-1 coverage")
        with Path(registrations_csv).open(newline="", encoding="utf-8-sig") as stream:
            for line, row in _read_evidence(stream):
                target = mapping.get((row["sid"], row["system"]))
                if target is None:
                    counts["unmapped_evidence_rows"] += 1
                    continue
                bucket, until, rec_start, rec_end = (local_time(row[k]) for k in (
                    "usage_start_local", "usage_end_local", "recording_start_local", "recording_end_local"))
                if until <= start or bucket >= end:
                    continue
                if bucket.minute or bucket.second or bucket.microsecond or until != bucket + HOUR:
                    raise ValueError(f"line {line}: require an exclusive, hour-aligned usage bucket")
                if rec_start >= rec_end:
                    raise ValueError(f"line {line}: invalid recording interval")
                if row["evidence"] not in {"registered", "no_registration"}:
                    raise ValueError(f"line {line}: invalid evidence type")
                left, right = max(bucket, rec_start), min(until, rec_end)
                if left < right:
                    spans[target, bucket].add((left, right))
                if row["evidence"] == "registered":
                    for product, flags in registrations.get((row["owner"], row["product_id"]), ()):
                        key = (target, bucket, product)
                        matches = positive if row["usage_flags_hex"].lower() in flags else uncertain
                        matches.setdefault(key, (line, row["product_id"], row["usage_flags_hex"]))
    with Path(activity_csv).open("w", newline="", encoding="utf-8") as activity, Path(audit_csv).open(
        "w", newline="", encoding="utf-8"
    ) as audit:
        resolved, log = csv.writer(activity), csv.writer(audit)
        resolved.writerow(ACTIVITY_FIELDS)
        log.writerow((*ACTIVITY_FIELDS, "reason"))
        hour = start
        while hour < end:
            for target in sorted(members):
                covered = full_hour(spans.get((target, hour), ()), hour)
                if trace is not None:
                    # One row per site hour, in model product order after the coverage bit.
                    evidence = [int(covered)]
                    timelines[target].append(evidence)
                for product in model_dict["products"]:
                    key = (target, hour, product)
                    if product in overrides and target in destinations and covered and complete:
                        state, reason = int(target in overrides[product]), "no89_declaration"
                    elif key in positive:
                        state, reason = 1, "matching_registration"
                    elif key in uncertain:
                        state, reason = None, "unreviewed_registration_flags"
                    elif target not in destinations:
                        state, reason = None, "no_system_mapping"
                    elif not covered:
                        state, reason = None, "missing_recording_coverage"
                    elif not complete:
                        state, reason = None, "extract_completeness_unconfirmed"
                    else:
                        state, reason = 0, "complete_extract_no_matching_registration"
                    data = (*target, hour.isoformat(), product, state)
                    log.writerow((*data, reason))
                    if trace is not None:
                        witness = positive.get(key) or uncertain.get(key)
                        decision = (state, reason, *(witness[1:] if witness else ()))
                        code = decisions.setdefault(decision, len(decisions))
                        evidence.append([code, witness[0]] if witness else code)
                    if state is not None:
                        resolved.writerow(data)
                    counts[{1:"active", 0:"inactive", None:"unknown"}[state]] += 1
            hour += HOUR
    if trace is not None:
        trace["decisions"] = list(decisions)
    return {s: counts[s] for s in ("active", "inactive", "unknown", "unmapped_evidence_rows")}


def _read_evidence(stream):
    reader = csv.DictReader(stream)
    if not EVIDENCE_FIELDS.issubset(reader.fieldnames or []):
        raise ValueError("missing SMF89 registration evidence columns")
    for row in reader:
        if None in row or any(row[k] is None for k in EVIDENCE_FIELDS):
            raise ValueError(f"malformed SMF89 registration evidence at line {reader.line_num}")
        yield reader.line_num, row


def aggregate_groups(result, model):
    """Sum one product at coincident hours across configured CPCs, then price the selected group peak."""
    from analyze import amount, tariff
    from exclude89 import for_product

    start, end = (local_time(model[k]) for k in ("start", "end"))
    if start >= end or any(t.minute or t.second or t.microsecond for t in (start, end)):
        raise ValueError("group period must use increasing whole hours")
    indexed = {}
    for row in result["hours"]:
        key = row["cpc"], local_time(row["hour"])
        if key in indexed:
            raise ValueError(f"duplicate capacity hour for {key}")
        indexed[key] = row
    seen = set()
    reports = []
    for spec in model.get("aggregate_groups", []):
        name, product, cpcs = spec["name"], spec["product"], spec["cpcs"]
        if not isinstance(name, str) or not name.strip() or name in seen:
            raise ValueError("aggregate groups require unique nonblank names")
        seen.add(name)
        if product not in model.get("products", {}):
            raise ValueError(f"{name}: unknown product")
        if (not isinstance(cpcs, list) or len(cpcs) < 2 or len(set(cpcs)) != len(cpcs)
                or not set(cpcs).issubset(model["cpcs"])):
            raise ValueError(f"{name}: specify two or more distinct roster CPCs")
        bands = spec.get("bands")
        if "bands" in spec:
            if not bands or not model.get("currency"):
                raise ValueError(f"{name}: group bands and model currency are required for pricing")
            tariff(amount(0), bands)
        hourly = []
        hour = start
        while hour < end:
            sources = {}
            excluded = []
            for cpc in cpcs:
                row = indexed.get((cpc, hour))
                value = row.get("product_means", {}).get(product) if row and row["complete"] else None
                sources[cpc] = None if value is None else amount(value)
                if row and (for_product(row, product) or {}).get("status") == "excluded":
                    excluded.append(cpc)
            retained = [value for cpc, value in sources.items() if cpc not in excluded]
            total = None if not retained or None in retained else sum(retained)
            observation = {"hour": hour.isoformat(), "msu": total, "cpc_product_msu": sources}
            if excluded:
                observation["excluded_cpcs"] = excluded
            hourly.append(observation)
            hour += HOUR
        ordered = sorted({row["msu"] for row in hourly if row["msu"] is not None}, reverse=True)
        excluded_hours = [row["hour"] for row in hourly if len(row.get("excluded_cpcs", ())) == len(cpcs)]
        missing_hours = [row["hour"] for row in hourly if row["msu"] is None and row["hour"] not in excluded_hours]
        complete = not missing_hours
        peak = ordered[0] if ordered else None
        second = ordered[1] if len(ordered) > 1 else None
        report = {
            "group": name, "product": product, "cpcs": cpcs, "coverage_complete": complete,
            "observed_peak_msu": peak, "observed_peak_hours": [r["hour"] for r in hourly if peak is not None and r["msu"] == peak],
            "second_distinct_msu": second, "second_distinct_hours": [r["hour"] for r in hourly if second is not None and r["msu"] == second],
            "missing_hours": missing_hours, "hourly": hourly,
        }
        if excluded_hours:
            report["excluded_hours"] = excluded_hours
        if bands:
            cost = tariff(peak, bands) if complete and peak is not None else None
            report.update(currency=model["currency"], estimated_period_peak_charge=cost,
                          cost_delta_if_peak_increases_one_msu=None if cost is None else tariff(peak+1, bands)-cost,
                          savings_if_peak_decreases_one_msu=None if cost is None else cost-tariff(max(peak-1,0), bands))
        reports.append(report)
    return reports
