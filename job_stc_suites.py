"""Apply explicit, disjoint site Suite memberships to recorded SMF 30 counters."""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
import json

from mvm import csv_line
import peak_jobs
from usage_period import site_hour, HOUR
from workload_peak_jobs import RUN

SCHEMA = "workbench-job-stc-suites-v1"
REPORT = "job-stc-suites"
INPUT = "job-stc-suites-selection.json"
BASIS = ("Recorded SMF 30-2/3 processor accounting on selected LPARs. The residual is the known unassigned part "
         "of the same mapped counters, not all LPAR CPU, unrecorded work, a WLM allocation or a charge.")
COUNTERS = ("cpt_seconds", "cps_seconds", "cpt_plus_cps_seconds")
KEYS = ("captured", "assigned", "residual", "identified_residual", "unidentified_residual", "unverified_residual")
BUCKETS = (
    ("captured", "Captured mapped SMF 30"), ("assigned", "Assigned to a Suite"), ("residual", "Residual in mapped SMF 30"),
    ("identified_residual", "Identified, no Suite"), ("unidentified_residual", "Unidentified run"),
    ("unverified_residual", "Unverified mapped evidence"),
)


def clean(value, *, blank=False):
    return isinstance(value, str) and value == value.strip() and (blank or bool(value))


def key(member):
    return tuple(member[field] for field in RUN)


def read_selection(data, model, identity):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate JSON key in Job/STC Suites selection")
        return result

    source = json.loads(data, object_pairs_hook=unique)
    if (not isinstance(source, dict) or set(source) != {"schema", "cpc", "endpoint_local", "lpars", "suites"}
            or source["schema"] != SCHEMA):
        raise ValueError(f"Job/STC Suites requires {SCHEMA}, CPC, local endpoint, LPARs and Suites")
    cpc, members = source["cpc"], source["lpars"]
    if not clean(cpc) or cpc not in model["cpcs"]:
        raise ValueError("select an exact modeled CPC for Job/STC Suites")
    if (not isinstance(members, list) or not members or any(not clean(lpar) for lpar in members)
            or len(set(members)) != len(members) or not set(members) <= set(model["cpcs"][cpc])):
        raise ValueError("select distinct modeled LPARs on the chosen CPC")
    if not {lpar for lpar in members} <= {lpar for machine, lpar in identity.values() if machine == cpc}:
        raise ValueError("each selected Suite LPAR needs an explicit SID mapping")
    endpoint = site_hour(source["endpoint_local"])
    left, right = endpoint - 3 * HOUR, endpoint + HOUR
    if left < site_hour(model["start"]) or right > site_hour(model["end"]):
        raise ValueError("the four-hour Suite window must be within the modeled site-local hours")
    suites = source["suites"]
    if not isinstance(suites, list) or not suites:
        raise ValueError("select at least one named Job/STC Suite")
    seen_names, seen_runs = set(), set()
    for suite in suites:
        if (not isinstance(suite, dict) or set(suite) != {"name", "members"} or not clean(suite["name"])
                or not isinstance(suite["members"], list) or not suite["members"]):
            raise ValueError("each Suite requires a name and at least one member")
        if suite["name"] in seen_names:
            raise ValueError("duplicate Suite name")
        seen_names.add(suite["name"])
        for member in suite["members"]:
            if (not isinstance(member, dict) or set(member) != {*RUN, "evidence"}
                    or any(not clean(value, blank=field == "jes_id") for field, value in member.items())):
                raise ValueError("each Suite member requires one exact run identity and nonempty site evidence")
            try:
                member["reader_start_local"] = peak_jobs.clock(member["reader_start_local"]).isoformat()
            except ValueError as exc:
                raise ValueError("Suite reader start must be a valid site-local timestamp without an offset") from exc
            if member["cpc"] != cpc or member["lpar"] not in members or identity.get(member["sid"]) != (cpc, member["lpar"]):
                raise ValueError("Suite member identity must agree with the chosen CPC, LPAR selection and SID map")
            ident = key(member)
            if ident in seen_runs:
                raise ValueError("duplicate or overlapping Suite membership for the same full Job/STC run identity")
            seen_runs.add(ident)
    source["endpoint_local"] = endpoint.isoformat()
    source["lpars"] = sorted(members)
    return source


def window_hours(selection):
    last = site_hour(selection["endpoint_local"])
    return [(last - i * HOUR).isoformat() for i in (3, 2, 1, 0)]


