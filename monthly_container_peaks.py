"""Site-declared container context at ordinary observed monthly peak occurrences."""
from collections import Counter
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from itertools import chain
import json
import re

import exclude89
import monthly
from reductions import component_list
from tenant_report_classes import blank
from tfp_production_plan import exact
from usage_period import Policy


SETTING = "container_peak_detail"
BASIS = ("Observed gross CPC or eligible product R4HA at each selected usage-month peak hour, before reductions. "
         "Container-only and combined reductions are site-supplied amounts in R4HA MSU at that same local hour. "
         "SMF 72-3 Tenant GP seconds and million SU are separate overlapping observations. "
         "No conversion, consumption total, pricing eligibility or charge is inferred.")
MAPPING_FIELDS = ("cpc", "lpar", "solution_id", "policy", "tenant_class")
SOLUTION = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", re.ASCII)


def name(value):
    return isinstance(value, str) and value and value == value.strip() and value.isprintable()


def read_settings(model, audit, *, option="--monthly-container-peaks"):
    settings = model.get(SETTING, {})
    if not isinstance(settings, dict) or settings.keys() - {"reduction_component", "collocated"}:
        raise ValueError(f"{SETTING} must contain only reduction_component and collocated")
    component = settings.get("reduction_component", "Container")
    if not name(component):
        raise ValueError(f"{SETTING}.reduction_component must be an exact nonempty name")
    rows = settings.get("collocated", [])
    if not isinstance(rows, list):
        raise ValueError(f"{SETTING}.collocated must be a list")
    declaration_audit = audit or {}
    solution_names = {row["solution_id"]: row["solution_name"] for row in declaration_audit.get("name_updates", ())}
    members = {}
    for row in declaration_audit.get("rows", ()):
        cpc, lpar = row["cpc"], row["lpar"]
        members[cpc, lpar] = dict(kind="whole_lpar", solution=row["solution_id"], line=row["line"], native_cpc=row["mapped_serial"],
                                  native_image=row["native_image_id"], solution_name=solution_names.get(row["solution_id"]), tenants=[])
    used = set()
    for line, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != set(MAPPING_FIELDS) or not all(map(name, row.values())):
            raise ValueError(f"{SETTING}.collocated entry {line}: require {', '.join(MAPPING_FIELDS)}")
        cpc, lpar, solution, policy, tenant = (row[key] for key in MAPPING_FIELDS)
        if lpar not in model["cpcs"].get(cpc, ()):
            raise ValueError(f"{SETTING}.collocated entry {line}: unknown exact CPC/LPAR {cpc}/{lpar}")
        if not SOLUTION.fullmatch(solution) or any(not v.isascii() or len(v) > 8 for v in (policy, tenant)):
            raise ValueError(f"{SETTING}.collocated entry {line}: invalid solution ID, WLM policy or Tenant class")
        member = members.setdefault((cpc, lpar), dict(kind="collocated", solution=solution, line=None,
                                                    solution_name=solution_names.get(solution), tenants=[]))
        if member["kind"] != "collocated" or member["solution"] != solution:
            raise ValueError(f"{SETTING}.collocated entry {line}: overlapping container assignments for {cpc}/{lpar}")
        claim = cpc, lpar, policy, tenant
        if claim in used:
            raise ValueError(f"{SETTING}.collocated entry {line}: duplicate Tenant mapping for {cpc}/{lpar}/{policy}/{tenant}")
        used.add(claim)
        member["tenants"].append((policy, tenant, line))
    if not members:
        raise ValueError(f"{option} requires --container-commands or explicit collocated mappings")
    return component, members, declaration_audit.get("source_sha256")


def amount(value):
    return None if value is None else exact(Fraction(str(value)))


def component_fractions(row):
    """Validate exact credit limits without changing the legacy adjusted report."""
    known = {}
    for key, value in row["components"].items():
        if value is None:
            continue
        dec = Decimal(str(value))
        if abs(dec.as_tuple().exponent) > 1000 or len(dec.as_tuple().digits) > 1000 or abs(dec.adjusted()) > 1000:
            raise ValueError(f'monthly Container reduction precision out of range at {row["cpc"]}/{row["lpar"]}/{row["hour"]}')
        known[key] = Fraction(dec)
    if row["gross_msu"] is not None and sum(known.values(), Fraction()) > Fraction(str(row["gross_msu"])):
        raise ValueError(f'combined reductions exceed raw LAC at {row["cpc"]}/{row["lpar"]}/{row["hour"]}')
    return known


