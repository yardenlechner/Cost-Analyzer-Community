"""Reconcile a product/CPC usage-period series with normalized hourly MSU evidence."""
import argparse
from collections import Counter
from decimal import Decimal, localcontext
from hashlib import sha256
from itertools import zip_longest
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import analyze
import exclude89
from monthly import ranked
from usage_period import HOUR, Policy, site_hour

FORMAT = "workbench-hourly-reference-v1"
RAW = "raw_product_r4ha"
ADJUSTED = "exclude89_product_r4ha"
RESOLVED = {"measured", "excluded"}
STATES = RESOLVED | {"unknown", "missing"}
PROBLEMS = {"value_mismatch", "state_mismatch", "membership_mismatch", "extra_reference"}


def unique_object(pairs):
    parsed = {}
    for key, value in pairs:
        if key in parsed:
            raise ValueError(f"duplicate reference JSON key: {key}")
        parsed[key] = value
    return parsed


def fields(data, names, context):
    if not isinstance(data, dict) or data.keys() != set(names.split()):
        raise ValueError(f"{context}: expected exactly {names}")
    return data


def label(value, context):
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f"{context}: expected a nonempty string without surrounding whitespace")
    return value


def local_hour(value, context):
    try:
        if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:00:00", value):
            return site_hour(value)
    except ValueError:
        pass
    raise ValueError(f"{context}: expected a valid site-local whole hour in YYYY-MM-DDTHH:00:00 format")


