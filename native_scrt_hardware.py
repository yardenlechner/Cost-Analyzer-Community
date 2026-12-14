"""Shared native SCRT hardware scope, input coverage and writer identity binding."""
from datetime import timedelta, timezone
from hashlib import sha256
import json
import re

from historical_peak_reference import fields, label, unique
from native_scrt_p5 import FORMAT, NAME, gaps, m5_coverage, only, report_context, validate_machine_scope
import smf70
from scenario import parse_hour
from usage_period import site_hour

SCOPE_FIELDS = "cpc machine_serial machine_type_model usage_month clock_basis"


def read_scope(data, scope_bytes, model, section, *, extra_fields=()):
    names = " ".join([SCOPE_FIELDS, *extra_fields])
    scope = fields(json.loads(scope_bytes, object_pairs_hook=unique), names, f"native SCRT {section} scope")
    for key in SCOPE_FIELDS.split():
        label(scope[key], key)
    validate_machine_scope(scope, model)
    report, run, release, printed_period, period = report_context(data, scope, {"M5", section})
    m5 = report["M5"].rows
    m5_header = only(m5, lambda r: r == ["", "SYSID", "Input Data Start", "", "Input Data End"], "M5 header")
    names = [r.fields[0] for r in m5[m5.index(m5_header) + 1:] if r.fields[0] != "CPC"]
    if not names or len(set(names)) != len(names) or any(re.fullmatch(NAME, name) is None for name in names):
        raise ValueError(f"native SCRT {section} needs unambiguous M5 writer names")
    covered, sids = m5_coverage(m5, names)
    cpc_span = covered["CPC"]
    if any(not period[0] <= start < end <= period[1] or not cpc_span[0] <= start < end <= cpc_span[1]
           for start, end in (span for span in covered.values() if span is not None)):
        raise ValueError("native SCRT M5 input spans must stay inside C5 and the CPC span")
    roster = {name for name, sid in sids.items() if sid is not None}
    if len({sids[name] for name in roster}) != len(roster):
        raise ValueError(f"native SCRT {section} needs an unambiguous M5 SYSID for each writer")
    model_names = model["cpcs"][scope["cpc"]]
    if not roster or roster != set(model_names) or len(model_names) != len(roster):
        raise ValueError(f"native SCRT {section} selected CPC model roster must exactly match the M5 LPARs with input")

    bounds = tuple(site_hour(model[key]) for key in ("start", "end"))
    if not cpc_span[0] <= bounds[0] < bounds[1] <= cpc_span[1]:
        raise ValueError(f"native SCRT {section} model bounds must stay inside the M5 CPC input span")

    plant, serial = scope["machine_serial"].split("-")
    machine_type = scope["machine_type_model"].split("-")[0]
    coverage = {key: gaps(report.get(key), key, period, f"{machine_type}-{serial}") for key in ("H4", "H6")}
    source = dict(format=FORMAT, release=release, run_date_time=run, sha256=sha256(data).hexdigest(),
                  scope_sha256=sha256(scope_bytes).hexdigest(), machine_serial=scope["machine_serial"],
                  machine_type_model=scope["machine_type_model"], usage_month=scope["usage_month"],
                  clock_basis=scope["clock_basis"], report_period=printed_period,
                  c5_period=span_json(period), model_period=span_json(bounds), m5_cpc=span_json(cpc_span),
                  m5_lpars={name: dict(sysid=sids[name], **span_json(covered[name])) for name in names},
                  coverage=coverage)
    return scope["cpc"], report, roster, covered, source, scope


def bind_model_clock(source, model, section):
    bounds = model.get("planning_bounds_utc")
    if (not isinstance(bounds, dict) or set(bounds) != {"start", "end"}
            or not all(isinstance(value, str) for value in bounds.values())):
        raise ValueError(f"native SCRT {section} requires explicit UTC model bounds")
    start, end = (parse_hour(bounds[key]) for key in ("start", "end"))
    local_start, local_end = (site_hour(value) for value in source["model_period"].values())
    offset = local_start - start.replace(tzinfo=None)
    if local_end - end.replace(tzinfo=None) != offset or abs(offset) >= timedelta(days=1):
        raise ValueError(f"native SCRT {section} modeled local and UTC bounds do not describe a single site clock")
    source["model_period_utc"] = dict(start=start.isoformat(), end_exclusive=end.isoformat())


