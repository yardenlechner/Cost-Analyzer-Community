"""Compare measured WLM GP seconds at explicitly selected monthly raw product peaks."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from fractions import Fraction
import json

from attribution import interval_id, section_bytes
from exclude89 import eligible_members
from gp_control import _display
from hourly_msu import scope_native_conflict
from monthly import build as monthly_build
from mvm import csv_line
import smf70
import smf72
from tenant_report_classes import product_status
from usage_period import Policy, site_hour
from workload_rollup import Capture, floor_hour

SCHEMA = "workbench-monthly-wlm-contributors-v1"
HOUR = timedelta(hours=1)
BASIS = ("Recorded GP seconds from matched RMF 72-3 service classes on eligible LPAR-hours. "
         "The selected product scopes the LPARs, not the attribution of workload to that product. "
         "Shares are of captured service-class GP seconds only. Not billable MSU, a workload R4HA, or cost.")
MONTHLY_FIELDS = ("observed", "expected", "outside_model", "missing_capacity", "unknown_activity", "excluded")


def read_selection(data, model):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate JSON key in monthly WLM selection")
        return result

    source = json.loads(data, object_pairs_hook=unique)
    required = {"schema", "cpc", "product", "reference_usage_month", "compared_usage_month"}
    optional = {"reference_peak_hour", "compared_peak_hour"}
    if (not isinstance(source, dict) or not required <= source.keys() <= required | optional
            or source["schema"] != SCHEMA):
        raise ValueError(f"monthly WLM selection requires {SCHEMA}, CPC, product and two usage months")
    for key, choices in (("cpc", model["cpcs"]), ("product", model.get("products", {}))):
        value = source[key]
        if not isinstance(value, str) or value not in choices:
            raise ValueError(f"monthly WLM selection requires an exact modeled {key}")
    policy = Policy(model)
    for name in ("reference", "compared"):
        policy.window(source[name+"_usage_month"])
        key = name+"_peak_hour"
        if key in source:
            source[key] = site_hour(source[key]).isoformat()
    if source["reference_usage_month"] == source["compared_usage_month"]:
        raise ValueError("monthly WLM comparison requires two distinct usage months")
    return source


def whole_utc(value):
    if value is None:
        return None
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        return None
    instant = instant.astimezone(timezone.utc)
    return instant if instant == floor_hour(instant) else None


def selected_windows(selection, model, result, hourly):
    """Find the original monthly peaks, then bind only the chosen eligible cells."""
    cpc, product = selection["cpc"], selection["product"]
    periods = {month["usage"]: month for month in monthly_build(result, model)}
    source = {site_hour(row["hour"]): row for row in result["hours"] if row["cpc"] == cpc}
    clocks = {(series["lpar"], site_hour(h["hour_local"])): whole_utc(h["hour_utc"])
              for series in hourly["series"] if series["cpc"] == cpc for h in series["hours"]}
    roster = model["cpcs"][cpc]
    windows = []
    for role in ("reference", "compared"):
        usage = selection[role+"_usage_month"]
        if usage not in periods:
            raise ValueError(f"monthly WLM usage month {usage!r} is outside the modeled capacity grid")
        period = periods[usage]
        entry = next(row for row in period["rows"] if row["cpc"] == cpc and row["product"] == product)
        top, ties = entry["levels"][0] if entry["levels"] else (None, [])
        endpoint_key = selection.get(role+"_peak_hour")
        if endpoint_key and endpoint_key not in ties:
            raise ValueError(f"{role} peak hour must be one of {usage}'s actual tied raw peak occurrences")
        endpoint_key = endpoint_key or (ties[0] if ties else None)
        month_complete = entry["observed"] + entry.get("excluded", 0) == entry["expected"]
        side = dict(usage_month=usage, billing_month=period["billing"], usage_period=period["usage_period"],
                    period_start=period["period_start"], period_end_exclusive=period["period_end_exclusive"],
                    selected_peak_hour=endpoint_key, tied_peak_hours=ties, raw_peak_msu=top,
                    raw_month_complete=month_complete, raw_month_coverage={key:entry.get(key, 0) for key in MONTHLY_FIELDS},
                    window_start_local=None, window_end_exclusive_local=None, endpoint_eligible_lpars=[], cells=[])
        windows.append(side)
        if endpoint_key is None:
            continue
        endpoint = site_hour(endpoint_key)
        start, stop = endpoint - 3*HOUR, endpoint + HOUR
        end_members = eligible_members(source[endpoint], product)
        side.update(window_start_local=start.isoformat(), window_end_exclusive_local=stop.isoformat(),
                    endpoint_eligible_lpars=sorted(end_members) if end_members is not None else [])
        offsets = set()
        for slot in range(4):
            local = start + slot*HOUR
            hour = source.get(local)
            # A non-endpoint writer remains visible, but is never counted in the window.
            eligible_cells = []
            for lpar in sorted(roster):
                endpoint_status = product_status(source[endpoint], product, lpar)
                status = (product_status(hour, product, lpar) if lpar in side["endpoint_eligible_lpars"]
                          else "outside_endpoint_roster" if end_members is not None else "unknown_endpoint_scope")
                cell = dict(lpar=lpar, slot=slot, local=local, utc=None, scope_status=status, product_scope_status=status,
                            endpoint_scope_status=endpoint_status, captured=None)
                side["cells"].append(cell)
                if status == "eligible":
                    cell["utc"] = clocks.get((lpar, local))
                    eligible_cells.append(cell)
            clock_set = {cell["utc"] for cell in eligible_cells if cell["utc"] is not None}
            if len(clock_set) > 1:
                for cell in eligible_cells:
                    cell["scope_status"] = "conflicting_writer_clocks"
                    cell["utc"] = None
            elif clock_set:
                offsets.add(local - next(iter(clock_set)).replace(tzinfo=None))
            for cell in eligible_cells:
                if cell["utc"] is None and cell["scope_status"] == "eligible":
                    cell["scope_status"] = "unknown_writer_clock"
        if len(offsets) > 1:
            for cell in side["cells"]:
                if cell["scope_status"] == "eligible":
                    cell.update(scope_status="changing_window_clock", utc=None)
    return windows


class CellCapture:
    def __init__(self, cpc, lpar, local, utc, mapping):
        model = {"planning_bounds_utc": {"start": utc.isoformat(), "end": (utc+HOUR).isoformat()},
                 "cpcs": {cpc:[lpar]}}
        self.scope = Capture(model, mapping, seconds_only=True)
        self.member, self.local, self.utc = (cpc, lpar), local, utc
        self.definitions = defaultdict(set)
        self.bad_clock = False

    def add_service(self, record, rows, key):
        first = rows[0]
        local = datetime.fromisoformat(first["interval_start_local"])
        if local != self.local + (key[-2] - self.utc):
            self.bad_clock = True
            return
        self.scope.add_72(record, rows)
        try:
            name = smf72.name(section_bytes(record, 1, 248)[176:184])
            if name:
                self.definitions[key].add(name)
        except ValueError:
            pass  # The underlying service validator will report an invalid control section.

    def finish(self):
        cpu_keys = set(self.scope.cpu[self.member])
        service_keys = set(self.scope.periods) | self.scope.issues_72
        details = {}
        info, values = self.scope.member_hour(self.member, self.utc, cpu_keys, service_keys, exact=details)
        definitions = set().union(*self.definitions.values())
        if self.bad_clock or len(definitions) > 1 or (info["status"] == "measured" and info["hour_local"] != self.local.isoformat()):
            info["status"] = "conflicting_service_clock" if self.bad_clock or len(definitions) <= 1 else "conflicting_service_definition"
            values = {}
        return dict(status=info["status"], writer=info["writer"], definition=next(iter(definitions)) if len(definitions) == 1 else None,
                    roster=details.get("service_periods"), values={key: value[0] if value is not None else None
                                                                  for key, value in values.items()})


def collect(inputs, mapping, cpc, windows):
    by_local, by_utc, cells = {}, defaultdict(list), defaultdict(list)
    for window in windows:
        for cell in window["cells"]:
            if cell["scope_status"] != "eligible" or cell["utc"] is None:
                continue
            key = cell["lpar"], cell["local"]
            cells[key].append(cell)
            if key not in by_local:
                capture = CellCapture(cpc, *key, cell["utc"], mapping)
                by_utc[capture.member, capture.utc].append(capture)
                by_local[key] = capture
    target_members = {capture.member for capture in by_local.values()}
    if not target_members:
        return
    for path in inputs:
        with smf70.open_capture(path) as stream:
            for record in smf70.iter_records(stream):
                if record[5] == 70:
                    sample = smf70.parse_record(record, mapping)
                    if sample is not None and sample.cpc == cpc:
                        match = by_local.get((sample.lpar, floor_hour(sample.start)))
                        if match is not None:
                            match.scope.add_70(record, sample)
                elif record[5] == 72:
                    sid = smf72.name(record[14:18])
                    member = mapping.get(sid)
                    if member not in target_members:
                        continue
                    rows = smf72.parse_record(record)
                    if not rows or rows[0]["class_type"] != "service":
                        continue
                    first = rows[0]
                    local = datetime.fromisoformat(first["interval_start_local"])
                    try:
                        key = interval_id(record, sid, local, timedelta(milliseconds=first["duration_ms"]), check_samples=False)
                    except ValueError:
                        fit = by_local.get((member[1], floor_hour(local)))
                        if fit is not None:
                            fit.bad_clock = True
                        continue
                    for fit in by_utc.get((member, floor_hour(key[-2])), ()):
                        fit.add_service(record, rows, key)
    for key, fit in by_local.items():
        observed = fit.finish()
        for cell in cells[key]:
            cell["captured"] = observed


OUTSIDE = {"excluded_product_lpar", "inactive_product_lpar", "outside_endpoint_roster"}


def exact(value):
    return [value.numerator, value.denominator] if value is not None else None


def cell_measure(cell):
    return cell["captured"] or {}


def window_metrics(window, labels):
    eligible = [cell for cell in window["cells"] if cell["scope_status"] not in OUTSIDE]
    covered = [cell for cell in eligible if cell_measure(cell).get("status") == "measured"]
    observed = {label for cell in covered for label in cell["captured"]["values"]}
    per_lpar = defaultdict(list)
    for cell in covered:
        per_lpar[cell["lpar"]].append(cell["captured"])
    unstable = any(any(item["roster"] != evidence[0]["roster"] or item["writer"] != evidence[0]["writer"]
                       for item in evidence)
                   or len({item["definition"] for item in evidence if item["definition"]}) > 1
                   for evidence in per_lpar.values())
    captured = [amount for cell in covered for amount in cell["captured"]["values"].values()]
    known = sum((amount for amount in captured if amount is not None), Fraction())
    all_captured = (bool(eligible) and len(eligible) == len(covered) and bool(captured)
                    and None not in captured and not unstable)
    total = known if all_captured else None
    window.update(expected_lpar_hours=len(eligible), matched_lpar_hours=len(covered),
                  stable_window_service_roster=not unstable if covered else None,
                  known_scope_gp_seconds=_display(known) if any(amount is not None for amount in captured) else None,
                  measured_scope_gp_seconds=_display(total), measured_scope_gp_seconds_exact=exact(total))
    amounts, display = {}, {}
    # Labels absent from a complete cell are not fabricated zero contributions.
    for label in labels:
        parts = [cell["captured"]["values"].get(label) for cell in covered]
        measured = [part for part in parts if part is not None]
        subtotal = sum(measured, Fraction()) if measured else None
        value = subtotal if eligible and len(measured) == len(eligible) and not unstable else None
        amounts[label] = value
        display[label] = dict(status="measured" if value is not None else "partial" if measured else "not_observed",
                              known_gp_seconds=_display(subtotal), gp_seconds=_display(value),
                              gp_seconds_exact=exact(value), measured_lpar_hours=len(measured),
                              share_percent=_display(value * 100 / total) if total and value is not None else None, rank=None)
    rankable = all_captured and all(amounts[label] is not None for label in observed)
    if rankable:
        previous, rank = None, None
        for pos, label in enumerate(sorted(observed, key=lambda l: (-amounts[l], l)), 1):
            if previous is None or previous != amounts[label]:
                previous, rank = amounts[label], pos
            display[label]["rank"] = rank
    window["rankable"] = rankable
    return amounts, display


def native_conflict(evidence, cpc, windows, policy):
    """Withhold when recorded CPC/LPAR names or physical slots positively disagree."""
    rosters = set().union(*(set(window["endpoint_eligible_lpars"]) for window in windows))
    usage = {window["usage_month"] for window in windows} | {
        policy.key(cell["local"].isoformat()) for window in windows for cell in window["cells"]
        if cell["product_scope_status"] == "eligible"}
    return scope_native_conflict(evidence, cpc, rosters, usage)


def compare_windows(before, after, evidence, cpc, policy):
    reasons = []
    if not before["raw_month_complete"] or not after["raw_month_complete"]:
        reasons.append("Incomplete ordinary usage-month evidence")
    if not before["selected_peak_hour"] or not after["selected_peak_hour"]:
        reasons.append("No observed raw product peak in one or both months")
    if not before["rankable"] or not after["rankable"]:
        reasons.append("Incomplete or unstable in-window WLM workload evidence")
    if before["endpoint_eligible_lpars"] != after["endpoint_eligible_lpars"]:
        reasons.append("Different eligible LPARs at the selected endpoints")
    sides = [{(cell["slot"], cell["lpar"]): cell_measure(cell) for cell in window["cells"]
              if cell["product_scope_status"] == "eligible"} for window in (before, after)]
    left, right = sides
    if left.keys() != right.keys():
        reasons.append("Different eligible LPAR-hour scopes within the windows")
    for key in left.keys() & right.keys():
        a, b = left[key], right[key]
        if (a.get("roster") is not None and b.get("roster") is not None and a["roster"] != b["roster"]
                or a.get("definition") and b.get("definition") and a["definition"] != b["definition"]):
            reasons.append("Different recorded WLM service-period scopes")
            break
    if any(left[key].get("writer") and right[key].get("writer") and left[key]["writer"] != right[key]["writer"]
           for key in left.keys() & right.keys()) or native_conflict(evidence, cpc, (before, after), policy):
        reasons.append("Conflicting recorded CPC or writer identity")
    months = {before["usage_month"], after["usage_month"]}
    if any(usage in months and source_cpc == cpc and hours
           for usage, source_cpc, hours in (evidence or {}).get("clock_conflicts", ())):
        reasons.append("Conflicting recorded site-local writer clocks in the selected CPC usage months")
    return reasons


def public_window(side):
    def cell_row(cell):
        captured = cell_measure(cell)
        return dict(lpar=cell["lpar"], relative_hour=cell["slot"], hour_local=cell["local"].isoformat(),
                    hour_utc=cell["utc"].isoformat() if cell["utc"] is not None else None,
                    scope_status=cell["scope_status"], product_scope_status=cell["product_scope_status"],
                    endpoint_scope_status=cell["endpoint_scope_status"],
                    capture_status=captured.get("status"),
                    writer=captured.get("writer"), service_definition=captured.get("definition"),
                    workloads=[dict(sysplex=label[0], policy=label[1], workload=label[2], gp_seconds=_display(amount),
                                    gp_seconds_exact=exact(amount))
                               for label, amount in sorted(captured.get("values", {}).items())])
    return dict(side, cells=[cell_row(cell) for cell in side["cells"]])


def build(selection, model, result, hourly, evidence, inputs, mapping):
    reference, compared = selected_windows(selection, model, result, hourly)
    collect(inputs, mapping, selection["cpc"], (reference, compared))
    labels = sorted({label for side in (reference, compared) for cell in side["cells"]
                     for label in cell_measure(cell).get("values", {})})
    before, a = window_metrics(reference, labels)
    after, b = window_metrics(compared, labels)
    reasons = compare_windows(reference, compared, evidence, selection["cpc"], Policy(model))
    rows = []
    for label in labels:
        comparable = not reasons and before[label] is not None and after[label] is not None
        rows.append(dict(sysplex=label[0], policy=label[1], workload=label[2],
                         reference=a[label], compared=b[label],
                         gp_seconds_change=_display(after[label] - before[label]) if comparable else None,
                         gp_seconds_change_exact=exact(after[label] - before[label]) if comparable else None,
                         rank_move=a[label]["rank"] - b[label]["rank"] if comparable else None))
    replay = dict(selection)
    for key, window in (("reference_peak_hour",reference), ("compared_peak_hour",compared)):
        if window["selected_peak_hour"] is not None:
            replay[key] = window["selected_peak_hour"]
    return dict(selection=replay, basis=BASIS, metric="GP seconds", reference=public_window(reference),
                compared=public_window(compared), comparison_status="withheld" if reasons else "comparable",
                withheld_reasons=reasons, rows=rows)


CSV_PREFIX = ("cpc", "product", "usage_period", "reference_usage_month", "reference_billing_month", "reference_peak_hour",
              "reference_window_start", "reference_window_end_exclusive", "reference_raw_month_complete",
              "compared_usage_month", "compared_billing_month", "compared_peak_hour", "compared_window_start",
              "compared_window_end_exclusive", "compared_raw_month_complete", "comparison_status", "withheld_reasons",
              "sysplex", "policy", "workload")
CSV_SIDE = ("status", "known_gp_seconds", "gp_seconds", "share_percent", "rank", "measured_lpar_hours")
CSV_HEADER = csv_line((*CSV_PREFIX, *(role+"_"+key for role in ("reference","compared") for key in CSV_SIDE),
                       "gp_seconds_change", "rank_move"))


def csv_row(report, row):
    scope = report["selection"]
    before, after = report["reference"], report["compared"]
    prefix = [scope["cpc"], scope["product"], before["usage_period"],
              *(side[key] for side in (before, after)
                for key in ("usage_month", "billing_month", "selected_peak_hour", "window_start_local", "window_end_exclusive_local", "raw_month_complete")),
              report["comparison_status"], " · ".join(report["withheld_reasons"])]
    values = [*prefix, row["sysplex"], row["policy"], row["workload"],
              *(row[role][key] for role in ("reference", "compared") for key in CSV_SIDE),
              row["gp_seconds_change"], row["rank_move"]]
    # Operator labels use spreadsheet protection; signed numeric changes stay numeric.
    base = csv_line(values[:-2]).rstrip("\r\n")
    suffix = ",".join('"' + (str(x) if x is not None else "") + '"' for x in values[-2:])
    return base + "," + suffix + "\r\n"


def csv_bytes(report):
    return (CSV_HEADER + "".join(csv_row(report,row) for row in report["rows"])).encode("utf-8-sig")


def json_bytes(report):
    return (json.dumps(report, ensure_ascii=True, indent=2) + "\n").encode("utf-8")