def hour_grid(start, end):
    return [start + i * HOUR for i in range((end - start) // HOUR)]


def roster(value, context):
    if not isinstance(value, list):
        raise ValueError(f"{context}: expected a list of LPAR names")
    names = [label(v, context) for v in value]
    if len(set(names)) != len(names):
        raise ValueError(f"{context}: duplicate LPAR name")
    return sorted(names)


def read_reference(data):
    ref = fields(json.loads(data, object_pairs_hook=unique_object), "format scope coverage provenance hours", "reference")
    if ref["format"] != FORMAT:
        raise ValueError(f"reference format must be {FORMAT}")
    scope = fields(ref["scope"], "usage_period usage_month cpc product basis lpar_roster", "reference scope")
    for key in ("cpc", "product"):
        label(scope[key], key)
    if scope["basis"] not in (RAW, ADJUSTED):
        raise ValueError("reference basis must identify raw or modeled EXCLUDE89 product R4HA")
    lpars = roster(scope["lpar_roster"], "reference LPAR roster")
    if not lpars:
        raise ValueError("reference LPAR roster is empty")
    window = Policy(scope).window(scope["usage_month"])
    scope = {**scope, "lpar_roster": lpars, **window.metadata()}
    cov = fields(ref["coverage"], "kind start_local end_local_exclusive", "reference coverage")
    start, end = (local_hour(cov[key], key) for key in ("start_local", "end_local_exclusive"))
    if cov["kind"] not in ("sample", "full_period"):
        raise ValueError("reference coverage kind must be sample or full_period")
    if not window.start <= start < end <= window.end:
        raise ValueError("reference comparison bounds must be an increasing range inside the usage period")
    if cov["kind"] == "full_period" and (start, end) != (window.start, window.end):
        raise ValueError("full_period reference coverage must use the exact usage-period bounds")
    provenance = fields(ref["provenance"], "source alignment", "reference provenance")
    for key, value in provenance.items():
        label(value, "reference provenance " + key)
    rows = {}
    if not isinstance(ref["hours"], list):
        raise ValueError("reference hours must be an array")
    for i, entry in enumerate(ref["hours"], 1):
        name = f"reference hour row {i}"
        row = fields(entry, "hour state msu lpars", name)
        hour = local_hour(row["hour"], name)
        if not window.start <= hour < window.end:
            raise ValueError(f"{name}: hour {row['hour']} is outside the declared usage period")
        if hour in rows:
            raise ValueError(f"{name}: duplicate reference hour {row['hour']}")
        state, value, members = row["state"], row["msu"], row["lpars"]
        if not isinstance(state, str) or state not in STATES:
            raise ValueError(f"{name}: invalid hour state")
        if state == "excluded" and scope["basis"] != ADJUSTED:
            raise ValueError(f"{name}: excluded hours require the modeled EXCLUDE89 basis")
        if state == "measured":
            if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,100}(?:\.[0-9]{1,100})?", value):
                raise ValueError(f"{name}: measured MSU must be a nonnegative decimal string")
            members = roster(members, name)
            if set(members) - set(lpars):
                raise ValueError(f"{name}: measured LPAR membership must be inside the declared roster")
            if not members and Decimal(value):
                raise ValueError(f"{name}: nonzero MSU requires eligible LPARs")
        elif value is not None or members is not None:
            raise ValueError(f"{name}: non-measured hours require null MSU and LPAR membership")
        rows[hour] = cell(state, value, members)
    return scope, window, cov, start, end, provenance, rows


def cell(state, msu=None, lpars=None):
    return dict(state=state, msu=msu, lpars=lpars)


def workbench_cell(row, product):
    if row is None:
        return cell("outside_model")
    if not row["complete"]:
        return cell("missing_capacity")
    decision = exclude89.for_product(row, product) or {}
    if decision.get("status") == "excluded":
        return cell("excluded")
    value = row["product_means"].get(product)
    members = exclude89.eligible_members(row, product)
    if value is None or members is None:
        return cell("unknown_activity")
    return cell("measured", format(Decimal(str(value)), "f"), sorted(members))


def compare_cells(observed, reference):
    if reference["state"] == "absent":
        return "missing_reference", None
    if observed["state"] == reference["state"] == "excluded":
        return "excluded_match", None
    if observed["state"] != "measured" or reference["state"] != "measured":
        if (observed["state"] in RESOLVED) != (reference["state"] in RESOLVED) or (
                observed["state"] in RESOLVED and observed["state"] != reference["state"]):
            return "state_mismatch", None
        return "unresolved_coverage", None
    if observed["lpars"] != reference["lpars"]:
        return "membership_mismatch", None
    left, right = Decimal(observed["msu"]), Decimal(reference["msu"])
    if left == right:
        return "value_match", "0"
    with localcontext() as context:
        # Preserve all significant places of both operands, including a borrow.
        context.prec = max(left.adjusted(), right.adjusted()) - min(
            left.as_tuple().exponent, right.as_tuple().exponent) + 3
        return "value_mismatch", format(left - right, "f")


def compare(result, model, data):
    scope, window, coverage, start, end, provenance, reference = read_reference(data)
    cpc, product = scope["cpc"], scope["product"]
    if Policy(model).mode != window.basis:
        raise ValueError("reference usage-period basis does not match the model")
    if cpc not in model["cpcs"] or product not in model.get("products", {}):
        raise ValueError("reference CPC and product must exactly match the model")
    if scope["lpar_roster"] != sorted(model["cpcs"][cpc]):
        raise ValueError("reference CPC LPAR roster does not match the model")
    month_hours = hour_grid(window.start, window.end)
    rules = exclude89.Rules(model)
    expected_range = hour_grid(start, end)
    expected_basis = ADJUSTED if any(rules.matches(cpc, product, h) for h in expected_range) else RAW
    if scope["basis"] != expected_basis:
        raise ValueError(f"reference product MSU basis does not match this model scope (expected {expected_basis})")

    observations = {}
    for row in result["hours"]:
        if row["cpc"] != cpc:
            continue
        instant = site_hour(row["hour"])
        if window.start <= instant < window.end:
            if instant in observations:
                raise ValueError(f"duplicate Workbench hour {row['hour']}")
            observations[instant] = workbench_cell(row, product)
    if not observations:
        raise ValueError("reference usage month does not intersect the modeled hours for this CPC")

    hours = []
    states = Counter()
    obs_counts, ref_counts = Counter(), Counter()
    extra_observed = extra_reference = 0
    for hour in month_hours:
        left = observations.get(hour, cell("outside_model"))
        right = reference.get(hour, cell("absent"))
        if start <= hour < end:
            status, delta = compare_cells(left, right)
            obs_counts[left["state"]] += 1
            ref_counts[right["state"]] += 1
            states[status] += 1
        elif hour in reference or left["state"] in RESOLVED:
            extra_observed += left["state"] in RESOLVED
            extra_reference += hour in reference
            status, delta = ("extra_reference" if hour in reference else "extra_workbench"), None
        else:
            continue
        hours.append(dict(hour=hour.isoformat(), workbench=left, reference=right, status=status, delta_msu=delta))

    expected = len(expected_range)
    paired = states["value_match"] + states["value_mismatch"]
    compatible = paired + states["excluded_match"] == expected and not extra_reference
    if compatible and paired:
        applicable = [row for row in hours if row["status"] in ("value_match", "value_mismatch")]
        left_levels, right_levels = (ranked((r["hour"], r[side]["msu"]) for r in applicable)
                                     for side in ("workbench", "reference"))
        peaks = []
        for i, (left, right) in enumerate(zip_longest(left_levels, right_levels), 1):
            matches = left is not None and right is not None and (
                Decimal(left[0]) == Decimal(right[0]) and left[1] == right[1])
            peaks.append(dict(level=i, workbench=list(left) if left else None,
                              reference=list(right) if right else None, match=matches))
        outcome = "differences" if states["value_mismatch"] else "match"
    else:
        peaks = None
        outcome = "no_measured_hours" if compatible else "not_verifiable"
    return dict(format=FORMAT, scope=scope, coverage=coverage, provenance=provenance,
                reference_sha256=sha256(data).hexdigest(),
                assessment=coverage["kind"] + "_" + outcome, peaks=peaks, hours=hours,
                counts=dict(expected=expected, month_expected=window.expected,
                            outside_comparison_range=window.expected-expected, compared_values=paired,
                            differences=sum(states[p] for p in PROBLEMS) + extra_reference,
                            workbench=dict(obs_counts), reference=dict(ref_counts), outcomes=dict(states),
                            extra_workbench=extra_observed, extra_reference=extra_reference))


def atomic(path, value):
    temp = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(value)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("capacity", type=Path, help="prepared Workbench interval CSV")
    cli.add_argument("--model", type=Path, required=True)
    cli.add_argument("--activity", type=Path, required=True)
    cli.add_argument("--reference", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True, help="reconciliation JSON")
    cli.add_argument("--html", type=Path, help="optional standalone reconciliation HTML")
    args = cli.parse_args()
    try:
        inputs = {p.resolve() for p in (args.capacity, args.model, args.activity, args.reference)}
        outputs = [p.resolve() for p in (args.out, args.html) if p is not None]
        if len(set(outputs)) != len(outputs) or inputs.intersection(outputs):
            raise ValueError("reference reconciliation outputs must be distinct and not overwrite inputs")
        model = json.loads(args.model.read_text(encoding="utf-8"))
        observed = analyze.run(args.capacity, model, args.activity, allow_unknown_activity=True,
                               include_job_scope=True)
        report = compare(observed, model, args.reference.read_bytes())
        if args.html:
            from monthly_reference_view import render
            atomic(args.html, render(report))
        atomic(args.out, json.dumps(report, indent=2) + "\n")
    except (ValueError, ArithmeticError, OSError, KeyError, TypeError) as error:
        cli.exit(2, f"error: {error}\n")


if __name__ == "__main__":
    main()
