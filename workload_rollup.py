"""Same-CPC, same-UTC-hour roll-ups of measured RMF WLM workload names."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from fractions import Fraction
import struct

from attribution import class_period_seconds, interval_id, physical_service_rate, section_bytes
from gp_control import _display, local_clock
from smf72 import name

ONE_HOUR = timedelta(hours=1)
STATUSES = {
    "measured": "Measured",
    "missing_70_1": "No matching RMF 70-1 capture",
    "missing_72_3": "No matching RMF 72-3 service evidence for every interval",
    "unplaceable": "Writer identity or UTC time cannot be established",
    "ambiguous_writer": "Conflicting writer identity",
    "invalid_70_1": "Duplicate, skipped or unconvertible RMF 70-1 interval",
    "invalid_72_3": "Duplicate, skipped or unusable RMF 72-3 service evidence",
    "incomplete_hour": "Intervals do not cover the same whole UTC hour without gaps or overlaps",
    "changed_roster": "Observed WLM policy or service-period roster changed within the hour",
    "unmeasured_period": "Resource consumption unavailable for a workload period",
    "unobserved_workload": "Selected sysplex, policy and workload not observed",
}


def floor_hour(stamp):
    return stamp.replace(minute=0, second=0, microsecond=0)


def bounds_from_model(model):
    try:
        spec = model["planning_bounds_utc"]
        raw = (spec["start"], spec["end"])
        if not all(isinstance(stamp, str) for stamp in raw):
            raise ValueError
        start, end = (datetime.fromisoformat(stamp.replace("Z", "+00:00")) for stamp in raw)
        if start.utcoffset() is None or end.utcoffset() is None:
            raise ValueError
        start, end = (stamp.astimezone(timezone.utc) for stamp in (start, end))
        if end <= start or any(stamp != floor_hour(stamp) for stamp in (start, end)):
            raise ValueError
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError("workload roll-up requires increasing whole UTC hours in planning_bounds_utc") from exc
    return start, end


def writer_id(record, sid):
    product = section_bytes(record, 0, 104)
    return (name(product[88:96]), name(product[96:104]), sid, product[50])


class Capture:
    def __init__(self, model, mapping, *, seconds_only=False):
        self.start, self.end = bounds_from_model(model)
        self.roster = {cpc: sorted(set(lpars)) for cpc, lpars in model["cpcs"].items() if lpars}
        self.cpu = defaultdict(dict)
        self.periods = defaultdict(dict)
        self.issues_72 = set()
        self.writer_members = defaultdict(set)
        self.bad_70_members = set()
        self.bad_72_writers = set()
        self.sid_writers = defaultdict(set) if mapping is not None else None
        self.seconds_only = seconds_only

    def in_range(self, key):
        start, duration = key[-2:]
        return start < self.end and start + duration > self.start

    def add_70(self, record, sample):
        member = sample.cpc, sample.lpar
        if sample.lpar not in self.roster.get(sample.cpc, ()):
            return
        try:
            key = interval_id(record, sample.sid, sample.start, sample.duration, check_samples=False)
        except ValueError:
            self.bad_70_members.add(member)
            return
        if not self.in_range(key):
            return
        self.writer_members[key[:4]].add(member)
        if self.sid_writers is not None:
            self.sid_writers[sample.sid].add(key[:4])
        try:
            # A seconds-only caller still needs a valid matching writer interval,
            # but does not need the capacity-side coefficient for an SU conversion.
            rate = Fraction(1) if self.seconds_only else physical_service_rate(section_bytes(record, 1, 232))
            if section_bytes(record, 0, 104)[30] & 0x40 or key in self.cpu[member]:
                rate = None
        except ValueError:
            rate = None
        self.cpu[member][key] = (sample.start, rate)

    def add_72(self, record, rows):
        if not rows or rows[0]["class_type"] != "service":
            return
        first = rows[0]
        try:
            key = interval_id(record, first["sid"], datetime.fromisoformat(first["interval_start_local"]),
                              timedelta(milliseconds=first["duration_ms"]), check_samples=False)
        except ValueError:
            self.bad_72_writers.add(writer_id(record, first["sid"]))
            return
        if not self.in_range(key):
            return
        try:
            if (name(record[18:22]) != "RMF" or section_bytes(record, 0, 104)[30] & 0x40
                    or not first["policy_available"] or not first["activity_available"]
                    or not all(first[field] for field in ("policy", "class_name", "workload"))):
                raise ValueError
            control = section_bytes(record, 1, 248)
            offset, size, count = struct.unpack_from(">IHH", record, 60)
            declared = int.from_bytes(control[160:162], "big")  # R723MCPG
            if not 1 <= declared <= 8 or count != declared or {row["period"] for row in rows} != set(range(1, count + 1)):
                raise ValueError("invalid service period directory")
            periods = self.periods[key]
            for i, (row, seconds) in enumerate(class_period_seconds(record, rows, control)):
                label = (row["policy"], row["class_name"], row["period"])
                if label in periods:
                    raise ValueError
                measured = bool(record[offset + i*size + 7] & 0x80)  # R723CADF resource consumption available.
                periods[label] = (row["workload"], seconds if measured else None)
        except ValueError:
            self.issues_72.add(key)

    def hour_keys(self, records):
        hours = defaultdict(set)
        for key in records:
            stamp, span = key[-2:]
            hour = max(self.start, floor_hour(stamp))
            stop = min(self.end, stamp + span)
            while hour < stop:
                hours[hour].add(key)
                hour += ONE_HOUR
        return hours

    def member_hour(self, member, hour, cpu_keys, service_keys, *, exact=None):
        writers = {key[:4] for key in cpu_keys | service_keys}
        captures = self.cpu[member]
        paired = len(cpu_keys & service_keys)
        local = candidates = None
        if cpu_keys:
            clocks = []
            for key in cpu_keys:
                start, span = key[-2:]
                first, last = max(hour, start), min(hour + ONE_HOUR, start + span)
                clocks.append((first, captures[key][0] + (first - start), last - first))
            local, candidates = local_clock(clocks)
        writer = next(iter(writers)) if len(writers) == 1 else None
        info = dict(status="measured", hour_local=local, local_hour_candidates=candidates or [],
                    matched_intervals=paired,
                    writer=dict(zip(("sysplex", "system", "sid", "partition"), writer)) if writer else None)
        if member in self.bad_70_members or writers & self.bad_72_writers:
            info["status"] = "unplaceable"
        elif any(len(self.writer_members[w]) > 1 or
                 (self.sid_writers is not None and len(self.sid_writers[w[2]]) > 1) for w in writers):
            info["status"] = "ambiguous_writer"
        elif not cpu_keys:
            info["status"] = "missing_70_1"
        elif len(writers) != 1:
            info["status"] = "ambiguous_writer"
        elif any(captures[key][1] is None for key in cpu_keys):
            info["status"] = "invalid_70_1"
        elif service_keys & self.issues_72:
            info["status"] = "invalid_72_3"
        elif cpu_keys - service_keys:
            info["status"] = "missing_72_3"
        elif service_keys - cpu_keys:
            info["status"] = "incomplete_hour"
        if info["status"] != "measured":
            return info, {}

        cursor = hour
        roster = None
        amounts = defaultdict(lambda: [Fraction(), None if self.seconds_only else Fraction()])
        unmeasured = set()
        intervals = []
        for key in sorted(cpu_keys):
            start, span = key[-2:]
            if cursor != start or start + span > hour + ONE_HOUR:
                info["status"] = "incomplete_hour"
                return info, {}
            cursor = start + span
            periods = self.periods[key]
            current_roster = {label: observed[0] for label, observed in periods.items()}
            if (len({label[0] for label in current_roster}) != 1
                    or (roster is not None and current_roster != roster)):
                info["status"] = "changed_roster"
                return info, {}
            roster = current_roster
            interval = defaultdict(Fraction)
            unavailable = set()
            for (policy, _, _), (workload, seconds) in periods.items():
                label = (writer[0], policy, workload)
                if seconds is None:
                    unmeasured.add(label)
                    unavailable.add(label)
                else:
                    amount = amounts[label]
                    amount[0] += seconds
                    if not self.seconds_only:
                        amount[1] += seconds * captures[key][1]
                        if exact is not None:
                            interval[label] += seconds * captures[key][1]
            if exact is not None:
                interval.update((label, None) for label in unavailable)
                intervals.append((start, cursor, captures[key][1], dict(interval)))
        if cursor != hour + ONE_HOUR:
            info["status"] = "incomplete_hour"
            return info, {}
        amounts.update((label, None) for label in unmeasured)
        if exact is not None:
            exact.update(intervals=intervals, service_periods=roster,
                         workloads={key: value[1] if value is not None else None for key, value in amounts.items()})
        return info, amounts

    def build(self, *, exact=None):
        """Optionally retain unrounded per-writer-hour and interval evidence for replay."""
        if self.seconds_only:
            raise ValueError("a seconds-only capture has no public service-unit roll-up")
        service_by_member = defaultdict(set)
        for key in self.periods.keys() | self.issues_72:
            for member in self.writer_members.get(key[:4], ()):
                service_by_member[member].add(key)

        scopes = []
        for cpc, roster in sorted(self.roster.items()):
            cpu_hours = {lpar: self.hour_keys(self.cpu[cpc, lpar]) for lpar in roster}
            service_hours = {lpar: self.hour_keys(service_by_member[cpc, lpar]) for lpar in roster}
            hours = []
            names = set()
            hour = self.start
            while hour < self.end:
                members, observed = {}, defaultdict(dict)
                for lpar in roster:
                    captured = {} if exact is not None else None
                    members[lpar], amounts = self.member_hour((cpc, lpar), hour, cpu_hours[lpar].get(hour, set()),
                                                              service_hours[lpar].get(hour, set()), exact=captured)
                    if captured is not None:
                        exact[cpc, lpar, hour] = {**members[lpar], **captured}
                    for label, amount in amounts.items():
                        observed[label][lpar] = amount
                names.update(observed)
                workloads = {}
                for label, contributions in observed.items():
                    known = [amount for amount in contributions.values() if amount is not None]
                    count = len(known)
                    workloads[label] = dict(
                        known_subtotal_gp_seconds=_display(sum(row[0] for row in known)) if known else None,
                        known_subtotal_million_su=_display(sum(row[1] for row in known)) if known else None,
                        measured_lpars=count,
                        contributions={lpar: dict(gp_seconds=_display(amount[0]), million_su=_display(amount[1]))
                                       if amount is not None else None for lpar, amount in contributions.items()})
                hours.append((hour.isoformat(), members, workloads))
                hour += ONE_HOUR

            index = {label: i for i, label in enumerate(sorted(names))}
            scopes.append(dict(cpc=cpc, expected_lpars=roster,
                               workloads=[dict(sysplex=s, policy=p, name=n) for s, p, n in index],
                               hours=[dict(hour_utc=stamp, lpars=members,
                                           observations={str(index[label]): row for label, row in workloads.items()})
                                      for stamp, members, workloads in hours]))
        return dict(
            start_utc=self.start.isoformat(), end_exclusive_utc=self.end.isoformat(),
            basis="Captured GP per matched RMF 72-3 service class period, with normalized zIIP/zAAP execution removed. "
                  "Million SU use each matching RMF 70-1 software rate before addition. Not billable MSU, R4HA or product activity.",
            dimension="WLM workload name within separately recorded sysplex and policy labels. "
                      "Equal names do not verify identical policy revisions or business classifications.",
            missing_definition="For the selected scope/hour/workload index, an absent member contribution is unknown, "
                               "not zero. Its scope/hour LPAR status explains unusable input; a measured LPAR without "
                               "this label did not have an observed matching workload. An explicit null contribution "
                               "means the identified workload had an unmeasured service period. An absent observation "
                               "has no known subtotal. Include every expected LPAR when reading coverage.",
            scope_limit="Report classes and other breakdown axes are not included. The GP conversion is not supported "
                        "when zCBP execution occurs, which the reader does not detect.",
            statuses=STATUSES, cpcs=scopes)
