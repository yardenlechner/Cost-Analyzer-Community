"""Join explicitly declared SMF 30 runs to WLM observations within a product window."""
from collections import Counter, defaultdict
import csv
from datetime import datetime
from io import StringIO

from peak_jobs import clock, empty_cells, text_number, tod_matches
from smf30 import native_writer_issue
from workload_rollup import STATUSES

RUN = ("cpc", "lpar", "sid", "job", "jes_id", "reader_start_local")
WORKLOAD = ("sysplex", "policy", "workload")
MAP_FIELDS = (*RUN, *WORKLOAD, "evidence")
BUCKETS = ("selected", "other", "unresolved", "captured_mapped")
COUNTERS = ("cpt_seconds", "cps_seconds")
STATUSES = {
    **STATUSES,
    "unaligned_local_hour": "Writer hour does not align exactly to a local hour",
    "ambiguous_local_hour": "Competing WLM writer hours share this local label",
    "no_local_hour": "No WLM writer hour for this local label in the UTC bounds",
    "writer_sid_mismatch": "WLM and SMF 30 writer SID differ",
    "writer_subsystem_mismatch": "SMF 30 system or sysplex contradicts the WLM writer",
    "invalid_smf30_subsystem": "SMF 30 subsystem identity section is malformed",
    "tod_clock_mismatch": "SMF 30 TOD does not agree with the WLM UTC hour",
    "no_run_mapping": "No explicit workload assignment for the identified run",
    "missing_run_identity": "Captured SMF 30 interval lacks a run identity",
}


