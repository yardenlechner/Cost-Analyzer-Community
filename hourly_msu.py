"""Compare writer RMF 70-1 hourly GP dispatch estimates and reported rolling LAC."""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from functools import lru_cache

from analyze import rows
from attribution import interval_id, physical_service_rate
from gp_control import _display, dispatch_seconds, entries
import smf70


@dataclass(frozen=True, slots=True)
class Interval:
    writer: tuple | None
    utc: datetime | None
    duration: timedelta
    effective_seconds: Fraction | None
    observed_lac: int
    rate: Fraction | None
    issues: tuple
    native_identity: tuple = field(compare=False)


def _unchanged(value):
    return value


def observation(record, sample, *, share=_unchanged):
    sections = smf70._sections(record)
    cpu = smf70._single(record, sections[1], 40, "CPU control")
    issues = []
    try:
        *writer, utc, _ = interval_id(record, sample.sid, sample.start, sample.duration)
    except ValueError:
        issues.append("Skipped samples or writer clock/identity unavailable")
        writer = utc = None
    rate = physical_service_rate(cpu)
    if rate is None:
        issues.append("Stable physical CPU adjustment factor unavailable")
    dispatch, dispatch_issues = dispatch_seconds(record)
    issues.extend(reason.replace("_", " ").capitalize() for reason in dispatch_issues)
    machine = smf70._machine(cpu)
    if not machine:
        issues.append("Physical CPC identity unavailable")
    product = smf70._single(record, sections[0], 76, "RMF product")
    partition = product[50]
    parts = tuple(sorted(smf70._text(part[:8]) for part in entries(record, sections[4])
                         if len(part) >= 9 and part[8] == partition)) if len(sections) > 4 else ()
    if writer is not None:
        writer = (*writer, machine, parts)
    writer, duration, rate, issues, native = share((writer, sample.duration, rate, tuple(issues),
                                                  (machine, partition, parts)))
    return Interval(writer, utc, duration, dispatch[0] if dispatch else None, sample.r4ha, rate, issues, native)


def _remember(slots, key, value):
    """Keep the usual single observation inline and retain all distinct alternatives."""
    existing = slots.get(key)
    if existing is None:
        slots[key] = value
    elif isinstance(existing, set):
        existing.add(value)
    elif existing != value:
        slots[key] = {existing, value}


def _alternatives(slot):
    if slot is None:
        return ()
    if isinstance(slot, set):
        return slot
    return (slot,)


def ratio_source(groups, local, step):
    """Collect clock and physical writer candidates before the slot sets are consumed."""
    offsets, slots, names = set(), set(), set()
    for i, group in enumerate(groups):
        nominal = local + timedelta(minutes=i * step)
        for interval in group:
            if interval.utc is not None:
                offsets.add(nominal - interval.utc.replace(tzinfo=None))
            if interval.writer is not None:
                machine, part = interval.writer[4], interval.writer[3]
                if machine and len(interval.writer[5]) == 1 and interval.writer[5][0] not in ("", "PHYSICAL"):
                    slots.add((machine, part))
                    names.add(interval.writer[5][0])
    return offsets, slots, names


def overlapping_hour_labels(samples, step):
    """Identify cross-hour UTC overlaps even when the affected hour is partial."""
    timelines = defaultdict(set)
    for (cpc, lpar, local), slot in samples.items():
        hour = local.replace(minute=0, second=0, microsecond=0)
        for item in _alternatives(slot):
            if item.utc is not None:
                # Cap subsecond overrun at the nominal grid edge. A short
                # interval cannot introduce overlap beyond its observed time.
                end = item.utc + min(item.duration, step)
                timelines[cpc, lpar].add((item.utc, end, hour))

    conflicting = set()
    for (cpc, lpar), intervals in timelines.items():
        active = {}
        for begin, end, hour in sorted(intervals):
            active = {label: finish for label, finish in active.items() if finish > begin}
            if active.keys() - {hour}:
                conflicting.update((cpc, lpar, label) for label in active)
                conflicting.add((cpc, lpar, hour))
            active[hour] = max(end, active.get(hour, end))
    return conflicting


def site_clock_conflicts(samples, step):
    """Affirmative UTC disagreements in the same CPC's site-local hour labels."""
    clocks = defaultdict(set)
    for (cpc, _, local), slot in samples.items():
        label = local.replace(minute=0, second=0, microsecond=0)
        for item in _alternatives(slot):
            if item.utc is not None:
                clocks[cpc,label].add(local - item.utc.replace(tzinfo=None))
    conflicts = {key for key, offsets in clocks.items() if len(offsets) > 1}
    conflicts.update((cpc,label) for cpc, _, label in overlapping_hour_labels(samples,step))
    return conflicts


