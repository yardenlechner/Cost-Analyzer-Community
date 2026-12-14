"""Shift an hourly workload profile and compare modeled four-hour CPC loads."""
import argparse
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
import json
from pathlib import Path


HOUR = timedelta(hours=1)


def parse_hour(value):
    hour = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if hour.tzinfo is None:
        raise ValueError("supply an explicit UTC offset for every hour")
    hour = hour.astimezone(timezone.utc)
    if hour.minute or hour.second or hour.microsecond:
        raise ValueError("each interval must start on a UTC hour boundary")
    return hour


def amount(value):
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise ValueError("invalid MSU value") from error
    if not number.is_finite() or number < 0:
        raise ValueError("MSU values must be finite and nonnegative")
    if len(number.as_tuple().digits) > 20 or abs(number.as_tuple().exponent) > 12:
        raise ValueError("MSU supports 20 significant digits and 12 decimal places")
    return Fraction(number)


def read_profiles(path, cpc):
    profiles = {}
    fields = {"cpc", "lpar", "hour", "workload", "msu"}
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        rows = csv.DictReader(stream)
        if not rows.fieldnames or set(rows.fieldnames) != fields or len(rows.fieldnames) != len(fields):
            raise ValueError("expected exactly cpc,lpar,hour,workload,msu")
        for row in rows:
            if row["cpc"] is None or None in row or None in row.values():
                raise ValueError(f"malformed row at line {rows.line_num}")
            if row["cpc"].strip() != cpc:
                continue
            key = row["lpar"].strip(), row["workload"].strip()
            try:
                if not all(key):
                    raise ValueError("LPAR and workload must be named")
                hour = parse_hour(row["hour"])
                series = profiles.setdefault(key, {})
                if hour in series:
                    raise ValueError("duplicate hour for the same LPAR and workload")
                series[hour] = amount(row["msu"])
            except ValueError as error:
                raise ValueError(f"line {rows.line_num}: {error}") from error
    if not profiles:
        raise ValueError(f"no workloads for CPC {cpc}")
    hours = sorted(set().union(*(series.keys() for series in profiles.values())))
    if len(hours) < 4 or hours[-1] - hours[0] != (len(hours) - 1) * HOUR:
        raise ValueError("at least four consecutive hours of CPC coverage are required")
    for key, series in profiles.items():
        if len(series) != len(hours):
            raise ValueError(f"incomplete hourly series for {key}; supply explicit zeroes")
    return hours, profiles


def shift_profile(hourly, shift):
    shifted = [Fraction(0)] * len(hourly)
    for index, used in enumerate(hourly):
        if used:
            target = index + shift
            if not 0 <= target < len(shifted):
                raise ValueError("shift moves nonzero usage outside input coverage")
            shifted[target] = used
    return shifted


def format_msu(value):
    # Decimal inputs and division by four produce a terminating decimal.
    value = Fraction(value)
    with localcontext() as context:
        context.prec = len(str(abs(value.numerator))) + 4 * len(str(value.denominator)) + 2
        number = Decimal(value.numerator) / Decimal(value.denominator)
        return format(number.normalize(), "f")


def calculate(path, cpc, lpar, workload, shift):
    hours, profiles = read_profiles(path, cpc)
    if (lpar, workload) not in profiles:
        raise ValueError(f"workload {workload} missing for {cpc}/{lpar}")
    source = [profiles[lpar, workload][hour] for hour in hours]
    shifted = shift_profile(source, shift)
    baseline = [sum(series[hour] for series in profiles.values()) for hour in hours]
    updated = [total - old + new for total, old, new in zip(baseline, source, shifted)]
    rows = []
    before = []
    after = []
    for index in range(3, len(hours)):
        before.append(sum(baseline[index-3:index+1]) / 4)
        after.append(sum(updated[index-3:index+1]) / 4)
        rows.append({
            "window_end_exclusive": (hours[index] + HOUR).isoformat(),
            "before_msu": format_msu(before[-1]),
            "after_msu": format_msu(after[-1]),
        })

    def peak(values):
        maximum = max(values)
        return {"msu": format_msu(maximum),
                "window_ends_exclusive": [row["window_end_exclusive"]
                                          for value, row in zip(values, rows) if value == maximum]}

    return {
        "model": "Four complete hours of GP consumption averaged across the supplied CPC workloads",
        "cpc": cpc, "lpar": lpar, "workload": workload, "shift_hours": shift,
        "coverage_start": hours[0].isoformat(), "coverage_end_exclusive": (hours[-1] + HOUR).isoformat(),
        "scope": "Modeled workload consumption only; no SCRT or billing adjustments",
        "workload_hourly_msu_sum_before": format_msu(sum(source)),
        "workload_hourly_msu_sum_after": format_msu(sum(shifted)),
        "before_peak": peak(before), "after_peak": peak(after),
        "peak_reduction_msu": format_msu(max(before) - max(after)), "windows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--cpc", required=True)
    parser.add_argument("--lpar", required=True)
    parser.add_argument("--workload", required=True)
    parser.add_argument("--shift-hours", type=int, required=True)
    args = parser.parse_args()
    try:
        report = calculate(args.input, args.cpc, args.lpar, args.workload, args.shift_hours)
    except (OSError, ValueError) as error:
        parser.exit(2, f"Error: {error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
