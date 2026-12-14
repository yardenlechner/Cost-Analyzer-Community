"""Rank measured job processor-accounting intervals around one selected local peak hour."""
import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction
from html import escape
from pathlib import Path
from smf30 import WORKLOAD_WRITER_FIELDS, native_writer_issue

TICKS_PER_MICROSECOND = 4096
HOUR = timedelta(hours=1)
METRICS = ("cpt", "srb")
COUNTERS = ("step_cpu_seconds", "step_srb_seconds")
REQUIRED = {"sid", "job", "jes_id", "step", "step_number", "subtype", "interval_start_local",
            "interval_start_tod_hex", "interval_end_tod_hex", *COUNTERS}
HEX_TOD = re.compile(r"[a-fA-F0-9]{16}\Z")


def clock(value):
    stamp = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if stamp.tzinfo is not None:
        raise ValueError("use the source system local clock without an offset")
    return stamp


def ticks(stamp, origin):
    span = stamp - origin
    return ((span.days * 86400 + span.seconds) * 1000000 + span.microseconds) * TICKS_PER_MICROSECOND


def tod_matches(utc, local, first_local, clock_offsets):
    # Basic TOD units are ticks since the 1900 epoch, modulo 2**64.
    # SMF 30 local labels are only precise to a hundredth of a second.
    origin = datetime(1900, 1, 1)
    raw_utc = datetime.fromisoformat(utc).replace(tzinfo=None)
    predicted = ticks(raw_utc, origin) - ticks(clock(local), clock(first_local))
    rollover = 2**64
    tolerance = 10000 * TICKS_PER_MICROSECOND
    if any(min((predicted - actual) % rollover, (actual - predicted) % rollover) > tolerance
           for actual in clock_offsets):
        return False
    return True


def measurement_cell(cell, observations, parts, evidence, first, hour):
    """Read known CPT/CPS and flag missing or contradictory writer-hour evidence."""
    seconds = [total if count else None for total, count in cell]
    issues = []
    if evidence is None:
        issues.append("no_unique_rmf_writer_hour")
    if not observations:
        issues.append("no_smf30_intervals")
    elif any(count != observations for _, count in cell):
        issues.append("missing_smf30_timer")
    if evidence is not None and observations:
        utc, (sysplex, system, sid) = evidence
        if any(record_sid != sid for record_sid, _, _ in parts):
            issues.append("smf30_writer_sid_mismatch")
        native_issue = native_writer_issue(dict(sysplex=sysplex, system=system), [x[2] for x in parts])
        if native_issue:
            issues.append(native_issue)
        if not tod_matches(utc.isoformat(), hour, first, [x[1] for x in parts]):
            issues.append("tod_clock_mismatch")
    return seconds, issues


def text_number(value):
    with localcontext() as ctx:
        ctx.prec = 42
        result = Decimal(value.numerator) / Decimal(value.denominator)
        return format(result.quantize(Decimal(".000000001")), "f").rstrip("0").rstrip(".") or "0"


class SidMap:
    def __init__(self, periods):
        self.periods = periods

    def lookup(self, sid, left, right):
        periods = self.periods.get(sid, [])
        for lo, hi, cpc, lpar in periods:
            if lo <= left and right <= hi:
                return (cpc, lpar), None
        if any(lo < right and hi > left for lo, hi, _, _ in periods):
            return None, "mapping_transition"
        return None, "unmapped_sid"


def load_mapping(path):
    """Load fixed or local half-open interval mappings; rows for one SID cannot overlap."""
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        base = {"sid", "cpc", "lpar"}
        fields = set(reader.fieldnames or [])
        if fields not in (base, base | {"valid_from", "valid_until"}):
            raise ValueError("map needs sid,cpc,lpar and optionally valid_from,valid_until")
        timed = "valid_from" in fields
        periods = defaultdict(list)
        for row in reader:
            if None in row or any(not row.get(k, "").strip() for k in fields):
                raise ValueError("mapping rows must contain all declared fields")
            lo, hi = (clock(row["valid_from"]), clock(row["valid_until"])) if timed else (datetime.min, datetime.max)
            if lo >= hi:
                raise ValueError("mapping validity must increase")
            periods[row["sid"].strip()].append((lo, hi, row["cpc"].strip(), row["lpar"].strip()))
    for key, spans in periods.items():
        spans.sort()
        if any(previous[1] > current[0] for previous, current in zip(spans, spans[1:])):
            raise ValueError(f"overlapping SID mappings for {key}")
    return SidMap(periods)