def read_map(contents, model, sid_map):
    assignments = {}
    with StringIO(contents.decode("utf-8-sig"), newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        try:
            if len(reader.fieldnames or ()) != len(MAP_FIELDS) or set(reader.fieldnames or ()) != set(MAP_FIELDS):
                raise ValueError("expected " + ",".join(MAP_FIELDS))
            for row in reader:
                if set(row) != set(MAP_FIELDS) or any(row[key] is None or row[key] != row[key].strip()
                                                     or (not row[key] and key != "jes_id") for key in MAP_FIELDS):
                    raise ValueError("supply every field without surrounding whitespace (JES ID may be empty)")
                row["reader_start_local"] = clock(row["reader_start_local"]).isoformat()
                cpc, lpar, sid = (row[key] for key in RUN[:3])
                if lpar not in model["cpcs"].get(cpc, ()) or sid_map.get(sid) != (cpc, lpar):
                    raise ValueError("run CPC/LPAR/SID must match the report model and SID map")
                key = tuple(row[field] for field in RUN)
                if key in assignments:
                    raise ValueError("duplicate run assignment")
                assignments[key] = tuple(row[field] for field in WORKLOAD), row["evidence"]
        except (ValueError, csv.Error) as exc:
            raise ValueError(f"workload job map line {reader.line_num or 1}: {exc}") from exc
    return assignments


def label_data(choice):
    return dict(zip(WORKLOAD, choice))


class WorkloadHours:
    """Index W01's own guarded whole-hour evidence by local member clock."""

    def __init__(self, rollup, assignments, *, map_supplied):
        self.assignments = assignments
        self.map_supplied = map_supplied
        self.aligned = defaultdict(list)
        self.unaligned = set()
        for scope in rollup["cpcs"]:
            names = [(row["sysplex"], row["policy"], row["name"]) for row in scope["workloads"]]
            for hour in scope["hours"]:
                by_member = defaultdict(dict)
                for identifier, observation in hour["observations"].items():
                    for lpar, contribution in observation["contributions"].items():
                        by_member[lpar][names[int(identifier)]] = contribution
                for lpar, info in hour["lpars"].items():
                    member = scope["cpc"], lpar
                    if info["hour_local"] is not None:
                        self.aligned[(*member, info["hour_local"])].append(
                            (hour["hour_utc"], info, by_member[lpar]))
                    self.unaligned.update((*member, local) for local in info["local_hour_candidates"])

    def hour(self, cpc, lpar, local):
        key = cpc, lpar, local
        matches = self.aligned.get(key, ())
        if len(matches) == 1 and key not in self.unaligned:
            utc, info, observations = matches[0]
            return utc, info.get("writer"), info["status"], observations
        status = "ambiguous_local_hour" if matches else "unaligned_local_hour" if key in self.unaligned else "no_local_hour"
        return None, None, status, {}

    def window(self, accounting):
        evidence = accounting["_workload_evidence"]
        cpc, hours, lpars = accounting["cpc"], accounting["hours"], accounting["lpars"]
        book = {(lpar, i): self.hour(cpc, lpar, local) for lpar in lpars for i, local in enumerate(hours)}
        groups = defaultdict(list)
        unresolved = defaultdict(list)
        all_chunks = defaultdict(list)
        linked = defaultdict(lambda: defaultdict(list))
        choices = {label for _, _, _, observed in book.values() for label in observed}
        for (lpar, i), (cells, rows) in evidence["unidentified"].items():
            item = (cells, rows)
            unresolved[lpar, i].append(("missing_run_identity", item))
            all_chunks[lpar, i].append(item)
        for run, hourly_cells, service in evidence["groups"]:
            assignment = self.assignments.get(run)
            choice, source = assignment or (None, None)
            if choice is not None:
                choices.add(choice)
            lpar, sid = run[1:3]
            matched, withheld = [], []
            for i, observed in enumerate(service):
                if not observed.rows:
                    continue
                item = hourly_cells[i], observed.rows
                all_chunks[lpar, i].append(item)
                utc, writer, status, observations = book[lpar, i]
                native_writers = evidence["native_writers"][run][i]
                why = link_issue(choice, status, writer, sid, observations, hours[0], hours[i], utc,
                                 evidence["clock_offsets"][sid], native_writers=native_writers)
                if why is not None:
                    unresolved[lpar, i].append((why, item))
                    withheld.append(dict(hour_local=hours[i], reason=why))
                else:
                    linked[lpar, i][choice].append(item)
                    matched.append(dict(hour_local=hours[i], hour_utc=utc, intervals=observed.rows,
                                        smf30_writer_evidence=[dict(system=system, sysplex=sysplex, status=status or "not_recorded")
                                                               for system, sysplex, status in sorted(native_writers)],
                                        **counter_report(hourly_cells[i]), **observed.report()))
            if matched:
                groups[choice].append((run, source, matched, withheld))

        def selected(choice):
            rows = []
            for (lpar, i), (utc, writer, status, observations) in book.items():
                seen = observations.get(choice)
                wlm_status = status if status != "measured" else (
                    "unobserved_workload" if choice not in observations else
                    "unmeasured_period" if seen is None else "measured")
                unknown = unresolved[lpar, i]
                measured = linked[lpar, i]
                rows.append(dict(lpar=lpar, hour_local=hours[i], hour_utc=utc, writer=writer, wlm_status=wlm_status,
                                 wlm_gp_seconds=seen["gp_seconds"] if seen is not None else None,
                                 wlm_million_su=seen["million_su"] if seen is not None else None,
                                 selected=subtotal(measured.get(choice, ())),
                                 other=subtotal(item for key, items in measured.items() if key != choice for item in items),
                                 unresolved=subtotal(item for _, item in unknown),
                                 unresolved_reasons=dict(sum_reasons(unknown)), captured_mapped=subtotal(all_chunks[lpar, i])))
            jobs = [dict(**dict(zip(RUN, run)), evidence=source, matched_hours=matched, withheld_hours=withheld)
                    for run, source, matched, withheld in groups.get(choice, ())]
            return dict(**(label_data(choice) if choice is not None else {}), coverage=rows, jobs=jobs)

        return dict(map_supplied=self.map_supplied, statuses=STATUSES,
                    outside_mapped_scope={key: item for key, item in accounting["quality"]["unassigned"].items()
                                          if key != "missing_run_identity"},
                    workloads=[selected(choice) for choice in sorted(choices)],
                    coverage_without_workload=None if choices else selected(None)["coverage"])


def link_issue(choice, status, writer, sid, observations, first_local, local, utc, clock_offsets, *, native_writers=()):
    if choice is None:
        return "no_run_mapping"
    if status != "measured":
        return status
    if writer is None or writer["sid"] != sid:
        return "writer_sid_mismatch"
    native_issue = native_writer_issue(writer, native_writers)
    if native_issue:
        return native_issue
    if not tod_matches(utc, local, first_local, clock_offsets):
        return "tod_clock_mismatch"
    if choice not in observations:
        return "unobserved_workload"
    if observations[choice] is None:
        return "unmeasured_period"
    return None


def counter_report(cells):
    return {name: text_number(total) if count else None for name, (total, count) in zip(COUNTERS, cells)}


def subtotal(items):
    output = empty_cells()
    fragments = 0
    for cells, count in items:
        fragments += count
        for result, (amount, known) in zip(output, cells):
            result[0] += amount
            result[1] += known
    return dict(fragments=fragments, cpt_known_fragments=output[0][1], cps_known_fragments=output[1][1],
                **counter_report(output))


def sum_reasons(items):
    reasons = Counter()
    for reason, (_, count) in items:
        reasons[reason] += count
    return reasons
