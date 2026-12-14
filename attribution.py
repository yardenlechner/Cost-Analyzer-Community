"""Build hourly captured GP MSU profiles from matching IBM RMF 70-1 and 72-3 intervals."""
import argparse
from collections import defaultdict, namedtuple
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
import json
import os
from pathlib import Path
import struct
import tempfile

import smf70
import smf72
import gp_control

ServicePeriod = namedtuple("ServicePeriod", "workload seconds importance goal_flags")


def section_bytes(record, triplet, minimum):
    offset, size, repetitions = struct.unpack_from(">IHH", record, 28 + 8 * triplet)
    if repetitions != 1 or size < minimum:
        raise ValueError("required RMF section is absent, repeated or too short")
    return record[offset:offset + size]


def uint(data, pos):
    return struct.unpack_from(">I", data, pos)[0]


def hfp(data, offset):
    """Positive IBM HFP64 to an exact rational value, including its 56-bit fraction."""
    value = int.from_bytes(data[offset:offset + 8], "big")
    fraction = value & ((1 << 56) - 1)
    if value >> 63 and fraction:
        raise ValueError("negative interval counter")
    return Fraction(fraction) * Fraction(2) ** (4 * (((value >> 56) & 127) - 64) - 56)


def interval_id(record, sid, local_start, duration, *, check_samples=True):
    product = section_bytes(record, 0, 104)
    if check_samples and product[30] & 0x40:
        raise ValueError("RMF flagged skipped measurement samples")
    offset_ticks = int.from_bytes(product[60:68], "big", signed=True)
    microseconds, remainder = divmod(offset_ticks, 4096)
    if remainder or abs(microseconds) >= 86400 * 1000000:
        raise ValueError("unsupported GMT offset in RMF product section")
    start = (local_start - timedelta(microseconds=microseconds)).replace(tzinfo=timezone.utc)
    names = smf72.name(product[88:96]), smf72.name(product[96:104])
    if not all(names) or not sid:
        raise ValueError("missing sysplex, system or SID for 70/72 reconciliation")
    return (*names, sid, product[50], start, duration)


def period_seconds(control, period):
    if len(control) < 248 or len(period) < 568:
        raise ValueError("missing normalization or specialty-service fields")
    cpu_coeff, srb_coeff, adjustment = (uint(control, n) for n in (52, 64, 172))
    if not all((cpu_coeff, srb_coeff, adjustment)):
        raise ValueError("missing service coefficient or logical adjustment factor")
    specialty = Fraction()
    for offset, factor_offset in ((544, 244), (560, 240)):
        usage, factor = hfp(period, offset), uint(control, factor_offset)
        if usage and not factor:
            raise ValueError("missing specialty normalization factor for nonzero usage")
        specialty += usage * factor / 256
    tcb = hfp(period, 32)
    srb = hfp(period, 56)
    misc_seconds = sum(hfp(period, n) for n in (152, 160, 168)) / 1000000
    seconds = ((tcb - specialty) / cpu_coeff + srb / srb_coeff) * adjustment / 1600 + misc_seconds
    if seconds < 0:
        raise ValueError("negative calculated GP time")
    return seconds


def physical_service_rate(control):
    """Modern RMF physical adjustment factor in million service units per CPU second."""
    if len(control) < 232 or control[5] & 0x40:
        return None
    actual, scale = uint(control, 224), uint(control, 228)
    return Fraction(16 * scale, actual) if actual and scale else None


def add_capacity(record, sample, capacities):
    key = interval_id(record, sample.sid, sample.start, sample.duration)
    control = section_bytes(record, 1, 232)
    rate = physical_service_rate(control)
    if rate is None:
        raise ValueError("missing modern physical CPU adjustment factor or scaling factor, or a mid-interval factor change")
    if key in capacities:
        raise ValueError("duplicate or ambiguous 70-1 interval")
    capacities[key] = ((sample.cpc, sample.lpar), rate)
    return key


def class_period_seconds(record, rows, control, *, require_measured=False):
    offset, size, count = struct.unpack_from(">IHH", record, 60)
    declared = int.from_bytes(control[160:162], "big")
    if (require_measured or declared) and declared != count:
        raise ValueError("incomplete class period directory")
    for i, row in enumerate(rows):
        period = record[offset + i * size:offset + (i + 1) * size]
        if require_measured and not period[7] & 0x80:  # R723CADF, resource consumption available
            raise ValueError("report period resource consumption unavailable")
        yield row, period_seconds(control, period)


