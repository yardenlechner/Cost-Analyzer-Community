"""Private local validation. The analyzer ZIP exists only inside a temporary directory."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile

import cost_analyzer
import exclude89
import monthly
import monthly_reference as reconciliation
import smf70
from usage_period import Policy
import validation_capture


# Each entry supplies the implementation to inspect and a concrete follow-up.
GUIDE = {
    "MODEL_BUILD": ("cost_analyzer.build", "Check the model, map and activity against the selected RDW files."),
    "MODEL_COVERAGE": ("analyze.run / usage_period.Policy", "Supply all expected intervals and product activity for the usage period."),
    "REGISTRATION_MAPPING": ("licensing.derive_activity", "Check 89-1 SID/system pairs against registration_systems and the 70-1 writer map."),
    "HOURLY_TOTALS": ("analyze.run / exclude89", "Check active LPARs, EXCLUDE89 and component means at the indicated hour."),
    "MONTHLY_PEAKS": ("monthly.build", "Review eligible hours and all tied times within each site-local usage period."),
    "HOURLY_LAC": ("smf70.iter_samples / analyze.run", "Check 70-1 measurement starts, interval length and reported SMF70LAC."),
    "R4HA_REBUILD": ("smf70.parse_record", "Obtain independent consumption history including the preceding four-hour window."),
    "EXTERNAL_REFERENCE": ("VALIDATION.md", "Review independent evidence for the same site, roster and hours."),
    "SCRT_REFERENCE": ("RESULT-CHECKS.md", "Compare native SCRT evidence with identical inputs, policy and usage period independently."),
    "MONTHLY_REFERENCE": ("monthly_reference.compare", "Check scope, basis, LPARs and hourly values against MONTHLY-REFERENCE.md."),
}
CODES = tuple(GUIDE)


def _check(code, status, detail):
    source, action = GUIDE[code]
    return dict(code=code, status=status, detail=detail, action=action,
                source=source + " / test_validation_engine.py")


def _measurements(inputs, mapping, model):
    """Read reported LAC again, independently of the analyzer's interval CSV."""
    identities = smf70.read_mapping(mapping) if mapping else None
    writers = dict(identities or {})
    samples = defaultdict(dict)
    start, end = (datetime.fromisoformat(model[k]) for k in ("start", "end"))
    for path in inputs:
        with smf70.open_capture(path) as stream:
            for sample in smf70.iter_samples(stream, identities):
                # The capture scan has already rejected conflicting bindings for one SID.
                writers[sample.sid] = sample.cpc, sample.lpar
                if start <= sample.start < end:
                    key = (sample.cpc, sample.lpar, sample.start.replace(minute=0).isoformat())
                    samples[key][sample.start.minute] = sample.r4ha
    return samples, writers


def _lac(samples, model, hours):
    minutes = set(range(0, 60, model["interval_minutes"]))
    checked = skipped = 0
    for row in hours:
        for lpar in model["cpcs"][row["cpc"]]:
            key = row["cpc"], lpar, row["hour"]
            values = samples.get(key, {})
            actual = row["lpar_means"].get(lpar)
            if values.keys() != minutes:
                if actual is not None:
                    return _check("HOURLY_LAC", "FAIL", f"Mean reported for incomplete {key}.")
                skipped += 1
                continue
            expected = Decimal(sum(values.values())) / len(minutes)
            if actual is None or Decimal(actual) != expected:
                return _check("HOURLY_LAC", "FAIL", f"{key}: expected {expected}, got {actual}.")
            checked += 1
    status = "NOT_TESTED" if not checked else "WARNING" if skipped else "PASS"
    return _check("HOURLY_LAC", status,
                  f"{checked} LPAR-hour means verified from reported LAC with the same decoder, {skipped} incomplete.")


