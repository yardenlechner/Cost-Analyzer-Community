"""Compare matched service-class GP accounting with shared-CP PR/SM effective dispatch."""
from collections import defaultdict
import csv
from datetime import timedelta
from decimal import Decimal, localcontext
from fractions import Fraction
from io import StringIO
import struct

import smf70


def entries(record, section):
    offset, width, count = section
    return [record[i:i + width] for i in range(offset, offset + width * count, width)] if width else []


def dispatch_seconds(record):
    """Return writer shared-CP effective dispatch, or evidence for withholding the control."""
    if not record[4] & 1:
        return None, ("writer_not_in_prsm_mode",)
    sections = smf70._sections(record)
    if len(sections) < 6 or not sections[5][2] or sections[5][1] < 24 or sections[4][1] < 60:
        return None, ("missing_prsm_dispatch_sections",)
    product = smf70._single(record, sections[0], 76, "RMF product")
    cpu = smf70._single(record, sections[1], 40, "CPU control")
    if cpu[4] & 0xe4 or not cpu[4] & 0x08:
        return None, ("prsm_extended_data_unavailable_or_configuration_changed",)
    if cpu[5] & 0x40:
        return None, ("physical_adjustment_factor_changed",)
    parts = entries(record, sections[4])
    writers = [part for part in parts if part[8] == product[50] and
               smf70._text(part[:8]) not in ("", "PHYSICAL")]
    if len(writers) != 1:
        return None, ("ambiguous_writer_partition",)
    writer = writers[0]
    if writer[9] & 0xf0 or writer[59]:
        return None, ("changing_partition_or_multithreading",)
    number, first = struct.unpack_from(">HI", writer, 10)
    engines = entries(record, sections[5])
    if not number or first + number > len(engines):
        return None, ("invalid_writer_processor_range",)
    for part in parts:
        if part is writer:
            continue
        other_count, other_first = struct.unpack_from(">HI", part, 10)
        if other_count and max(first, other_first) < min(first + number, other_first + other_count):
            return None, ("overlapping_partition_processor_ranges",)
    _, duration = smf70._timing(product)
    interval_us = duration // timedelta(microseconds=1)
    names = []
    if len(sections) > 6 and sections[6][2]:
        names = [smf70._text(item[:16]) for item in entries(record, sections[6])]
        if sections[6][1] < 16:
            return None, ("short_processor_name_directory",)
        # Validate the directory's CP anchor before trusting numeric CIX.
        # Accept a blank reserved slot 0, or the CP as the first entry.
        if names[0] == "":
            names = names[1:]
        if not names or names[0] != "CP" or names.count("CP") != 1:
            return None, ("unknown_processor_name_directory",)
    seen_cp_addresses = set()
    effective_us = total_us = 0
    for engine in engines[first:first + number]:
        pdt, address, weight = struct.unpack_from(">QHH", engine, 0)
        cix, edt = struct.unpack_from(">HQ", engine, 14)
        if names and not (0 < cix <= len(names) and names[cix-1]):
            return None, ("unknown_processor_name",)
        if cix in (3, 4, 5, 6):
            continue
        if cix != 1:
            return None, ("unknown_processor_type",)
        if address in seen_cp_addresses:
            return None, ("duplicate_cp_address",)
        seen_cp_addresses.add(address)
        if weight in (0, 65535):
            return None, ("nonshared_or_unknown_cp_weight",)
        if engine[12] & 0xe4:
            return None, ("wait_completion_or_cp_configuration_change",)
        if edt > pdt or pdt > interval_us:
            return None, ("dispatch_counter_out_of_range",)
        if pdt and not edt:
            return None, ("effective_dispatch_unavailable_or_zero",)
        effective_us += edt
        total_us += pdt
    if not seen_cp_addresses:
        return None, ("no_general_purpose_cp",)
    if not total_us:
        return None, ("zero_effective_dispatch_unconfirmed",)
    return (Fraction(effective_us, 1000000), Fraction(total_us, 1000000)), ()


def _display(value):
    if value is None:
        return None
    with localcontext() as context:
        context.prec = 52
        decimal = Decimal(value.numerator) / Decimal(value.denominator)
        return format(decimal.quantize(Decimal(".000000001")), "f").rstrip("0").rstrip(".") or "0"


def importance_category(raw, goal_flags):
    """Recognize R723CIMP only when the period has a compatible documented goal."""
    if raw is None or goal_flags is None or not goal_flags & 0xf8:
        return None, "missing_goal_metadata"
    goal = goal_flags & 0xf8  # R723CRGF bits 0–4 are the defined goal types.
    if goal not in (0x80, 0x40, 0x20, 0x10, 0x08):
        return None, "ambiguous_goal_type"
    if not 0 <= raw <= 5:
        return None, "importance_outside_documented_range"
    if (goal in (0x10, 0x08)) != (raw == 0):
        return None, "importance_conflicts_with_goal_type"
    return raw, None