def declaration_identity(declaration, native):
    if not declaration or declaration["kind"] != "whole_lpar":
        return None
    typ, serial = declaration["native_cpc"].split("-")
    image = declaration["native_image"]
    corroborated = bool(native)
    recorded = set()
    for machine, partition, parts in native:
        names = {part for part in parts if part and part != "PHYSICAL"}
        if machine:
            recorded.add((machine, partition))
            model_type, _, model_serial = machine.split("-")
            if model_type != typ or not model_serial.endswith(serial):
                return "native_declaration_conflict"
        if names and names != {image}:
            return "native_declaration_conflict"
        corroborated &= bool(machine and names)
    if len(recorded) > 1:
        return "native_declaration_conflict"
    return "corroborated" if corroborated else "site_declared_only"


def member_row(cpc, lpar, hour, raw, declaration, components, chosen, component, configured, captured, conflict, native):
    kind = declaration["kind"] if declaration else "unassigned"
    named = components.get(component)
    identity = declaration_identity(declaration, native)
    disputed = identity == "native_declaration_conflict"
    if declaration is None:
        container_status = "no_declaration"
    elif not configured:
        container_status = "component_not_configured"
    elif disputed:
        container_status = identity
    elif conflict:
        container_status = "conflicting_site_hour"
    elif component not in chosen:
        container_status = "component_not_eligible"
    elif named is None:
        container_status = "missing_reduction"  # No CSV or no record for that time, never assumed zero.
    else:
        container_status = "supplied"
    absent = [r for r in chosen if components.get(r) is None]
    combined = None
    if not chosen:
        combined_status = "no_applicable_components"
    elif disputed:
        combined_status = identity
    elif conflict:
        combined_status = "conflicting_site_hour"
    elif absent:
        combined_status = "partial" if len(absent) < len(chosen) else "missing_reduction"
    else:
        combined_status = "supplied"
        combined = exact(sum((components[r] for r in chosen), Fraction()))
    tenants = []
    for policy, tenant, line in declaration["tenants"] if declaration else ():
        if captured is None or conflict:
            observation = blank("conflicting_site_hour" if conflict else "no_tenant_capture")
        else:
            observation = captured.at_local_hour(cpc, lpar, hour, policy, tenant)
        # Tenant quantities never fill either site reduction field.
        tenants.append(dict(observation, mapping_entry=line, policy=policy, tenant_class=tenant))
    return dict(lpar=lpar, kind=kind, solution_id=declaration["solution"] if declaration else None,
                solution_name=declaration.get("solution_name") if declaration else None,
                command_line=declaration["line"] if declaration else None,
                declared_native_cpc=declaration.get("native_cpc") if declaration else None,
                declared_native_image=declaration.get("native_image") if declaration else None,
                declaration_identity_status=identity, raw_lpar_r4ha_msu=amount(raw),
                ineligible_source_container_msu=exact(named) if container_status == "component_not_eligible" else None,
                container_status=container_status, container_r4ha_reduction_msu=exact(named)
                if container_status == "supplied" else None,
                container_applies=component in chosen if configured else None,
                combined_status=combined_status, combined_reduction_msu=combined,
                eligible_components=list(chosen), missing_components=absent,
                tenant_observations=tenants)


