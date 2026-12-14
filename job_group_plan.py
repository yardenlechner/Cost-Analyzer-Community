"""Replay one move, scale or time shift of explicitly assigned SMF 30 runs."""
import csv
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from hashlib import sha256
from io import StringIO
import json
import re

from peak_jobs import TICKS_PER_MICROSECOND, clock, counters, csv_rows, interval_clock, ticks
from scenario import format_msu
from smf30 import WORKLOAD_WRITER_FIELDS, native_writer_issue
from workload_rollup import ONE_HOUR, bounds_from_model
from workload_peak_jobs import RUN, WORKLOAD

EPOCH = datetime(1900, 1, 1)
ROLLOVER = 2**64
LOCAL_PRECISION = 10000 * TICKS_PER_MICROSECOND
HOUR_TICKS = 3600 * 1000000 * TICKS_PER_MICROSECOND
MEMBER = ("cpc", "lpar")
SCHEMA = "workbench-job-group-plan-v1"
MOVE_COLUMNS = ("selected_debit_million_su", "selected_credit_million_su", "unmoved_million_su")
SHIFT_COLUMNS = ("selected_shift_out_million_su", "selected_shift_in_million_su", "unshifted_million_su")
SCALE_COLUMNS = ("selected_baseline_million_su", "selected_scenario_million_su", "unchanged_million_su")


def names(row, fields):
    if (not isinstance(row, dict) or set(row) != set(fields)
            or any(not isinstance(value, str) or value.strip() != value
                   or (not value and key != "jes_id") for key, value in row.items())):
        raise ValueError("job group plan requires exactly " + ", ".join(fields))
    return tuple(row[field] for field in fields)


def read_factor(value):
    # Parse decimal before converting to Fraction. Bound the exponent before expansion.
    error = "scale factor must be a nonnegative decimal number with at most 31 integer and 30 fractional digits"
    if type(value) is str and len(value) <= 80 and re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", value):
        try:
            value = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError(error) from exc
    if type(value) is int:
        value = Decimal(value)
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise ValueError(error)
    if not value:
        return "0"
    sign, digits, exponent = value.as_tuple()
    end = len(digits)
    while digits[end-1] == 0:
        end -= 1
    exponent += len(digits) - end
    if exponent < -30 or value.adjusted() > 30:
        raise ValueError(error)
    value = Decimal((sign, digits[:end], exponent))
    return quantity(Fraction(value))


def operation(plan):
    return next(kind for kind in ("move", "scale", "shift") if kind in plan)


def bucket_components(kind):
    return {"move": MOVE_COLUMNS, "scale": SCALE_COLUMNS, "shift": SHIFT_COLUMNS}[kind]