def _registration(counts, model, writers):
    evidence = counts.get("licensing_evidence")
    if not evidence or not counts["registrations"] or not model.get("registration_systems"):
        return _check("REGISTRATION_MAPPING", "NOT_TESTED", "No paired registration evidence and automatic activity model.")
    unverified = 0
    for row in model["registration_systems"]:
        sid = row["sid"]
        if sid not in writers:
            unverified += 1
        elif writers[sid] != (row["cpc"], row["lpar"]):
            return _check("REGISTRATION_MAPPING", "FAIL",
                          f"Writer and registration targets disagree for SID {sid}. Product results withheld.")
    missed, unknown = evidence["unmapped_evidence_rows"], evidence["unknown"]
    return _check("REGISTRATION_MAPPING", "WARNING" if missed or unknown or unverified else "PASS",
                  f"{counts['registrations']} evidence rows, {missed} unmapped, {unknown} unknown LPAR/product hours, "
                  f"{unverified} registration targets without writer bindings.")


def _audit(result, model, metrics):
    """Construct eligible totals from components, then rank without monthly.ranked."""
    policy = Policy(model)
    rules = exclude89.Rules(model)
    series = defaultdict(dict)
    total = incomplete = unknown = excluded = 0
    mismatch = None
    for row in result["hours"]:
        cpc, hour = row["cpc"], row["hour"]
        usage = policy.key(hour)
        means = row["lpar_means"]
        if not row["complete"]:
            incomplete += 1
            continue
        series[usage, cpc, None][hour] = sum(Decimal(x) for x in means.values())
        for product in model.get("products", {}):
            decision = row.get("product_exclusions", {}).get(product, {})
            actual = row["product_means"].get(product)
            active = row["active_product_lpars"].get(product)
            if active is None:
                unknown += 1
                if actual is not None:
                    mismatch = f"{cpc}/{product} {hour}: total without known activity."
                continue
            matches = rules.matches(cpc, product, datetime.fromisoformat(hour))
            withheld = set().union(*matches.values())
            members = sorted(set(active) - withheld)
            if not members and (active or withheld == set(model["cpcs"][cpc])):
                excluded += 1
                if actual is not None or decision.get("status") != "excluded":
                    mismatch = f"{cpc}/{product} {hour}: expected exclusion, got {actual}."
                continue
            if decision.get("eligible_lpars", active) != members:
                mismatch = f"{cpc}/{product} {hour}: expected eligible LPARs {members}."
            expected = sum((Decimal(means[l]) for l in members), Decimal(0))
            if actual is None or Decimal(actual) != expected:
                mismatch = f"{cpc}/{product} {hour}: components sum to {expected}, got {actual}."
            series[usage, cpc, product][hour] = expected
            total += 1
    yield _check("HOURLY_TOTALS", "FAIL" if mismatch else "PASS" if total else "NOT_TESTED",
                 mismatch or f"{total} eligible product-hour sums checked, {excluded} excluded, {unknown} unknown.")
    peaks = metrics["peaks"] = []
    outside = 0
    mismatch = None
    for month in monthly.build(result, model):
        for row in month["rows"]:
            key = month["usage"], row["cpc"], row["product"]
            if row["product"] is None:
                outside += row["outside_model"]
            values = series.pop(key, {})
            peak = max(values.values(), default=None)
            tied = sorted(t for t, v in values.items() if v == peak)
            levels = row["levels"]
            if (row["observed"] != len(values) or bool(values) != bool(levels)
                    or levels and (Decimal(levels[0][0]) != peak or levels[0][1] != tied)):
                mismatch = f"{key}: expected {peak} at {tied}, got {levels[:1]}."
            if peak is not None:
                peaks.append(dict(usage=key[0], cpc=key[1], product=key[2], peak_msu=str(peak), hours=tied))
    if series:
        mismatch = f"Missing monthly series for {next(iter(series))}."
    partial = outside or incomplete or unknown
    yield _check("MODEL_COVERAGE", "WARNING" if partial else "PASS",
                 f"{'Partial' if partial else 'Complete'} usage period coverage. {outside} CPC-hours outside model, "
                 f"{incomplete} incomplete CPC-hours, {unknown} unknown product-hours, {excluded} excluded.")
    summary = ", ".join(f"{p['usage']} {p['cpc']}/{p['product'] or 'all LPARs'} {p['peak_msu']} MSU"
                        for p in peaks[:10])
    yield _check("MONTHLY_PEAKS", "FAIL" if mismatch else "PASS" if peaks else "NOT_TESTED",
                 mismatch or f"{len(peaks)} observed series checked including ties. First peaks: {summary or 'none'}.")