def counters(row):
    values = []
    for field in COUNTERS:
        raw = row[field]
        if raw is None:
            raise ValueError("truncated counter column")
        if not raw.strip():
            values.append(None)
            continue
        number = Decimal(raw)
        if not number.is_finite() or number < 0:
            raise ValueError(f"invalid {field}")
        values.append(Fraction(number))
    return values


def empty_cells():
    return [[Fraction(0), 0] for _ in METRICS]


def add(cells, values, fraction):
    for cell, value in zip(cells, values):
        if value is not None:
            cell[0] += value * fraction
            cell[1] += 1


def amounts(cells):
    return {metric + "_seconds": text_number(total) if n else None
            for metric, (total, n) in zip(METRICS, cells)}


@dataclass
class ConvertedTime:
    msu: Fraction = Fraction(0)
    seconds: Fraction = Fraction(0)
    rows: int = 0
    issues: set = field(default_factory=set)
    rates: set = field(default_factory=set)

    def accumulate(self, values, share, rate, issue):
        self.rows += 1
        if issue:
            self.issues.add(issue)
        if rate is not None:
            self.rates.add(rate)
        if None in values:
            self.issues.add("missing_cpt_or_cps")
        else:
            seconds = sum(values) * share
            self.seconds += seconds
            if rate is not None and not issue:
                self.msu += seconds * rate

    def report(self):
        usable = self.rows > 0 and not self.issues
        complete_timers = self.rows > 0 and "missing_cpt_or_cps" not in self.issues
        return dict(observed_cpt_plus_cps_seconds=text_number(self.seconds) if complete_timers else None,
                    observed_gp_msu=text_number(self.msu) if usable else None,
                    observed_peak_contribution_msu=text_number(self.msu / 4) if usable else None,
                    rates_million_su_per_second=[text_number(r) for r in sorted(self.rates)],
                    conversion_issues=sorted(self.issues) if self.rows else ["no_observed_intervals"])


