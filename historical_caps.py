"""Audit historical RMF 70-1 LAC, writer-partition defined capacity and available capacity."""
import argparse
from collections import defaultdict
from datetime import timedelta, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
import json
import os
from pathlib import Path
import struct
import tempfile

from scenario import parse_hour
import smf70
from coverage_gaps import apply_coverage

HOUR = timedelta(hours=1)
RAW_COVERAGE_ISSUES = {
    "crossing_hour", "overlap", "incomplete_hour", "no_writer_samples", "off_grid_interval",
    "rmf_skipped_samples", "changing_writer_identity", "partition_activation_changed",
}


def string_amount(value):
    if value is None:
        return None
    value = Fraction(value)
    with localcontext() as ctx:
        ctx.prec = 40
        d = (Decimal(value.numerator) / Decimal(value.denominator)).quantize(Decimal(".000001"))
    return format(d, "f").rstrip("0").rstrip(".")


def fraction_parts(value):
    return [value.numerator, value.denominator] if value is not None else None


def processor_evidence(record, sections, part):
    """Conservative guard across *all* logical engines of the writer partition."""
    if len(part) < 16 or len(sections) < 6:
        return ("processor_configuration_unknown",)
    pos, size, total = sections[5]
    number, first = struct.unpack_from(">HI", part, 10)
    if not number or size < 16:
        return ("processor_configuration_unknown",)
    if first + number > total:
        raise ValueError("invalid writer logical processor span")
    observed = set()
    for idx in range(first, first + number):
        item = record[pos + idx * size:pos + (idx + 1) * size]
        if int.from_bytes(item[10:12], "big") == 65535:
            observed.add("dedicated_processor_seen")
        if item[12] & 0x18:
            observed.add("hard_cap_or_cap_change_seen")
        if size >= 76 and int.from_bytes(item[72:76], "big"):
            observed.add("absolute_hardware_cap_seen")
        if size >= 80 and int.from_bytes(item[76:80], "big"):
            observed.add("hardware_group_limit_seen")
    return tuple(sorted(observed)) or ("no_guard_flag_seen",)


def decode(record, mapping):
    sample = smf70.parse_record(record, mapping)
    if sample is None:
        return None
    sections = smf70._sections(record)
    p = smf70._single(record, sections[0], 76, "RMF product")
    cpu = smf70._single(record, sections[1], 40, "CPU control")
    group_change_stck = cpu[66:74].hex() if len(cpu) >= 74 else None
    ticks = int.from_bytes(p[60:68], "big", signed=True)
    micros, rem = divmod(ticks, 4096)
    if rem or abs(micros) >= 86400 * 1000000:
        raise ValueError("invalid GMT offset")
    start = (sample.start - timedelta(microseconds=micros)).replace(tzinfo=timezone.utc)
    dc = group = gcap = partition_flags = None
    processor = ("processor_configuration_unknown",)
    group_state = "unknown"
    if len(sections) > 4:
        pos, width, count = sections[4]
        matches = []
        if width >= 9:
            for index in range(count):
                part = record[pos + width * index:pos + width * (index + 1)]
                if part[8] == p[50] and smf70._text(part[:8]) not in ("", "PHYSICAL"):
                    matches.append(part)
        if len(matches) == 1:
            part = matches[0]
            processor = processor_evidence(record, sections, part)
            if len(part) >= 10:
                partition_flags = part[9]
            if len(part) >= 56:
                dc = int.from_bytes(part[52:56], "big")
            if len(part) >= 58:
                group_state = "member" if part[56] & 0x40 else "none"
                if group_state == "member" and len(part) >= 72:
                    group = smf70._text(part[60:68]) or None
                    gcap = int.from_bytes(part[68:72], "big")
    return ((sample.cpc, sample.lpar), start, sample.duration,
            sample.r4ha, sample.available_msu, dc, group_state, group, gcap, bool(p[30] & 0x40), processor, partition_flags, group_change_stck, micros,
            (sample.sid, p[50], bytes(p[88:104])))