def build(result, model, settings, adjustments=None, tenant_capture=None, clock_conflicts=(), native_identities=None):
    component, declared, source_sha256 = settings
    native_identities = native_identities or {}
    policy = model.get("reduction_policy")
    cpc_components, product_components, configured = (), {}, False
    if policy is not None:
        if not isinstance(policy, dict) or not isinstance(policy.get("product_components"), dict):
            raise ValueError("the monthly Container report requires a valid reduction policy")
        available = set(component_list(policy["components"]))
        cpc_components = component_list(policy["cpc_components"], available)
        if not available or set(policy["product_components"]) != set(model.get("products", {})):
            raise ValueError("declare modeled product and CPC reduction components")
        product_components = {p: component_list(values, available) for p, values in policy["product_components"].items()}
        configured = component in available
    per_lpar = {(r["cpc"], r["lpar"], r["hour"]): component_fractions(r) for r in
                (adjustments or {}).get("lpar_hours", ())}
    hours = {(r["cpc"], r["hour"]): r for r in result["hours"]}
    conflicts = set(clock_conflicts)
    clock = Policy(model)
    by_period = Counter((clock.key(hour.isoformat()), cpc) for cpc, hour in conflicts)
    scopes = []
    for period in monthly.build(result, model):
        for row in period["rows"]:
            cpc, product = row["cpc"], row["product"]
            scope = dict(usage_month=period["usage"], billing_month=period["billing"],
                         cpc=cpc, product=product, mvm_version=bool(row.get("mvm_version")),
                         usage_period=period["usage_period"], period_start=period["period_start"],
                         period_end_exclusive=period["period_end_exclusive"],
                         covered_hours=row["observed"], expected_hours=row["expected"],
                         coverage_status=("complete" if row["observed"] + row.get("excluded", 0) == row["expected"]
                                          else "partial" if row["observed"] else "unavailable"),
                         excluded_hours=row.get("excluded", 0), missing_capacity_hours=row["missing_capacity"],
                         site_clock_conflict_hours=by_period[period["usage"], cpc],
                         outside_model_hours=row["outside_model"], unknown_activity_hours=row["unknown_activity"],
                         occurrences=[])
            scopes.append(scope)
            if not row["levels"]:
                continue
            value, times = row["levels"][0]
            chosen = cpc_components if product is None else product_components.get(product, ())
            for hour in times:
                gross = hours[cpc, hour]
                members = tuple(gross["lpar_means"] if product is None else (exclude89.eligible_members(gross, product) or ()))
                conflict = (cpc, datetime.fromisoformat(hour)) in conflicts
                rows = [member_row(cpc, lpar, hour, gross["lpar_means"][lpar], declared.get((cpc, lpar)),
                                   per_lpar.get((cpc, lpar, hour), {}), chosen, component, configured,
                                   tenant_capture, conflict, native_identities.get((cpc,lpar,hour), ()))
                        for lpar in sorted(members)]
                scope["occurrences"].append(dict(hour=hour, peak_r4ha_msu=amount(value), rows=rows,
                                                  occurrence_status="observed" if rows else "known_inactive",
                                                  clock_status="conflicting_site_hour" if conflict else "site_local"))
    return dict(schema="workbench-monthly-container-peaks-v1", basis=BASIS, container_component=component,
                reductions_supplied=adjustments is not None, declaration_source_sha256=source_sha256, scopes=scopes)


SCOPE_FIELDS = ("usage_month", "billing_month", "usage_period", "period_start", "period_end_exclusive",
                "cpc", "product", "mvm_version", "coverage_status", "covered_hours",
                "expected_hours", "excluded_hours", "missing_capacity_hours", "unknown_activity_hours", "outside_model_hours",
                "site_clock_conflict_hours")
PEAK_FIELDS = ("hour", "peak_r4ha_msu", "occurrence_status", "clock_status")
LPAR_FIELDS = ("lpar", "kind", "solution_id", "command_line", "declared_native_cpc", "declared_native_image",
               "declaration_identity_status", "raw_lpar_r4ha_msu", "container_status", "ineligible_source_container_msu",
               "container_r4ha_reduction_msu", "container_applies", "combined_status", "combined_reduction_msu",
               "eligible_components", "missing_components")
TENANT_FIELDS = ("mapping_entry", "hour_utc", "sid", "sysplex", "system", "writer_partition", "policy",
                 "service_definition", "tenant_class", "observation_status", "expected_intervals", "measured_intervals",
                 "missing_intervals", "unusable_intervals", "gp_seconds", "million_su", "known_gp_seconds",
                 "known_million_su", "issues")
CSV_FIELDS = (*SCOPE_FIELDS, "container_component", *PEAK_FIELDS, "record", *LPAR_FIELDS, *TENANT_FIELDS, "solution_name")


def export_rows(report):
    """The browser shares the archive's escape and flat row ordering contract."""
    for scope in report["scopes"]:
        context = {field: scope[field] for field in SCOPE_FIELDS}
        context["container_component"] = report["container_component"]
        if not scope["occurrences"]:
            yield dict(context, record="no_peak")
        for occurrence in scope["occurrences"]:
            peak = {field: occurrence[field] for field in PEAK_FIELDS}
            yield dict(context, **peak, record="peak")
            for row in occurrence["rows"]:
                item = {field: row[field] for field in LPAR_FIELDS}
                yield dict(context, **peak, record="lpar", **item, solution_name=row["solution_name"])
                for tenant in row["tenant_observations"]:
                    keys = {key: row[key] for key in ("lpar", "kind", "solution_id", "solution_name")}
                    yield dict(context, **peak, record="tenant", **keys,
                               **{field: tenant.get(field) for field in TENANT_FIELDS})


def csv_bytes(report):
    def cell(value):
        if isinstance(value, list):
            value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        elif isinstance(value, bool):
            value = str(value).lower()
        value = "" if value is None else str(value)
        if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "@", "-")):
            value = "'" + value
        return '"' + value.replace('"', '""') + '"'

    rows = ((row.get(key) for key in CSV_FIELDS) for row in export_rows(report))
    return ("\r\n".join(",".join(cell(v) for v in line) for line in chain([CSV_FIELDS], rows))
            + "\r\n").encode("utf-8-sig")