@contextmanager
def csv_rows(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not REQUIRED <= set(reader.fieldnames or []):
            raise ValueError("expected a decoded SMF 30 interval CSV")
        yield ((reader.line_num, row) for row in reader)


def interval_clock(row, line_number):
    if None in row or row["subtype"] not in ("2", "3"):
        raise ValueError(f"unexpected job interval row {line_number}")
    local = clock(row["interval_start_local"])
    times = row["interval_start_tod_hex"], row["interval_end_tod_hex"]
    if not all(HEX_TOD.fullmatch(t or "") for t in times):
        raise ValueError("invalid TOD hex")
    first, last = (int(t, 16) for t in times)
    if not first or last < first:
        raise ValueError("invalid TOD range")
    return local, first, last


class WindowIndex:
    """File-backed index over decoded rows shared by the requested four-hour windows."""

    def __init__(self, db, source):
        self.db = db
        self.total_rows = 0
        self.max_duration_us = 0
        db.execute("CREATE TABLE jobs (line INTEGER PRIMARY KEY, start_us INTEGER, end_us INTEGER, data TEXT)")
        with csv_rows(source) as rows:
            for line, row in rows:
                local, first, last = interval_clock(row, line)
                start = ticks(local, datetime.min) // TICKS_PER_MICROSECOND
                duration = -(-(last - first) // TICKS_PER_MICROSECOND)
                self.max_duration_us = max(self.max_duration_us, duration)
                self.total_rows += 1
                db.execute("INSERT INTO jobs VALUES (?, ?, ?, ?)", (line, start, start + duration, json.dumps(row)))
        db.execute("CREATE INDEX jobs_by_start ON jobs(start_us)")
        db.commit()

    @contextmanager
    def rows(self, begin, end):
        lo = ticks(begin, datetime.min) // TICKS_PER_MICROSECOND
        hi = ticks(end, datetime.min) // TICKS_PER_MICROSECOND
        # The outward-rounded candidate filter includes zero-duration boundary records.
        # The shared accounting path still checks and clips at exact TOD tick boundaries.
        sql = ("SELECT line,data FROM jobs WHERE start_us >= ? AND start_us < ? "
               "AND end_us >= ? ORDER BY line")
        with closing(self.db.execute(sql, (lo - self.max_duration_us, hi, lo))) as cursor:
            yield ((line, json.loads(data)) for line, data in cursor)


def build(jobs_csv, mapping, cpc, peak_hour, *, lpars=None, rank_by="cpt", rates=None, workload_evidence=False, measurement_evidence=False):
    """Use the full CSV. rank_by selects CPT or CPS; 'srb' is the CPS metric."""
    peak = clock(peak_hour)
    if peak.minute or peak.second or peak.microsecond or not cpc or rank_by not in METRICS:
        raise ValueError("supply CPC, a whole-hour local peak label, and metric cpt or srb")
    begin, end = peak - 3 * HOUR, peak + HOUR
    per_hour = 3600 * 1000000 * TICKS_PER_MICROSECOND
    window = 4 * per_hour
    if isinstance(mapping, dict):
        mapping = SidMap({sid: [(datetime.min, datetime.max, *member)] for sid, member in mapping.items()})
    available = {lpar for periods in mapping.periods.values() for lo, hi, m, lpar in periods
                 if m == cpc and lo < end and hi > begin}
    scope = available if lpars is None else set(lpars)
    if not scope or not scope <= available:
        raise ValueError("selected CPC/LPAR has no mapping during this window")
    groups = {}
    rejected = defaultdict(empty_cells)
    reasons = Counter()
    seen = {}
    captures = [empty_cells() for _ in range(4)]
    captured_service = [ConvertedTime() for _ in range(4)]
    quality = Counter()
    clock_offsets = {}
    invalid = Counter()
    observed = set()
    hourly_steps = defaultdict(list)
    unidentified = defaultdict(lambda: [empty_cells(), 0]) if workload_evidence else None
    native_writers = defaultdict(lambda: [set() for _ in range(4)]) if workload_evidence else None
    measured_lpars = defaultdict(lambda: [empty_cells(), 0, set()]) if measurement_evidence else None
    indexed = isinstance(jobs_csv, WindowIndex)
    with (jobs_csv.rows(begin, end) if indexed else csv_rows(jobs_csv)) as rows:
        for line_number, row in rows:
            quality["input_rows"] += 1
            local, first, last = interval_clock(row, line_number)
            duration = last - first
            off = ticks(local, begin)
            left, right = max(0, off), min(window, off + duration)
            if duration == 0:
                if 0 <= off < window:
                    quality["zero_duration_rows"] += 1
                    # A nonzero counter with no elapsed duration cannot be allocated.
                    if any(v for v in counters(row) if v is not None):
                        raise ValueError("positive CPU counter on a zero-duration interval")
                continue
            if left >= right:
                continue
            quality["rows_overlapping_window_before_deduplication"] += 1
            # Outward rounding for mapping cuts only; allocation below retains all TOD ticks.
            mapping_start = begin + timedelta(microseconds=left // TICKS_PER_MICROSECOND)
            mapping_end = begin + timedelta(microseconds=-(-right // TICKS_PER_MICROSECOND))
            machine, reason = mapping.lookup(row["sid"], mapping_start, mapping_end)
            if machine and (machine[0] != cpc or machine[1] not in scope):
                quality["other_cpc_or_lpar_rows"] += 1
                continue
            values = counters(row)
            reader_time = row.get("reader_start_local") or ""
            if reader_time:
                reader_time = clock(reader_time).isoformat()
            run_key = row["sid"], row["job"], row["jes_id"], reader_time
            identity = (*run_key, row["step_number"], row["step"], first, last)
            signature = (tuple(values), off, row["subtype"])
            if workload_evidence or measurement_evidence:
                native = tuple(row.get(field) or "" for field in WORKLOAD_WRITER_FIELDS)
                signature = (*signature, native)
            if identity in seen:
                if seen[identity] != signature:
                    raise ValueError("conflicting duplicate job-step interval")
                quality["exact_duplicate_rows"] += 1
                continue
            seen[identity] = signature
            if not machine:
                reasons[reason] += 1
                add(rejected[reason], values, Fraction(right-left, duration))
                continue
            # Local start is recorded to 1/100 s. Detect clock jumps among intersecting rows.
            sid = row["sid"]
            offset = first - off
            low, high = clock_offsets.get(sid, (offset, offset))
            low, high = min(low, offset), max(high, offset)
            if not measurement_evidence and high-low > TICKS_PER_MICROSECOND * 10000:
                raise ValueError(f"ambiguous local/TOD clock relationship for {sid}: split at the clock change")
            clock_offsets[sid] = low, high
            observed.add(machine[1])
            quality["mapped_interval_rows"] += 1
            for metric, v in zip(METRICS, values):
                if v is None:
                    invalid[metric] += 1
            if left != off or right != off+duration or left // per_hour != (right-1) // per_hour:
                quality["prorated_rows"] += 1
            if not row["job"] or not reader_time:
                reason = "missing_run_identity"
                reasons[reason] += 1
                add(rejected[reason], values, Fraction(right-left, duration))
            else:
                # Identical job names can be submitted multiple times with recycled JES identifiers.
                key = (*machine, *run_key)
                if key not in groups:
                    groups[key] = {"by_hour": [empty_cells() for _ in range(4)], "total": empty_cells(), "rows": 0,
                                   "missing": Counter(), "service": [ConvertedTime() for _ in range(4)]}
                group = groups[key]
                hourly_steps[(*key, row["step_number"], row["step"])].append((first, last))
                group["rows"] += 1
                for metric, v in zip(METRICS, values):
                    if v is None:
                        group["missing"][metric] += 1
                add(group["total"], values, Fraction(right-left, duration))
            for i in range(left // per_hour, (right-1) // per_hour + 1):
                lo, hi = max(left, i * per_hour), min(right, (i + 1) * per_hour)
                part = Fraction(hi - lo, duration)
                if measured_lpars is not None:
                    measured = measured_lpars[machine[1], i]
                    add(measured[0], values, part)
                    measured[1] += 1
                    measured[2].add((sid, offset, native))
                if rates is None:
                    rate, issue = None, "no_writer_rate_evidence"
                else:
                    rate, issue = rates.lookup(cpc, machine[1], sid,
                        begin + timedelta(microseconds=lo // TICKS_PER_MICROSECOND),
                        begin + timedelta(microseconds=-(-hi // TICKS_PER_MICROSECOND)))
                    if rate is None and not issue:
                        issue = "no_writer_rate_evidence"
                captured_service[i].accumulate(values, part, rate, issue)
                add(captures[i], values, part)
                if reason and unidentified is not None:
                    bucket = unidentified[machine[1], i]
                    add(bucket[0], values, part)
                    bucket[1] += 1
                if not reason:
                    if native_writers is not None:
                        native_writers[key][i].add(native)
                    add(group["by_hour"][i], values, part)
                    group["service"][i].accumulate(values, part, rate, issue)
    if indexed:
        quality["input_rows"] = jobs_csv.total_rows
    for spans in hourly_steps.values():
        spans.sort()
        if any(previous[1] > current[0] for previous, current in zip(spans, spans[1:])):
            raise ValueError("overlapping intervals for the same mapped job run and step")
    metric_index = METRICS.index(rank_by)
    ordered = sorted(groups.items(), key=lambda kv: (not kv[1]["total"][metric_index][1],
                                                       -kv[1]["total"][metric_index][0], kv[0]))
    # Compare unrounded contributions. Jobs with unusable conversions stay unranked.
    contributions = []
    for key, group in groups.items():
        service = group["service"]
        if not any(hour.issues for hour in service):
            contributions.append((sum(hour.msu for hour in service), key))
    contribution_ranks = {}
    previous_value = None
    for position, (value, key) in enumerate(sorted(contributions, reverse=True), 1):
        if value != previous_value:
            contribution_rank, previous_value = position, value
        contribution_ranks[key] = contribution_rank
    ranked = []
    last_rank, previous = None, None
    for key, group in ordered:
        _, lpar, sid, job, jes, reader_time = key
        total, observations = group["total"][metric_index]
        if observations and total != previous:
            last_rank, previous = len(ranked)+1, total
        service = group["service"]
        issues = sorted({issue for hour in service for issue in hour.issues})
        measured = sum(hour.msu for hour in service)
        row = dict(peak_contribution_rank=contribution_ranks.get(key),
                   observed_peak_contribution_msu=text_number(measured / 4) if not issues else None,
                   conversion_issues=issues, lpar=lpar, sid=sid, job=job, jes_id=jes, reader_start_local=reader_time,
                   rank=last_rank if observations else None,
                   intervals=group["rows"], invalid_timers=dict(group["missing"]),
                   by_hour=[dict(**amounts(cell), **hour.report()) for cell, hour in zip(group["by_hour"], service)], **amounts(group["total"]))
        ranked.append(row)
    for quality_field in ("input_rows","rows_overlapping_window_before_deduplication","zero_duration_rows",
                          "other_cpc_or_lpar_rows","exact_duplicate_rows","mapped_interval_rows","prorated_rows"):
        quality.setdefault(quality_field, 0)
    report = dict(cpc=cpc, lpars=sorted(scope), peak_hour=peak.isoformat(), window_start=begin.isoformat(),
                window_end_exclusive=end.isoformat(), hours=[(begin+i*HOUR).isoformat() for i in range(4)],
                rank_by=rank_by, jobs=ranked,
                identified_run_sum_msu=(text_number(sum(value for value, _ in contributions) / 4)
                                         if groups and len(contributions)==len(groups) else None),
                mapped_captured_by_hour=[dict(**amounts(cell), **hour.report()) for cell,hour in zip(captures,captured_service)],
                quality=dict(**quality, invalid_mapped_timers=dict(invalid), lpars_with_records=sorted(observed),
                             lpars_without_records=sorted(scope-observed), complete_job_capture=None,
                             unassigned={k: dict(rows=n, **amounts(rejected[k])) for k, n in reasons.items()}))
    if workload_evidence:
        # Keep exact in-memory inputs for optional W02 classification. The
        # caller drops this payload before emitting the legacy accounting.
        report["_workload_evidence"] = dict(groups=[(key, group["by_hour"], group["service"])
                                                  for key, group in ordered],
                                            unidentified=unidentified, clock_offsets=clock_offsets, native_writers=native_writers)
    if measurement_evidence:
        report["_measurement_evidence"] = measured_lpars
    return report


def html(report, *, title="Job accounting at peak", scope_panel=""):
    def safe(value):
        return escape(str(value)) if value is not None else "—"
    def table(headers, rows):
        head = "".join("<th>"+safe(s)+"</th>" for s in headers)
        body = "".join("<tr>"+"".join("<td>"+safe(s)+"</td>" for s in row)+"</tr>" for row in rows)
        if not body:
            body = f'<tr><td colspan="{len(headers)}">No rows in this scope.</td></tr>'
        return '<div class="scroll"><table><thead><tr>'+head+'</tr></thead><tbody>'+body+'</tbody></table></div>'
    q = report["quality"]
    context = report.get("cpc_peak_context")
    comparison = ""
    if context:
        figures = table(("CPC peak from LAC (MSU)", "Identified runs’ observed contribution (MSU)",
                         "Runs with unresolved conversion"),
                        [(context["raw_lac_peak_msu"], context["identified_run_sum_msu"], context["unconvertible_runs"])])
        comparison = ("<section><h2>CPC peak and observed job contributions</h2>" + figures +
                      "<p>The job sum covers recorded CPT and CPS for identified runs with usable rates. "
                      "It is withheld if any identified run has an unresolved conversion. The CPC peak comes from "
                      "separate LPAR capacity measurements. The difference does not measure unassigned job service.</p></section>")
    data = [(r["rank"], r["lpar"], r["sid"], r["job"], r["jes_id"], r["reader_start_local"], r["intervals"],
             r["cpt_seconds"], r["srb_seconds"], r.get("observed_peak_contribution_msu"), r.get("peak_contribution_rank"), ", ".join(r.get("conversion_issues", [])), r["invalid_timers"].get("cpt", 0), r["invalid_timers"].get("srb", 0))
            for r in report["jobs"]]
    contribution = ("Observed four-hour contribution (MSU)" if "window_hour" in report
                    else "Observed peak contribution (MSU)")
    ranked = table(("Rank","LPAR","SID","Job","JES ID","Reader start","Intervals","CPT seconds","CPS seconds",contribution,"MSU rank","Conversion issues",
                    "Missing CPT","Missing CPS"), data)
    hourly = [(r["job"], r["jes_id"], r["sid"], r["reader_start_local"], metric,
               *(hour.get(key) for hour in r["by_hour"])) for r in report["jobs"]
              for metric, key in (("CPT seconds","cpt_seconds"),("CPS seconds","srb_seconds"),
                                  ("Observed GP (MSU)","observed_gp_msu"),(contribution,"observed_peak_contribution_msu"))]
    by_hour = table(("Job","JES ID","SID","Reader start","Counter",*report["hours"]), hourly)
    captures = table(("Hour","Captured CPT seconds","Captured CPS seconds"),
                     [(h,r["cpt_seconds"],r["srb_seconds"]) for h,r in zip(report["hours"],report["mapped_captured_by_hour"])])
    reasons = table(("Reason","Rows","Observed CPT seconds","Observed CPS seconds"),
                    [(k,v["rows"],v["cpt_seconds"],v["srb_seconds"]) for k,v in q["unassigned"].items()])
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{safe(title)}</title>
<style>body{{font:15px system-ui;color:#183044;background:#f5f7f8;padding:clamp(10px,3vw,40px);max-width:1400px;margin:auto}}section{{background:white;border:1px solid #ced8dd;border-radius:8px;padding:16px;margin:12px 0}}h1,h2{{margin:.4em 0}}p{{line-height:1.5}}.scroll{{overflow:auto;max-height:500px}}table{{border-spacing:0;width:100%;font-size:14px}}th,td{{text-align:left;padding:7px 9px;white-space:nowrap;border-bottom:1px solid #e0e6e9}}th{{position:sticky;top:0;background:#e8f2f2}}</style>
<h1>{safe(title)}</h1><p>{safe(report['cpc'])} · {safe(', '.join(report['lpars']))} · Hour starting {safe(report.get('window_hour') or report['peak_hour'])}</p>
<p>Four-hour window from {safe(report['window_start'])} up to {safe(report['window_end_exclusive'])} (exclusive), local system clock.</p>
{scope_panel}{comparison}
<section><h2>Ranked job runs</h2><p>Sorted by measured {safe('CPT' if report['rank_by']=='cpt' else 'CPS')} seconds in the window. A dash means the timer had no valid observations. For partly missing timers, totals include recorded values only.</p>{ranked}</section>
<section><h2>Run breakdown by hour</h2><p>CPU within an interval that crosses a boundary is apportioned in proportion to elapsed time. Each observed hour uses CPT + CPS seconds times the matching writer’s physical software rate. One quarter of that measured service contributes to the four-hour estimate. Each run subtotal covers its observed intervals. A missing counter or unusable rate leaves the affected conversion unresolved. Other processor accounting components and product cost remain outside this estimate.</p>{by_hour}</section>
<section><h2>Captured counters and coverage</h2>{captures}<p>{q['mapped_interval_rows']} mapped intervals, {q['exact_duplicate_rows']} duplicate rows, {q['prorated_rows']} intervals prorated, {len(report['jobs'])} identified runs. Total job capture and unmeasured CPU remain unknown. Mapped LPARs without observations: {safe(', '.join(q['lpars_without_records']) or 'none')}.</p>
<h3>Unassigned intervals</h3><p>Missing identities stay in captured totals. Intervals without a single valid mapping are shown here separately because the selected CPC cannot be established.</p>{reasons}</section></html>"""


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("jobs", type=Path)
    cli.add_argument("--map", required=True, type=Path)
    cli.add_argument("--cpc", required=True)
    cli.add_argument("--peak-hour", required=True)
    cli.add_argument("--lpar", action="append", dest="lpars")
    cli.add_argument("--rank-by", choices=METRICS, default="cpt")
    cli.add_argument("--html", type=Path)
    args = cli.parse_args()
    try:
        report = build(args.jobs, load_mapping(args.map), args.cpc, args.peak_hour,
                       lpars=args.lpars, rank_by=args.rank_by)
        if args.html:
            if args.html.resolve() in (args.map.resolve(), args.jobs.resolve()):
                raise ValueError("output collides with an input")
            args.html.write_text(html(report), encoding="utf-8")
        print(json.dumps(report, indent=2))
    except (OSError, ValueError, ArithmeticError, TypeError) as exc:
        cli.exit(2, f"error: {exc}\n")