def scope_native_conflict(evidence, cpc, rosters, usage):
    """Return whether recorded RMF machine or partition evidence contradicts a modeled scope."""
    machines, partitions, aliases, names, slots = set(), defaultdict(set), defaultdict(set), {}, {}
    for period, machine_alias, lpar, serials, observed, _ in (evidence or {}).get("identities", ()):
        if period not in usage:
            continue
        for serial in serials:
            aliases[serial].add(machine_alias)
        if machine_alias != cpc or lpar not in rosters:
            continue
        machines.update(serials)
        for serial, slot, name in observed:
            partitions[lpar].add((serial or None, slot, name))
            if (slot in slots and slots[slot] != lpar) or (name in names and names[name] != lpar):
                return True
            slots[slot], names[name] = lpar, lpar
    return len(machines) > 1 or any(len(aliases[machine]) > 1 for machine in machines) or any(
        len({(slot, name) for _, slot, name in values}) > 1 for values in partitions.values())


class Capture:
    def __init__(self, model, *, retain_contributor_identities=False):
        self.start, self.end = (datetime.fromisoformat(model[key]) for key in ("start", "end"))
        self.step = model["interval_minutes"]
        self.members = model["cpcs"]
        self.series = {(cpc, lpar): [] for cpc, lpars in model["cpcs"].items() for lpar in lpars}
        self.products = list(model.get("products", {}))
        self.samples = {}
        self.contributor_native = {} if retain_contributor_identities else None
        # A writer normally repeats the same metadata for thousands of intervals.
        # Bound the cache in case every interval has a distinct context.
        self._share = lru_cache(maxsize=1024)(_unchanged)

    def add(self, record, sample):
        local = sample.start
        # The normal capacity grid validates its own configuration and input rows.
        # Leave unexpected aliases/times to that existing validator.
        if (self.start.tzinfo is None and self.end.tzinfo is None and self.start <= local < self.end
                and (sample.cpc, sample.lpar) in self.series):
            key = sample.cpc, sample.lpar, local
            interval = observation(record, sample, share=self._share)
            _remember(self.samples, key, interval)
            if self.contributor_native is not None:
                # Native identity does not participate in Interval equality.
                _remember(self.contributor_native, key, interval.native_identity)
            return interval

    def monthly_contributor_identities(self, policy):
        """Summarize affirmative native identity evidence without transferring raw records."""
        grouped = {}
        for cpc, lpar, local in self.samples:
            label = local.replace(minute=0, second=0, microsecond=0)
            usage = policy.key(label.isoformat())
            entry = grouped.setdefault((usage, cpc, lpar), dict(machines=set(), partitions=set(), unnamed=0))
            for machine, number, names in _alternatives(self.contributor_native.get((cpc, lpar, local))):
                if machine:
                    entry["machines"].add(machine)
                named = {name for name in names if name and name != "PHYSICAL"}
                if not machine or len(names) != 1 or len(named) != 1:
                    entry["unnamed"] += 1
                entry["partitions"].update((machine, number, name) for name in named)
        conflicts = defaultdict(set)
        for cpc, label in self.recorded_site_clock_conflicts():
            conflicts[policy.key(label.isoformat()), cpc].add(label.isoformat())
        self.contributor_native.clear()
        return dict(identities=[[*key, sorted(value["machines"]), sorted(value["partitions"]), value["unnamed"]]
                                for key, value in sorted(grouped.items())],
                    clock_conflicts=[[*key, sorted(times)] for key, times in sorted(conflicts.items())])

    def recorded_hour_native_identities(self):
        """Private raw machine/image candidates grouped by modeled site hour."""
        result = defaultdict(set)
        for (cpc, lpar, local), alternatives in self.contributor_native.items():
            key = cpc, lpar, local.replace(minute=0, second=0, microsecond=0).isoformat()
            result[key].update(_alternatives(alternatives))
        return result

    def recorded_site_clock_conflicts(self):
        return site_clock_conflicts(self.samples,timedelta(minutes=self.step))

    def build(self, result, activity=None, *, include_dispatch_volume=False, clock_evidence=None, ratio_evidence=None,
              job_writers=None, dispatch_evidence=None):
        """Optionally collect private dispatch, clock, or selected Job/STC writer evidence."""
        known = defaultdict(dict)
        if activity and self.products:
            for row in rows(activity, ("cpc", "lpar", "hour", "product", "active")):
                key = row["cpc"], row["lpar"], datetime.fromisoformat(row["hour"])
                known[key][row["product"]] = row["active"] == "1"
        overlapping = overlapping_hour_labels(self.samples, timedelta(minutes=self.step))
        for hour in result["hours"]:
            local = datetime.fromisoformat(hour["hour"])
            cpc = hour["cpc"]
            for lpar in self.members[cpc]:
                raw = hour["lpar_means"].get(lpar)
                average = consumed = raw_fraction = utc = None
                issues, alignment = set(), set()
                offsets, writer = set(), None
                slots = [(cpc, lpar, local + timedelta(minutes=m)) for m in range(0, 60, self.step)]
                if ratio_evidence is not None:
                    groups = [_alternatives(self.samples.get(key)) for key in slots]
                    ratio_offsets, ratio_slots, ratio_names = ratio_source(groups, local, self.step)
                    documented_slots = sum(bool(group) for group in groups)
                    ratio_writer = None
                if (cpc, lpar, local) in overlapping:
                    alignment.add("Overlapping UTC windows across site-local hours")
                if raw is None:
                    issues.add("Missing scheduled RMF 70-1 samples")
                else:
                    values = [_alternatives(self.samples.pop(key, None)) for key in slots]
                    if any(len(group) != 1 for group in values):
                        alignment.add("Conflicting writer interval observations")
                    else:
                        intervals = [next(iter(group)) for group in values]
                        issues.update(issue for item in intervals for issue in item.issues)
                        offsets = {local + timedelta(minutes=index * self.step) - item.utc.replace(tzinfo=None)
                                   for index, item in enumerate(intervals) if item.utc is not None}
                        if len(offsets) > 1:
                            alignment.add("Writer UTC offset changed within the hour")
                        if any(item.utc is None for item in intervals):
                            alignment.add("Incomplete writer clock evidence")
                        if len({item.writer for item in intervals if item.writer is not None}) > 1:
                            alignment.add("RMF writer changed within the hour")
                        if not alignment:
                            utc, writer = intervals[0].utc, intervals[0].writer
                            if include_dispatch_volume or ratio_evidence is not None:
                                raw_fraction = Fraction(sum(item.observed_lac for item in intervals),len(intervals))
                            if ratio_evidence is not None and len(ratio_slots) == 1:
                                ratio_writer = next(iter(ratio_slots))
                        if not issues and not alignment:
                            micros = sum(item.duration // timedelta(microseconds=1) for item in intervals)
                            consumed = sum(item.effective_seconds * item.rate for item in intervals)
                            average = consumed * 3_600_000_000 / micros
                if alignment:
                    raw = None
                if job_writers is not None and (cpc, hour["hour"]) in job_writers[0] and writer is not None:
                    job_writers[1][cpc, lpar, hour["hour"]] = utc, writer[:3]
                if clock_evidence is not None:
                    clock_evidence[cpc, lpar, local] = (
                        tuple(sorted((local - offset).replace(tzinfo=timezone.utc) for offset in offsets)),
                        utc is not None,
                        bool(alignment - {"Incomplete writer clock evidence"}),
                    )
                scope = known.get((cpc, lpar, local), {})
                hour_row = dict(hour_local=hour["hour"], hour_utc=utc.isoformat() if utc else None,
                                   dispatch_msu_per_hour=_display(average),
                                   raw_mean_lac_msu_per_hour=str(raw) if raw is not None else None,
                                   active_products=[p for p, active in scope.items() if active],
                                   unknown_products=[p for p in self.products if p not in scope],
                                   issues=sorted(alignment | issues))
                if include_dispatch_volume:
                    hour_row["dispatch_consumed_msu_fraction"] = (
                        [consumed.numerator, consumed.denominator] if consumed is not None else None)
                    hour_row["raw_lac_fraction"] = (
                        [raw_fraction.numerator, raw_fraction.denominator] if raw_fraction is not None else None)
                if ratio_evidence is not None:
                    ratio_evidence[cpc, lpar, local] = dict(
                        utc=utc, consumed=consumed, raw=raw_fraction, writer=ratio_writer,
                        offsets=ratio_offsets, slots=ratio_slots, names=ratio_names, documented_intervals=documented_slots,
                        expected_intervals=len(slots), issues=hour_row["issues"])
                if dispatch_evidence is not None:
                    dispatch_evidence[cpc, lpar, local] = dict(utc=utc, consumed=consumed, rate=average,
                                                              issues=hour_row["issues"])
                self.series[cpc, lpar].append(hour_row)
        return {"unit": "MSU/h",
                "hour_basis": "Fixed-grid site-local hour start, with equivalent UTC start when aligned.",
                "dispatch_basis": "RMF 70-1 writer shared GP CP effective dispatch (SMF70EDT), converted "
                                  "by interval physical CPU service rates and normalized to one hour.",
                "r4ha_basis": "Unadjusted hourly mean of the writer's already-rolling SMF70LAC samples.",
                "product_basis": "LPAR activity filter only. Not product usage or billing.",
                "products": self.products,
                "series": [dict(cpc=cpc, lpar=lpar, hours=hours)
                           for (cpc, lpar), hours in self.series.items()]}
