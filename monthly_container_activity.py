"""Admit independently supplied Container activity without altering ordinary capacity."""
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
from fractions import Fraction
from hashlib import sha256
from io import StringIO
import json
import re

from cost_tables import MAX_DECIMAL_CHARS
from monthly_container_peaks import SOLUTION, declaration_identity
from mvm import csv_line
from tfp_production_plan import exact
from usage_period import HOUR, Policy, site_hour

UNIT = "R4HA MSU"
FIELDS = ("cpc","lpar","solution_id","hour_local","hour_utc","unit","activity_r4ha_msu")
LOCAL = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2})?")
UTC = re.compile(LOCAL.pattern + r"(?:Z|\+00:00)")
DECIMAL = re.compile(r"[0-9]+(?:\.[0-9]+)?")
BASIS = ("Highest admitted site-supplied hourly Container activity R4HA for each declared CPC, LPAR and solution. "
         "Not a peak reduction, whole-LPAR raw R4HA, SMF 72 time, consumption total or licensed price. "
         "A product filter displays eligible declared LPARs at the selected gross peak occurrence; "
         "it does not turn their monthly activity into product usage.")


def read(data, model, settings):
    """Strict CSV parse. Reconcile valid rows with model clocks in a later stage."""
    roster = model["cpcs"]
    _, declared, _ = settings
    captured = {}
    reader = csv.reader(StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    try:
        if tuple(next(reader, ())) != FIELDS:
            raise ValueError("Container activity CSV requires " + ",".join(FIELDS))
        for values in reader:
            try:
                if len(values) != len(FIELDS):
                    raise ValueError("wrong number of fields")
                cpc, lpar, solution, local, utc, unit, value = values
                if lpar not in roster.get(cpc, ()) or (cpc,lpar) not in declared:
                    raise ValueError(f"require an exact declared CPC/LPAR, got {cpc!r}/{lpar!r}")
                if not SOLUTION.fullmatch(solution):
                    raise ValueError("expected an opaque exact solution ID")
                if not LOCAL.fullmatch(local):
                    raise ValueError("expected an explicit whole site-local hour")
                actual_local = site_hour(local)
                if not UTC.fullmatch(utc):
                    raise ValueError("expected an ISO UTC timestamp with Z or +00:00")
                actual_utc = datetime.fromisoformat(utc.replace("Z","+00:00")).astimezone(timezone.utc)
                if actual_utc.second or actual_utc.microsecond:
                    raise ValueError("expected a minute-aligned UTC hour start")
                if unit != UNIT:
                    raise ValueError(f"unit must be exactly {UNIT}")
                if len(value) > MAX_DECIMAL_CHARS or not DECIMAL.fullmatch(value):
                    raise ValueError("expected a finite nonnegative plain decimal R4HA")
                key = (cpc,lpar,actual_local)
                if key in captured:
                    raise ValueError(f"duplicate CPC/LPAR/site hour {cpc}/{lpar}/{actual_local.isoformat()}")
                captured[key] = dict(solution=solution, utc=actual_utc, amount=Fraction(value), line=reader.line_num)
            except ValueError as exc:
                raise ValueError(f"Container activity CSV line {reader.line_num}: {exc}") from exc
    except csv.Error as exc:
        raise ValueError(f"Container activity CSV line {reader.line_num}: {exc}") from exc
    if not captured:
        raise ValueError("Container activity CSV has no observations")
    return captured


def observed_identity(candidates):
    slots = {(machine,number) for machine,number,_ in candidates if machine}
    names = {part for _,_,parts in candidates for part in parts if part and part != "PHYSICAL"}
    return slots, names


def source_payload(row):
    if row is None:
        return dict(source_solution=None, source_hour_utc=None, source_activity_r4ha_msu=None, source_line=None)
    return dict(source_solution=row["solution"], source_hour_utc=row["utc"].isoformat(),
                source_activity_r4ha_msu=exact(row["amount"]), source_line=row["line"])


def month_detail(window, member, model_window, source, native, clocks, conflicts, alias_conflicts):
    cpc,lpar,declaration = member
    statuses = Counter()
    slots, names, offsets = set(), set(), set()
    samples = []
    admitted = []
    alias_changed = (window.usage,cpc,lpar) in alias_conflicts
    local = window.start
    while local < window.end:
        origin = source.get((cpc,lpar,local))
        utc = known_value = None
        identity = None
        if not model_window[0] <= local < model_window[1]:
            statuses["outside_model"] += 1
            local += HOUR
            continue
        else:
            scope = (cpc,lpar,local.isoformat())
            identities = native.get(scope, ())
            slots_here, names_here = observed_identity(identities)
            slots.update(slots_here)
            names.update(names_here)
            identity = declaration_identity(declaration, identities)
            if identity is None:
                identity = "recorded_writer_present" if slots_here and names_here else "site_declared_only"
            utc = clocks.get(scope)
            if utc is not None:
                offsets.add(local - utc.replace(tzinfo=None))
            if origin is not None and origin["solution"] != declaration["solution"]:
                status = "conflicting_solution"
            elif alias_changed or len(slots_here) > 1 or len(names_here) > 1 or identity == "native_declaration_conflict":
                status = "conflicting_native_identity"
            elif (cpc,local) in conflicts:
                status = "conflicting_site_clock"
            elif origin is None:
                status = "missing_activity"
            elif utc is None:
                status = "unverified_writer_clock"
            elif utc != origin["utc"]:
                status = "conflicting_source_clock"
            else:
                status = "admitted"
                known_value = origin["amount"]
                admitted.append((local,utc,known_value))
        statuses[status] += 1
        samples.append(dict(hour_local=local.isoformat(), writer_hour_utc=utc.isoformat() if utc is not None else None,
                            identity_status=identity, status=status, activity_r4ha_msu=exact(known_value),
                            **source_payload(origin)))
        local += HOUR
    identity_changed = alias_changed or len(slots) > 1 or len(names) > 1
    clock_changed = len(offsets) > 1
    issues = [issue for present, issue in ((identity_changed,"native_identity_changed"),
                  (clock_changed,"site_utc_offset_changed"),
                  (statuses["conflicting_solution"],"conflicting_solution_membership")) if present]
    maximum = max((row[2] for row in admitted), default=None) if not identity_changed else None
    ties = [dict(hour_local=local.isoformat(),hour_utc=utc.isoformat())
            for local,utc,value in admitted if value == maximum]
    complete = len(admitted) == window.expected and not issues
    coverage = "complete" if complete else "identity_changed" if identity_changed else "partial" if admitted else "unavailable"
    return dict(usage_month=window.usage, **window.metadata(), cpc=cpc,lpar=lpar,solution_id=declaration["solution"],
                solution_name=declaration.get("solution_name"),
                kind=declaration["kind"], command_line=declaration["line"],
                declared_native_cpc=declaration.get("native_cpc"), declared_native_image=declaration.get("native_image"),
                declared_tenant_mappings=[dict(policy=policy,tenant_class=label,model_row=line)
                                          for policy,label,line in declaration["tenants"]],
                observed_native_partitions=[dict(machine=machine,partition=partition)
                                            for machine,partition in sorted(slots)],
                observed_native_images=sorted(names),
                observed_max_r4ha_msu=exact(maximum), complete_max_r4ha_msu=exact(maximum) if complete else None,
                observed_max_hours=ties, coverage=coverage, observed_hours=len(admitted),
                outside_model_hours=statuses["outside_model"], missing_hours=statuses["missing_activity"],
                scope_issues=issues, hour_statuses=dict(sorted(statuses.items())), samples=samples)


def trimmed_peaks(report, cpcs, clocks):
    """Retain only declared members and the ordinary actual-tie reduction context."""
    rows = []
    scope_keys = ("usage_month","billing_month","usage_period","period_start","period_end_exclusive",
                  "cpc","product","mvm_version","coverage_status")
    member_keys = ("lpar","solution_id","solution_name","container_status","container_r4ha_reduction_msu","combined_status",
                   "combined_reduction_msu","declaration_identity_status")
    for scope in report["scopes"]:
        if scope["cpc"] not in cpcs:
            continue
        occurrences = []
        for occurrence in scope["occurrences"]:
            eligible = [{key: row[key] for key in member_keys} for row in occurrence["rows"] if row["kind"] != "unassigned"]
            local = occurrence["hour"]
            stamps = {clocks.get((scope["cpc"], row["lpar"], local)) for row in occurrence["rows"]}
            utc = next(iter(stamps)).isoformat() if len(stamps) == 1 and None not in stamps and occurrence["clock_status"] == "site_local" else None
            occurrences.append(dict(hour=local, hour_utc=utc, gross_peak_r4ha_msu=occurrence["peak_r4ha_msu"],
                                    clock_status=occurrence["clock_status"], occurrence_status=occurrence["occurrence_status"],
                                    eligible=eligible))
        rows.append(dict(**{key:scope[key] for key in scope_keys}, occurrences=occurrences))
    return rows


def build(model, settings, hourly, native, conflicts, source, original, peak_report):
    component, declared, declaration_sha = settings
    policy = Policy(model)
    start,end = (site_hour(model[key]) for key in ("start","end"))
    native = native or {}
    conflicts = set(conflicts)
    clocks = {(series["cpc"],series["lpar"],item["hour_local"]):datetime.fromisoformat(item["hour_utc"])
              for series in hourly["series"] for item in series["hours"] if item["hour_utc"] is not None}
    aliases = defaultdict(set)
    for key, observed in native.items():
        cpc,lpar,local = key
        slots, _ = observed_identity(observed)
        stamp = site_hour(local)
        if start <= stamp < end:
            usage = policy.key(local)
            for machine, part in slots:
                aliases[usage,machine,part].add((usage,cpc,lpar))
    alias_conflicts = {key for entries in aliases.values() if len(entries)>1 for key in entries}
    rows = []
    window = policy.window(policy.key(start.isoformat()))
    billing = model.get("billing_months",{})
    while window.start < end:
        for (cpc,lpar),declaration in sorted(declared.items()):
            item = month_detail(window,(cpc,lpar,declaration),(start,end),source,native,clocks,conflicts,alias_conflicts)
            rows.append(dict(item,billing_month=billing.get(window.usage)))
        if window.end >= end:
            break
        window = policy.window(policy.key(window.end.isoformat()))
    outside = [dict(cpc=cpc,lpar=lpar,hour_local=stamp.isoformat(),**source_payload(row))
               for (cpc,lpar,stamp),row in sorted(source.items()) if not start <= stamp < end]
    return dict(schema="workbench-monthly-container-activity-max-v1", unit=UNIT,basis=BASIS,
                input_sha256=sha256(original).hexdigest(),declaration_source_sha256=declaration_sha,
                reduction_component=component,reduction_input_supplied=peak_report["reductions_supplied"],
                rows=rows, outside_model_observations=outside, peak_scopes=trimmed_peaks(peak_report,{c for c,_ in declared},clocks))


CSV_FIELDS = ("record","usage_month","billing_month","usage_period","period_start","period_end_exclusive",
              "cpc","lpar","solution_id","kind","command_line","declared_native_cpc","declared_native_image",
              "declared_tenant_mappings","observed_native_partitions","observed_native_images",
              "unit","coverage","expected_hours","observed_hours","outside_model_hours","missing_hours",
              "scope_issues","hour_statuses","observed_max_r4ha_msu","complete_max_r4ha_msu","observed_max_hours",
              "product","mvm_version","peak_hour_local","peak_hour_utc","gross_peak_r4ha_msu","clock_status","occurrence_status","container_status",
              "container_r4ha_reduction_msu","combined_status","combined_reduction_msu","declaration_identity_status","solution_name")
CSV_HEADER = csv_line(CSV_FIELDS)


def csv_row(item, kind, **extra):
    fields = dict(item,record=kind,unit=UNIT,**extra)
    def cell(key):
        value = fields.get(key)
        return json.dumps(value, ensure_ascii=False, separators=(",",":")) if isinstance(value,(list,dict)) else value
    return csv_line([cell(key) for key in CSV_FIELDS])


def context_lines(scope, occurrence):
    if occurrence is None:
        return [csv_row(scope,"no_peak",coverage=scope["coverage_status"])]
    extra = dict(coverage=scope["coverage_status"],peak_hour_local=occurrence["hour"], peak_hour_utc=occurrence["hour_utc"],
                 gross_peak_r4ha_msu=occurrence["gross_peak_r4ha_msu"],clock_status=occurrence["clock_status"],
                 occurrence_status=occurrence["occurrence_status"])
    return [csv_row(scope,"gross_peak",**extra), *(csv_row(dict(scope,**row),"reduction_at_peak",**extra)
                                                  for row in occurrence["eligible"])]


def csv_bytes(report):
    peaks = [line for scope in report["peak_scopes"] for occurrence in (scope["occurrences"] or [None])
             for line in context_lines(scope,occurrence)]
    return (CSV_HEADER+"".join(csv_row(row,"activity_max") for row in report["rows"])+"".join(peaks)).encode("utf-8-sig")


def json_bytes(report):
    return (json.dumps(report,ensure_ascii=True,indent=2,allow_nan=False)+"\n").encode("utf-8")
