"""Compare native E5 MLC tool values to explicitly mapped local product evidence."""
from collections import Counter
from decimal import Decimal
from fractions import Fraction
import json
import re

import exclude89
from historical_peak_reference import label
from mvm import csv_line
from native_scrt_hardware import bind_model_clock, ClockBoundWriterScope, printed_gap, read_scope
from native_scrt_p5 import MLC_HEADER, PRODUCT_ID, heading, integer, only
from scenario import parse_hour
from tfp_production_plan import exact
from usage_period import HOUR, site_hour

TITLE = "Native SCRT E5 product comparison"
IPLA_HEADER = ["IPLA Product Name", "IPLA Product ID", *MLC_HEADER[2:]]
BASIS = ("Native E5 MLC Tool MSUs are SCRT output, not a local licensed calculation. Workbench raw peaks "
         "use coincident hourly mean LAC for the modeled active LPARs. Modeled eligible peaks also honor local "
         "EXCLUDE89 and neither includes imported reductions. E5 has no peak timestamp. A sample difference is "
         "eligible peak minus Tool MSUs, never Customer MSUs, and does not establish whole-month parity or billing.")


def validate_map(raw, model):
    if not isinstance(raw, dict):
        raise ValueError("native SCRT E5 product_map must map each native product ID to one exact modeled product")
    targets, bindings = set(), {}
    for product_id, name in raw.items():
        if not re.fullmatch(PRODUCT_ID, product_id):
            raise ValueError(f"native SCRT E5 product_map has invalid native product ID {product_id!r}")
        label(name, "native SCRT E5 modeled product")
        products = model.get("products", {})
        if name not in products or name in targets:
            raise ValueError(f"native SCRT E5 product_map needs unique, existing modeled products: {name!r}")
        targets.add(name)
        activity = products[name].get("activity")
        if activity is None:
            basis = "site_activity"
        elif isinstance(activity, dict) and activity.get("type") == "no89":
            basis = "no89"
        elif isinstance(activity, dict) and activity.get("type") == "registration89":
            if activity.get("product_ids") != [product_id]:
                raise ValueError(f"native SCRT E5 mapping of {name!r} must match its sole registration89 product ID")
            basis = "registration89"
        else:
            raise ValueError(f"native SCRT E5 mapping of {name!r} has an unsupported activity basis")
        bindings[product_id] = dict(modeled_product=name, activity_basis=basis)
    return bindings


def read_rows(rows, section):
    result = {}
    for record in rows:
        cells = record.fields
        context = f"E5 {section} record {record.number}"
        if not 3 <= len(cells) <= 5 or not cells[0].strip():
            raise ValueError(f"native SCRT {context}: malformed product row")
        name, product_id, tool, customer, comment = [*cells, *[""] * (5 - len(cells))]
        if not (re.fullmatch(PRODUCT_ID, product_id) or section == "IPLA" and product_id == "(All)"):
            raise ValueError(f"native SCRT {context}: unsupported product ID {product_id!r}")
        if product_id in result:
            raise ValueError(f"native SCRT {context}: duplicate product ID {product_id!r}")
        if len(comment) > 255:
            raise ValueError(f"native SCRT {context}: Customer Comments exceed 255 characters")
        result[product_id] = dict(native_record=record.number, native_product_name=name,
            native_tool_msu=integer(tool, context + " Tool MSUs", optional=True),
            customer_msu=integer(customer, context + " Customer MSUs", optional=True),
            customer_comments=comment or None)
    return result


def read_reference(data, scope_bytes, model):
    cpc, report, _, _, source, scope = read_scope(data, scope_bytes, model, "E5", extra_fields=("product_map",))
    bind_model_clock(source, model, "E5")
    bindings = validate_map(scope["product_map"], model)
    rows = report["E5"].rows
    heading(rows, "PRODUCT SUMMARY INFORMATION", "E5")
    mlc = only(rows, lambda row: row == MLC_HEADER, "E5 MLC header")
    ipla = only(rows, lambda row: row == IPLA_HEADER, "E5 IPLA header", optional=True)
    if rows.index(mlc) != 1 or (ipla is not None and rows.index(ipla) <= rows.index(mlc)):
        raise ValueError("unsupported native SCRT E5 table order")
    stop = rows.index(ipla) if ipla is not None else len(rows)
    return dict(cpc=cpc, source=source, bindings=bindings, ipla_header_present=ipla is not None,
                mlc=read_rows(rows[2:stop], "MLC"),
                ipla=read_rows(rows[stop+1:], "IPLA") if ipla is not None else {})


class WriterScope(ClockBoundWriterScope):
    def __init__(self, reference, interval_minutes):
        super().__init__(reference, interval_minutes, "E5")


def rank(values):
    peak = max((value for _, value in values), default=None)
    return (exact(Fraction(peak)) if peak is not None else None,
            [hour for hour, value in values if value == peak])


