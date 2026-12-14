"""Put independently observed CPC peaks and supplied projections on explicit billing labels."""
import csv
from fractions import Fraction
from io import StringIO
import re

from cost_tables import check_month
from monthly_usage_efficiency import COVERAGE, DENOMINATOR
from tfp_production_plan import exact
from usage_period import Policy

PROJECTION_FIELDS = ("cpc", "usage_month", "billing_month", "projected_peak_r4ha_msu_per_hour")
CSV_FIELDS = (
    "cpc", "row_kind", "usage_month", "billing_month", "physical_cpc", "roster_lpars", "usage_period",
    "period_start", "period_end_exclusive", "utc_offset_site_minus_utc_seconds",
    "expected_hours", "modeled_hours", "outside_model_hours", "raw_r4ha_hours", "observed_status", "scope_issues",
    "observed_peak_r4ha_msu_per_hour", "observed_peak_hours_local", "observed_peak_hours_utc",
    "partial_sample_peak_r4ha_msu_per_hour", "partial_sample_peak_hours_local", "partial_sample_peak_hours_utc",
    "projected_peak_r4ha_msu_per_hour", "projection_status",
)
BASIS = ("Raw coincident CPC peaks in MSU/h on explicitly mapped billing labels. Usage windows and eligible "
         "writer evidence are unchanged by billing labels. The report does not calculate forecasts, adjustments or charges.")


def billing_map(model):
    mapping = model.get("billing_months", {})
    if not isinstance(mapping, dict):
        raise ValueError("billing_months must map usage months to billing months")
    inverse = {}
    for usage, billing in mapping.items():
        check_month(usage)
        check_month(billing)
        if billing in inverse:
            raise ValueError(f"CPC summary billing month {billing} maps to more than one usage month")
        inverse[billing] = usage
    return dict(sorted(inverse.items()))


def projections(data, model, inverse):
    if data is None:
        return {}
    rows = {}
    with StringIO(data.decode("utf-8-sig"), newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        try:
            headers = reader.fieldnames or []
            if len(headers) != len(PROJECTION_FIELDS) or set(headers) != set(PROJECTION_FIELDS):
                raise ValueError("CPC projections require " + ", ".join(PROJECTION_FIELDS))
            for row in reader:
                where = f"CPC projections CSV line {reader.line_num}"
                if None in row or any(row[key] is None for key in PROJECTION_FIELDS):
                    raise ValueError(f"{where}: incomplete or ambiguous row")
                cpc, usage, billing, amount = (row[key] for key in PROJECTION_FIELDS)
                if cpc not in model["cpcs"]:
                    raise ValueError(f"{where}: CPC must be configured in the model")
                check_month(usage)
                check_month(billing)
                if inverse.get(billing) != usage:
                    raise ValueError(f"{where}: usage and billing months must match the explicit billing_months mapping")
                key = (cpc, billing)
                if key in rows:
                    raise ValueError(f"{where}: duplicate CPC projection for {billing}")
                if len(amount) > 500 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", amount):
                    raise ValueError(f"{where}: projected peak must be a nonnegative plain decimal in MSU/h")
                # Keep the exact supplied decimal, including reported zero and significant fractional digits.
                rows[key] = amount
        except csv.Error as exc:
            raise ValueError(f"CPC projections CSV line {reader.line_num}: malformed CSV") from exc
    return rows


def observation(evidence):
    result = dict(physical_cpc=None, utc_offset_site_minus_utc_seconds=None, modeled_hours=0,
                  raw_r4ha_hours=0, observed_status="outside_capture", scope_issues=[],
                  observed_peak_r4ha_msu_per_hour=None, observed_peak_hours_local=[], observed_peak_hours_utc=[],
                  partial_sample_peak_r4ha_msu_per_hour=None, partial_sample_peak_hours_local=[],
                  partial_sample_peak_hours_utc=[])
    if evidence is None:
        return result
    keys = ("physical_cpc", "utc_offset_site_minus_utc_seconds", "modeled_hours", "raw_r4ha_hours", "scope_issues")
    result.update((key, evidence[key]) for key in keys)
    if evidence["scope_issues"]:
        result["observed_status"] = "unverified_scope"
        return result
    points = [hour for hour in evidence["hours"] if hour["raw_r4ha_msu_per_hour"] is not None]
    if not points:
        result["observed_status"] = "unavailable"
        return result
    measured_full_peak = evidence["monthly_peak_raw_r4ha_msu_per_hour"]
    if measured_full_peak is not None:
        peak = measured_full_peak
        times = set(evidence["monthly_peak_hours_local"])
        picks = [point for point in points if point["hour_local"] in times]
        result["observed_status"] = "complete"
        prefix = "observed"
    else:
        maximum = max(Fraction(point["raw_r4ha_msu_per_hour"]) for point in points)
        peak = exact(maximum)
        picks = [point for point in points if Fraction(point["raw_r4ha_msu_per_hour"]) == maximum]
        result["observed_status"] = "partial"
        prefix = "partial_sample"
    result.update({
        prefix + "_peak_r4ha_msu_per_hour": peak,
        prefix + "_peak_hours_local": [point["hour_local"] for point in picks],
        prefix + "_peak_hours_utc": [point["hour_utc"] for point in picks],
    })
    return result


def build(model, efficiency_report, projection_bytes=None):
    """Share the ordinary monthly denominator and clock/native-scope checks without re-binning it."""
    policy = Policy(model)
    inverse = billing_map(model)
    supplied = projections(projection_bytes, model, inverse)
    captured = {(row["cpc"], row["usage_month"]): row for row in efficiency_report["rows"]}

    def row(cpc, usage, billing):
        window = policy.window(usage)
        measured = observation(captured.get((cpc, usage)))
        projected = supplied.get((cpc, billing))
        return dict(cpc=cpc, row_kind="billing" if billing is not None else "unmapped_usage",
                    usage_month=usage, billing_month=billing, roster_lpars=sorted(model["cpcs"][cpc]),
                    **window.metadata(), outside_model_hours=window.expected-measured["modeled_hours"], **measured,
                    projected_peak_r4ha_msu_per_hour=projected,
                    projection_status="supplied" if projected is not None else "not_supplied")

    rows = []
    for cpc in sorted(model["cpcs"]):
        rows.extend(row(cpc, usage, billing) for billing, usage in inverse.items())
        rows.extend(row(cpc, usage, None) for candidate, usage in sorted(captured)
                    if candidate == cpc and usage not in model.get("billing_months", {}))
    return dict(basis=BASIS, denominator_basis=DENOMINATOR, coverage_basis=COVERAGE, unit="MSU/h",
                cpcs=sorted(model["cpcs"]), rows=rows)


def csv_bytes(report, cpc=None):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(CSV_FIELDS)
    for row in report["rows"]:
        if cpc is not None and cpc != row["cpc"]:
            continue
        cells = []
        for key in CSV_FIELDS:
            value = row[key]
            if isinstance(value, list):
                value = " · ".join(value)
            if key in {"cpc", "roster_lpars"} and re.match(r"^[\s\ufeff]*[=+@-]", value):
                value = "'" + value
            cells.append(value)
        writer.writerow(cells)
    return output.getvalue().encode("utf-8-sig")
