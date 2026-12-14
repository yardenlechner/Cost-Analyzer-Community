"""Compare printed native N7 usage against exact scoped RMF GP dispatch evidence."""
from decimal import Decimal
import json

from mvm import csv_line
from native_scrt_hardware import ClockBoundWriterScope, bind_model_clock, printed_gap, read_scope
from native_scrt_p5 import heading, integer, native_hour, only, scalar
from usage_period import HOUR, site_hour

HEADER = ["", "Total MSU Consumed", "Peak Hour Consumption", "Date/Time", "OS"]
TITLE = "Native SCRT N7 dispatch comparison"
BASIS = ("N7 reports total consumption (MSU) and peak hourly consumption (MSU/h). "
         "The Workbench sums the ordinary RMF 70-1 shared GP CP effective dispatch estimate over known complete hours. "
         "Hourly rates are normalized by their recorded duration. CPC estimates require simultaneous complete observations "
         "for every scoped LPAR and never sum partition peaks. Printed totals and observed SMF subtotals are not full-month parity.")


def read_reference(data, scope_bytes, model):
    cpc, report, roster, covered, source, _ = read_scope(data, scope_bytes, model, "N7")
    bind_model_clock(source, model, "N7")

    rows = report["N7"].rows
    heading(rows, "DETAIL LPAR USAGE DATA SECTION", "N7")
    header = only(rows, lambda r: r == HEADER, "N7 consumption header")
    if rows.index(header) != 1:
        raise ValueError("unsupported native SCRT N7 header order")
    printed = {}
    for row in rows[2:]:
        member = row.fields[0]
        is_cpc = member == "CPC"
        if (len(row.fields) != (4 if is_cpc else 5) or member not in {*roster, "CPC"}
                or member in printed or (not is_cpc and not row.fields[4].strip())):
            raise ValueError(f"native SCRT N7 malformed, duplicate or out-of-scope row at record {row.number}")
        total, peak, clock = row.fields[1:4]
        span = covered[member]
        stamp = native_hour(clock, f"N7 {member} Date/Time")
        if not span[0] <= stamp < span[1]:
            raise ValueError(f"native SCRT N7 {member} peak hour is outside its M5 input span")
        printed[member] = dict(native_record=row.number, native_total_msu=integer(total, f"N7 {member} total"),
                               native_peak_msu_per_hour=integer(peak, f"N7 {member} peak rate"),
                               native_first_printed=clock, native_first_local=stamp.isoformat(),
                               native_os=None if is_cpc else row.fields[4])
    if set(printed) != {*roster, "CPC"}:
        raise ValueError("native SCRT N7 rows must exactly match the M5 LPARs with input and one CPC")
    machine_total = integer(scalar(report["B5"].rows, "Machine MSU Consumed", "B5 machine consumption"),
                            "B5 machine consumption")
    if machine_total != printed["CPC"]["native_total_msu"]:
        raise ValueError("native SCRT N7 CPC total disagrees with B5 Machine MSU Consumed")
    return dict(cpc=cpc, printed=printed, source=source)


class WriterScope(ClockBoundWriterScope):
    def __init__(self, reference, interval_minutes):
        super().__init__(reference, interval_minutes, "N7")


def measure(value):
    """Use exact arithmetic for the rounded nine-place display, retaining the original fraction."""
    if value is None:
        return None, None
    scaled = round(value * 10**9)
    whole, fraction = divmod(abs(scaled), 10**9)
    sign = "-" if scaled < 0 else ""
    return f"{sign}{whole}.{fraction:09d}", [value.numerator, value.denominator]


def with_measures(row, **amounts):
    for key, amount in amounts.items():
        row[key], row[key + "_fraction"] = measure(amount)
    return row