def product_peaks(hours, product):
    raw, eligible = [], []
    counts = Counter()
    for h, clock_ok in hours:
        if not h["complete"]:
            counts["missing_capacity_hours"] += 1
            continue
        if not clock_ok:
            counts["missing_clock_hours"] += 1
            continue
        active = h["active_product_lpars"].get(product)
        if active is None:
            counts["unknown_activity_hours"] += 1
            continue
        value = h["product_means"].get(product)
        decision = exclude89.for_product(h, product)
        before = decision["raw_product_msu"] if decision else value
        if before is None:
            counts["unknown_activity_hours"] += 1
            continue
        counts["active_hours" if active else "inactive_hours"] += 1
        raw.append((h["hour"], before))
        if value is None:
            counts["fully_excluded_hours"] += 1
        else:
            eligible.append((h["hour"], value))
            if decision and decision["status"] == "partial":
                counts["partly_excluded_hours"] += 1
    peak, peak_hours = rank(raw)
    eligible_peak, eligible_hours = rank(eligible)
    coverage = ("unavailable" if not raw else "partial" if len(raw) != len(hours) else
                "fully_excluded" if not eligible else "known_inactive" if not counts["active_hours"] else "observed")
    return dict(modeled_activity=coverage, raw_peak_msu=peak, raw_peak_times_local=peak_hours,
                eligible_peak_msu=eligible_peak, eligible_peak_times_local=eligible_hours,
                known_raw_hours=len(raw), eligible_hours=len(eligible),
                **{key: counts[key] for key in ("missing_capacity_hours", "missing_clock_hours", "unknown_activity_hours",
                    "fully_excluded_hours", "partly_excluded_hours", "active_hours", "inactive_hours")})


def compare(reference, result, clocks):
    cpc, source = reference["cpc"], reference["source"]
    roster = {name for name, item in source["m5_lpars"].items() if item["sysid"] is not None}
    start, end = (site_hour(x) for x in source["model_period"].values())
    start_utc = parse_hour(source["model_period_utc"]["start"])
    by_hour = {h["hour"]: h for h in result["hours"] if h["cpc"] == cpc}
    hours = []
    local = start
    while local < end:
        h = by_hour[local.isoformat()]
        utc = start_utc + (local - start)
        aligned = all(clocks.get((cpc, lpar, local)) == ((utc,), True, False) for lpar in roster)
        hours.append((h, aligned))
        local += HOUR
    full_span = source["model_period"] == source["m5_cpc"]
    native_gap = any(printed_gap(source, "CPC", h["hour"], roster) for h, _ in hours)
    empty_flags = ("modeled_activity", "raw_peak_msu", "raw_peak_times_local", "eligible_peak_msu",
        "eligible_peak_times_local", "known_raw_hours", "eligible_hours", "missing_capacity_hours", "missing_clock_hours",
        "unknown_activity_hours", "fully_excluded_hours", "partly_excluded_hours", "active_hours", "inactive_hours")
    empty = dict.fromkeys(empty_flags)
    native_fields = ("native_record", "native_product_name", "native_tool_msu", "customer_msu", "customer_comments")
    output = []
    for section, product_ids in (("MLC", [*reference["mlc"], *sorted(reference["bindings"].keys() - reference["mlc"].keys())]),
                                 ("IPLA", reference["ipla"])):
        for product_id in product_ids:
            native = reference[section.lower()].get(product_id)
            binding = reference["bindings"].get(product_id) if section == "MLC" else None
            modeled = product_peaks(hours, binding["modeled_product"]) if binding else empty
            delta = None
            if section == "IPLA":
                status = "ipla_not_compared"
            elif native is None:
                status = "not_printed"
            elif binding is None:
                status = "unmapped"
            elif native["native_tool_msu"] is None:
                status = "no_tool_msu"
            elif not full_span:
                status = "partial_m5_span"
            elif native_gap:
                status = "native_report_gap"
            elif modeled["known_raw_hours"] != len(hours):
                status = "incomplete_modeled_evidence"
            elif modeled["eligible_peak_msu"] is None:
                status = "no_eligible_peak"
            else:
                status = "compared_sample"
                delta = exact(Fraction(modeled["eligible_peak_msu"]) - native["native_tool_msu"])
            output.append(dict(section=section, native_product_id=product_id, **(native or dict.fromkeys(native_fields)),
                **(binding or dict(modeled_product=None, activity_basis=None)), **modeled,
                comparison_status=status, eligible_minus_tool_msu=delta))
    return dict(schema="workbench-native-scrt-e5-v1", cpc=cpc, basis=BASIS, source=source,
                modeled_hours=len(hours), model_matches_m5_span=full_span, reported_gap_in_model=native_gap,
                ipla_header_present=reference["ipla_header_present"], rows=output)


def json_bytes(report):
    return (json.dumps(report, indent=2) + "\n").encode()


def csv_bytes(report):
    columns = ("section", "native_product_id", "native_record", "native_product_name", "native_tool_msu",
        "customer_msu", "customer_comments", "modeled_product", "activity_basis", "modeled_activity", "raw_peak_msu",
        "raw_peak_times_local", "eligible_peak_msu", "eligible_peak_times_local", "known_raw_hours", "eligible_hours",
        "missing_capacity_hours", "missing_clock_hours", "unknown_activity_hours", "fully_excluded_hours",
        "partly_excluded_hours", "active_hours", "inactive_hours", "comparison_status", "eligible_minus_tool_msu")
    context_columns = ("cpc", "usage_month", "model_start_local", "model_end_local_exclusive")
    source = report["source"]
    context = [report["cpc"], source["usage_month"], *source["model_period"].values()]
    def cell(key, value):
        if isinstance(value, list):
            return json.dumps(value,separators=(",",":"))
        if key in {"raw_peak_msu", "eligible_peak_msu", "eligible_minus_tool_msu"} and value is not None:
            return Decimal(value)
        return value
    return (csv_line((*columns,*context_columns)) + "".join(csv_line([cell(k,row[k]) for k in columns] + context)
                                                            for row in report["rows"])).encode("utf-8-sig")
