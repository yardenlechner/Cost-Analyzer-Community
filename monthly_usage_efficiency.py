"""Compare captured effective GP with same-scope, concurrent raw LAC by usage month."""
from collections import Counter, defaultdict
import csv
from datetime import timedelta
from fractions import Fraction
from io import StringIO
import re

from cost_tables import check_month
from tfp_production_plan import exact
from usage_period import Policy

BASIS = ("Observed shared-GP effective dispatch divided by nominal site hours, against the coincident raw "
         "R4HA of the same fixed CPC/LPAR roster. Local usage evidence, not BMC contract efficiency or billing.")
NUMERATOR = ("Sum of accepted RMF 70-1 GP dispatch quantities in MSU divided by the number of nominal included hours. "
             "Subsecond-short intervals contribute their measured quantity only.")
DENOMINATOR = ("Maximum simultaneous CPC sum of each writer's validated raw hourly mean SMF70LAC (MSU/h). "
               "Already rolling; no additional averaging, reductions or licensed adjustments.")
COVERAGE = ("Every roster member needs all scheduled slots, each less than one second away from nominal duration, "
            "with aligned clock and writer evidence. A single captured interval cannot cover a partial writer hour.")
CSV_FIELDS = (
    "usage_month", "billing_month", "cpc", "physical_cpc", "roster_lpars", "usage_period",
    "period_start", "period_end_exclusive", "utc_offset_site_minus_utc_seconds",
    "expected_hours", "modeled_hours", "outside_model_hours", "dispatch_hours", "raw_r4ha_hours", "paired_hours",
    "status", "scope_issues", "monthly_average_dispatch_msu_per_hour", "monthly_peak_raw_r4ha_msu_per_hour",
    "monthly_peak_hours_local", "monthly_ratio", "monthly_ratio_above_one",
    "paired_sample_basis", "paired_sample_average_dispatch_msu_per_hour", "paired_sample_peak_raw_r4ha_msu_per_hour",
    "paired_sample_peak_hours_local", "paired_sample_ratio", "paired_sample_ratio_above_one"
)


def hour_evidence(local, members):
    """A CPC-hour is comparative only if all writers are physically distinct and concurrent."""
    reasons = []
    utc = {item["utc"] for _, item in members}
    writers = [item["writer"] for _, item in members]
    if None in utc:
        reasons.append("missing_or_unverified_writer_clock")
    if len(utc - {None}) > 1:
        reasons.append("writers_not_simultaneous")
    if None in writers:
        reasons.append("missing_or_unverified_writer_identity")
    identified = [slot for slot in writers if slot is not None]
    if len({machine for machine, _ in identified}) > 1:
        reasons.append("conflicting_physical_cpcs")
    if len(set(identified)) != len(identified):
        reasons.append("duplicate_physical_partition")
    if any(item["raw"] is None for _, item in members):
        reasons.append("raw_r4ha_unavailable")
    if any(item["consumed"] is None for _, item in members):
        reasons.append("effective_gp_dispatch_unavailable")
    comparable = not any(reason in (
        "missing_or_unverified_writer_clock", "writers_not_simultaneous", "missing_or_unverified_writer_identity",
        "conflicting_physical_cpcs", "duplicate_physical_partition") for reason in reasons)
    raw = (sum((item["raw"] for _, item in members), Fraction())
           if comparable and "raw_r4ha_unavailable" not in reasons else None)
    consumed = (sum((item["consumed"] for _, item in members), Fraction())
                if comparable and "effective_gp_dispatch_unavailable" not in reasons else None)
    return dict(hour_local=local.isoformat(), hour_utc=next(iter(utc)).isoformat() if comparable else None,
                consumed=consumed, raw=raw, reasons=reasons, contributors=[
                    dict(lpar=name, physical_cpc=item["writer"][0] if item["writer"] else None,
                         physical_partition=item["writer"][1] if item["writer"] else None,
                         native_partition_candidates=sorted(item["names"]),
                         hour_utc=item["utc"].isoformat() if item["utc"] else None,
                         dispatch_consumed_msu=exact(item["consumed"]), raw_r4ha_msu_per_hour=exact(item["raw"]),
                         documented_intervals=item["documented_intervals"], expected_intervals=item["expected_intervals"],
                         issues=item["issues"])
                    for name, item in members])


def peak(hours):
    if not hours:
        return None, []
    maximum = max(row["raw"] for row in hours)
    return maximum, [row["hour_local"] for row in hours if row["raw"] == maximum]