def span_json(span):
    start, end = span or (None, None)
    return dict(start_local=start.isoformat() if start else None, end_local_exclusive=end.isoformat() if end else None)


class WriterScope:
    """Bind modeled aliases and physical LPAR/SYSID evidence for the whole selected window."""
    def __init__(self, reference, section="N5"):
        self.reference = reference
        self.section = section
        self.source = source = reference["source"]
        self.start, self.end = (site_hour(x) for x in source["model_period"].values())
        plant, serial = source["machine_serial"].split("-")
        self.expected = (source["machine_type_model"].split("-")[0], plant, serial.lstrip("0"))
        self.writers = set()

    def add(self, record, sample):
        if not self.start <= sample.start < self.end:
            return
        relevant = sample.cpc == self.reference["cpc"]
        try:
            native = smf70.parse_record(record)
        except smf70.RecordError:
            if relevant:
                raise ValueError(f"native SCRT {self.section} could not corroborate the selected physical RMF writer") from None
            return
        if native is None:
            if relevant:
                raise ValueError(f"native SCRT {self.section} could not corroborate the selected physical RMF writer")
            return
        parts = native.cpc.split("-")
        physical = (*parts[:2], parts[2].lstrip("0"))
        known = self.source["m5_lpars"].get(native.lpar, {}).get("sysid")
        if not relevant:
            if physical == self.expected and known:
                raise ValueError(f"native SCRT {self.section} physical writer was mapped outside the selected CPC")
            return
        if physical != self.expected:
            raise ValueError(f"native SCRT {self.section} B5 machine differs from the physical RMF writer machine")
        if sample.lpar != native.lpar or not known or native.sid != known:
            raise ValueError(f"native SCRT {self.section} M5 LPAR or SYSID differs from the physical RMF writer")
        span = self.source["m5_lpars"][native.lpar]
        if not site_hour(span["start_local"]) <= sample.start < site_hour(span["end_local_exclusive"]):
            raise ValueError(f"native SCRT {self.section} observed RMF writer is outside its M5 input span")
        self.writers.add((native.lpar, native.sid))

    def finish(self):
        self.source["rmf_writers"] = [dict(lpar=lpar, sysid=sid) for lpar, sid in sorted(self.writers)]


class ClockBoundWriterScope(WriterScope):
    def __init__(self, reference, interval_minutes, section):
        super().__init__(reference, section)
        window = reference["source"]["model_period_utc"]
        self.utc_start, self.utc_end = (parse_hour(window[key]) for key in ("start", "end_exclusive"))
        self.offset = self.start - self.utc_start.replace(tzinfo=None)
        self.nominal = timedelta(minutes=interval_minutes)
        self.observed_offset = False

    def add(self, record, sample):
        super().add(record, sample)
        if sample.cpc != self.reference["cpc"] or not self.source["m5_lpars"].get(sample.lpar, {}).get("sysid"):
            return
        # Observe clocks on both sides of the join, even for a neighboring local label
        # that would actually land in the receiving UTC window.
        product = smf70._single(record, smf70._sections(record)[0], 76, "RMF product")
        micros, remainder = divmod(int.from_bytes(product[60:68], "big", signed=True), 4096)
        if remainder or abs(micros) >= 86_400_000_000:
            return  # The ordinary dispatch estimator will also withhold the unbound sample.
        offset = timedelta(microseconds=micros)
        utc = (sample.start - offset).replace(tzinfo=timezone.utc)
        duration = min(sample.duration, self.nominal)
        if (sample.start < self.end and sample.start + duration > self.start
                or utc < self.utc_end and utc + duration > self.utc_start):
            if offset != self.offset:
                raise ValueError(f"native SCRT {self.section} modeled local and UTC bounds do not match a single recorded RMF site clock")
            self.observed_offset = True

    def finish(self):
        super().finish()
        self.source["recorded_offset_seconds"] = self.offset // timedelta(seconds=1) if self.observed_offset else None

def printed_gap(source, member, stamp, roster):
    for section in ("H6", "H4"):
        for gap in source["coverage"][section]["gaps"]:
            if (section == "H6" or gap["member"] in (roster if member == "CPC" else {member})) and (
                    gap["start_local"] <= stamp < gap["end_local_exclusive"]):
                return section
    return None