def workload_breakdowns(keys, capacities, classes, reports, captured, total_dispatch):
    """Alternative partitions of captured service work and a separate report-only overlay."""
    workloads, service, importance, reported = (defaultdict(lambda: [Fraction(), Fraction(), 0]) for _ in range(4))
    workload_by_service = defaultdict(set)
    importance_values, importance_issues = defaultdict(set), defaultdict(set)
    report_issues_by_class = defaultdict(set)
    report_issues = set()

    def add(group, label, seconds, rate):
        values = group[label]
        values[0] += seconds
        values[1] += seconds * rate
        values[2] += 1

    for key in keys:
        _, rate = capacities[key]
        policies = set()
        for (policy, name, _), period in classes[key].items():
            policies.add(policy)
            add(workloads, (policy, period.workload), period.seconds, rate)
            add(service, (policy, name), period.seconds, rate)
            workload_by_service[policy, name].add(period.workload)
            level, issue = importance_category(period.importance, period.goal_flags)
            label = policy, level
            add(importance, label, period.seconds, rate)
            if period.importance is not None:
                importance_values[label].add(period.importance)
            if issue:
                importance_issues[label].add(issue)
        observations, issues = reports.get(key, ({}, ()))
        report_issues.update(issues)
        for label, (seconds, issue) in observations.items():
            if label[0] not in policies:
                report_issues.add("report_policy_does_not_match_service_policy")
            elif issue:
                report_issues_by_class[label].add(issue)
            else:
                add(reported, label, seconds, rate)

    def by_seconds(group):
        return sorted(group.items(), key=lambda item: (-item[1][0], item[0]))

    def measures(seconds, msu):
        return dict(gp_seconds=_display(seconds), million_su=_display(msu),
                    captured_percent=_display(seconds * 100 / captured) if captured else None,
                    total_dispatch_percent=_display(seconds * 100 / total_dispatch) if total_dispatch else None)

    def contributors(group, *, show_workloads=False):
        for (policy, name), (seconds, msu, _) in by_seconds(group):
            row = dict(policy=policy, name=name, **measures(seconds, msu))
            if show_workloads:
                row["workloads"] = sorted(workload_by_service[policy, name])
            yield row

    report_rows = []
    for label in sorted(reported.keys() | report_issues_by_class.keys(),
                        key=lambda label: (label not in reported, -reported.get(label, (0,))[0], label)):
        seconds, msu, count = reported.get(label, (None, None, 0))
        policy, name = label
        row = dict(policy=policy, name=name, gp_seconds=_display(seconds), million_su=_display(msu),
                   observed_intervals=count)
        if report_issues_by_class.get(label):
            row["issues"] = sorted(report_issues_by_class[label])
        report_rows.append(row)
    importance_rows = []
    for label in sorted(importance, key=lambda label: (label[0], label[1] is None, label[1])):
        seconds, msu, count = importance[label]
        policy, level = label
        importance_rows.append(dict(policy=policy, importance=level,
                                    evidence_status="unknown" if level is None else "recorded",
                                    raw_importance_values=sorted(importance_values[label]),
                                    issues=sorted(importance_issues[label]), period_observations=count,
                                    **measures(seconds, msu)))
    return dict(workload_name=list(contributors(workloads)), service_class=list(contributors(service, show_workloads=True)),
                importance=importance_rows,
                report_class=report_rows,
                report_class_issues=sorted(report_issues))