def add_classes(record, classes, reports, *, tenant_capture=None):
    rows = smf72.parse_record(record, include_goal_flags=True)
    if not rows:
        return
    if rows[0]["class_type"] == "tenant_report":
        if tenant_capture is not None:
            tenant_capture.add(record,rows)
        return
    first = rows[0]
    if first["class_type"] == "report":
        add_report_class(record, rows, reports)
        return
    if smf72.name(record[18:22]) != "RMF":
        raise ValueError("only IBM RMF 72-3 is supported")
    control = section_bytes(record, 1, 248)
    if not first["policy_available"] or not first["activity_available"]:
        raise ValueError("unavailable 72-3 policy or activity")
    if not all(first[field] for field in ("policy", "class_name", "workload")):
        raise ValueError("missing policy, service class or workload identity")
    key = interval_id(record, first["sid"], datetime.fromisoformat(first["interval_start_local"]),
                      timedelta(milliseconds=first["duration_ms"]))
    if tenant_capture is not None:
        tenant_capture.service_definition(key,smf72.name(control[176:184]))  # R723MIDN
    periods = classes[key]
    for row, seconds in class_period_seconds(record, rows, control):
        label = (row["policy"], row["class_name"], row["period"])
        if label in periods:
            raise ValueError("duplicate 72-3 class period")
        periods[label] = ServicePeriod(row["workload"], seconds, row["importance"], row["goal_flags"])


def add_report_class(record, rows, reports):
    """Optional observations never enter the service-period roster or capture total."""
    first = rows[0]
    try:
        key = interval_id(record, first["sid"], datetime.fromisoformat(first["interval_start_local"]),
                          timedelta(milliseconds=first["duration_ms"]), check_samples=False)
    except ValueError:
        return  # Cannot place this observation on a writer interval.
    observations, issues = reports.setdefault(key, ({}, set()))
    if not first["policy_available"] or not first["policy"] or not first["class_name"]:
        issues.add("report_policy_or_class_identity_unavailable")
        return
    label = (first["policy"], first["class_name"])
    if label in observations:
        observations[label] = (None, "duplicate_report_class_interval")
        return
    if (smf72.name(record[18:22]) != "RMF" or section_bytes(record, 0, 104)[30] & 0x40
            or not first["activity_available"]):
        observations[label] = (None, "report_activity_unavailable")
        return
    try:
        control = section_bytes(record, 1, 248)
        if len({row["period"] for row in rows}) != len(rows):
            raise ValueError("duplicate report class period")
        seconds = sum(seconds for _, seconds in class_period_seconds(record, rows, control, require_measured=True))
    except ValueError:
        observations[label] = (None, "invalid_report_period_or_gp_fields")
    else:
        observations[label] = (seconds, None)


def hourly_rows(capacities, classes, start=None, end=None, roster=None):
    if (start is None) != (end is None):
        raise ValueError("start and end must be supplied together")
    if start is not None:
        if (start.tzinfo is None or end.tzinfo is None or end <= start or
                any(x.minute or x.second or x.microsecond for x in
                    (start.astimezone(timezone.utc), end.astimezone(timezone.utc)))):
            raise ValueError("require increasing timezone-aware, whole-UTC-hour bounds")
        in_period = lambda key: key[-2] < end and key[-2] + key[-1] > start
        capacities = {key: value for key, value in capacities.items() if in_period(key)}
        classes = {key: value for key, value in classes.items() if in_period(key)}
    if roster is not None:
        selected = set(roster)
        keep = {key for key, value in capacities.items() if value[0] in selected}
        if {capacities[key][0] for key in keep} != selected:
            raise ValueError("missing expected CPC/LPAR in attribution inputs")
        capacities = {key: capacities[key] for key in keep}
        classes = {key: classes[key] for key in keep if key in classes}
    if not capacities or capacities.keys() != classes.keys():
        raise ValueError("70-1 and service-class 72-3 writer intervals must match exactly")
    timelines = defaultdict(list)
    for key, (machine, rate) in capacities.items():
        capture_start, duration = key[-2:]
        timelines[machine].append((capture_start, duration, classes[key], rate))
    result = []
    cpc_ranges = {}
    for (cpc, lpar), intervals in sorted(timelines.items()):
        expected_periods = None
        hourly = defaultdict(Fraction)
        previous_end = None
        requested_bounds = (start, end)
        for interval_start, duration, periods, rate in sorted(intervals, key=lambda item: item[0]):
            hour = interval_start.replace(minute=0, second=0, microsecond=0)
            if previous_end is None:
                if interval_start != hour:
                    raise ValueError("capture begins with a partial hour")
                first_hour = hour
            elif interval_start != previous_end:
                raise ValueError("gap or overlap in LPAR interval coverage")
            previous_end = interval_start + duration
            if previous_end > hour + timedelta(hours=1):
                raise ValueError("interval crosses a UTC hour boundary")
            roster = {key: entry.workload for key, entry in periods.items()}
            if expected_periods is None:
                expected_periods = roster
            elif roster != expected_periods:
                raise ValueError("incomplete or changing WLM policy/class-period roster")
            for period in periods.values():
                hourly[hour, period.workload] += period.seconds * rate
        if previous_end.minute or previous_end.second or previous_end.microsecond:
            raise ValueError("capture ends with a partial hour")
        bounds = first_hour, previous_end
        if start is not None and bounds != requested_bounds:
            raise ValueError("incomplete requested attribution coverage")
        if cpc_ranges.setdefault(cpc, bounds) != bounds:
            raise ValueError("LPARs on a CPC must cover the same hours")
        for (hour, workload), msu in sorted(hourly.items()):
            with localcontext() as context:
                context.prec = 40
                rounded = (Decimal(msu.numerator) / Decimal(msu.denominator)).quantize(Decimal("0.000000001"))
            result.append((cpc, lpar, hour.isoformat(), workload, format(rounded, "f")))
    return result, len(capacities)