@dataclass
class Known:
    """Exact known counters, recording unavailable fragments separately from measured zero."""
    cell: list = field(default_factory=peak_jobs.empty_cells)
    fragments: int = 0

    def merge(self, cell, n):
        for target, (total, count) in zip(self.cell, cell):
            target[0] += total
            target[1] += count
        self.fragments += n

    def add(self, other):
        self.merge(other.cell, other.fragments)

    def display(self, supported=True):
        cpt, cps = [peak_jobs.text_number(total) if n else None for total, n in self.cell]
        complete = bool(self.fragments) and all(n == self.fragments for _, n in self.cell)
        combined = peak_jobs.text_number(sum(total for total, _ in self.cell)) if complete and supported else None
        return dict(cpt_seconds=cpt, cps_seconds=cps, cpt_plus_cps_seconds=combined, fragments=self.fragments,
                    cpt_observations=self.cell[0][1], cps_observations=self.cell[1][1])


def evaluate(selection, jobs_source, identity, writer_hours):
    cpc, lpars, hours = selection["cpc"], selection["lpars"], window_hours(selection)
    accounting = peak_jobs.build(jobs_source, identity, cpc, site_hour(hours[-1]), lpars=lpars,
                                 measurement_evidence=True, workload_evidence=True)
    evidence = accounting["_workload_evidence"]
    captured = accounting["_measurement_evidence"]
    groups = {run: (cells, services) for run, cells, services in evidence["groups"]}
    assignments = {key(member) for suite in selection["suites"] for member in suite["members"]}
    cells, lpar_totals = {}, {lpar: defaultdict(Known) for lpar in lpars}
    for lpar in lpars:
        for i, hour in enumerate(hours):
            clock = writer_hours.get((cpc, lpar, hour))
            raw, n, parts = captured.get((lpar, i), (peak_jobs.empty_cells(), 0, set()))
            _, issues = peak_jobs.measurement_cell(raw, n, parts, clock, hours[0], hour)
            cells[lpar, i] = dict(lpar=lpar, hour_local=hour, hour_utc=clock[0].isoformat() if clock else None,
                                  rmf_writer=dict(zip(("sysplex", "system", "sid"), clock[1])) if clock else None,
                                  issues=issues, clocks=clock, totals=defaultdict(Known))
            cells[lpar, i]["totals"]["captured"].merge(raw, n)
    offsets = {site_hour(cell["hour_local"]) - cell["clocks"][0].replace(tzinfo=None)
               for cell in cells.values() if cell["clocks"] is not None}
    if len(offsets) > 1:
        for cell in cells.values():
            cell["issues"].append("inconsistent_site_clock_in_selected_window")
    writer_breakers = {"no_unique_rmf_writer_hour", "smf30_writer_sid_mismatch", "invalid_smf30_subsystem",
                       "writer_subsystem_mismatch", "tod_clock_mismatch", "inconsistent_site_clock_in_selected_window"}
    blocked = {loc for loc, cell in cells.items() if writer_breakers.intersection(cell["issues"])}
    # Classify each fragment once. An unsupported timing/identity retains the raw counters in a separate residual.
    remaining_runs = []
    for run, (by_hour, service) in sorted(groups.items()):
        for i, hour in enumerate(service):
            loc = run[1], i
            if hour.rows:
                bucket = "unverified_residual" if loc in blocked else "assigned" if run in assignments else "identified_residual"
                cells[loc]["totals"][bucket].merge(by_hour[i], hour.rows)
                if bucket != "assigned":
                    amount = Known()
                    amount.merge(by_hour[i], hour.rows)
                    remaining_runs.append(dict(zip(RUN, run), bucket=bucket, hour_local=hours[i],
                                               hour_utc=cells[loc]["hour_utc"], observed=amount.display()))
    for loc, (contents, n) in evidence["unidentified"].items():
        bucket = "unverified_residual" if loc in blocked else "unidentified_residual"
        cells[loc]["totals"][bucket].merge(contents, n)
    public_cells = []
    for (lpar, i), cell in cells.items():
        cell.pop("clocks")
        amounts = cell.pop("totals")
        for bucket in KEYS[3:]:
            amounts["residual"].add(amounts[bucket])
        for bucket in KEYS:
            lpar_totals[lpar][bucket].add(amounts[bucket])
        public_cells.append(dict(cell, totals={bucket: amounts[bucket].display() for bucket in KEYS}))
    suites = []
    for suite in selection["suites"]:
        total, details, lpar_sums = Known(), [], defaultdict(Known)
        for member in suite["members"]:
            run = key(member)
            lpar = member["lpar"]
            known, run_hours, withheld = Known(), [], 0
            recorded = groups.get(run)
            if recorded:
                by_hour, service = recorded
                for i, hour in enumerate(service):
                    if not hour.rows:
                        continue
                    at = lpar, i
                    raw = Known()
                    raw.merge(by_hour[i], hour.rows)
                    qualifies = at not in blocked
                    if qualifies:
                        known.add(raw)
                    else:
                        withheld += raw.fragments
                    run_hours.append(dict(hour_local=hours[i], hour_utc=cells[at]["hour_utc"],
                                          status="attributed" if qualifies else "withheld", observed=raw.display()))
            status = ("unobserved" if not recorded else "unverified" if not known.fragments else
                      "partial" if withheld or known.display()["cpt_plus_cps_seconds"] is None else "observed")
            total.add(known)
            lpar_sums[lpar].add(known)
            details.append(dict(member, status=status, totals=known.display(supported=(status == "observed")),
                                withheld_fragments=withheld, hours=run_hours))
        complete = all(member["status"] == "observed" for member in details)
        sums = {lpar: tm.display(supported=all(row["status"] == "observed" for row in details if row["lpar"] == lpar))
                for lpar, tm in sorted(lpar_sums.items())}
        suites.append(dict(name=suite["name"], totals=total.display(supported=complete), by_lpar=sums,
                           status="observed" if complete else "partial" if total.fragments else "unavailable", members=details))
    quality = accounting["quality"]
    return dict(schema=SCHEMA, basis=BASIS, cpc=cpc, lpars=lpars, endpoint_local=hours[-1],
                window_start_local=hours[0], window_end_exclusive_local=accounting["window_end_exclusive"], hours=hours,
                suites=suites, lpar_hours=public_cells, residual_run_hours=remaining_runs, complete_lpar_cpu_seconds=None,
                lpar_totals={lpar: {bucket: amounts[bucket].display() for bucket in KEYS}
                             for lpar, amounts in lpar_totals.items()},
                outside_mapped_scope={reason: item for reason, item in quality["unassigned"].items()
                                      if reason != "missing_run_identity"},
                quality={name: quality[name] for name in ("mapped_interval_rows", "exact_duplicate_rows", "prorated_rows", "other_cpc_or_lpar_rows")},
                selection=selection)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=True, indent=2) + "\n").encode()