def _reference(result, model, path):
    comparison = reconciliation.compare(result, model, path.read_bytes())
    counts = comparison["counts"]
    status = "FAIL" if counts["differences"] else "PASS" if comparison["assessment"] == "full_period_match" else "WARNING"
    scope = comparison["scope"]
    detail = (f"{scope['usage_month']} {scope['cpc']}/{scope['product']} {comparison['assessment']}. "
              f"{counts['compared_values']} values compared, {counts['differences']} differences. "
              "Normalized input only. Source provenance is unverified.")
    for row in comparison["hours"]:
        if row["status"] in reconciliation.PROBLEMS:
            detail += f" {row['hour']} {row['status']}: {row['workbench']} vs {row['reference']}."
            break
    return _check("MONTHLY_REFERENCE", status, detail)


def _build(inputs, model, mapping, activity, reference, metrics):
    stage = "MODEL_BUILD"
    try:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "validation.zip"
            counts = cost_analyzer.build(inputs, output, model, mapping, activity, show_prices=False)
            with ZipFile(output) as archive:
                result = json.loads(archive.read("capacity.json"))
        config = json.loads(model.read_bytes())
        metrics.update(intervals=counts["intervals"], registrations=counts["registrations"])
        yield _check(stage, "PASS", f"{counts['intervals']} intervals, {counts['registrations']} registration rows.")
        stage = "HOURLY_LAC"
        samples, writers = _measurements(inputs, mapping, config)
        yield _lac(samples, config, result["hours"])
        del samples
        stage = "REGISTRATION_MAPPING"
        registration = _registration(counts, config, writers)
        yield registration
        if registration["status"] == "FAIL":
            return
        stage = "MODEL_COVERAGE"
        yield from _audit(result, config, metrics)
        if reference:
            stage = "MONTHLY_REFERENCE"
            yield _reference(result, config, reference)
    except Exception as exc:
        # Convert library and input errors into a failed local diagnostic, never a partial success.
        yield _check(stage, "FAIL", f"{type(exc).__name__}: {exc}")


def run(inputs, model=None, mapping=None, activity=None, monthly_reference=None, *, full=True):
    start = perf_counter()
    paths = [Path(p) for p in inputs]
    mapping = Path(mapping) if mapping else None
    report = validation_capture.scan(paths, mapping)
    checks, metrics = report["checks"], report["metrics"]
    skipped = "A prerequisite failed."
    results = {}
    if not any(c["status"] == "FAIL" for c in checks):
        if not full or not model:
            skipped = "Capture scan only." if not full else "No model supplied."
        else:
            results = {item["code"]: item for item in _build(
                paths, Path(model), mapping, Path(activity) if activity else None,
                Path(monthly_reference) if monthly_reference else None, metrics)}
    reasons = {
        "R4HA_REBUILD": "Reported SMF70LAC does not establish an independent rolling four-hour reconstruction.",
        "EXTERNAL_REFERENCE": "Independent site evidence requires separate review.",
        "SCRT_REFERENCE": "No native SCRT comparison.",
    }
    if not monthly_reference:
        reasons["MONTHLY_REFERENCE"] = "No normalized hourly reference supplied."
    for code in CODES:
        checks.append(results.get(code) or _check(code, "NOT_TESTED", reasons.get(code, skipped)))
    metrics["seconds"] = round(perf_counter() - start, 6)
    return dict(checks=checks, metrics=metrics)
