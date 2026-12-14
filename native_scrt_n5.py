"""Compare printed N5 hardware peaks with scoped, exact raw RMF writer means."""
from datetime import datetime, timedelta, timezone
from fractions import Fraction
import json

from mvm import csv_line
from native_scrt_hardware import WriterScope, printed_gap, read_scope
from native_scrt_p5 import heading, integer, native_hour, only, scalar
from tfp_production_plan import exact
from usage_period import HOUR, site_hour

HEADER = ["", "Highest", "Hour Count", "Date/Time", "", "2nd Highest", "Hour Count", "Date/Time"]
TITLE = "Native SCRT N5 peak comparison"
BASIS = ("N5 values and counts are printed IBM results. Workbench values are exact, uncapped raw LAC "
         "sample means for each modeled LPAR, summed over simultaneous complete members for the CPC. "
         "The two rankings are independent. A difference is Workbench raw minus printed N5 at the same first printed hour. "
         "No rounding rule, unprinted N5 tie hour, missing partition or month-wide parity is inferred.")


def record_peak(cells, member, rank, span):
    if rank == 2 and cells in (["", "", ""], ["-", "-", "-"]):
        return None
    context = f"N5 {member} rank {rank}"
    value = integer(cells[0], context + " MSU")
    count = integer(cells[1], context + " Hour Count")
    stamp = native_hour(cells[2], context + " Date/Time")
    if not span[0] <= stamp < span[1] or not 1 <= count <= (span[1] - stamp) // HOUR:
        raise ValueError(f"native SCRT {context}: first time or count is outside the M5 input span")
    return dict(msu=value, count=count, printed_hour=cells[2], first_local=stamp.isoformat())


def read_reference(data, scope_bytes, model):
    cpc, report, roster, covered, source, _ = read_scope(data, scope_bytes, model, "N5")
    rows = report["N5"].rows
    heading(rows, "DETAIL LPAR DATA SECTION", "N5")
    header = only(rows, lambda r: r == HEADER, "N5 peak header")
    if rows.index(header) != 1 or rows[0].fields != ["DETAIL LPAR DATA SECTION"]:
        raise ValueError("unsupported native SCRT N5 header order")
    printed = {}
    for row in rows[2:]:
        cells = row.fields
        member = cells[0]
        if len(cells) != len(HEADER) or cells[4] or member not in {*roster, "CPC"} or member in printed:
            raise ValueError(f"native SCRT N5 malformed, duplicate or out-of-scope row at record {row.number}")
        span = covered[member]
        first, second = (record_peak(cells[1:4], member, 1, span), record_peak(cells[5:], member, 2, span))
        if second and (second["msu"] >= first["msu"] or second["first_local"] == first["first_local"]
                       or first["count"] + second["count"] >
                       (span[1] - site_hour(min(first["first_local"], second["first_local"]))) // HOUR):
            raise ValueError(f"native SCRT N5 {member}: expected distinct ordered values, first hours and feasible counts")
        printed[member] = dict(record=row.number, peaks=[first, second])
    if set(printed) != {*roster, "CPC"}:
        raise ValueError("native SCRT N5 rows must exactly match the M5 LPARs with input and one CPC")
    machine_peak = integer(scalar(report["B5"].rows, "Machine Peak Utilization", "B5 machine peak"), "B5 machine peak")
    if machine_peak != printed["CPC"]["peaks"][0]["msu"]:
        raise ValueError("native SCRT N5 CPC Highest disagrees with B5 machine peak")

    return dict(cpc=cpc, printed=printed, source=source)


def compare(reference, caps):
    source = reference["source"]
    cpc = reference["cpc"]
    start, end = (site_hour(x) for x in source["model_period"].values())
    utc_start, utc_end = (datetime.fromisoformat(caps[key]) for key in ("start_utc", "end_utc_exclusive"))
    offset = start - utc_start.replace(tzinfo=None)
    observed = caps["activity_clock_offsets_us"].get(cpc, [])
    if (end - utc_end.replace(tzinfo=None) != offset or abs(offset) >= timedelta(days=1)
            or observed not in ([], [offset // timedelta(microseconds=1)])):
        raise ValueError("native SCRT N5 modeled local and UTC bounds do not match a single recorded RMF site clock")
    expected = (end - start) // HOUR
    roster = set(reference["printed"]) - {"CPC"}
    series = {member: {} for member in reference["printed"]}
    for row in caps["rows"]:
        if row["cpc"] == cpc and row["raw_coverage_complete"]:
            local = (datetime.fromisoformat(row["hour_utc"]).replace(tzinfo=None) + offset).isoformat()
            series[row["lpar"]][local] = Fraction(row["raw_lac_sum"], row["observed_count"])
    for local in series[min(roster)]:
        if all(local in series[name] for name in roster):
            series["CPC"][local] = sum(series[name][local] for name in roster)
    result_rows = []
    for member in ["CPC", *sorted(roster)]:
        item = reference["printed"][member]
        values = series[member]
        by_value = {}
        for hour, value in values.items():
            by_value.setdefault(value, []).append(hour)
        levels = sorted(by_value, reverse=True)[:2] if len(values) == expected else []
        for index, peak in enumerate(item["peaks"]):
            raw_level = levels[index] if index < len(levels) else None
            raw_hours = sorted(by_value[raw_level]) if raw_level is not None else []
            first = peak["first_local"] if peak else None
            gap = printed_gap(source, member, first, roster) if first else None
            at_first = values.get(first) if first and not gap else None
            if first is None:
                match = "not_printed"
            elif gap:
                match = "native_report_gap"
            elif not start.isoformat() <= first < end.isoformat():
                match = "outside_modeled_window"
            elif at_first is None:
                match = "no_complete_raw_hour"
            else:
                match = "matched"
            matched_utc = ((site_hour(first) - offset).replace(tzinfo=timezone.utc).isoformat()
                           if match == "matched" else None)
            result_rows.append(dict(member=member, rank=index + 1, native_record=item["record"],
                                    native_msu=peak["msu"] if peak else None, native_hour_count=peak["count"] if peak else None,
                                    native_first_printed=peak["printed_hour"] if peak else None, native_first_local=first,
                                    match_status=match, gap_section=gap, matched_raw_utc=matched_utc,
                                    raw_at_native_first_msu=exact(at_first),
                                    raw_minus_native_at_first_msu=exact(at_first - peak["msu"] if at_first is not None else None),
                                    raw_rank_msu=exact(raw_level), raw_rank_hour_count=len(raw_hours) if raw_hours else None,
                                    raw_rank_first_local=raw_hours[0] if raw_hours else None,
                                    raw_rank_hours_local=raw_hours, raw_complete_hours=len(values), modeled_hours=expected))
    return dict(schema="workbench-native-scrt-n5-v1", cpc=cpc, basis=BASIS, source=source,
                utc_start=utc_start.isoformat(), utc_end_exclusive=utc_end.isoformat(),
                recorded_offset_seconds=(offset // timedelta(seconds=1)) if observed else None,
                rows=result_rows)


def json_bytes(report):
    return (json.dumps(report, indent=2) + "\n").encode()


def csv_bytes(report):
    columns = (*report["rows"][0].keys(), "cpc", "usage_month", "model_start_local", "model_end_local_exclusive")
    source = report["source"]
    context = [report["cpc"], source["usage_month"], *source["model_period"].values()]
    return (csv_line(columns) + "".join(csv_line([json.dumps(x) if isinstance(x, list) else x
                                                  for x in row.values()] + context)
                                       for row in report["rows"])).encode("utf-8-sig")