CSV_FIELDS = ("record", "cpc", "window_start_local", "endpoint_local", "window_end_exclusive_local", "lpar", "suite", "bucket",
              "hour_local", "hour_utc", "rmf_sysplex", "rmf_system", "rmf_sid", "sid", "job", "jes_id", "reader_start_local", "evidence", "status", "issues",
              *COUNTERS, "fragments", "cpt_observations", "cps_observations")


def csv_bytes(report):
    context = {field: report[field] for field in ("cpc", "window_start_local", "endpoint_local", "window_end_exclusive_local")}
    lines = [csv_line(CSV_FIELDS)]

    def add(kind, values, **fields):
        row = dict(context, record=kind)
        row.update(fields, **values)
        lines.append(csv_line(Decimal(row[column]) if column in COUNTERS and row.get(column) is not None
                              else row.get(column) for column in CSV_FIELDS))

    for suite in report["suites"]:
        name = suite["name"]
        add("suite", suite["totals"], suite=name, status=suite["status"])
        for lpar, values in suite["by_lpar"].items():
            add("suite_lpar", values, suite=name, lpar=lpar)
        for member in suite["members"]:
            identity = {field: member[field] for field in (*RUN, "evidence")}
            add("member", member["totals"], suite=name, status=member["status"], **identity)
            for hour in member["hours"]:
                add("member_hour", hour["observed"], suite=name, status=hour["status"], hour_local=hour["hour_local"],
                    hour_utc=hour["hour_utc"], **identity)
    for row in report["residual_run_hours"]:
        fields = {field: row[field] for field in (*RUN, "bucket", "hour_local", "hour_utc")}
        add("residual_run_hour", row["observed"], **fields)
    for lpar, totals in report["lpar_totals"].items():
        for bucket, cell in totals.items():
            add("lpar_window", cell, lpar=lpar, bucket=bucket)
    for cell in report["lpar_hours"]:
        for bucket, values in cell["totals"].items():
            add("lpar_hour", values, lpar=cell["lpar"], bucket=bucket, hour_local=cell["hour_local"],
                hour_utc=cell["hour_utc"], issues=" · ".join(cell["issues"]),
                **{f"rmf_{name}": value for name, value in (cell["rmf_writer"] or {}).items()})
    for reason, entry in sorted(report["outside_mapped_scope"].items()):
        add("outside_mapped_scope", {"cpt_seconds": entry["cpt_seconds"], "cps_seconds": entry["srb_seconds"]},
            status=reason, fragments=entry["rows"])
    return ("\ufeff" + "".join(lines)).encode()