def metrics(ordered, expected, scope_issues):
    raw_hours = [row for row in ordered if row["raw"] is not None]
    gp_hours = [row for row in ordered if row["consumed"] is not None]
    pairs = [row for row in raw_hours if row["consumed"] is not None]
    full_avg = full_peak = ratio = paired_avg = paired_peak = paired_ratio = None
    full_peaks, paired_peaks = [], []
    sample_basis = "unavailable"
    if scope_issues:
        status = "unverified_month_scope"
    else:
        if len(gp_hours) == expected:
            full_avg = sum(row["consumed"] for row in gp_hours) / expected
        if len(raw_hours) == expected:
            full_peak, full_peaks = peak(raw_hours)
        if full_avg is None or full_peak is None:
            status = "incomplete_coverage"
        elif not full_peak:
            status = "zero_raw_peak"
        else:
            status = "complete"
            ratio = full_avg / full_peak
        if pairs:
            paired_avg = sum(row["consumed"] for row in pairs) / len(pairs)
            paired_peak, paired_peaks = peak(pairs)
            if paired_peak:
                paired_ratio = paired_avg / paired_peak
            sample_basis = "same_as_full_month" if len(pairs) == expected else "paired_hours_only"
    return dict(dispatch_hours=len(gp_hours), raw_r4ha_hours=len(raw_hours), paired_hours=len(pairs),
                status=status, monthly_average_dispatch_msu_per_hour=exact(full_avg),
                monthly_peak_raw_r4ha_msu_per_hour=exact(full_peak), monthly_peak_hours_local=full_peaks,
                monthly_ratio=exact(ratio), monthly_ratio_above_one=None if ratio is None else ratio > 1,
                paired_sample_basis=sample_basis, paired_sample_average_dispatch_msu_per_hour=exact(paired_avg),
                paired_sample_peak_raw_r4ha_msu_per_hour=exact(paired_peak), paired_sample_peak_hours_local=paired_peaks,
                paired_sample_ratio=exact(paired_ratio),
                paired_sample_ratio_above_one=None if paired_ratio is None else paired_ratio > 1)


def build(model, evidence):
    """Group the hourly engine's private evidence with the ordinary usage-period policy."""
    policy = Policy(model)
    billing = model.get("billing_months", {})
    if not isinstance(billing, dict):
        raise ValueError("billing_months must map usage months to billing months")
    for used, invoiced in billing.items():
        check_month(used)
        check_month(invoiced)
    hours = defaultdict(lambda: defaultdict(dict))
    physical_aliases = defaultdict(set)
    for (cpc, lpar, local), row in evidence.items():
        usage = policy.key(local.isoformat())
        hours[usage, cpc][local][lpar] = row
        for machine, _ in row["slots"]:
            physical_aliases[usage, machine].add(cpc)

    rows = []
    for (usage, cpc), by_local in sorted(hours.items()):
        window = policy.window(usage)
        roster = sorted(model["cpcs"][cpc])
        offsets = set()
        slots_by_member, names_by_member = defaultdict(set), defaultdict(set)
        series = []
        for local, writers in sorted(by_local.items()):
            if set(writers) != set(roster):
                raise ValueError("usage efficiency requires the modeled LPAR grid, including unavailable hours")
            for name, item in writers.items():
                offsets.update(item["offsets"])
                slots_by_member[name].update(item["slots"])
                names_by_member[name].update(item["names"])
            series.append(hour_evidence(local, [(name, writers[name]) for name in roster]))

        machines = {machine for slots in slots_by_member.values() for machine, _ in slots}
        occurrences = Counter(slot for slots in slots_by_member.values() for slot in slots)
        name_occurrences = Counter(name for names in names_by_member.values() for name in names)
        issues = []
        if len(machines) > 1:
            issues.append("physical_cpc_changed_or_conflicts")
        if len(offsets) > 1:
            issues.append("site_utc_offset_changed_or_conflicts")
        if any(len(slots) > 1 for slots in slots_by_member.values()):
            issues.append("physical_partition_changed")
        if any(len(names) > 1 for names in names_by_member.values()):
            issues.append("native_partition_name_changed")
        if any(count > 1 for count in occurrences.values()) or any(count > 1 for count in name_occurrences.values()):
            issues.append("physical_partition_has_multiple_lpar_aliases")
        if any(len(physical_aliases[usage, machine]) > 1 for machine in machines):
            issues.append("physical_cpc_has_multiple_cpc_aliases")
        if not machines:
            issues.append("no_verified_physical_cpc")
        if not offsets:
            issues.append("no_observed_site_utc_offset")
        site_offset = None
        if len(offsets) == 1:
            micros = next(iter(offsets)) // timedelta(microseconds=1)
            site_offset = micros // 1_000_000 if micros % 1_000_000 == 0 else exact(Fraction(micros, 1_000_000))
        summary = metrics(series, window.expected, issues)
        audit = [dict(**{key: value for key, value in row.items() if key not in {"consumed", "raw"}},
                      dispatch_consumed_msu=exact(row["consumed"]), raw_r4ha_msu_per_hour=exact(row["raw"])) for row in series]
        rows.append(dict(usage_month=usage,billing_month=billing.get(usage),cpc=cpc,
                         physical_cpc=next(iter(machines)) if len(machines) == 1 else None,
                         roster_lpars=roster, utc_offset_site_minus_utc_seconds=site_offset,
                         **window.metadata(),modeled_hours=len(series),outside_model_hours=window.expected-len(series),
                         scope_issues=issues, **summary, hours=audit))
    return dict(basis=BASIS,numerator_basis=NUMERATOR,denominator_basis=DENOMINATOR,coverage_basis=COVERAGE,rows=rows)


def csv_bytes(report):
    stream = StringIO(newline="")
    output = csv.writer(stream)
    output.writerow(CSV_FIELDS)
    for row in report["rows"]:
        cells = []
        for field in CSV_FIELDS:
            cell = row[field]
            if isinstance(cell, list):
                cell = " · ".join(cell)
            if field in {"cpc", "roster_lpars"} and re.match(r"^[\s\ufeff]*[=+@-]",cell):
                cell = "'" + cell
            cells.append(cell)
        output.writerow(cells)
    return stream.getvalue().encode("utf-8-sig")