def summarize(capacities, classes, dispatch, selected_hours, local_starts, reports):
    """Aggregate only the interval set already admitted by the hourly profile validator."""
    bins = defaultdict(list)
    clocks = defaultdict(list)
    keys_by_hour = defaultdict(list)
    for key, (machine, rate) in capacities.items():
        hour = key[-2].replace(minute=0, second=0, microsecond=0).isoformat()
        label = (*machine, hour)
        if label in selected_hours:
            captured = sum(period.seconds for period in classes[key].values())
            bins[label].append((captured, rate, *dispatch[key], key[:4]))
            clocks[label].append((key[-2], local_starts[key], key[-1]))
            keys_by_hour[label].append(key)
    hours = []
    for (cpc, lpar, hour), intervals in sorted(bins.items()):
        issues = {issue for _, _, _, reasons, _ in intervals for issue in reasons}
        if len({writer for _, _, _, _, writer in intervals}) != 1:
            issues.add("writer_identity_changed")
        captured = sum(cap for cap, _, _, _, _ in intervals)
        cap_su = sum(cap * rate for cap, rate, _, _, _ in intervals)
        effective = effective_su = diff = diff_su = pct = None
        total = total_su = total_pct = total_diff = total_diff_su = None
        status = "unresolved"
        if not issues:
            effective = sum(dispatch[0] for _, _, dispatch, _, _ in intervals)
            total = sum(dispatch[1] for _, _, dispatch, _, _ in intervals)
            effective_su = sum(dispatch[0] * rate for _, rate, dispatch, _, _ in intervals)
            total_su = sum(dispatch[1] * rate for _, rate, dispatch, _, _ in intervals)
            diff, diff_su = effective - captured, effective_su - cap_su
            total_diff, total_diff_su = total - captured, total_su - cap_su
            pct, total_pct = captured * 100 / effective, captured * 100 / total
            status = "captured_exceeds_dispatch" if diff < 0 or diff_su < 0 else "compared"
        hour_local, local_candidates = local_clock(clocks[cpc, lpar, hour])
        breakdowns = workload_breakdowns(keys_by_hour[cpc, lpar, hour], capacities, classes, reports, captured, total)
        hours.append(dict(cpc=cpc, lpar=lpar, hour_utc=hour, hour_local=hour_local,
                          local_hour_candidates=local_candidates, intervals=len(intervals),
                          captured_gp_seconds=_display(captured), dispatch_gp_seconds=_display(effective),
                          difference_seconds=_display(diff), capture_percent=_display(pct),
                          captured_million_su=_display(cap_su), dispatch_million_su=_display(effective_su),
                          difference_million_su=_display(diff_su), total_dispatch_gp_seconds=_display(total),
                          ibm_capture_percent=_display(total_pct), total_difference_seconds=_display(total_diff),
                          total_dispatch_million_su=_display(total_su), total_difference_million_su=_display(total_diff_su),
                          status=status, issues=sorted(issues), breakdowns=breakdowns))
    return dict(hours=hours, scope="Recorded RMF 72-3 service-class GP time against the same writer's "
                "shared-CP dispatch in RMF 70-1. The GP capture ratio uses total dispatch (PDT); the separate "
                "effective comparison uses EDT. Both differences subtract captured time. "
                "These hourly measurements are not product allocations or billed MSU.",
                breakdown_scope=dict(
                    basis="CPC, LPAR and UTC hour from matched RMF 70-1 and 72-3 writer intervals",
                    additive_within_view=["workload_name", "service_class", "importance"],
                    overlapping_view="report_class",
                    unsupported=["suite", "subsystem_address_space", "tenant_report_class"],
                    importance_scope="Recorded service-class-period R723CIMP values with a compatible R723CRGF goal. "
                    "Raw 0 is not ranked and does not identify the goal type. Unknown contains measured captured work "
                    "with unconfirmed importance, not dispatch outside the capture.",
                    normalization="zIIP and zAAP removed. Captures with zCBP execution are outside the supported basis. "
                    "The reader does not detect zCBP or automatically withhold affected figures.",
                    period_availability="Service views retain the existing profile checks. Ordinary report classes also "
                    "require the resource consumption available flag (R723CADF) on every recorded period."))


def importance_csv(hours):
    """Serialize the same importance buckets shown in each selected-hour panel."""
    stream = StringIO(newline="")
    fields = ("cpc", "lpar", "hour_utc", "hour_local", "policy", "importance", "evidence_status", "raw_importance_values",
              "issues", "period_observations", "gp_seconds", "million_su", "captured_percent", "total_dispatch_percent")
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for hour in hours:
        scope = {key: hour[key] for key in fields[:4]}
        for bucket in hour["breakdowns"]["importance"]:
            row = {**scope, **bucket, "raw_importance_values": "|".join(map(str, bucket["raw_importance_values"])),
                   "issues": "|".join(bucket["issues"])}
            for field in ("cpc", "lpar", "policy"):
                value = row[field]
                if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@")):
                    row[field] = "'" + value
            writer.writerow(row)
    return stream.getvalue().encode("utf-8-sig")


def local_clock(intervals):
    """Trace a UTC comparison back to an exact local-clock hour, without rounding."""
    offsets = {local - utc.replace(tzinfo=None) for utc, local, _ in intervals}
    def floor_hour(stamp):
        return stamp.replace(minute=0, second=0, microsecond=0)
    if len(offsets) == 1 and not (next(iter(offsets)) % timedelta(hours=1)):
        return floor_hour(intervals[0][1]).isoformat(), []
    # These are only candidates. An unaligned UTC hour may straddle two local
    # hours, neither of which can use that UTC aggregate without remeasurement.
    candidates = {floor_hour(stamp).isoformat() for _, local, duration in intervals
                  for stamp in (local, local + duration - timedelta(microseconds=1))}
    return None, sorted(candidates)