def make_row(machine, hour, entries, interval_minutes=None):
    coverage_end = hour
    issues = set()
    samples = []
    identities = set()
    for entry in sorted(entries, key=lambda x: x[1]):
        _, start, duration, lac, wla, dc, group_status, group, group_cap, skipped, processor, partition_flags, group_change_stck, offset_us, _ = entry
        end = start + duration
        grid_end = end
        if interval_minutes is not None:
            delta = timedelta(minutes=interval_minutes)
            aligned = (start - hour) % delta == timedelta(0)
            if aligned and smf70.matches_nominal_seconds(duration.total_seconds(), interval_minutes * 60):
                grid_end = start + delta
                if grid_end <= hour:
                    # The recorded subsecond tail remains in the exact-time coverage audit.
                    continue
            else:
                issues.add("off_grid_interval")
        identities.add(entry[-1])
        if start < hour or grid_end > hour + HOUR:
            issues.add("crossing_hour")
        if max(start, hour) < coverage_end:
            issues.add("overlap")
        if start > coverage_end:
            issues.add("incomplete_hour")
        coverage_end = max(grid_end, coverage_end)
        if skipped:
            issues.add("rmf_skipped_samples")
        issues.update(set(processor) - {"no_guard_flag_seen", "processor_configuration_unknown"})
        if partition_flags is not None:
            if partition_flags & 2:
                issues.add("defined_capacity_changed_within_interval")
            if partition_flags & 1 and dc:
                issues.add("undefined_capacity_flag_with_nonzero_limit")
            if partition_flags & 0x80:
                issues.add("partition_activation_changed")
            if partition_flags & 0x70:
                issues.add("partition_processor_configuration_changed")
        samples.append({"local_offset_microseconds": offset_us, "writer_partition_flags_hex": None if partition_flags is None else f"{partition_flags:02x}",
                        "processor_evidence": processor, "start_utc": start.isoformat(), "end_utc": end.isoformat(),
                        "coverage_grid_end_utc": grid_end.isoformat(), "lac": lac, "wla": wla,
                        "writer_dc": dc, "capacity_group_state": group_status,
                        "capacity_group_name": group, "capacity_group_limit": group_cap,
                        "group_join_leave_stck": group_change_stck})
    if not samples:
        issues.add("no_writer_samples")
    elif coverage_end < hour + HOUR:
        issues.add("incomplete_hour")
    if len(identities) > 1:
        issues.add("changing_writer_identity")
    limits = {item["writer_dc"] for item in samples}
    if None in limits:
        issues.add("writer_defined_capacity_unavailable")
    defined = sorted(v for v in limits if v is not None)
    if len(defined) > 1:
        issues.add("defined_capacity_changed_within_hour")
    raw_sum = sum(s["lac"] for s in samples)
    wla_sum = sum(s["wla"] for s in samples)
    raw = Fraction(raw_sum, len(samples)) if samples else None
    available = Fraction(wla_sum, len(samples)) if samples else None
    limit = candidate = basis = None
    if not issues:
        if defined == [0]:
            if any(s["wla"] == 0 for s in samples):
                issues.add("available_capacity_unavailable")
            else:
                limit, basis = available, "available_capacity_mean"
        else:
            limit, basis = Fraction(defined[0]), "configured_defined_capacity"
        if limit is not None:
            candidate = min(raw, limit)
    return {"cpc": machine[0], "lpar": machine[1], "hour_utc": hour.isoformat(),
            "status": "unresolved" if issues else "individual_comparison_only",
            "issues": sorted(issues), "observed_count": len(samples),
            "raw_coverage_complete": not bool(issues & RAW_COVERAGE_ISSUES),
            "raw_lac_sum": raw_sum, "wla_sum": wla_sum,
            "raw_lac_mean_msu": string_amount(raw), "wla_mean_msu": string_amount(available),
            "defined_capacity_values": defined, "comparison_limit_msu": string_amount(limit),
            "comparison_basis": basis, "individual_candidate_msu": string_amount(candidate),
            "individual_candidate_fraction": fraction_parts(candidate),
            "group_rule_applied": False, "intervals": samples}


def peak_summary(hours, expected_hours):
    """Rank exact values and preserve every tied UTC hour, within the stated bounds."""
    ties = defaultdict(list)
    for hour, value in hours:
        ties[value].append(hour)
    complete = len(hours) == expected_hours
    values = sorted(ties, reverse=True) if complete else []
    peak = values[0] if values else None
    second = values[1] if len(values) > 1 else None
    peak_hours = sorted(ties.get(peak, []))
    second_hours = sorted(ties.get(second, []))
    return {
        "eligible_hours": len(hours), "coverage_complete": complete,
        "peak_msu": string_amount(peak), "peak_hours_utc": peak_hours,
        "first_peak_hour_utc": peak_hours[0] if peak_hours else None,
        "peak_hour_count": len(peak_hours), "peak_msu_fraction": fraction_parts(peak),
        "second_distinct_peak_msu": string_amount(second), "second_distinct_hours_utc": second_hours,
        "first_second_distinct_hour_utc": second_hours[0] if second_hours else None,
        "second_distinct_hour_count": len(second_hours),
        "second_distinct_peak_msu_fraction": fraction_parts(second),
    }, peak


