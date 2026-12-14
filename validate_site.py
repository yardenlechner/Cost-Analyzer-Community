"""Local SMF validation and opt-in, allowlisted diagnostics. See VALIDATION.md."""

import argparse
import json
import os
from pathlib import Path
import sys
import time


PRIVATE_SCHEMA = "site-validation-v1"
CODES = (
    "VALIDATION_RUN", "RDW_BOUNDARIES", "RECORD_INVENTORY", "SUPPORTED_DECODE",
    "MEASUREMENT_START", "DUPLICATE_INTERVALS", "CONFLICTING_INTERVALS", "SID_MAPPING",
    "MODEL_BUILD", "MODEL_COVERAGE", "REGISTRATION_MAPPING", "HOURLY_TOTALS",
    "MONTHLY_PEAKS", "HOURLY_LAC", "R4HA_REBUILD", "EXTERNAL_REFERENCE",
    "SCRT_REFERENCE", "MONTHLY_REFERENCE",
)
STATUSES = ("FAIL", "WARNING", "PASS", "NOT_TESTED")


def _statuses(checks):
    if type(checks) is not list or len(checks) != len(CODES):
        raise ValueError("Incomplete check list")
    found = {}
    for row in checks:
        if type(row) is not dict:
            raise ValueError("Invalid check")
        code, status = row.get("code"), row.get("status")
        # Accept the original v1 identifier in saved private reports.
        if code == "BMC_REFERENCE":
            code = "EXTERNAL_REFERENCE"
        if (type(code) is not str or code not in CODES or code in found
                or type(status) is not str or status not in STATUSES):
            raise ValueError("Invalid check code or status")
        found[code] = status
    return found


def _overall(found):
    if found["VALIDATION_RUN"] == "FAIL":
        return "FAIL"
    statuses = {found[c] for c in CODES[1:]}
    return next(s for s in STATUSES if s in statuses)


def sanitized(report):
    """Reconstruct a fixed-length, fixed-order diagnostic or reject the entire report."""
    if type(report) is not dict or report.get("schema") != PRIVATE_SCHEMA:
        raise ValueError("Unsupported private report")
    found = _statuses(report.get("checks"))
    if found["VALIDATION_RUN"] not in ("PASS", "FAIL") or report.get("status") != _overall(found):
        raise ValueError("Invalid report status")
    return {"schema": "site-diagnostics-v1",
            "checks": [{"code": c, "status": found[c]} for c in CODES]}


def _peak_rss():
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform == "darwin":
            return peak
        if sys.platform.startswith("linux"):
            return peak * 1024
    except (ImportError, AttributeError, OSError, ValueError):
        pass
    return None


def validate(inputs, model=None, mapping=None, activity=None, monthly_reference=None, *, full=True):
    """Run locally. Returned paths, evidence, timings and messages are private."""
    start = time.perf_counter()
    replay = []
    try:
        import validation_engine

        paths = [Path(p) for p in inputs]
        if not paths:
            raise ValueError("No inputs")
        options = dict(model=model, mapping=mapping, activity=activity,
                       monthly_reference=monthly_reference)
        replay = ["validate_site.py", *(str(p.absolute()) for p in paths)]
        for name, value in options.items():
            if value is not None:
                options[name] = Path(value)
                replay.extend(["--" + name.replace("_", "-"), str(options[name].absolute())])
        if not full:
            replay.append("--scan-only")
        result = validation_engine.run(paths, full=full, **options)
        checks = [dict(code="VALIDATION_RUN", status="PASS", detail="Engine returned all checks.",
                       action="Review each check before using results.", source="Validator"),
                  *result["checks"]]
        found = _statuses(checks)
        metrics = dict(result["metrics"])
        elapsed = time.perf_counter() - start
        records = metrics.get("records_read")
        metrics["records_per_second"] = records / elapsed if records is not None and elapsed else None
        json.dumps([checks, metrics], allow_nan=False)
    except (Exception, SystemExit) as error:
        elapsed = time.perf_counter() - start
        checks = [dict(code="VALIDATION_RUN", status="FAIL",
                       detail=f"{type(error).__name__}: {error}",
                       action="Check inputs, dependencies, permissions and temporary storage, then rerun.",
                       source="Validator")]
        checks.extend(dict(code=c, status="NOT_TESTED", detail="No trusted result.",
                           action="Resolve VALIDATION_RUN first.", source="Validator") for c in CODES[1:])
        found = _statuses(checks)
        metrics = {"records_per_second": None}
    metrics.update(validation_seconds=elapsed, process_peak_rss_bytes=_peak_rss())
    return dict(schema=PRIVATE_SCHEMA, status=_overall(found), checks=checks,
                metrics=metrics, replay_arguments=replay)


def _write(path, content):
    with open(path, "x", encoding="utf-8", newline="\n",
              opener=lambda p, flags: os.open(p, flags, 0o600)) as output:
        output.write(content)


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("inputs", nargs="*", type=Path, help="Unblocked RDW files")
    for name in ("model", "mapping", "activity", "monthly-reference"):
        cli.add_argument("--" + name, type=Path)
    cli.add_argument("--scan-only", action="store_true", help="Skip model analysis")
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--report", type=Path, help="New private JSON file")
    mode.add_argument("--preview", type=Path, help="Show only diagnostics for this private report")
    cli.add_argument("--export", type=Path, help="New diagnostics file, requires preview and confirmation")
    args = cli.parse_args(argv)
    if args.preview:
        if any((args.inputs, args.scan_only, args.model, args.mapping, args.activity, args.monthly_reference)):
            cli.error("Preview accepts only a private report and optional --export")
        try:
            with args.preview.open(encoding="utf-8") as stream:
                data = sanitized(json.load(stream, object_pairs_hook=_unique))
            content = json.dumps(data, indent=2) + "\n"
            print(content, end="", flush=True)
            if args.export:
                print("Review these statuses. Type EXPORT to save this exact preview locally.",
                      file=sys.stderr)
                if input() != "EXPORT":
                    return 2
                _write(args.export, content)
        except (OSError, EOFError, ValueError, RecursionError):
            print("Cannot preview or export. Check report format, access and destination.", file=sys.stderr)
            return 2
        return 0

    if not args.inputs or args.export:
        cli.error("Provide RDW inputs with --report. Use --export only with --preview")
    if (args.activity or args.monthly_reference) and (not args.model or args.scan_only):
        cli.error("Activity and reference checks require --model and a full run")
    report = validate(args.inputs, args.model, args.mapping, args.activity,
                      args.monthly_reference, full=not args.scan_only)
    try:
        _write(args.report, json.dumps(report, indent=2, allow_nan=False) + "\n")
    except OSError:
        print("Cannot write private report. Use a new writable path.", file=sys.stderr)
        return 2
    print(report["status"], "| Review the private report and all NOT_TESTED checks.")
    return int(report["status"] == "FAIL")


if __name__ == "__main__":
    sys.exit(main())