def build_profiles(input_path, output_path, mapping=None, *, start=None, end=None, roster=None, tenant_capture=None):
    """Read a mixed RDW file or iterable of files with unique writer identities."""
    inputs = [Path(input_path)] if isinstance(input_path, (str, Path)) else list(map(Path, input_path))
    output_path = Path(output_path)
    if output_path.resolve() in [path.resolve() for path in inputs]:
        raise ValueError("output must differ from input")
    capacities, classes, dispatch, local_starts, reports = {}, defaultdict(dict), {}, {}, {}
    for path in inputs:
        with smf70.open_capture(path) as stream:
            for number, record in enumerate(smf70.iter_records(stream), 1):
                try:
                    if record[5] == 70:
                        sample = smf70.parse_record(record, mapping)
                        if sample:
                            key = add_capacity(record, sample, capacities)
                            dispatch[key] = gp_control.dispatch_seconds(record)
                            local_starts[key] = sample.start
                    elif record[5] == 72:
                        add_classes(record, classes, reports, tenant_capture=tenant_capture)
                except ValueError as exc:
                    raise ValueError(f"{path}: record {number}: {exc}") from exc
    if mapping is not None:
        observed = defaultdict(set)
        for key in capacities:
            observed[key[2]].add(key[:2] + (key[3],))
        if any(len(identities) > 1 for identities in observed.values()):
            raise ValueError("SID mapping collides across distinct RMF writers")
    rows, count = hourly_rows(capacities, classes, start, end, roster)
    selected_hours = {row[:3] for row in rows}
    control = gp_control.summarize(capacities, classes, dispatch, selected_hours, local_starts, reports)
    if tenant_capture is not None:
        tenant_capture.bind(capacities,classes,local_starts,selected_hours)
    with tempfile.NamedTemporaryFile("w", newline="", encoding="utf-8", dir=output_path.parent,
                                     delete=False) as out:
        temp = Path(out.name)
        try:
            writer = csv.writer(out)
            writer.writerow(("cpc", "lpar", "hour", "workload", "msu"))
            writer.writerows(rows)
            out.close()
            os.replace(temp, output_path)
        finally:
            temp.unlink(missing_ok=True)
    return {"rows": len(rows), "matched_writer_intervals": count,
            "basis": "Captured general-purpose application seconds from RMF 72-3 service classes times matching 70-1 software rate",
            "unattributed_msu": None, "residual_status": "see hourly GP control for the measured dispatch difference",
            "gp_control": control,
            "scope": "Captured workloads only; measured R4HA, billable utilization and workload-model peaks are distinct"}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inputs", type=Path, nargs="+")
    cli.add_argument("output", type=Path)
    cli.add_argument("--map", type=Path)
    args = cli.parse_args()
    try:
        if args.map and args.map.resolve() == args.output.resolve():
            raise ValueError("output collides with the mapping")
        mapping = smf70.read_mapping(args.map) if args.map else None
        print(json.dumps(build_profiles(args.inputs, args.output, mapping), indent=2))
    except (OSError, ValueError, ArithmeticError) as exc:
        cli.exit(2, f"error: {exc}\n")