def period_peaks(rows, expected_hours):
    members = defaultdict(list)
    for row in rows:
        members[row["cpc"], row["lpar"]].append(row)
    peaks = []
    for (cpc, lpar), observations in sorted(members.items()):
        raw = []
        candidates = []
        for row in observations:
            hour = row["hour_utc"]
            if row["raw_coverage_complete"]:
                raw.append((hour, Fraction(row["raw_lac_sum"], row["observed_count"])))
            fraction = row["individual_candidate_fraction"]
            if fraction is not None:
                candidates.append((hour, Fraction(*fraction)))
        raw_summary, raw_peak = peak_summary(raw, expected_hours)
        candidate_summary, candidate_peak = peak_summary(candidates, expected_hours)
        difference = raw_peak - candidate_peak if raw_peak is not None and candidate_peak is not None else None
        peaks.append({"cpc": cpc, "lpar": lpar, "expected_hours": expected_hours,
                      "raw": raw_summary, "individual_candidate": candidate_summary,
                      "raw_minus_candidate_peak_msu": string_amount(difference)})
    return peaks


def cpc_period_peaks(rows, lpar_peaks, expected_hours):
    """Sum each complete set of simultaneous writer means before ranking CPC hours."""
    writer_peaks = defaultdict(dict)
    by_cpc = defaultdict(lambda: defaultdict(dict))
    for peak in lpar_peaks:
        writer_peaks[peak["cpc"]][peak["lpar"]] = peak
    for row in rows:
        by_cpc[row["cpc"]][row["hour_utc"]][row["lpar"]] = row

    peaks = []
    for cpc, local_peaks in sorted(writer_peaks.items()):
        roster = set(local_peaks)
        raw_series = []
        candidate_series = []
        observations = []
        for hour, writers in sorted(by_cpc[cpc].items()):
            raw = {lpar: Fraction(row["raw_lac_sum"], row["observed_count"])
                   for lpar, row in writers.items() if row["raw_coverage_complete"]}
            candidates = {lpar: Fraction(*row["individual_candidate_fraction"])
                          for lpar, row in writers.items() if row["individual_candidate_fraction"] is not None}
            missing_raw = sorted(roster - raw.keys())
            missing_candidates = sorted(roster - candidates.keys())
            raw_sum = None if missing_raw else sum(raw.values())
            candidate_sum = None if missing_candidates else sum(candidates.values())
            if raw_sum is not None:
                raw_series.append((hour, raw_sum))
            if candidate_sum is not None:
                candidate_series.append((hour, candidate_sum))
            observations.append(dict(hour_utc=hour, raw_msu=string_amount(raw_sum),
                                     raw_msu_fraction=fraction_parts(raw_sum),
                                     individual_candidate_msu=string_amount(candidate_sum),
                                     individual_candidate_fraction=fraction_parts(candidate_sum),
                                     raw_unresolved_lpars=missing_raw,
                                     individual_unresolved_lpars=missing_candidates))
        entry = dict(cpc=cpc, lpars=sorted(roster), expected_hours=expected_hours, hours=observations)
        for measure, series in (("raw", raw_series), ("individual_candidate", candidate_series)):
            summary, coincident = peak_summary(series, expected_hours)
            separate_maxima = None
            if coincident is not None:
                separate_maxima = sum(Fraction(*writer[measure]["peak_msu_fraction"])
                                      for writer in local_peaks.values())
            summary["sum_of_lpar_maxima_msu"] = string_amount(separate_maxima)
            summary["sum_of_lpar_maxima_fraction"] = fraction_parts(separate_maxima)
            entry[measure] = summary
        peaks.append(entry)
    return peaks