def read_plan(data, model):
    def unique(pairs):
        result = dict(pairs)
        if len(pairs) != len(result):
            raise ValueError("duplicate JSON key in job group plan")
        return result

    try:
        raw = json.loads(data, object_pairs_hook=unique, parse_float=Decimal)
    except InvalidOperation as exc:
        raise ValueError("invalid decimal in job group plan") from exc
    if (not isinstance(raw, dict) or raw.get("schema") != SCHEMA
            or set(raw) - {"binding", "schema"} not in ({"move"}, {"scale"}, {"shift"})):
        raise ValueError(f"job group plan requires schema {SCHEMA} and exactly one of move, scale or shift")
    kind = operation(raw)
    action = raw[kind]
    extra = {"move": "target", "scale": "factor", "shift": "hours"}[kind]
    if (not isinstance(action, dict) or set(action) != {"jobs", extra, "product_membership"}
            or action["product_membership"] not in ("fixed", "unverified")):
        raise ValueError(f"{kind} requires jobs, {extra} and product_membership (fixed or unverified)")
    rows = action["jobs"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("select at least one Job/STC run")
    selected = set()
    for row in rows:
        ident = names(row, RUN)
        ident = (*ident[:-1], clock(ident[-1]).isoformat())
        if ident in selected:
            raise ValueError("duplicate selected Job/STC run")
        selected.add(ident)
    source_members = {run[:2] for run in selected}
    if len(source_members) != 1:
        raise ValueError("select runs on one source LPAR")
    members = set(source_members)
    if kind == "move":
        target = names(action["target"], MEMBER)
        if target in source_members:
            raise ValueError("select a different target LPAR")
        members.add(target)
    elif kind == "scale":
        action["factor"] = read_factor(action["factor"])
    else:
        offset = action["hours"]
        if type(offset) is not int or not offset:
            raise ValueError("shift hours must be a signed nonzero integer")
        try:
            start, end = bounds_from_model(model)
            start + offset * ONE_HOUR
            end + offset * ONE_HOUR
        except OverflowError as exc:
            raise ValueError("shift hours exceed representable UTC timestamps") from exc
    for cpc, lpar in members:
        if lpar not in model["cpcs"].get(cpc, ()):
            raise ValueError("Job/STC plan LPARs must be declared in the site model")
    if ("binding" in raw and (not isinstance(raw["binding"], dict)
            or not raw["binding"] or any(not isinstance(value, str) for value in raw["binding"].values()))):
        raise ValueError("invalid job group replay binding")
    action["jobs"] = [dict(zip(RUN, run)) for run in sorted(selected)]
    return raw


def bind(plan, provenance):
    names = ("model_sha256", "logical_rdw_sha256", "map_sha256", "workload_job_map_sha256", "activity_sha256")
    binding = {key: provenance[key] for key in names if key in provenance}
    kind = operation(plan)
    binding[f"{kind}_sha256"] = sha256(json.dumps(plan[kind], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if "binding" in plan and plan["binding"] != binding:
        raise ValueError(f"job group replay does not match the original {kind}, model, SMF, SID map, workload job map or activity")
    return {**plan, "binding": binding}


def quantity(value):
    if value is None:
        return None
    denominator = value.denominator
    for factor in (2, 5):
        while denominator % factor == 0:
            denominator //= factor
    return format_msu(value) if denominator == 1 else str(value)


def utc_ticks(stamp):
    return ticks(stamp.replace(tzinfo=None), EPOCH)


def utc_label(tod):
    # Text is convenient to inspect; exact sub-microsecond units are exported as ticks.
    return (EPOCH + timedelta(microseconds=tod // TICKS_PER_MICROSECOND)).isoformat() + "+00:00"


def clock_matches(first, local, hour, source):
    if source["hour_local"] is None:
        return False
    offset = ticks(clock(source["hour_local"]), hour.replace(tzinfo=None))
    return abs(first + offset - ticks(local, EPOCH)) <= LOCAL_PRECISION


def job_intervals(jobs, selected, identity, lo, hi, local_lo, local_hi, *, shifting=False):
    """Keep authoritative runs separate from same-name or reused-JES runs."""
    by_name = defaultdict(set)
    for run in selected:
        by_name[run[2:5]].add(run)
    intervals, issues = defaultdict(dict), defaultdict(set)
    excluded = defaultdict(set)
    quality = Counter(exact_duplicates=0, same_name_other_run_rows_in_capture=0)
    with csv_rows(jobs) as rows:
        for line, row in rows:
            candidates = by_name.get((row['sid'], row['job'], row['jes_id']))
            if not candidates:
                continue
            reader = row.get("reader_start_local")
            if reader:
                reader = clock(reader).isoformat()
                run = (*identity.get(row["sid"], (None, None)), row['sid'], row['job'], row['jes_id'], reader)
                if run not in candidates:
                    quality['same_name_other_run_rows_in_capture'] += 1
                    continue
                candidates = (run,)
            local, first, last = interval_clock(row, line)
            span = last - first
            first += ((lo - first) // ROLLOVER) * ROLLOVER
            if first + span <= lo and first + ROLLOVER < hi:
                first += ROLLOVER
            # A contradictory local label must not discard part of a selected run silently.
            inside = (first < hi and first + span > lo) if span else lo <= first < hi
            if not inside and not local_lo <= local < local_hi:
                if shifting and reader:
                    excluded[run].add((local,first,first+span,row["step_number"],row["step"]))
                continue
            if not reader or not inside:
                issue = "ambiguous_missing_reader_start" if not reader else "tod_clock_mismatch"
                for run in candidates:
                    issues[run].add(issue)
                continue
            values = tuple(counters(row))
            if span == 0:
                if values != (0, 0):
                    issues[run].add("unusable_zero_duration_row")
                continue
            if shifting and (first < lo or first + span > hi):
                issues[run].add("source_interval_crosses_horizon")
            key = (first, first + span, row["step_number"], row["step"])
            native = tuple(row[field] for field in WORKLOAD_WRITER_FIELDS)
            signature = (local, values, row["subtype"], native)
            if key in intervals[run]:
                if intervals[run][key] == signature:
                    quality['exact_duplicates'] += 1
                else:
                    issues[run].add("conflicting_duplicate_interval")
                continue
            intervals[run][key] = signature
    return intervals, issues, quality, excluded


def evidence_status(evidence, label):
    if evidence["status"] != "measured":
        return evidence["status"]
    if label in evidence["missing_workloads"]:
        return "missing_service_period"
    labels = evidence["workloads"]
    if label not in labels:
        return "unobserved_workload"
    return "unmeasured_period" if labels[label] is None else None


def validate_rosters(exact):
    """A period observed on this writer/policy cannot disappear as a measured zero."""
    expected = defaultdict(set)
    for key, observed in exact.items():
        if observed["status"] == "measured":
            writer = tuple(observed["writer"].values())
            for period, workload in observed["service_periods"].items():
                expected[(*key[:2], writer, period[0])].add((period, workload))
    for key, observed in exact.items():
        if observed["status"] == "measured":
            periods = observed["service_periods"]
            writer = observed["writer"]
            policy = next(iter(periods))[0]
            scope = (*key[:2], tuple(writer.values()), policy)
            missing = expected[scope] - periods.items()
            observed["missing_workloads"] = {(writer["sysplex"], period[0], workload) for period, workload in missing}


def writer_clocks(exact):
    """Return local timestamps only when an individual label has one unambiguous UTC hour."""
    counts = Counter()
    unaligned = set()
    for (cpc, lpar, _), observed in exact.items():
        if observed["hour_local"] is not None:
            counts[cpc, lpar, observed["hour_local"]] += 1
        unaligned.update((cpc, lpar, local) for local in observed["local_hour_candidates"])
    return {(cpc, lpar, hour): observed["hour_local"]
            for (cpc, lpar, hour), observed in exact.items()
            if observed["status"] == "measured" and (cpc, lpar, observed["hour_local"]) not in unaligned
            and counts[cpc, lpar, observed["hour_local"]] == 1}


def windows(hours, partitions, captured, scenario, context, policy, kind):
    """Evaluate coincident windows; known-inactive product and known zero are distinct."""
    roster = defaultdict(list)
    for cpc, lpar in partitions:
        roster[cpc].append(lpar)
    scenarios = [("LPAR", cpc, lpar, None) for cpc, lpar in partitions]
    scenarios += [("CPC", cpc, None, None) for cpc in sorted(roster)]
    scenarios += [("Product", row["cpc"], row["product"], row["membership"]) for row in (context or {}).get("groups", ())]

    def average(data, cpc, members, index):
        values = [data[cpc, lpar, hour] for lpar in members for hour in hours[index-3:index+1]]
        return None if None in values else sum(values, Fraction()) / 4

    def peak(rows, key):
        if not rows or any(row[key] is None for row in rows):
            return None
        active = [row for row in rows if row['members']]
        if not active:
            return dict(msu="0", window_ends_exclusive_utc=[])
        highest = max(row[key] for row in active)
        return dict(msu=quantity(highest), window_ends_exclusive_utc=[row['window_end_exclusive_utc']
                                                                    for row in active if row[key] == highest])

    output = []
    for scope, cpc, name, membership in scenarios:
        rows = []
        for i in range(3, len(hours)):
            members = ([name] if scope == "LPAR" else roster[cpc] if scope == "CPC" else
                       membership[i] if membership is not None else None)
            before = average(captured, cpc, members, i) if members is not None else None
            after = (average(scenario, cpc, members, i) if scenario is not None and members is not None
                     and (scope != "Product" or policy == "fixed") else None)
            rows.append(dict(window_end_exclusive_utc=(hours[i] + ONE_HOUR).isoformat(), members=members,
                             baseline_msu=before, scenario_msu=after,
                             baseline_status=("unknown_product_membership" if members is None else
                                              "missing_captured_gp" if before is None else "available"),
                             scenario_status=(f"{kind}_blocked" if scenario is None else
                                              "product_membership_not_asserted_fixed" if scope == "Product" and policy != "fixed" else
                                              "unknown_product_membership" if members is None else
                                              "missing_captured_gp" if after is None else "available")))
        output.append(dict(scope=scope, cpc=cpc, name=name, baseline_peak=peak(rows, "baseline_msu"),
                           scenario_peak=peak(rows, "scenario_msu"),
                           windows=[{**row, **{key: quantity(row[key]) for key in ("baseline_msu", "scenario_msu")}} for row in rows]))
    return output


def native_placement_issue(native, member, origin_local, arrival_local):
    basis = []
    for local in (origin_local, arrival_local):
        observed = native.get((*member, local or ""), ())
        slots = {(machine, partition) for machine, partition, _ in observed if machine}
        names = {image for _, _, images in observed for image in images if image and image != "PHYSICAL"}
        if len(slots) > 1 or len(names) > 1:
            return "ambiguous_native_partition"
        basis.append((slots, names))
    if any(left and right and left != right for left, right in zip(*basis)):
        return "native_partition_changed"
    return None


def shift_alternatives(plan, offsets, model):
    """Bind each additional offset as an ordinary, independently replayable shift."""
    if "shift" not in plan or "binding" not in plan or not isinstance(offsets, list) or not 1 <= len(offsets) <= 23:
        raise ValueError("compare 2 to 24 shifts on one selected group")
    seen = {plan["shift"]["hours"]}
    for offset in offsets:
        candidate = {"schema": SCHEMA, "shift": {**plan["shift"], "hours": offset}}
        checked = read_plan(json.dumps(candidate), model)
        if offset in seen:
            raise ValueError("choose distinct shift hours")
        seen.add(offset)
        yield bind(checked, plan["binding"])


def shift_summary(report):
    cpc = next(row for row in report["peaks"] if row["scope"] == "CPC" and row["cpc"] == report["source"]["cpc"])
    status = report["status"]
    if status == "shifted" and (not cpc["baseline_peak"] or not cpc["scenario_peak"]):
        status = "incomplete_cpc_windows"
    return dict(plan=report["plan"], status=status, rank=None, blockers=report["blockers"],
                placement=report["placement"], retained_million_su=report["shifted_within_lpar_million_su"],
                peak=cpc["scenario_peak"], baseline_peak=cpc["baseline_peak"],
                complete_windows=sum(w["scenario_msu"] is not None for w in cpc["windows"]),
                total_windows=len(cpc["windows"]))


def rank_shifts(rows):
    def score(row):
        return Fraction(row["peak"]["msu"]) if row["status"] == "shifted" else None

    rows.sort(key=lambda row: (row["status"] != "shifted", score(row), row["plan"]["shift"]["hours"]))
    previous = None
    for position, row in enumerate(rows, 1):
        value = score(row)
        if value is None:
            break
        if value != previous:
            rank = position
            previous = value
        row["rank"] = rank
    return rows


def evaluate(model, plan, exact, jobs, identity, assignments, product_context, *, native_hours=None,
             additional_shifts=None):
    kind = operation(plan)
    selected = [names(row, RUN) for row in plan[kind]["jobs"]]
    start, end = bounds_from_model(model)
    local_start, local_end = (clock(model[key]) for key in ("start", "end"))
    validate_rosters(exact)
    safe_clocks = writer_clocks(exact)
    intervals, initial_issues, quality, excluded = job_intervals(
        jobs, selected, identity, utc_ticks(start), utc_ticks(end), local_start, local_end, shifting=kind == "shift")

    def replay(candidate):
        # Target issues belong to a single offset. Share only the original observations.
        issues = defaultdict(set, {run: reasons.copy() for run, reasons in initial_issues.items()})
        return _replay(model, candidate, exact, identity, assignments, product_context, native_hours or {},
                       selected, safe_clocks, intervals, issues, quality, excluded)

    report = replay(plan)
    if additional_shifts is not None:
        alternatives = list(shift_alternatives(plan, additional_shifts, model))
        rows = [shift_summary(report)]
        rows.extend(shift_summary(replay(candidate)) for candidate in alternatives)
        report["shift_ranking"] = rank_shifts(rows)
    return report


def _replay(model, plan, exact, identity, assignments, product_context, native_hours,
            selected, safe_clocks, intervals, issues, quality, excluded):
    kind = operation(plan)
    action = plan[kind]
    source = selected[0][:2]
    target = names(action["target"], MEMBER) if kind == "move" else None
    factor = Fraction(action["factor"]) if kind == "scale" else None
    offset = action["hours"] if kind == "shift" else None
    start, end = bounds_from_model(model)
    lo, hi = utc_ticks(start), utc_ticks(end)
    hours = [start + n * ONE_HOUR for n in range((end - start) // ONE_HOUR)]
    arrival_work = defaultdict(Fraction)
    placement_work = Counter()
    placement_counts = Counter()
    unknown_placement_amounts = 0
    hourly_debits, exact_debits, exact_caps = defaultdict(Fraction), defaultdict(Fraction), {}
    job_reports = []
    for run in selected:
        rows = intervals[run]
        report = dict(run=dict(zip(RUN, run)), workload=None, membership_evidence=None, pieces=[])
        if offset is not None:
            report["original_outside_horizon_intervals"] = len(excluded[run])
        job_reports.append(report)
        chosen = assignments.get(run)
        if chosen is None or identity.get(run[2]) != source:
            issues[run].add("no_run_mapping")
        if not rows:
            issues[run].add("no_observed_intervals_in_scope")
        ordered = sorted(rows)
        if any(previous[1] > current[0] for previous, current in zip(ordered, ordered[1:])):
            issues[run].add("overlapping_run_intervals")
        if chosen is None:
            continue
        label, proof = chosen
        report.update(workload=dict(zip(WORKLOAD, label)), membership_evidence=proof)
        for first, last, step_no, step in ordered:
            local, vals, subtype, native = rows[first, last, step_no, step]
            left, right = max(lo, first), min(hi, last)
            # Each applicable hour has a validated contiguous writer-interval roster.
            for i in range((left - lo) // HOUR_TICKS, (right - 1 - lo) // HOUR_TICKS + 1):
                hour = hours[i]
                captured_source = exact[(*source, hour)]
                source_issue = evidence_status(captured_source, label)
                target_issue = evidence_status(exact[(*target, hour)], label) if target else None
                if not source_issue and captured_source['writer']['sid'] != run[2]:
                    source_issue = "writer_sid_mismatch"
                if not source_issue:
                    source_issue = native_writer_issue(captured_source['writer'], (native,))
                if not source_issue and (*source, hour) not in safe_clocks:
                    source_issue = "unaligned_or_ambiguous_local_hour"
                if not source_issue and not clock_matches(first, local, hour, captured_source):
                    source_issue = "tod_clock_mismatch"
                if None in vals:
                    issues[run].add("missing_cpt_or_cps")
                if source_issue or target_issue:
                    issues[run].update(f"{side}:{issue}" for side, issue in (("source", source_issue), ("target", target_issue)) if issue)
                hour_left, hour_right = max(left, utc_ticks(hour)), min(right, utc_ticks(hour + ONE_HOUR))
                cuts = captured_source.get('intervals', ()) or [(hour, hour + ONE_HOUR, None, {})]
                for begin, stop, rate, captured_wlm in cuts:
                    a, b = max(hour_left, utc_ticks(begin)), min(hour_right, utc_ticks(stop))
                    if a >= b:
                        continue
                    share = Fraction(b-a, last-first)
                    part = [None if value is None else value * share for value in vals]
                    amount = sum(part) * rate if None not in part and not source_issue else None
                    report['pieces'].append(dict(hour_utc=hour.isoformat(), start_utc=utc_label(a), end_exclusive_utc=utc_label(b),
                                                 start_tod_ticks=str(a), end_tod_ticks_exclusive=str(b),
                                                 record_start_tod_ticks=str(first), record_end_tod_ticks_exclusive=str(last),
                                                 step_number=step_no, step=step, subtype=subtype,
                                                 **dict(zip(WORKLOAD_WRITER_FIELDS, native)),
                                                 cpt_seconds=quantity(part[0]), cps_seconds=quantity(part[1]),
                                                 source_million_su_per_second=quantity(rate), observed_million_su=quantity(amount)))
                    if offset is not None:
                        arrival = hour + offset * ONE_HOUR
                        if not start <= arrival < end:
                            reason = "outside_horizon"
                        else:
                            receiving = exact[(*source, arrival)]
                            issue = evidence_status(receiving, label)
                            if not issue and receiving["writer"] != captured_source["writer"]:
                                issue = "writer_identity_mismatch"
                            if not issue and (*source, arrival) not in safe_clocks:
                                issue = "unaligned_or_ambiguous_local_hour"
                            if not issue:
                                issue = native_placement_issue(native_hours, source, captured_source["hour_local"],
                                                               receiving["hour_local"])
                            reason = issue or "eligible"
                        if reason != "eligible":
                            issues[run].add("shift_target:" + reason)
                        placement_counts[reason] += 1
                        if amount is None:
                            unknown_placement_amounts += 1
                        else:
                            placement_work[reason] += amount
                            if reason == "eligible":
                                arrival_work[arrival, label] += amount
                        shifted_a, shifted_b = a + offset * HOUR_TICKS, b + offset * HOUR_TICKS
                        report["pieces"][-1].update(
                            shifted_hour_utc=arrival.isoformat(),
                            shifted_start_utc=utc_label(shifted_a), shifted_end_exclusive_utc=utc_label(shifted_b),
                            shifted_start_tod_ticks=str(shifted_a), shifted_end_tod_ticks_exclusive=str(shifted_b),
                            placement_status=reason, source_evidence_status=(source_issue or
                                ("missing_cpt_or_cps" if None in part else "measured")))
                    if amount is not None:
                        hourly_debits[hour, label] += amount
                        exact_debits[begin, label] += amount
                        exact_caps[begin, label] = captured_wlm[label]
    # Verify the unscaled selected component fits before changing any captured bucket.
    blockers = [dict(reason="selected_work_exceeds_source_workload_interval", interval_start_utc=begin.isoformat(),
                     workload=dict(zip(WORKLOAD, label)), selected_million_su=quantity(amount),
                     captured_million_su=quantity(exact_caps[begin, label]))
                for (begin, label), amount in sorted(exact_debits.items()) if amount > exact_caps[begin, label]]
    for run, report in zip(selected, job_reports):
        report['issues'] = sorted(issues[run])
        if report['issues']:
            blockers.append(dict(run=report['run'], reasons=report['issues']))
    applied = not blockers
    if offset is not None:
        for report in job_reports:
            for piece in report["pieces"]:
                piece["applied_shift_million_su"] = piece["observed_million_su"] if applied else None
    if kind == "scale":
        for report in job_reports:
            for piece in report['pieces']:
                observed = piece['observed_million_su']
                piece['scaled_million_su'] = quantity(Fraction(observed) * factor) if applied and observed is not None else None
    partitions = sorted((cpc, lpar) for cpc, lpars in model['cpcs'].items() for lpar in lpars)
    # Include other measured workloads/LPARs so unchanged work and unknown observations are explicit.
    totals, after, bucket_rows = {}, {}, []
    for member in partitions:
        labels = sorted({label for hour in hours for label in
                         (set(exact[(*member, hour)].get('workloads', ())) |
                          exact[(*member, hour)].get('missing_workloads', set()))})
        for hour in hours:
            captured = exact[(*member, hour)]
            values = captured.get('workloads', {})
            delta = Fraction()
            for label in labels:
                baseline = None if label in captured.get('missing_workloads', ()) else values.get(label)
                debit = hourly_debits[hour, label] if member == source and applied else Fraction()
                credit = (debit * factor if kind == "scale" else
                          arrival_work[hour, label] if offset is not None and member == source and applied else
                          hourly_debits[hour, label] if member == target and applied else Fraction())
                delta += credit - debit
                residual = baseline - debit if applied and baseline is not None else None
                columns = bucket_components(kind)
                bucket_rows.append(dict(cpc=member[0], lpar=member[1], hour_utc=hour.isoformat(),
                                        **dict(zip(WORKLOAD, label)), baseline_million_su=quantity(baseline),
                                        **dict(zip(columns, (quantity(debit) if applied else None,
                                                              quantity(credit) if applied else None, quantity(residual)))),
                                        scenario_million_su=quantity(residual + credit) if residual is not None else None,
                                        evidence_status=evidence_status(captured, label) or "measured"))
            baseline = (sum(values.values(), Fraction()) if values and None not in values.values()
                        and not captured['missing_workloads'] else None)
            totals[(*member, hour)] = baseline
            after[(*member, hour)] = baseline + delta if applied and baseline is not None else None
    selected_total = sum(hourly_debits.values(), Fraction()) if applied else None
    lpar_hours = []
    for key, total in totals.items():
        cpc, lpar, hour = key
        status = exact[key]['status']
        if status == "measured" and total is None:
            status = "missing_service_period" if exact[key]['missing_workloads'] else "unmeasured_period"
        lpar_hours.append(dict(cpc=cpc, lpar=lpar, hour_utc=hour.isoformat(), evidence_status=status,
                               baseline_million_su=quantity(total), scenario_million_su=quantity(after[key])))
    if kind == "scale":
        details = dict(selected_baseline_million_su=quantity(selected_total),
                       selected_scenario_million_su=quantity(selected_total * factor) if applied else None)
        change_basis = {"scale": "Replace the selected measured service with factor × that service on the original LPAR, workload and UTC hour."}
        residual_key = "unchanged"
    elif offset is not None:
        details = dict(
            shifted_from_source_million_su=quantity(selected_total),
            shifted_within_lpar_million_su=quantity(sum(arrival_work.values(), Fraction())) if applied else None,
            placement=dict(requested_hours=offset, clock="UTC",
                known_eligible_million_su=quantity(placement_work["eligible"]),
                known_outside_horizon_million_su=quantity(placement_work["outside_horizon"]),
                known_unresolved_receiving_million_su=quantity(sum(
                    amount for status,amount in placement_work.items() if status not in ("eligible", "outside_horizon"))),
                accounting_pieces_by_status=dict(sorted(placement_counts.items())),
                pieces_with_unknown_measured_service=unknown_placement_amounts,
                original_outside_horizon_intervals=sum(map(len, excluded.values()))))
        change_basis = {"shift": "Debit the original UTC buckets and concurrently credit the translated UTC buckets on the same LPAR and workload. Resident work stays in place. No CPU re-rating, queueing or cost."}
        residual_key = "unshifted"
    else:
        details = dict(moved_from_source_million_su=quantity(selected_total), added_to_target_million_su=quantity(selected_total))
        change_basis = {"target": "Credit the unchanged source service quantity in the same UTC hour and declared workload. No target CPU re-rating."}
        residual_key = "unmoved"
    movement = {"target": action["target"]} if kind == "move" else {}
    return dict(status={"scale": "scaled", "move": "moved", "shift": "shifted"}[kind] if applied else "blocked",
                start_utc=start.isoformat(), end_exclusive_utc=end.isoformat(),
                plan=plan, source=dict(zip(MEMBER, source)), **movement, blockers=blockers, **details,
                basis={"work": "Measured SMF 30 CPT + CPS apportioned by exact elapsed TOD ticks and converted at each matched source RMF software rate.",
                       "baseline": "Captured RMF 72-3 service-class GP at matched 70-1 rates. Missing and unmeasured values are not zero.",
                       **change_basis,
                       "peaks": "Four whole captured GP hours, with the original verified endpoint membership if fixed. No LAC, SCRT, entitlement or pricing.",
                       residual_key: "Unselected and unattributed captured GP remain in place. Complete job capture and unmeasured service are unknown."},
                money_status="not_evaluated", capture_quality=dict(**quality, complete_job_capture=None),
                jobs=job_reports, workload_hours=bucket_rows, lpar_hours=lpar_hours,
                peaks=windows(hours, partitions, totals, after if applied else None, product_context, action["product_membership"], kind))


def csv_bytes(report):
    stream = StringIO(newline="")
    components = bucket_components(operation(report["plan"]))
    columns = ("cpc", "lpar", "hour_utc", *WORKLOAD, "baseline_million_su",
               *components, "scenario_million_su", "evidence_status")
    writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    text_fields = (*MEMBER, *WORKLOAD)
    for row in report['workload_hours']:
        protected = {field: csv_safe(row[field]) for field in text_fields}
        writer.writerow({**row, **protected})
    return stream.getvalue().encode("utf-8-sig")


def csv_safe(value):
    return ("'" + value if isinstance(value,str) and
            (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "-", "+", "@"))) else value)


def placement_csv_bytes(report):
    """New shift-only export projected from the selected measured pieces, not resident totals."""
    fields = ("hour_utc", "start_utc", "end_exclusive_utc", "start_tod_ticks", "end_tod_ticks_exclusive",
              "shifted_hour_utc", "shifted_start_utc", "shifted_end_exclusive_utc", "shifted_start_tod_ticks",
              "shifted_end_tod_ticks_exclusive", "step_number", "step", "subtype", "cpt_seconds", "cps_seconds",
              "source_million_su_per_second", "observed_million_su", "source_evidence_status",
              "placement_status", "applied_shift_million_su")
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=(*RUN, *WORKLOAD, *fields), lineterminator="\n")
    writer.writeheader()
    for job in report["jobs"]:
        for piece in job["pieces"]:
            row = {**job["run"], **job["workload"], **{key:piece[key] for key in fields}}
            writer.writerow({key:csv_safe(value) for key,value in row.items()})
    return stream.getvalue().encode("utf-8-sig")
