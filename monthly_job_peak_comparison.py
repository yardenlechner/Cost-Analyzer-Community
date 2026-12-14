"""Compare measured SMF 30 counters in two ordinary monthly product peak windows."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
import json

from exclude89 import eligible_members
from monthly import build as monthly_build
from hourly_msu import scope_native_conflict
from mvm import csv_line
import peak_jobs
from usage_period import Policy, site_hour

SCHEMA = "workbench-monthly-job-peak-comparison-v1"
REPORT = "monthly-job-peak-comparison"
HOUR = timedelta(hours=1)
SIDES = ("reference", "compared")
COUNTERS = ("cpt_seconds", "cps_seconds", "cpt_plus_cps_seconds")
BASIS = ("Recorded SMF 30-2/3 CPT and CPS seconds on the LPARs eligible at each selected product endpoint. "
         "These are observations, not complete job capture, product CPU, MSU or cost. Runs are not joined across months.")


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=True, indent=2) + "\n").encode()


def read_selection(data, model):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate JSON key in monthly Job/STC selection")
        return result

    source = json.loads(data, object_pairs_hook=unique)
    required = {"schema", "cpc", "product", *(f"{role}_usage_month" for role in SIDES)}
    optional = {f"{role}_peak_hour" for role in SIDES}
    if (not isinstance(source, dict) or not required <= source.keys() <= required | optional
            or source["schema"] != SCHEMA):
        raise ValueError(f"monthly Job/STC selection requires {SCHEMA}, CPC, product and two usage months")
    for field, choices in (("cpc", model["cpcs"]), ("product", model.get("products", {}))):
        if not isinstance(source[field], str) or source[field] not in choices:
            raise ValueError(f"monthly Job/STC selection requires an exact modeled {field}")
    policy = Policy(model)
    for role in SIDES:
        policy.window(source[role + "_usage_month"])
        if role + "_peak_hour" in source:
            source[role + "_peak_hour"] = site_hour(source[role + "_peak_hour"]).isoformat()
    if source["reference_usage_month"] == source["compared_usage_month"]:
        raise ValueError("monthly Job/STC comparison requires two distinct usage months")
    return source


def select_windows(selection, model, result):
    """Bind the requested endpoints to the ordinary monthly peak and eligibility rule."""
    cpc, product = selection["cpc"], selection["product"]
    months = {month["usage"]: month for month in monthly_build(result, model)}
    points = {hour["hour"]: hour for hour in result["hours"] if hour["cpc"] == cpc}
    for role in SIDES:
        usage = selection[role + "_usage_month"]
        if usage not in months:
            raise ValueError(f"monthly Job/STC usage month {usage!r} is outside the modeled capacity grid")
        month = months[usage]
        row = next(row for row in month["rows"] if (row["cpc"], row["product"]) == (cpc, product))
        peak, ties = row["levels"][0] if row["levels"] else (None, [])
        explicit = selection.get(role + "_peak_hour")
        if explicit is not None and explicit not in ties:
            raise ValueError(f"{role} Job/STC peak hour must be one of {usage}'s actual tied maximum occurrences")
        endpoint = explicit or (ties[0] if ties else None)
        span = [(site_hour(endpoint) - i * HOUR).isoformat() for i in (3, 2, 1, 0)] if endpoint else []
        members = eligible_members(points[endpoint], product) if endpoint else None
        excluded = row.get("excluded", 0)
        yield dict(role=role, usage_month=usage, billing_month=month["billing"], usage_period=month["usage_period"],
                   period_start=month["period_start"], period_end_exclusive=month["period_end_exclusive"],
                   selected_peak_hour=endpoint, tied_peak_hours=ties, peak_msu=peak,
                   peak_basis="modeled_exclude89" if result.get("exclude89") else "ordinary_raw_lac",
                   mvm_version=row.get("mvm_version", False),
                   eligible_lpars=sorted(members) if members is not None else None,
                   usage_complete=row["observed"] + excluded == row["expected"],
                   month_coverage={key: row.get(key, 0) for key in ("observed", "expected", "outside_model",
                                                                   "missing_capacity", "unknown_activity", "excluded")},
                   window_start_local=span[0] if span else None,
                   window_end_exclusive_local=(site_hour(endpoint) + HOUR).isoformat() if endpoint else None,
                   hours=span, outside_model_hours=[hour for hour in span if hour not in points])


def collect(window, cpc, jobs_source, identity, writers):
    eligible = window["eligible_lpars"] or []
    available = set(eligible) & {lpar for machine, lpar in identity.values() if machine == cpc}
    accounting = (peak_jobs.build(jobs_source, identity, cpc, site_hour(window["selected_peak_hour"]),
                                  lpars=available, measurement_evidence=True) if available else None)
    mapped = accounting["_measurement_evidence"] if accounting else {}
    quality = accounting["quality"] if accounting else {}
    window["unassigned"] = quality.get("unassigned", {})
    window["exact_duplicate_rows"] = quality.get("exact_duplicate_rows", 0)
    window["prorated_rows"] = quality.get("prorated_rows", 0)
    window["run_hours"] = []
    for run in accounting["jobs"] if accounting else ():
        identity_fields = {key: run[key] for key in ("lpar", "sid", "job", "jes_id", "reader_start_local")}
        for i, observed in enumerate(run["by_hour"]):
            if observed["conversion_issues"] == ["no_observed_intervals"]:
                continue
            window["run_hours"].append(dict(**identity_fields, relative_hour=i,
                hour_local=window["hours"][i], cpt_seconds=observed["cpt_seconds"], cps_seconds=observed["srb_seconds"],
                cpt_plus_cps_seconds=observed["observed_cpt_plus_cps_seconds"],
                timers_complete="missing_cpt_or_cps" not in observed["conversion_issues"]))
    window["run_hours"].sort(key=lambda row: tuple(row[key] for key in
                                  ("lpar", "sid", "job", "jes_id", "reader_start_local", "relative_hour")))
    window["cells"] = []
    offsets, observed_writers = set(), defaultdict(set)
    partition_values = {}
    for lpar in eligible:
        observations = [[], []]
        supported = True
        for i, hour in enumerate(window["hours"]):
            cell, count, parts = mapped.get((lpar, i), (peak_jobs.empty_cells(), 0, set()))
            writer = writers.get((cpc, lpar, hour))
            seconds, issues = peak_jobs.measurement_cell(cell, count, parts, writer, window["window_start_local"], hour)
            if hour in window["outside_model_hours"]:
                issues.append("outside_modeled_hours")
            if lpar not in available:
                issues.append("lpar_has_no_smf30_sid_mapping")
            values = [peak_jobs.text_number(value) if value is not None else None for value in seconds]
            combined = peak_jobs.text_number(sum(seconds)) if count and all(n == count for _, n in cell) else None
            if writer:
                utc, names = writer
                offsets.add(site_hour(hour) - utc.replace(tzinfo=None))
                observed_writers[lpar].add(names)
            for values_seen, value in zip(observations, seconds):
                if value is not None:
                    values_seen.append(value)
            supported = supported and not issues
            window["cells"].append(dict(lpar=lpar, relative_hour=i, hour_local=hour,
                hour_utc=writer[0].isoformat() if writer else None,
                rmf_writer=dict(zip(("sysplex", "system", "sid"), writer[1])) if writer else None,
                interval_fragments=count, cpt_observations=cell[0][1], cps_observations=cell[1][1],
                cpt_seconds=values[0], cps_seconds=values[1], cpt_plus_cps_seconds=combined, issues=issues))
        window_total = [sum(totals, Fraction()) if totals else None for totals in observations]
        partition_values[lpar] = (window_total, supported)
    return partition_values, offsets, observed_writers


def evaluate(selection, model, windows, evidence, jobs_source, identity, writers):
    """Produce comparable observed deltas only for adequately bound four-hour windows."""
    cpc = selection["cpc"]
    before, after = windows
    sides = [collect(window, cpc, jobs_source, identity, writers) for window in windows]
    reasons = []
    if any(not window["usage_complete"] for window in windows):
        reasons.append("Incomplete ordinary usage-month evidence")
    if any(not window["selected_peak_hour"] for window in windows):
        reasons.append("No observed product peak in one or both months")
    if not before["eligible_lpars"] or not after["eligible_lpars"]:
        reasons.append("No validated eligible LPARs at one or both endpoints")
    elif before["eligible_lpars"] != after["eligible_lpars"]:
        reasons.append("Different eligible LPARs at the selected endpoints")
    if set(before["hours"]) & set(after["hours"]):
        reasons.append("The selected local Job/STC windows overlap")
    if any(window["outside_model_hours"] for window in windows):
        reasons.append("At least one four-hour window extends outside the modeled hours")
    clock_intervals = []
    for window, (_, offsets, _) in zip(windows, sides):
        if len(offsets) > 1:
            reasons.append(f"Changing or conflicting RMF writer UTC offsets within the {window['role']} window")
        if len(offsets) == 1 and window["hours"]:
            offset = next(iter(offsets))
            clock_intervals.append((site_hour(window["window_start_local"]) - offset,
                                    site_hour(window["window_end_exclusive_local"]) - offset))
    if len(clock_intervals) == 2:
        (a, b), (c, d) = clock_intervals
        if a < d and c < b and not set(before["hours"]) & set(after["hours"]):
            reasons.append("The selected UTC Job/STC windows overlap")
    lpars = set(before["eligible_lpars"] or ()) | set(after["eligible_lpars"] or ())
    policy = Policy(model)
    months = {window["usage_month"] for window in windows} | {policy.key(h) for window in windows for h in window["hours"]}
    if any(usage in months and source_cpc == cpc and hours
           for usage, source_cpc, hours in evidence.get("clock_conflicts", ())):
        reasons.append("Conflicting recorded RMF clocks in the selected CPC usage scope")
    if scope_native_conflict(evidence, cpc, lpars, months):
        reasons.append("Conflicting recorded native CPC/LPAR identity")
    if any(set(window["unassigned"]) - {"missing_run_identity"} for window in windows):
        reasons.append("Unmapped intervals prevent confirming the captured scope in a window")
    rows = []
    for lpar in sorted(lpars):
        partitions = [measures.get(lpar, ([None, None], False)) for measures, _, _ in sides]
        before_writers, after_writers = [writer_set.get(lpar, set()) for _, _, writer_set in sides]
        row_reasons = list(reasons)
        if len(before_writers | after_writers) > 1:
            row_reasons.append("Different recorded RMF writer identities")
        if not all(complete for _, complete in partitions):
            row_reasons.append("Incomplete or incompatible SMF 30 evidence for this partition's four hours")
        values = []
        for seconds, supported in partitions:
            values.append([*seconds, sum(seconds) if supported else None])
        delta = [b - a for a, b in zip(*values)] if not row_reasons else [None] * len(COUNTERS)
        display = lambda items: dict(zip(COUNTERS, [peak_jobs.text_number(x) if x is not None else None for x in items]))
        rows.append(dict(lpar=lpar, reasons=row_reasons, comparable=not row_reasons,
                         reference=display(values[0]), compared=display(values[1]), change=display(delta)))
    bound = dict(selection)
    for window in windows:
        if window["selected_peak_hour"] is not None:
            bound[window["role"] + "_peak_hour"] = window["selected_peak_hour"]
    return dict(schema=SCHEMA, selection=bound, basis=BASIS, windows=windows, reasons=reasons, partitions=rows)


CSV_COLUMNS = ("record", "cpc", "product", "usage_period", "peak_basis",
               *(f"{role}_{field}" for role in SIDES for field in
                 ("usage_month", "billing_month", "period_start", "period_end_exclusive", "selected_peak_hour",
                  "peak_msu", "window_start_local", "window_end_exclusive_local", "eligible_lpars", "tied_peak_hours",
                  "usage_complete", "month_coverage")),
               "role", "lpar", "relative_hour", "hour_local", "hour_utc", "rmf_writer", "sid", "job", "jes_id",
               "reader_start_local", "interval_fragments", "cpt_observations", "cps_observations", "timers_complete",
               "issues", *COUNTERS, *(f"{side}_{counter}" for side in (*SIDES, "change") for counter in COUNTERS))


def csv_bytes(report):
    before, after = report["windows"]
    context = dict(cpc=report["selection"]["cpc"], product=report["selection"]["product"],
                   usage_period=before["usage_period"], peak_basis=before["peak_basis"])
    for window in before, after:
        role = window["role"]
        context.update({f"{role}_{key}": value for key, value in window.items() if f"{role}_{key}" in CSV_COLUMNS})
    numeric_fields = {*COUNTERS, *(f"{side}_{counter}" for side in (*SIDES, "change") for counter in COUNTERS)}
    def line(kind, row):
        item = dict(context, record=kind, **row)
        def value(key):
            cell = item.get(key)
            if isinstance(cell, (list, dict, bool)):
                return json.dumps(cell, ensure_ascii=True, separators=(",", ":"))
            if cell is not None and key in numeric_fields:
                return Decimal(cell)  # Trusted signed seconds, not operator-supplied formula text.
            return cell
        return csv_line(value(column) for column in CSV_COLUMNS)
    parts = [csv_line(CSV_COLUMNS), line("comparison_scope", {"issues": report["reasons"]})]
    for item in report["partitions"]:
        row = {"lpar": item["lpar"], "issues": item["reasons"]}
        row.update({f"{scope}_{counter}": item[scope][counter] for scope in (*SIDES, "change") for counter in COUNTERS})
        parts.append(line("partition_comparison", row))
    for window in before, after:
        role = window["role"]
        for reason, row in sorted(window["unassigned"].items()):
            parts.append(line("unassigned", dict(role=role, issues=[reason], interval_fragments=row["rows"],
                                                 cpt_seconds=row["cpt_seconds"], cps_seconds=row["srb_seconds"])))
        for row in window["cells"]:
            parts.append(line("partition_hour", dict(role=role, **row)))
        for row in window["run_hours"]:
            parts.append(line("run_hour", dict(role=role, **row)))
    return ("\ufeff" + "".join(parts)).encode()