def build(inputs, *, mapping=None, start=None, end=None, roster=None, local_clock_bounds=None, interval_minutes=None):
    """Return a JSON-ready audit for the chosen UTC time window and CPC/LPAR roster."""
    if (start is None) != (end is None):
        raise ValueError("supply both start and end")
    if interval_minutes is not None and (type(interval_minutes) is not int or interval_minutes < 1 or 60 % interval_minutes):
        raise ValueError("interval_minutes must divide 60")
    if interval_minutes is not None and start is None:
        raise ValueError("nominal-grid analysis requires explicit UTC bounds")
    period_source = "explicit UTC bounds" if start is not None else "first through last observed UTC hour"
    if start is not None:
        start, end = parse_hour(start.isoformat()), parse_hour(end.isoformat())
        if start >= end:
            raise ValueError("require an increasing timezone-aware UTC-hour range")
    members = None if roster is None else set(roster)
    if members is not None and not members:
        raise ValueError("roster must contain at least one CPC/LPAR")
    clock_offsets = defaultdict(set)
    buckets = defaultdict(list)
    seen = {}
    duplicates = 0
    for path in ([inputs] if isinstance(inputs, (str, Path)) else inputs):
        with smf70.open_capture(path) as stream:
            for number, record in enumerate(smf70.iter_records(stream), 1):
                try:
                    entry = decode(record, mapping)
                    if entry is None:
                        continue
                    machine, first, duration = entry[:3]
                    if members is not None and machine not in members:
                        continue
                    end_interval = first + duration
                    if local_clock_bounds:
                        local_first = first.replace(tzinfo=None) + timedelta(microseconds=entry[-2])
                        # Observe both sides of the join, including a repeated local hour outside UTC bounds.
                        if ((local_first < local_clock_bounds[1] and local_first + duration > local_clock_bounds[0])
                                or (start is not None and first < end and end_interval > start)):
                            clock_offsets[machine[0]].add(entry[-2])
                    if start is not None and (end_interval <= start or first >= end):
                        continue
                    identity = machine, first
                    if identity in seen:
                        if seen[identity] != entry:
                            raise ValueError("conflicting capacity observations at one writer timestamp")
                        duplicates += 1
                        continue
                    seen[identity] = entry
                    hour = first.replace(minute=0, second=0, microsecond=0)
                    while hour < end_interval:
                        if start is None or start <= hour < end:
                            buckets[machine, hour].append(entry)
                        hour += HOUR
                except ValueError as exc:
                    raise ValueError(f"{path}: record {number}: {exc}") from exc
    if not buckets and (start is None or members is None):
        raise ValueError("no matching writer intervals")
    if members is None:
        members = {k[0] for k in buckets}
    if start is None:
        hours = [k[1] for k in buckets]
        start, end = min(hours), max(hours) + HOUR
    rows = []
    hour = start
    while hour < end:
        rows.extend(make_row(machine, hour, buckets.get((machine, hour), []), interval_minutes) for machine in sorted(members))
        hour += HOUR
    expected_hours = (end - start) // HOUR
    gap_histories = apply_coverage(rows, buckets, start, end)
    lpar_peaks = period_peaks(rows, expected_hours)
    return {"scope": "Arithmetic comparison of raw LPAR LAC with recorded individual settings only; "
                     "no validation of native/shared/soft-cap eligibility, physical enforcement, group caps, product activity or billing.",
            "start_utc": start.isoformat(), "end_utc_exclusive": end.isoformat(),
            "interval_minutes": interval_minutes,
            "within_hour_policy": ("Equal-weight LAC and WLA samples on declared aligned slots; subsecond duration differences accepted. "
                                   "Temporal gap/overlap audit uses exact recorded durations." if interval_minutes else
                                   "Equal-weight LAC and WLA samples; require contiguous full-hour, hour-contained measurements and a stable writer DC."),
            "activity_clock_offsets_us": {cpc: sorted(values) for cpc, values in clock_offsets.items()},
            "period_source": period_source, "period_peaks": lpar_peaks,
            "cpc_period_peaks": cpc_period_peaks(rows, lpar_peaks, expected_hours),
            "roster_source": "observed CPC/LPARs" if roster is None else "explicit CPC/LPARs",
            "duplicate_intervals_ignored": duplicates,
            "coverage_gaps": gap_histories,
            "unresolved_hours": sum(r["status"] == "unresolved" for r in rows), "rows": rows}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inputs", type=Path, nargs="+")
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--format", choices=("json", "html"), default="json")
    cli.add_argument("--map", type=Path)
    cli.add_argument("--start", type=parse_hour)
    cli.add_argument("--end", type=parse_hour)
    cli.add_argument("--interval-minutes", type=int, help="evaluate nominal RMF slots within explicit UTC bounds; preserve exact gap audit")
    args = cli.parse_args()
    try:
        inputs = args.inputs + ([args.map] if args.map else [])
        if args.out.resolve() in {p.resolve() for p in inputs}:
            raise ValueError("output overlaps an input")
        report = build(args.inputs, mapping=smf70.read_mapping(args.map) if args.map else None,
                       start=args.start, end=args.end, interval_minutes=args.interval_minutes)
        with tempfile.TemporaryDirectory(dir=args.out.parent) as temp:
            target = Path(temp) / "report"
            if args.format == "html":
                from historical_view import render
                contents = render(report, standalone=True)
            else:
                contents = json.dumps(report, indent=2) + "\n"
            target.write_text(contents, encoding="utf-8")
            os.replace(target, args.out)
    except (ValueError, OSError) as exc:
        cli.exit(2, f"error: {exc}\n")


if __name__ == "__main__":
    main()