def compare(reference, evidence):
    cpc, source, printed = (reference[k] for k in ("cpc", "source", "printed"))
    roster = sorted(set(printed) - {"CPC"})
    start, end = (site_hour(value) for value in source["model_period"].values())
    count = (end - start) // HOUR
    series = {member: {} for member in printed}
    missing = {}

    for i in range(count):
        local = start + i * HOUR
        for member in roster:
            series[member][local] = evidence.get((cpc, member, local), {
                "utc": None, "consumed": None, "rate": None, "issues": ["No RMF hour evidence"]})
        parts = {member: series[member][local] for member in roster}
        missing[local] = [member for member, point in parts.items() if point["consumed"] is None]
        utc = {point["utc"] for point in parts.values()}
        if len(utc - {None}) > 1:
            raise ValueError("native SCRT N7 CPC writer hours do not align to the same UTC hour")
        joined = next(iter(utc)) if len(utc) == 1 else None
        complete = joined is not None and not missing[local]
        series["CPC"][local] = dict(utc=joined,
            consumed=sum(p["consumed"] for p in parts.values()) if complete else None,
            rate=sum(p["rate"] for p in parts.values()) if complete else None,
            issues=[] if complete else ["Not every scoped LPAR has complete aligned dispatch"])

    rows, hours = [], []
    for member in ["CPC", *roster]:
        observed = series[member]
        known = {local: point for local, point in observed.items() if point["rate"] is not None}
        native = printed[member]
        printed_local = site_hour(native["native_first_local"])
        same_hour = known.get(printed_local)
        native_gap = printed_gap(source, member, native["native_first_local"], roster)
        match = ("outside_modeled_window" if not start <= printed_local < end else
                 "native_report_gap" if native_gap else "matched" if same_hour else "no_complete_dispatch")
        same_hour = same_hour if match == "matched" else None
        for local, point in observed.items():
            gap = printed_gap(source, member, local.isoformat(), roster)
            hours.append(with_measures(dict(member=member, hour_local=local.isoformat(),
                hour_utc=point["utc"].isoformat() if point["utc"] is not None else None,
                status="observed" if point["rate"] is not None else "no_complete_dispatch",
                native_gap_section=gap, unavailable_lpars=missing[local] if member == "CPC" else None,
                issues=point["issues"]), estimated_consumed_msu=point["consumed"], estimated_rate_msu_per_hour=point["rate"]))
        total = sum(point["consumed"] for point in known.values()) if known else None
        highest = max((point["rate"] for point in known.values()), default=None)
        ties = [dict(local=local.isoformat(), utc=point["utc"].isoformat())
                for local, point in known.items() if point["rate"] == highest]
        span = source["m5_cpc"] if member == "CPC" else source["m5_lpars"][member]
        same_span = all(span[key] == source["model_period"][key] for key in source["model_period"])
        native_missing = any(printed_gap(source, member, local.isoformat(), roster) for local in observed)
        comparable = len(known) == count and same_span and not native_missing
        rows.append(with_measures(dict(member=member, **native, native_peak_match=match, native_peak_gap_section=native_gap,
            matched_smf_hour_utc=same_hour["utc"].isoformat() if same_hour else None,
            complete_hours=len(known), modeled_hours=count, observed_peak_times=ties, m5_span_matches_model=same_span,
            total_comparable=comparable,
            coverage="complete_modeled_window" if len(known) == count else "partial" if known else "unavailable"),
            known_consumed_msu=total, same_span_minus_native_msu=total-native["native_total_msu"] if comparable else None,
            observed_peak_msu_per_hour=highest, estimated_at_native_peak_msu_per_hour=same_hour["rate"] if same_hour else None,
            at_native_peak_minus_native_msu_per_hour=same_hour["rate"]-native["native_peak_msu_per_hour"] if same_hour else None))
    return dict(schema="workbench-native-scrt-n7-v1", cpc=cpc, basis=BASIS, source=source, rows=rows, hours=hours)


def json_bytes(report):
    return (json.dumps(report, indent=2) + "\n").encode()


def csv_bytes(report, *, hourly=False):
    records = report["hours" if hourly else "rows"]
    columns = (*records[0].keys(), "cpc", "usage_month", "model_start_local", "model_end_local_exclusive")
    source = report["source"]
    context = [report["cpc"], source["usage_month"], *source["model_period"].values()]
    def cell(key, value):
        # Only internally formatted quantities may be signed numeric cells.
        if isinstance(value, str) and key.endswith(("_msu", "_msu_per_hour")):
            return Decimal(value)
        return json.dumps(value, separators=(",", ":")) if isinstance(value, list) else value
    return (csv_line(columns) + "".join(csv_line([cell(k, v) for k, v in row.items()] + context)
                                       for row in records)).encode("utf-8-sig")
