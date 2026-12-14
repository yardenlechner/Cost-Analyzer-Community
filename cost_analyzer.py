"""Decode local RDW inputs into a single analysis archive, using one pass over the source files."""
import argparse
import csv
import json
import os
import sys
import tempfile
from collections import Counter
from contextlib import ExitStack, closing
from datetime import datetime, timedelta
from hashlib import sha256
import framing
import dashboard
import licensing
import mvm
import pricingplex
import tfp_usage
import monthly_reference as reconciliation
from usage_period import Policy as UsagePeriodPolicy
import planning
from scenario_pricing import product_context
from html import escape
import contract
import cap_plan
import reductions
import attribution
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

import analyze
import smf30
import smf70
import smf72
import smf89
import scrt_reference

HEADERS = {
    "intervals": ("cpc","lpar","timestamp","r4ha","duration_seconds"),
    "jobs": smf30.FIELDS, "workloads": smf72.COLUMNS, "registrations": smf89.COLUMNS,
}

def diagnostic(message):
    """Keep untrusted paths and error details on one printable terminal line."""
    return "".join(char if char.isprintable() else repr(char)[1:-1] for char in str(message))


def report_progress(message):
    print(diagnostic(message), file=sys.stderr, flush=True)


def input_records(stream, path, input_format):
    try:
        if input_format == "rdw":
            yield from smf70.iter_records(stream)
            return
        count = 0
        for count, record in enumerate(framing.records(stream, blocked=input_format == "bdw"), 1):
            if len(record) < 6:
                raise ValueError(f"record {count}: short SMF record")
            yield record
        if not count:
            raise ValueError("empty input")
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def extract(inputs, directory, mapping, *, digest=None, hourly_capture=None, rollup_capture=None,
            native_writers=(), workload_jobs_source=None, readiness_capture=None, progress=False, input_format="rdw", on_progress=None):
    counts = Counter()
    with ExitStack() as stack:
        writers = {}
        for name, fields in HEADERS.items():
            stream = stack.enter_context((directory/(name+".csv")).open("w",newline="",encoding="utf-8"))
            writers[name] = csv.writer(stream)
            writers[name].writerow(fields)
        workload_jobs_writer = None
        if workload_jobs_source is not None:
            workload_jobs_source.parent.mkdir()
            stream = stack.enter_context(workload_jobs_source.open("w", newline="", encoding="utf-8"))
            workload_jobs_writer = csv.writer(stream)
            workload_jobs_writer.writerow((*smf30.FIELDS, *smf30.WORKLOAD_WRITER_FIELDS))
        for index, path in enumerate(inputs, 1):
            if progress:
                report_progress(f"Extracting input {index}: {path}")
            if on_progress is not None:
                on_progress("input", index)
            on_read = (lambda size: on_progress("reading", index, size)) if on_progress is not None else None
            with smf70.open_capture(path, on_read) as stream:
                for number, record in enumerate(input_records(stream, path, input_format),1):
                    if digest is not None:
                        digest.update(record)
                    counts["records_read"] += 1
                    try:
                        kind = record[5]
                        if kind == 70:
                            s = smf70.parse_record(record,mapping)
                            if s:
                                writers["intervals"].writerow((s.cpc,s.lpar,s.start.isoformat(),s.r4ha,s.duration.total_seconds()))
                                counts["intervals"] += 1
                                interval = hourly_capture.add(record,s) if hourly_capture is not None else None
                                if readiness_capture is not None:
                                    readiness_capture.add70(record,s,interval)

                                if rollup_capture is not None:
                                    rollup_capture.add_70(record, s)
                                for native_scope in native_writers:
                                    native_scope.add(record, s)
                        elif kind == 30:
                            job = smf30.parse_record(record)
                            if job:
                                cells = [job[k] for k in smf30.FIELDS]
                                writers["jobs"].writerow(cells)
                                if workload_jobs_writer is not None:
                                    workload_jobs_writer.writerow((*cells, *smf30.workload_writer_evidence(record)))
                                counts["jobs"] += 1
                        elif kind == 72:
                            rows = smf72.parse_record(record)
                            if rollup_capture is not None:
                                rollup_capture.add_72(record, rows)
                            for row in rows:
                                writers["workloads"].writerow([row[k] for k in smf72.COLUMNS])
                                counts["workloads"] += 1
                        elif kind == 89:
                            evidence = smf89.rows(record)
                            if readiness_capture is not None:
                                evidence = list(evidence)
                                readiness_capture.add89(record,evidence)
                            for row in evidence:
                                writers["registrations"].writerow(row)
                                counts["registrations"] += 1
                    except (ValueError,IndexError) as exc:
                        raise ValueError(f"{path}: record {number}: {exc}") from exc
                    if progress and number % 10000 == 0:
                        report_progress(f"Input {index} in progress: {counts['records_read']} records total")
            if progress:
                report_progress(f"Finished input {index}: {counts['records_read']} records total")
    if on_progress is not None:
        on_progress("input", None)
    if not any(counts[k] for k in HEADERS):
        raise ValueError("no supported rows found")
    return counts

def detail_page(title, note, headings, rows):
    def line(values,tag):
        return "<tr>"+"".join(f"<{tag}>"+escape(str(v) if v is not None else "Unknown")+f"</{tag}>" for v in values)+"</tr>"
    return ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<style>body{font:16px system-ui;color:#19333e;max-width:980px;margin:2rem auto;padding:1rem}td,th{padding:.5rem 1rem;text-align:left;border-bottom:1px solid #ccc}table{border-collapse:collapse}</style>'
            '<a href="summary.html">Capacity report</a><h1>'+escape(title)+'</h1><p>'+escape(note)+'</p><table>'+line(headings,"th")+"".join(line(r,"td") for r in rows)+"</table>")

def write_product_windows(work, result, identity, rates, job_hours, all_job_hours, jobs_source,
                          gp_control=None, workload_hours=None, tenant_capture=None, monthly_comparison_scope=None):
    from collections import defaultdict
    from functools import lru_cache
    import peak_jobs
    import product_jobs
    import product_interval_chart

    hours_by_cpc = defaultdict(dict)
    for hour in result["hours"]:
        hours_by_cpc[hour["cpc"]][hour["hour"]] = hour
    period = {row["hour"] for row in result["hours"]}
    requested = set()
    for value in job_hours:
        hour = datetime.fromisoformat(value) if isinstance(value, str) else value
        if not isinstance(hour, datetime) or hour.tzinfo or hour.isoformat() not in period:
            raise ValueError(f"job hour must be a whole local hour within the analysis period: {value}")
        requested.add(hour.isoformat())
    if all_job_hours:
        requested = period
    peaks = [peak for peak in result["peaks"] if peak["product"] is not None]
    if requested and not peaks:
        raise ValueError("job-hour selection requires at least one configured product")
    coverage = None
    if gp_control is not None and peaks:
        from product_gp_coverage import CoverageIndex
        coverage = CoverageIndex(gp_control, period)

    # Keep only the most recently computed SMF 30 window. Multiple products can share a roster.
    @lru_cache(maxsize=1)
    def accounting(cpc, hour, members):
        return peak_jobs.build(jobs_source, identity, cpc, datetime.fromisoformat(hour),
                               lpars=members, rates=rates, workload_evidence=workload_hours is not None)

    manifest = []
    links = []
    for number, peak in enumerate(peaks, 1):
        name = f"product-jobs-{number}"
        hours = hours_by_cpc[peak["cpc"]]
        first = peak["hours"][0] if peak["coverage_complete"] and peak["hours"] else None
        prepared = sorted(requested | ({first} if first else set()))
        windows = []
        for hour in prepared:
            page = name if hour == first else name + "-hour-" + datetime.fromisoformat(hour).strftime("%Y%m%d%H")
            windows.append(dict(hour=hour, html=page + ".html", json=page + ".json"))

        def write_page(report, page, nav, chart=""):
            if (report["cpc"], report["product"]) == monthly_comparison_scope:
                nav += '<p><a href="monthly-job-peak-comparison.html">Monthly Job/STC peak window comparison</a></p>'
            if coverage is not None and report["accounting"] is not None:
                report["gp_coverage"] = coverage.window(report["accounting"])
            if workload_hours is not None and report["accounting"] is not None:
                from workload_peak_jobs_view import csv_bytes
                scoped = dict(report["accounting"])
                report["workload_jobs"] = workload_hours.window(scoped)
                scoped.pop("_workload_evidence")
                report["accounting"] = scoped
                exports = {}
                for kind in ("jobs", "coverage"):
                    filename = f"{page}-workload-{kind}.csv"
                    (work / filename).write_bytes(csv_bytes(report, kind))
                    exports[kind] = filename
                report["workload_jobs"]["exports"] = exports
            if tenant_capture is not None:
                from tenant_report_classes import csv_bytes
                evidence = tenant_capture.window(report,report.get("gp_coverage"),hours)
                if evidence["status"] == "available":
                    filename = page + "-tenant-report-classes.csv"
                    (work / filename).write_bytes(csv_bytes(evidence))
                    evidence["export"] = filename
                report["tenant_report_classes"] = evidence
            (work / (page + ".json")).write_text(json.dumps(report, default=str, indent=2), encoding="utf-8")
            (work / (page + ".html")).write_text(product_jobs.html(report, nav, chart), encoding="utf-8")

        report = product_jobs.build_window(peak, hours.get(first), accounting=accounting)
        chart = product_interval_chart.render(list(hours.values()), peak["product"], windows, first, first,
                                              modeled_exclusions=bool(result.get("exclude89")))
        nav = product_jobs.interval_navigation(windows, first, name, default=True)
        write_page(report, name, nav, chart)
        entry = {key: value for key, value in report.items()
                 if key not in {"accounting", "gp_coverage", "workload_jobs", "tenant_report_classes"}}
        entry.update(html=name + ".html", json=name + ".json", interval_windows=windows)
        manifest.append(entry)
        peak["job_window_page"] = name
        label = " · ".join(str(value) for value in (
            peak["cpc"], peak["product"], first or "No period peak", report["status"].replace("_", " ")))
        links.append(f'<li><a href="{name}.html">{escape(label)}</a></li>')

        for index, window in enumerate(windows):
            hour = window["hour"]
            if hour == first:
                continue
            selected_report = product_jobs.build_window(peak, hours[hour], accounting=accounting)
            adjacent = windows[max(0, index - 1):index + 2]
            nav = product_jobs.interval_navigation(adjacent, hour, name, default=False)
            write_page(selected_report, Path(window["html"]).stem, nav)
    (work / "product-job-windows.json").write_text(json.dumps(manifest, default=str, indent=2), encoding="utf-8")
    return "<ul>" + "".join(links) + "</ul>" if links else "<p>No configured products.</p>"


def build(inputs, output, config, mapping=None, activity=None, *, profiles=None,
          derive_profiles=False, show_prices=False, label=None, contract_config=None, budget=None, input_format="rdw", cap=None, credits=None, historical=False, job_windows=False, job_hours=(), all_job_hours=False,
          exclude89_commands=None, monthly_reference=None, historical_peak_reference=None, workload_rollup=False,
          native_scrt_p5=None, native_scrt_p5_scope=None, no89_commands=None, workload_job_map=None, job_group_plan=None, lpar_migration=None, monthly_usage_efficiency=False,
          tenant_report_classes=False, cost_coefficient_adjustment=None, contract_product_costs=None,
          contract_cpc_summary=False, cpc_peak_projections=None, lpar_clone=None, reduction_scaling_plan=None,
          svc_terms=None, svc_edit=None, container_commands=None,
          contract_period_comparison=None, contract_comparison_budget=None, monthly_container_peaks=False,
          monthly_wlm_contributors=None, lpar_removal=None, contract_product_history=None, container_activity_r4ha=None,
          contract_product_shares=False, wlm_workload_removal=None, native_scrt_n5=None, native_scrt_n5_scope=None,
          monthly_job_peak_comparison=None, native_scrt_n7=None, native_scrt_n7_scope=None,
          native_scrt_e5=None, native_scrt_e5_scope=None, job_stc_suites=None,
          monthly_evidence_readiness=False, native_scrt_coverage=None, native_scrt_coverage_scope=None,
          merge_overlapping_inputs=False, recheck_scrt_evidence=None, additional_job_shifts=None, progress=False, on_progress=None):
    if additional_job_shifts is not None and job_group_plan is None:
        raise ValueError("shift comparison requires a Job/STC group plan")
    if merge_overlapping_inputs:
        if input_format != 'rdw':
            raise ValueError('--merge-overlapping-inputs requires unblocked RDW files')
        if any(path is not None for path in (native_scrt_p5,native_scrt_n5,native_scrt_n7,native_scrt_e5)):
            raise ValueError('native P5/N5/N7/E5 replay requires the exact original ordered input; '
                             'use the original input without --merge-overlapping-inputs')
    if (native_scrt_coverage is None) != (native_scrt_coverage_scope is None):
        raise ValueError('native SCRT coverage requires both --native-scrt-coverage and --native-scrt-coverage-scope')
    monthly_evidence_readiness = monthly_evidence_readiness or native_scrt_coverage is not None
    if job_stc_suites is not None and (not job_windows or mapping is None):
        raise ValueError("--job-stc-suites requires --peak-jobs and an explicit SID map")
    if monthly_job_peak_comparison is not None and (not job_windows or mapping is None):
        raise ValueError("--monthly-job-peak-comparison requires --peak-jobs and an explicit SID map")
    if tenant_report_classes and (not job_windows or not derive_profiles or mapping is None):
        raise ValueError("--tenant-report-classes requires --peak-jobs, --derive-profiles and an explicit SID map")
    if monthly_wlm_contributors is not None and mapping is None:
        raise ValueError("--monthly-wlm-contributors requires an explicit SID map")
    if lpar_migration is not None and mapping is None:
        raise ValueError("--lpar-migration requires an explicit SID map")
    if lpar_clone is not None and mapping is None:
        raise ValueError("--lpar-clone requires an explicit SID map")
    if lpar_removal is not None and mapping is None:
        raise ValueError("--lpar-removal requires an explicit SID map")
    if wlm_workload_removal is not None and mapping is None:
        raise ValueError("--wlm-workload-removal requires an explicit SID map")
    if job_group_plan is not None and (workload_job_map is None or mapping is None):
        raise ValueError("--job-group-plan requires --workload-job-map and an explicit SID map")
    if job_group_plan is None and workload_job_map is not None and (not job_windows or not workload_rollup or mapping is None):
        raise ValueError("--workload-job-map requires --peak-jobs, --workload-rollup and an explicit SID map")
    if no89_commands is not None and activity is not None:
        raise ValueError("NO89 command import and manual product activity cannot be combined")
    if historical_peak_reference is not None and not historical:
        raise ValueError("--historical-peak-reference requires --historical-caps")
    if (native_scrt_p5 is None) != (native_scrt_p5_scope is None):
        raise ValueError("native P5 requires both --native-scrt-p5 and --native-scrt-p5-scope")
    if native_scrt_p5 is not None and (not historical or historical_peak_reference is not None):
        raise ValueError("native P5 requires --historical-caps and cannot be combined with a published reference")
    if (native_scrt_n5 is None) != (native_scrt_n5_scope is None):
        raise ValueError("native N5 requires both --native-scrt-n5 and --native-scrt-n5-scope")
    if (native_scrt_n7 is None) != (native_scrt_n7_scope is None):
        raise ValueError("native N7 requires both --native-scrt-n7 and --native-scrt-n7-scope")
    if (native_scrt_e5 is None) != (native_scrt_e5_scope is None):
        raise ValueError("native E5 requires both --native-scrt-e5 and --native-scrt-e5-scope")
    if (job_hours or all_job_hours) and not job_windows:
        raise ValueError("job-hour selection requires --peak-jobs")
    if job_hours and all_job_hours:
        raise ValueError("choose explicit job hours or all job hours")
    if profiles and derive_profiles:
        raise ValueError("choose derived or supplied workload profiles")
    if bool(contract_config) != bool(budget):
        raise ValueError("contract configuration and budget CSV must be supplied together")
    if reduction_scaling_plan is not None and credits is None:
        raise ValueError("--reduction-scaling-plan requires --reductions")
    if cpc_peak_projections is not None and not contract_cpc_summary:
        raise ValueError("--cpc-peak-projections requires --contract-cpc-summary")
    if (contract_period_comparison is None) != (contract_comparison_budget is None):
        raise ValueError("--contract-period-comparison and --contract-comparison-budget must be supplied together")
    if contract_period_comparison is not None and not contract_config:
        raise ValueError("contract period comparison requires the reference contract and budget CSV")
    if contract_product_costs is not None and not contract_config:
        raise ValueError("--contract-product-costs requires the contract configuration and budget CSV")
    if contract_product_shares and contract_product_costs is None:
        raise ValueError("--contract-product-shares requires --contract-product-costs")
    if contract_product_history is not None and not contract_config:
        raise ValueError("--contract-product-history requires the contract configuration and budget CSV")
    if contract_config and not show_prices:
        raise ValueError("contract report contains amounts; enable --show-prices")
    protected = [*inputs,config] + [p for p in (mapping,activity,profiles,contract_config,budget,contract_product_costs,cpc_peak_projections,cap,credits,reduction_scaling_plan,exclude89_commands,no89_commands,monthly_reference,historical_peak_reference,
                                                                   native_scrt_p5,native_scrt_p5_scope,native_scrt_n5,native_scrt_n5_scope,native_scrt_n7,native_scrt_n7_scope,native_scrt_e5,native_scrt_e5_scope,workload_job_map,job_group_plan,lpar_migration,
                                                                   cost_coefficient_adjustment,lpar_clone,svc_terms,svc_edit,container_commands,contract_period_comparison,contract_comparison_budget,
                                                                   monthly_wlm_contributors,lpar_removal,contract_product_history,container_activity_r4ha,wlm_workload_removal,monthly_job_peak_comparison,job_stc_suites,
                                                                   native_scrt_coverage,native_scrt_coverage_scope,recheck_scrt_evidence) if p]
    if output.resolve() in [Path(p).resolve() for p in protected]:
        raise ValueError("output collides with an input")
    contract_source = Path(contract_config).read_bytes() if contract_config is not None else None
    forecast_config = contract.load_configuration(
        contract_source, strict_product_changes=contract_product_history is not None,
        strict_product_shares=contract_product_shares) if contract_source is not None else {}
    has_cost_table_forecast = "cost_table_forecast" in forecast_config
    changes_config = forecast_config.get("product_cost_changes")
    explain_changes = (contract_product_history is not None and isinstance(changes_config, dict)
                       and "usage_scopes" in changes_config)
    from model_commands import load as load_model
    prepare_model = coefficient_report = None
    if cost_coefficient_adjustment is not None:
        from cost_coefficient_adjustment import adjust, json_bytes as coefficient_json
        change_input = cost_coefficient_adjustment.read_bytes()

        def prepare_model(original):
            nonlocal coefficient_report
            edited, replay, evidence = adjust(original, change_input)
            if show_prices:
                coefficient_report = edited, replay, evidence
            return edited

    has_svc = svc_terms is not None or svc_edit is not None
    source_model, model, commands = load_model(config,exclude89=exclude89_commands,no89=no89_commands,container=container_commands,
                                               prepare=prepare_model,
                                               strict_context=("Contract cost-table forecast" if has_cost_table_forecast
                                                               else "Product cost explanation" if explain_changes
                                                               else "Single Version Charging" if has_svc
                                                               else "Reduction scaling plan" if reduction_scaling_plan is not None
                                                               else "Contract CPC summary" if contract_cpc_summary
                                                               else "Monthly Container detail" if monthly_container_peaks or container_activity_r4ha is not None
                                                               else "Native SCRT N5" if native_scrt_n5 is not None
                                                               else "Native SCRT N7" if native_scrt_n7 is not None
                                                               else "Native SCRT E5" if native_scrt_e5 is not None
                                                               else 'Monthly evidence readiness' if monthly_evidence_readiness else None))
    if "no89" in commands and activity is not None:
        raise ValueError("NO89 command import and manual product activity cannot be combined")
    wlm_request = None
    if monthly_wlm_contributors is not None:
        import monthly_wlm_contributors as wlm_compare
        wlm_selection = monthly_wlm_contributors.read_bytes()
        wlm_request = wlm_compare.read_selection(wlm_selection, model)
    monthly_jobs_request = None
    if monthly_job_peak_comparison is not None:
        import monthly_job_peak_comparison as job_compare
        monthly_jobs_selection = Path(monthly_job_peak_comparison).read_bytes()
        monthly_jobs_request = job_compare.read_selection(monthly_jobs_selection, model)
    if has_svc:
        import single_version_charging as svc
        svc_state, svc_replay, svc_audit = svc.evaluate(model, svc_terms.read_bytes() if svc_terms else None,
                                                      svc_edit.read_bytes() if svc_edit else None)
    tfp_config = tfp_usage.Configuration(model) if "tfp_usage" in model else None
    has_tfp_plan = "tfp_production_plan" in model
    if has_tfp_plan and tfp_config is None:
        raise ValueError("tfp_production_plan requires declared tfp_usage solutions")
    container_peak_settings = None
    need_container_context = monthly_container_peaks or container_activity_r4ha is not None
    if need_container_context:
        import monthly_container_peaks as container_peak_detail
        container_peak_settings = container_peak_detail.read_settings(
            model,commands.get("container",(None,None))[1],
            option="--monthly-container-peaks" if monthly_container_peaks else "--container-activity-r4ha")
    container_activity_input = None
    if container_activity_r4ha is not None:
        import monthly_container_activity as container_activity
        container_activity_input = Path(container_activity_r4ha).read_bytes()
        container_activity_source = container_activity.read(container_activity_input, model, container_peak_settings)
    monthly_tenant_capture = bool(monthly_container_peaks and derive_profiles and mapping is not None
                                  and any(item["tenants"] for item in container_peak_settings[1].values()))
    tenant_capture = None
    if tenant_report_classes or monthly_tenant_capture:
        if tenant_report_classes and not model.get("products"):
            raise ValueError("--tenant-report-classes requires configured products")
        from tenant_report_classes import Capture as TenantCapture
        tenant_capture = TenantCapture(retain_local_hours=monthly_tenant_capture)
    group_input = migration_input = clone_input = planner_identity = exact_workload = None
    shifting_job_group = False
    removal_input = workload_removal_input = planner_mapping_bytes = None
    if job_group_plan is not None:
        import job_group_plan as group_planner
        group_input = group_planner.read_plan(job_group_plan.read_bytes(), model)
        shifting_job_group = group_planner.operation(group_input) == "shift"
        exact_workload = {}
    if lpar_migration is not None:
        import lpar_migration as migration
        migration_input = migration.read_plan(lpar_migration.read_bytes(), model)
        exact_workload = {}
    if lpar_removal is not None or wlm_workload_removal is not None:
        planner_mapping_bytes = Path(mapping).read_bytes()
        planner_identity = smf70.read_mapping_bytes(planner_mapping_bytes)
    if lpar_removal is not None:
        import lpar_removal as removal_planner
        removal_input = removal_planner.read_plan(lpar_removal.read_bytes(), model, planner_identity)
        exact_workload = {}
    if wlm_workload_removal is not None:
        import wlm_workload_removal as workload_removal_planner
        workload_removal_input = workload_removal_planner.read_plan(wlm_workload_removal.read_bytes(), model, planner_identity)
        exact_workload = {}
    if lpar_clone is not None:
        import lpar_clone as clone_planner
        if planner_identity is None:
            planner_identity = smf70.read_mapping(mapping)
        clone_input = clone_planner.read_plan(lpar_clone.read_bytes(), model, planner_identity)
        member = clone_input["clone"]["source"]
        if (member["cpc"], member["lpar"]) not in planner_identity.values():
            raise ValueError("LPAR clone source is not identified in the explicit SID map")
        exact_workload = {}
    usage_policy = UsagePeriodPolicy(model)
    plexes = pricingplex.configured(model)
    unified_scrt = all(path is not None for path in (native_scrt_p5, native_scrt_n5, native_scrt_n7, native_scrt_e5))
    supplied_native = None
    native_writers = []
    if recheck_scrt_evidence is not None and not unified_scrt:
        raise ValueError("--recheck-scrt-evidence requires all four native SCRT sections and their scopes")
    if native_scrt_p5 is not None:
        from native_scrt_p5 import WriterScope, read_reference
        supplied_native = read_reference(native_scrt_p5.read_bytes(), native_scrt_p5_scope.read_bytes(), model,
                                         unified=unified_scrt)
        native_writers.append(WriterScope(supplied_native))
    supplied_n5 = None
    if native_scrt_n5 is not None:
        import native_scrt_n5 as n5
        supplied_n5 = n5.read_reference(native_scrt_n5.read_bytes(), native_scrt_n5_scope.read_bytes(), model)
        native_writers.append(n5.WriterScope(supplied_n5))
    supplied_n7 = None
    if native_scrt_n7 is not None:
        import native_scrt_n7 as n7
        n7_scope = native_scrt_n7_scope.read_bytes()
        supplied_n7 = n7.read_reference(native_scrt_n7.read_bytes(), n7_scope, model)
        native_writers.append(n7.WriterScope(supplied_n7, model["interval_minutes"]))
    supplied_e5 = None
    if native_scrt_e5 is not None:
        import native_scrt_e5 as e5
        e5_scope = native_scrt_e5_scope.read_bytes()
        supplied_e5 = e5.read_reference(native_scrt_e5.read_bytes(), e5_scope, model)
        native_writers.append(e5.WriterScope(supplied_e5, model["interval_minutes"]))
    readiness_capture = None
    if monthly_evidence_readiness:
        import monthly_evidence_readiness as readiness
        native_coverage = None
        if native_scrt_coverage is not None:
            native_coverage = readiness.read_native(native_scrt_coverage.read_bytes(),native_scrt_coverage_scope.read_bytes(),model)
        readiness_capture = readiness.Capture(model,native_coverage)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        work=Path(temp)
        if has_svc:
            from single_version_charging_view import render as render_svc
            saved, audit, audit_csv = svc.json_bytes(svc_state), svc.json_bytes(svc_audit), svc.csv_bytes(svc_audit)
            bound_svc = svc.json_bytes(svc_replay) if svc_replay is not None else None
            (work/"svc-terms.json").write_bytes(saved)
            (work/"svc-audit.json").write_bytes(audit)
            (work/"svc-audit.csv").write_bytes(audit_csv)
            (work/"svc-audit.html").write_text(render_svc(svc_audit, saved, bound_svc, audit_csv, audit), encoding="utf-8")
            if bound_svc is not None:
                (work/"svc-edit-input.json").write_bytes(bound_svc)
        if coefficient_report is not None:
            from cost_coefficient_view import render as render_coefficients
            edited, replay, evidence = coefficient_report
            edited_json, bound_json = coefficient_json(edited), coefficient_json(replay)
            (work/'adjusted-cost-model.json').write_bytes(edited_json)
            (work/'cost-coefficients-input.json').write_bytes(bound_json)
            (work/'cost-coefficients.json').write_bytes(coefficient_json(evidence))
            (work/'cost-coefficients.html').write_text(render_coefficients(evidence, edited_json, bound_json), encoding='utf-8')
        if input_format not in ("rdw","bdw","sdw"):
            raise ValueError("unsupported input format")
        # These features reopen source paths through RDW-only readers.
        reread = historical or supplied_n5 is not None or derive_profiles or job_windows or wlm_request is not None
        if input_format in ("bdw", "sdw") and reread:
            normalized=work/"normalized"
            normalized.mkdir()
            paths=[]
            for index,path in enumerate(inputs):
                dest=normalized/f"{index}.rdw"
                framing.normalize(path, dest, blocked=input_format == "bdw")
                paths.append(dest)
            inputs=paths
            input_format="rdw"
        digest = sha256()
        from hourly_msu import Capture
        model_start, model_end = (datetime.fromisoformat(model[key]) for key in ("start", "end"))
        modeled_endpoints = (model_start, model_end - timedelta(hours=1))
        has_monthly_contributors = bool(model.get("products")) and all(
            h.tzinfo is None and not (h.minute or h.second or h.microsecond) for h in modeled_endpoints
        ) and usage_policy.key(modeled_endpoints[0].isoformat()) != usage_policy.key(modeled_endpoints[1].isoformat())
        retain_native = (has_monthly_contributors or has_cost_table_forecast or explain_changes or wlm_request is not None
                         or monthly_jobs_request is not None or monthly_evidence_readiness)
        hourly_capture = Capture(model, retain_contributor_identities=retain_native or need_container_context or shifting_job_group)
        identity = planner_identity if planner_identity is not None else smf70.read_mapping(mapping) if mapping else None
        overlap_audit = None
        if merge_overlapping_inputs:
            from overlap_inputs import stage
            staging = work/'merged-input'
            staging.mkdir()
            merged = staging/'capture.rdw'
            overlap_audit = stage(inputs,merged,identity)
            inputs = [merged]
        suites_request = None
        if job_stc_suites is not None:
            import job_stc_suites as job_suites
            suites_selection = Path(job_stc_suites).read_bytes()
            suites_request = job_suites.read_selection(suites_selection, model, identity)
        scaling_identity = identity if reduction_scaling_plan is not None else None
        forecast_identity = identity if has_cost_table_forecast else None
        if migration_input is not None:
            member = migration_input["move"]["source"]
            if (member["cpc"], member["lpar"]) not in identity.values():
                raise ValueError("LPAR migration source is not identified in the explicit SID map")
        workload_map_bytes = workload_job_map.read_bytes() if workload_job_map is not None else None
        workload_assignments = {}
        if workload_map_bytes is not None:
            from workload_peak_jobs import read_map
            workload_assignments = read_map(workload_map_bytes, model, identity)
        workload_hours = None
        rollup_capture = None
        if workload_rollup or exact_workload is not None:
            from workload_rollup import Capture as WorkloadCapture
            rollup_capture = WorkloadCapture(model, identity)
        workload_jobs_source = (work/"workload-input"/"jobs.csv"
                                if group_input is not None or (job_windows and workload_rollup)
                                or monthly_jobs_request is not None or suites_request is not None else None)
        counts=extract(inputs,work,identity,digest=digest,hourly_capture=hourly_capture,rollup_capture=rollup_capture,
                       native_writers=native_writers,workload_jobs_source=workload_jobs_source,readiness_capture=readiness_capture,
                       progress=progress, input_format=input_format, on_progress=on_progress)
        if on_progress is not None:
            on_progress("processing")
        if progress:
            report_progress("Processing extracted data")
        if overlap_audit is not None:
            counts['physical_input_records'] = overlap_audit['physical_records']
            counts['overlapping_duplicate_records'] = overlap_audit['duplicate_records']
            (work/'input-overlap-audit.json').write_text(json.dumps(overlap_audit,indent=2),encoding='utf-8')
        if rollup_capture is not None:
            from workload_rollup_view import render as render_rollup
            rollup = rollup_capture.build(exact=exact_workload)
            if workload_rollup:
                (work/"workload-rollup.json").write_text(json.dumps(rollup, separators=(",", ":")), encoding="utf-8")
                (work/"workload-rollup.html").write_text(render_rollup(rollup), encoding="utf-8")
            if job_windows and workload_rollup:
                from workload_peak_jobs import WorkloadHours
                workload_hours = WorkloadHours(rollup, workload_assignments, map_supplied=workload_map_bytes is not None)
            del rollup_capture, rollup
        fingerprint = digest.hexdigest()
        provenance = dict(model_sha256=scrt_reference.model_digest(model), logical_rdw_sha256=fingerprint)
        if overlap_audit is not None:
            provenance['logical_rdw_order'] = overlap_audit['order']
            provenance['overlap_audit_file'] = 'input-overlap-audit.json'
        if workload_map_bytes is not None:
            provenance["workload_job_map_sha256"] = sha256(workload_map_bytes).hexdigest()
        for scope in native_writers:
            from native_scrt_p5 import verify_pair
            verify_pair(scope.reference, fingerprint, provenance["model_sha256"])
            scope.finish()
        if supplied_native is not None:
            provenance.update(native_scrt_p5_sha256=supplied_native["source"]["sha256"],
                              native_scrt_p5_scope_sha256=supplied_native["source"]["scope_sha256"])
        if supplied_n5 is not None:
            provenance.update(native_scrt_n5_sha256=supplied_n5["source"]["sha256"],
                              native_scrt_n5_scope_sha256=supplied_n5["source"]["scope_sha256"])
        if supplied_n7 is not None:
            provenance.update(native_scrt_n7_sha256=supplied_n7["source"]["sha256"],
                              native_scrt_n7_scope_sha256=supplied_n7["source"]["scope_sha256"])
        if supplied_e5 is not None:
            provenance.update(native_scrt_e5_sha256=supplied_e5["source"]["sha256"],
                              native_scrt_e5_scope_sha256=supplied_e5["source"]["scope_sha256"])
        if commands:
            provenance["source_model_sha256"] = scrt_reference.model_digest(source_model)
        for name, (data, imported) in commands.items():
            if name == "container":
                from container_commands import audit_json, canonical_commands, csv_bytes as container_csv
                from container_declarations_view import render as render_container
                canonical = canonical_commands(imported["commands"], imported["name_updates"])
                exported, records = audit_json(imported), container_csv(imported)
                provenance["container_input_sha256"] = imported["source_sha256"]
                provenance["container_commands_sha256"] = imported["canonical_commands_sha256"]
                (work/"container-input.txt").write_bytes(data)
                (work/"container-commands.txt").write_bytes(canonical)
                (work/"container-declarations.json").write_bytes(exported)
                (work/"container-declarations.csv").write_bytes(records)
                (work/"container-declarations.html").write_text(
                    render_container(imported, data, canonical, exported, records), encoding="utf-8")
                continue
            (work/f"{name}-commands.txt").write_bytes(data)
            (work/f"{name}-import.json").write_text(json.dumps(imported,indent=2),encoding="utf-8")
            provenance[f"{name}_commands_sha256"] = sha256(data).hexdigest()
        if removal_input is not None and activity is not None:
            # Use the same manual activity bytes for evaluation and the replay hash.
            snapshot = work/"removal-inputs"
            snapshot.mkdir()
            source = Path(activity).read_bytes()
            activity = snapshot/"activity.csv"
            activity.write_bytes(source)
        for key, path in (("map", mapping), ("activity", activity), ("profiles", profiles),
                          ("contract", contract_config), ("budget", budget), ("cap", cap), ("credits", credits)):
            if key == "map" and planner_mapping_bytes is not None:
                provenance["map_sha256"] = sha256(planner_mapping_bytes).hexdigest()
            elif path:
                checksum = sha256()
                with Path(path).open("rb") as source:
                    for chunk in iter(lambda: source.read(65536), b""):
                        checksum.update(chunk)
                provenance[key + "_sha256"] = checksum.hexdigest()
        reference_bytes = monthly_reference.read_bytes() if monthly_reference else None
        if reference_bytes is not None:
            provenance["monthly_reference_sha256"] = sha256(reference_bytes).hexdigest()
        historical_reference_bytes = historical_peak_reference.read_bytes() if historical_peak_reference else None
        if historical_reference_bytes is not None:
            provenance["historical_peak_reference_sha256"] = sha256(historical_reference_bytes).hexdigest()
        cpc_projection_bytes = Path(cpc_peak_projections).read_bytes() if cpc_peak_projections is not None else None
        if cpc_projection_bytes is not None:
            provenance["cpc_peak_projections_sha256"] = sha256(cpc_projection_bytes).hexdigest()
        product_cost_bytes = Path(contract_product_costs).read_bytes() if contract_product_costs is not None else None
        if product_cost_bytes is not None:
            provenance["contract_product_costs_sha256"] = sha256(product_cost_bytes).hexdigest()
        history_cost_bytes = Path(contract_product_history).read_bytes() if contract_product_history is not None else None
        if history_cost_bytes is not None:
            provenance["contract_product_history_sha256"] = sha256(history_cost_bytes).hexdigest()
        scaling_input = Path(reduction_scaling_plan).read_bytes() if reduction_scaling_plan is not None else None
        if scaling_input is not None:
            provenance["reduction_scaling_plan_sha256"] = sha256(scaling_input).hexdigest()
        period_request = None
        if contract_period_comparison is not None:
            import contract_period_comparison as period_compare
            request_bytes = Path(contract_period_comparison).read_bytes()
            period_budget_bytes = Path(contract_comparison_budget).read_bytes()
            provenance["contract_period_comparison_sha256"] = sha256(request_bytes).hexdigest()
            provenance["contract_comparison_budget_sha256"] = sha256(period_budget_bytes).hexdigest()
            period_request = period_compare.read_request(request_bytes)
        if wlm_request is not None:
            provenance["monthly_wlm_selection_input_sha256"] = sha256(wlm_selection).hexdigest()
        if monthly_jobs_request is not None:
            provenance["monthly_job_peak_selection_input_sha256"] = sha256(monthly_jobs_selection).hexdigest()
        if suites_request is not None:
            provenance["job_stc_suites_selection_input_sha256"] = sha256(suites_selection).hexdigest()
        if container_activity_input is not None:
            provenance["container_activity_input_sha256"] = sha256(container_activity_input).hexdigest()
        (work/"input-digests.json").write_text(json.dumps(provenance, indent=2))
        automatic = any("activity" in spec for spec in model.get("products",{}).values())
        activity_trace = {} if automatic else None
        if automatic and activity:
            raise ValueError("manual and derived product activity cannot be combined")
        if automatic:
            activity=work/"activity.csv"
            counts["licensing_evidence"]=licensing.derive_activity(work/"registrations.csv",model,activity,work/"product-audit.csv",
                                                                   trace=activity_trace)
        result=analyze.run(work/"intervals.csv",model,activity,allow_unknown_activity=automatic,
                           include_job_scope=job_windows or bool(model.get("products")))
        if group_input is not None:
            from job_group_plan_view import render as render_group_plan
            group_input = group_planner.bind(group_input, provenance)
            writer_clocks = {"hours": [dict(cpc=cpc, lpar=lpar, hour_utc=hour.isoformat(), hour_local=local)
                                      for (cpc, lpar, hour), local in group_planner.writer_clocks(exact_workload).items()]}
            products = product_context(model, activity, control=writer_clocks)
            report = group_planner.evaluate(model, group_input, exact_workload, workload_jobs_source,
                                            identity, workload_assignments, products,
                                            additional_shifts=additional_job_shifts,
                                            native_hours=hourly_capture.recorded_hour_native_identities() if shifting_job_group else None)
            replay = (json.dumps(group_input, indent=2) + "\n").encode("utf-8")
            bucket_csv = group_planner.csv_bytes(report)
            (work/"job-group-plan-input.json").write_bytes(replay)
            (work/"job-group-plan.csv").write_bytes(bucket_csv)
            (work/"job-group-plan.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            placement_csv = group_planner.placement_csv_bytes(report) if shifting_job_group else None
            if placement_csv is not None:
                (work/"job-group-shift-placement.csv").write_bytes(placement_csv)
            (work/"job-group-plan.html").write_text(render_group_plan(report, replay, bucket_csv, placement_csv), encoding="utf-8")
        if migration_input is not None:
            from lpar_migration_view import render as render_migration
            migration_input = migration.bind(migration_input, provenance)
            plan_report = migration.evaluate(model, migration_input, exact_workload, activity)
            replay = (json.dumps(migration_input, indent=2) + "\n").encode("utf-8")
            hourly_csv = migration.csv_bytes(plan_report)
            (work/"lpar-migration-input.json").write_bytes(replay)
            (work/"lpar-migration.csv").write_bytes(hourly_csv)
            (work/"lpar-migration.json").write_text(json.dumps(plan_report, indent=2), encoding="utf-8")
            (work/"lpar-migration.html").write_text(render_migration(plan_report, replay, hourly_csv), encoding="utf-8")
        if clone_input is not None:
            from lpar_clone_view import render as render_clone
            clone_input = clone_planner.bind(clone_input, provenance)
            clone_report = clone_planner.evaluate(model, clone_input, exact_workload, activity)
            replay = (json.dumps(clone_input, indent=2) + "\n").encode("utf-8")
            hourly_csv = clone_planner.csv_bytes(clone_report)
            structured = (json.dumps(clone_report, indent=2) + "\n").encode("utf-8")
            (work/"lpar-clone-input.json").write_bytes(replay)
            (work/"lpar-clone.csv").write_bytes(hourly_csv)
            (work/"lpar-clone.json").write_bytes(structured)
            (work/"lpar-clone.html").write_text(render_clone(clone_report, replay, hourly_csv, structured), encoding="utf-8")
        if removal_input is not None:
            from lpar_removal_view import render as render_removal
            removal_input = removal_planner.bind(removal_input, provenance)
            removal_report = removal_planner.evaluate(model, removal_input, exact_workload, activity)
            replay = (json.dumps(removal_input, indent=2) + "\n").encode("utf-8")
            hourly_csv = removal_planner.csv_bytes(removal_report)
            structured = (json.dumps(removal_report, indent=2) + "\n").encode("utf-8")
            (work/"lpar-removal-input.json").write_bytes(replay)
            (work/"lpar-removal.csv").write_bytes(hourly_csv)
            (work/"lpar-removal.json").write_bytes(structured)
            (work/"lpar-removal.html").write_text(render_removal(removal_report, replay, hourly_csv, structured), encoding="utf-8")
        if workload_removal_input is not None:
            from wlm_workload_removal_view import render as render_workload_removal
            workload_removal_input = workload_removal_planner.bind(workload_removal_input, provenance)
            evaluation = workload_removal_planner.evaluate(model, workload_removal_input, exact_workload)
            replay = (json.dumps(workload_removal_input, indent=2) + "\n").encode("utf-8")
            download_csv = workload_removal_planner.csv_bytes(evaluation)
            structured = (json.dumps(evaluation, indent=2) + "\n").encode("utf-8")
            (work/"wlm-workload-removal-input.json").write_bytes(replay)
            (work/"wlm-workload-removal.json").write_bytes(structured)
            (work/"wlm-workload-removal.csv").write_bytes(download_csv)
            (work/"wlm-workload-removal.html").write_text(
                render_workload_removal(evaluation, replay, download_csv, structured), encoding="utf-8")
        del exact_workload
        reference_scope = None
        if reference_bytes is not None:
            from monthly_reference_view import render as render_reconciliation
            reconciled = reconciliation.compare(result, model, reference_bytes)
            reference_scope = reconciled["scope"]
            (work/"monthly-reference.json").write_text(json.dumps(reconciled,indent=2),encoding="utf-8")
            (work/"monthly-reference.html").write_text(render_reconciliation(reconciled,back=True),encoding="utf-8")
        if "usage_period" in model:
            result["usage_period"] = usage_policy.mode
        from hourly_msu_view import render as render_hourly_msu
        clock_evidence = {} if plexes or supplied_e5 is not None else None
        plex_clocks = clock_evidence if plexes else None
        container_native = hourly_capture.recorded_hour_native_identities() if need_container_context else None
        native_monthly = hourly_capture.monthly_contributor_identities(usage_policy) if retain_native else None
        if readiness_capture is not None:
            from monthly_evidence_readiness_view import render as render_readiness
            conflicts = {(cpc,datetime.fromisoformat(hour)) for _,cpc,times in native_monthly['clock_conflicts'] for hour in times}
            report = readiness_capture.build(result,native_monthly,conflicts,manual_activity=activity is not None and not automatic)
            structured, download = readiness.json_bytes(report), readiness.csv_bytes(report)
            (work/'monthly-evidence-readiness.json').write_bytes(structured)
            (work/'monthly-evidence-readiness.csv').write_bytes(download)
            (work/'monthly-evidence-readiness.html').write_text(render_readiness(report,download,structured),encoding='utf-8')
        contributor_identities = native_monthly if has_monthly_contributors else None
        if scaling_input is not None or has_cost_table_forecast or explain_changes or need_container_context:
            scaling_clocks = ({(cpc,datetime.fromisoformat(hour)) for _,cpc,times in native_monthly["clock_conflicts"]
                               for hour in times} if native_monthly is not None else hourly_capture.recorded_site_clock_conflicts())
        else:
            scaling_clocks = ()
        ratio_input = {} if monthly_usage_efficiency or contract_cpc_summary else None
        writer_scope = set()
        if monthly_jobs_request is not None:
            monthly_job_windows = list(job_compare.select_windows(monthly_jobs_request, model, result))
            writer_scope.update((monthly_jobs_request["cpc"], hour) for window in monthly_job_windows for hour in window["hours"])
        if suites_request is not None:
            writer_scope.update((suites_request["cpc"], hour) for hour in job_suites.window_hours(suites_request))
        job_writers = (writer_scope, {}) if writer_scope else None
        n7_evidence = {} if supplied_n7 is not None else None
        hourly = hourly_capture.build(result,activity,include_dispatch_volume=tfp_config is not None,
                                      clock_evidence=clock_evidence, ratio_evidence=ratio_input, job_writers=job_writers,
                                      dispatch_evidence=n7_evidence)
        if supplied_e5 is not None:
            from native_scrt_e5_view import render as render_e5
            compared_e5 = e5.compare(supplied_e5, result, clock_evidence)
            e5_csv, e5_json = e5.csv_bytes(compared_e5), e5.json_bytes(compared_e5)
            (work/"native-scrt-e5.csv").write_bytes(e5_csv)
            (work/"native-scrt-e5.json").write_bytes(e5_json)
            (work/"native-scrt-e5-scope.json").write_bytes(e5_scope)
            (work/"native-scrt-e5.html").write_text(render_e5(compared_e5,e5_csv,e5_json,e5_scope), encoding="utf-8")
        if n7_evidence is not None:
            from native_scrt_n7_view import render as render_n7
            compared_n7 = n7.compare(supplied_n7, n7_evidence)
            del n7_evidence
            structured, download = n7.json_bytes(compared_n7), n7.csv_bytes(compared_n7)
            hours_csv = n7.csv_bytes(compared_n7, hourly=True)
            (work/"native-scrt-n7.json").write_bytes(structured)
            (work/"native-scrt-n7.csv").write_bytes(download)
            (work/"native-scrt-n7-hours.csv").write_bytes(hours_csv)
            (work/"native-scrt-n7-scope.json").write_bytes(n7_scope)
            (work/"native-scrt-n7.html").write_text(
                render_n7(compared_n7, download, hours_csv, structured, n7_scope), encoding="utf-8")
        if wlm_request is not None:
            from monthly_wlm_contributors_view import render as render_wlm
            comparison = wlm_compare.build(wlm_request, model, result, hourly, native_monthly, inputs, identity)
            structured, download = wlm_compare.json_bytes(comparison), wlm_compare.csv_bytes(comparison)
            (work/"monthly-wlm-selection.json").write_bytes(wlm_compare.json_bytes(comparison["selection"]))
            (work/"monthly-wlm-contributors.json").write_bytes(structured)
            (work/"monthly-wlm-contributors.csv").write_bytes(download)
            (work/"monthly-wlm-contributors.html").write_text(render_wlm(comparison, download, structured), encoding="utf-8")
        if ratio_input is not None:
            import monthly_usage_efficiency as efficiency
            observed_monthly = efficiency.build(model, ratio_input)
            if monthly_usage_efficiency:
                from monthly_usage_efficiency_view import render as render_efficiency
                download = efficiency.csv_bytes(observed_monthly)
                (work/"monthly-usage-efficiency.json").write_text(json.dumps(observed_monthly,indent=2),encoding="utf-8")
                (work/"monthly-usage-efficiency.csv").write_bytes(download)
                (work/"monthly-usage-efficiency.html").write_text(render_efficiency(observed_monthly,download),encoding="utf-8")
            if contract_cpc_summary:
                import contract_cpc_summary as cpc_trend
                from contract_cpc_summary_view import render as render_cpc_summary
                trend = cpc_trend.build(model, observed_monthly, cpc_projection_bytes)
                download = cpc_trend.csv_bytes(trend)
                (work/"contract-cpc-summary.json").write_text(json.dumps(trend,indent=2),encoding="utf-8")
                (work/"contract-cpc-summary.csv").write_bytes(download)
                (work/"contract-cpc-summary.html").write_text(render_cpc_summary(trend,download),encoding="utf-8")
        if tfp_config is not None:
            from tfp_usage_view import render as render_tfp_usage
            solution_report = tfp_usage.build(tfp_config,hourly,include_exact=has_tfp_plan,show_prices=show_prices)
            if has_tfp_plan:
                import tfp_production_plan
                from tfp_production_plan_view import render as render_tfp_plan
                evaluation = tfp_production_plan.evaluate(
                    model["tfp_production_plan"], tfp_config, solution_report, show_prices=show_prices)
                plan_csv = tfp_production_plan.csv_bytes(evaluation)
                cumulative_csv = tfp_production_plan.cumulative_csv_bytes(evaluation)
                (work/"tfp-production-plan.json").write_text(json.dumps(evaluation,indent=2),encoding="utf-8")
                (work/"tfp-production-plan.csv").write_bytes(plan_csv)
                (work/"tfp-production-cumulative.csv").write_bytes(cumulative_csv)
                (work/"tfp-production-plan.html").write_text(render_tfp_plan(evaluation,plan_csv,cumulative_csv),encoding="utf-8")
                for month in solution_report["months"]:
                    for row in month["rows"]:
                        row.pop("complete_value_fraction")
            summary_csv = tfp_usage.csv_bytes(solution_report)
            (work/"tfp-monthly.json").write_text(json.dumps(solution_report,indent=2),encoding="utf-8")
            (work/"tfp-monthly.csv").write_bytes(summary_csv)
            (work/"tfp-hourly.csv").write_bytes(tfp_usage.csv_bytes(solution_report,hourly=True))
            (work/"tfp-monthly.html").write_text(render_tfp_usage(solution_report,summary_csv),encoding="utf-8")
            # Keep the existing hourly report's schema and rate semantics.
            for series in hourly["series"]:
                for hour in series["hours"]:
                    hour.pop("dispatch_consumed_msu_fraction")
                    hour.pop("raw_lac_fraction")
        (work/"hourly-msu.json").write_text(json.dumps(hourly,indent=2),encoding="utf-8")
        (work/"hourly-msu.html").write_text(render_hourly_msu(hourly),encoding="utf-8")
        result["group_peaks"]=licensing.aggregate_groups(result,model)
        mvm.withhold_period_prices(result,model)
        if historical or supplied_n5 is not None:
            import historical_caps
            bounds=model.get("planning_bounds_utc")
            if not bounds:
                raise ValueError("historical comparison requires explicit UTC model bounds")
            local_bounds = tuple(datetime.fromisoformat(model[key]) for key in ("start", "end"))
            caps=historical_caps.build(inputs, mapping=smf70.read_mapping(mapping) if mapping else None,
                start=datetime.fromisoformat(bounds["start"].replace("Z","+00:00")),
                end=datetime.fromisoformat(bounds["end"].replace("Z","+00:00")),
                roster={(c,l) for c,ls in model["cpcs"].items() for l in ls},
                local_clock_bounds=local_bounds if supplied_n5 is not None or model.get("products") else None,
                interval_minutes=model["interval_minutes"])
        if supplied_n5 is not None:
            from native_scrt_n5_view import render as render_n5
            n5_report = n5.compare(supplied_n5, caps)
            n5_csv = n5.csv_bytes(n5_report)
            (work/"native-scrt-n5.json").write_bytes(n5.json_bytes(n5_report))
            (work/"native-scrt-n5.csv").write_bytes(n5_csv)
            (work/"native-scrt-n5.html").write_text(render_n5(n5_report, n5_csv), encoding="utf-8")
        if historical:
            import raw_groups
            group_evidence=raw_groups.evaluate(caps)
            if model.get("products"):
                from historical_products import product_period_peaks
                caps["product_period_peaks"] = product_period_peaks(caps, result, model, local_bounds, group_evidence)
            if result.get("exclude89"):
                caps["product_peak_scope"] = "Historical raw and cap comparisons retain all observed activity. Modeled EXCLUDE89 applies to ordinary product peak reports, not these evidence comparisons."
            if historical_reference_bytes is not None or supplied_native is not None:
                import historical_peak_reference as peak_evidence
                declared = supplied_native
                if declared is None:
                    declared = peak_evidence.published(historical_reference_bytes)
                compared = peak_evidence.compare(declared,caps,group_evidence,model)
                caps["historical_peak_comparison"] = compared
                (work/"historical-peak-comparison.json").write_text(json.dumps(compared,indent=2),encoding="utf-8")
            (work/"historical-caps.json").write_text(json.dumps(caps,default=str,indent=2))
            from group_evidence_view import render as render_group_evidence
            (work/"capacity-groups.json").write_text(json.dumps(group_evidence,indent=2),encoding="utf-8")
            (work/"capacity-groups.html").write_text(render_group_evidence(group_evidence,caps),encoding="utf-8")
            from historical_view import render as render_historical
            (work/"historical-caps.html").write_text(render_historical(caps), encoding="utf-8")
        if unified_scrt:
            import native_scrt_comparison as unified
            issue, packets = unified.compare_sections(
                compared, n5_report, compared_n7, compared_e5, caps["product_period_peaks"])
            if recheck_scrt_evidence is not None:
                if issue:
                    raise ValueError(f"SCRT comparison withheld. {issue}")
                counts["scrt_evidence_recheck"] = unified.recheck(recheck_scrt_evidence.read_bytes(), packets)
            (work/"native-scrt-comparison.html").write_text(
                unified.render(compared, compared_n7, compared_e5, issue, packets), encoding="utf-8")
        control = None
        if derive_profiles:
            bounds=model.get("planning_bounds_utc")
            if not bounds:
                raise ValueError("planning_bounds_utc must specify the exact UTC start and end for the model period")
            profiles=work/"hourly-workloads.csv"
            roster={(c,l) for c,ls in model["cpcs"].items() for l in ls}
            quality=attribution.build_profiles(inputs,profiles,smf70.read_mapping(mapping) if mapping else None,
                start=datetime.fromisoformat(bounds["start"].replace("Z","+00:00")),
                end=datetime.fromisoformat(bounds["end"].replace("Z","+00:00")),roster=roster,
                tenant_capture=tenant_capture)
            from gp_control_view import render as render_gp_control
            from gp_control import importance_csv
            control=quality["gp_control"]
            (work/"gp-control.json").write_text(json.dumps(control,indent=2),encoding="utf-8")
            (work/"gp-control.html").write_text(render_gp_control(control),encoding="utf-8")
            (work/"gp-importance.csv").write_bytes(importance_csv(control["hours"]))
            (work/"attribution-quality.json").write_text(json.dumps(quality,default=str,indent=2))
        if job_windows:
            import peak_jobs
            if mapping is None:
                raise ValueError("peak job drill-down requires an explicit SID map")
            identity=smf70.read_mapping(mapping)
            from job_rates import RateIndex
            rates=RateIndex.from_inputs(inputs,identity)
            pages=[]
            for peak in result["peaks"]:
                if peak["product"] is not None or not peak["coverage_complete"] or not peak["hours"]:
                    continue
                report=peak_jobs.build(work/"jobs.csv",identity,peak["cpc"],datetime.fromisoformat(peak["hours"][0]),
                                       lpars=model["cpcs"][peak["cpc"]],rates=rates)
                converted=[job["observed_peak_contribution_msu"] for job in report["jobs"]]
                missing=converted.count(None)
                report["cpc_peak_context"]={
                    "raw_lac_peak_msu":str(peak["peak_msu"]),
                    "identified_run_sum_msu":report["identified_run_sum_msu"],
                    "unconvertible_runs":missing,
                }
                num=len(pages)+1
                name=f"jobs-peak-{num}"
                peak["job_window_page"] = name
                (work/(name+".json")).write_text(json.dumps(report,default=str,indent=2))
                (work/(name+".html")).write_text(peak_jobs.html(report),encoding="utf-8")
                pages.append('<li><a href="'+name+'.html">'+escape(peak["cpc"])+' · '+escape(peak["hours"][0])+'</a></li>')
            with ExitStack() as stack:
                jobs_source = workload_jobs_source if workload_jobs_source is not None else work / "jobs.csv"
                if job_hours or all_job_hours or monthly_jobs_request is not None:
                    try:
                        import sqlite3
                    except ModuleNotFoundError as exc:
                        if exc.name not in ("sqlite3", "_sqlite3"):
                            raise
                        # The hosted Python bundle has no SQLite wheel. The normal
                        # CSV scan uses the same exact accounting and window clipping.
                    else:
                        index_dir = work / "job-index"
                        index_dir.mkdir()
                        db = stack.enter_context(closing(sqlite3.connect(index_dir / "intervals.sqlite")))
                        jobs_source = peak_jobs.WindowIndex(db, jobs_source)
                if monthly_jobs_request is not None:
                    from monthly_job_peak_comparison_view import render as render_job_comparison
                    compared_jobs = job_compare.evaluate(monthly_jobs_request, model, monthly_job_windows, native_monthly,
                                                         jobs_source, identity, job_writers[1] if job_writers else {})
                    structured, download = job_compare.json_bytes(compared_jobs), job_compare.csv_bytes(compared_jobs)
                    resolved_selection = job_compare.json_bytes(compared_jobs["selection"])
                    name = job_compare.REPORT
                    (work/"monthly-job-peak-selection.json").write_bytes(resolved_selection)
                    (work/(name + ".json")).write_bytes(structured)
                    (work/(name + ".csv")).write_bytes(download)
                    (work/(name + ".html")).write_text(
                        render_job_comparison(compared_jobs, download, structured, resolved_selection), encoding="utf-8")
                if suites_request is not None:
                    from job_stc_suites_view import render as render_job_suites
                    evaluated_suites = job_suites.evaluate(suites_request, jobs_source, identity, job_writers[1])
                    structured, download = job_suites.json_bytes(evaluated_suites), job_suites.csv_bytes(evaluated_suites)
                    replay = job_suites.json_bytes(suites_request)
                    name = job_suites.REPORT
                    (work/job_suites.INPUT).write_bytes(replay)
                    (work/(name + ".json")).write_bytes(structured)
                    (work/(name + ".csv")).write_bytes(download)
                    (work/(name + ".html")).write_text(render_job_suites(evaluated_suites, download, structured, replay),
                                                        encoding="utf-8")
                product_links = write_product_windows(work, result, identity, rates, job_hours,
                                                      all_job_hours, jobs_source, control, workload_hours,
                                                      tenant_capture if tenant_report_classes else None,
                                                      ((monthly_jobs_request["cpc"], monthly_jobs_request["product"])
                                                       if monthly_jobs_request is not None else None))
            index = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                     '<title>Peak job drill-down</title><a href="summary.html">Capacity report</a>'
                     '<h1>Jobs in the peak window</h1><h2>CPC peaks</h2>'
                     '<p>First tied maximum for each completely covered CPC, site-local hour.</p><ul>'
                     + "".join(pages) + '</ul><h2>Product peaks</h2>'
                     '<p>Select a product to inspect jobs on the LPARs active at its peak.</p>' + product_links)
            if monthly_jobs_request is not None:
                index += '<p><a href="monthly-job-peak-comparison.html">Monthly Job/STC peak window comparison</a></p>'
            if suites_request is not None:
                index += '<p><a href="job-stc-suites.html">Job/STC Suites</a></p>'
            (work / "peak-jobs.html").write_text(index, encoding="utf-8")
        product_planning = None
        if profiles:
            profile_label="Captured WLM general-processor service from matched 70-1/72-3" if derive_profiles else "Separate supplied hourly GP profiles"
            if label:
                profile_label=f"{label} · {profile_label}"
            if derive_profiles:
                product_planning=product_context(model,activity,include_prices=show_prices,control=control)
            if result.get("exclude89") and not derive_profiles:
                profile_label += " · Product baseline exclusions require captured GP profiles and product activity."
            (work/"planning.html").write_text(planning.render(profiles,profile_label,product_planning),encoding="utf-8")
        if cap:
            if not profiles:
                raise ValueError("--cap requires hourly workload profiles")
            report=cap_plan.run(profiles,cap,work/"cap-output")
            for filename in ("after.csv","evaluation.json"):
                (work/"cap-output"/filename).rename(work/("cap-"+filename))
            details=[(r["hour_utc"],r["baseline_cpc_r4_msu"],r["modeled_cpc_r4_msu"],r["queue_million_su"]) for r in report["hours"]]
            title="Defined Capacity scenario"
            (work/"cap.html").write_text(detail_page(title,report["scope"]+" End backlog: "+report["backlog_end_million_su"]+" million SU.",["Hour (UTC)","Before","After","End queue"], details),encoding="utf-8")
        adjusted = None
        if credits:
            from reductions_view import render as render_reductions
            baseline_credits = credits
            if scaling_input is not None or "evidence" in model["reduction_policy"]:
                original_credits = Path(credits).read_bytes()
                if sha256(original_credits).hexdigest() != provenance["credits_sha256"]:
                    raise ValueError("original reductions CSV changed during the build")
                internal = work/"scaling-input"
                internal.mkdir()
                baseline_credits = internal/"baseline.csv"
                baseline_credits.write_bytes(original_credits)
            if scaling_input is not None:
                import reduction_scaling_plan as scaling
                from reduction_scaling_view import render as render_scaling
                plan_report, effective = scaling.evaluate(result,model,original_credits,activity,scaling_input,
                                                          provenance,clock_conflicts=scaling_clocks,sid_map=scaling_identity)
                replay = scaling.json_bytes(plan_report["plan"])
                plan_csv = scaling.csv_bytes(plan_report)
                (work/"reduction-scaling.json").write_bytes(scaling.json_bytes(plan_report))
                (work/"reduction-scaling-plan.json").write_bytes(replay)
                (work/"reduction-scaling.csv").write_bytes(plan_csv)
                (work/"reduction-scaling-effective.csv").write_bytes(effective)
                (work/"reduction-scaling.html").write_text(render_scaling(plan_report,plan_csv,replay,effective),encoding="utf-8")
            adjusted=reductions.compare(result,model,baseline_credits,activity)
            (work/"adjustments.json").write_text(json.dumps(adjusted,default=str,indent=2))
            (work/"adjustments.html").write_text(render_reductions(adjusted),encoding="utf-8")
        if contract_config:
            if contract_product_shares and sha256(contract_source).hexdigest() != provenance["contract_sha256"]:
                raise ValueError("contract configuration changed while building product cost shares")
            if has_cost_table_forecast and sha256(contract_source).hexdigest() != provenance["contract_sha256"]:
                raise ValueError("contract configuration changed while building the forecast")
            projection,replay=contract.evaluate(contract_config,budget,source_digests=provenance,
                                                verify_sources=(product_cost_bytes is not None or history_cost_bytes is not None
                                                                or has_cost_table_forecast or period_request is not None),
                                                allow_cost_forecast=has_cost_table_forecast,
                                                period_comparison=period_request is not None)
            cost_forecast_panel = ""
            if has_cost_table_forecast:
                import contract_cost_table_forecast as forecast_tables
                from contract_cost_table_view import render as render_cost_forecast
                binding = forecast_tables.source_binding(provenance,activity,forecast_identity)
                overlay, forecast_replay = forecast_tables.evaluate(forecast_config,projection,model,result,binding,
                                                                     clock_conflicts=scaling_clocks,
                                                                     native_identities=native_monthly["identities"])
                cost_forecast_csv = forecast_tables.csv_bytes(overlay)
                (work/"contract-cost-table-forecast.json").write_bytes(forecast_tables.json_bytes(overlay))
                (work/"contract-cost-table-forecast.csv").write_bytes(cost_forecast_csv)
                (work/"contract-cost-table-replay.json").write_bytes(forecast_replay)
                cost_forecast_panel = render_cost_forecast(overlay,cost_forecast_csv,forecast_replay)
            if period_request is not None:
                from contract_period_comparison_view import render as render_period_comparison
                compared = period_compare.evaluate(projection, period_request, period_budget_bytes, provenance)
                period_csv = period_compare.csv_bytes(compared)
                period_json = period_compare.json_bytes(compared)
                (work/"contract-period-comparison.csv").write_bytes(period_csv)
                (work/"contract-period-comparison.json").write_bytes(period_json)
                (work/"contract-period-comparison.html").write_text(
                    render_period_comparison(compared, period_csv, period_json), encoding="utf-8")
            product_costs = product_costs_to_date = None
            if product_cost_bytes is not None:
                import contract_products
                product_costs = contract_products.reconcile(product_cost_bytes,projection)
                (work/"contract-product-costs.json").write_bytes(contract_products.json_bytes(product_costs))
                (work/"contract-product-costs.csv").write_bytes(contract_products.csv_bytes(product_costs))
                product_costs_to_date = contract_products.cost_to_date(product_costs)
                (work/"contract-product-cost-to-date.json").write_bytes(contract_products.json_bytes(product_costs_to_date))
                (work/"contract-product-cost-to-date.csv").write_bytes(contract_products.cost_to_date_csv(product_costs_to_date))
            product_changes = None
            if history_cost_bytes is not None:
                import contract_product_changes as changes
                if sha256(contract_source).hexdigest() != provenance["contract_sha256"]:
                    raise ValueError("contract configuration changed while building product cost changes")
                product_changes = changes.evaluate(history_cost_bytes,forecast_config,projection,itemized=product_costs,
                    itemized_digest=provenance.get("contract_product_costs_sha256"))
                if explain_changes:
                    changes.explain(product_changes, changes_config["usage_scopes"], model, result,
                                    scaling_clocks, native_monthly["identities"])
                (work/"contract-product-cost-changes.json").write_bytes(changes.json_bytes(product_changes))
                (work/"contract-product-cost-changes.csv").write_bytes(changes.csv_bytes(product_changes))
            product_shares = None
            if contract_product_shares:
                import contract_product_shares as shares
                product_shares = shares.evaluate(product_costs,product_costs_to_date)
                (work/"contract-product-cost-shares.json").write_bytes(shares.json_bytes(product_shares))
                (work/"contract-product-cost-shares.csv").write_bytes(shares.csv_bytes(product_shares))
            (work/"contract.json").write_text(json.dumps(projection,default=str,indent=2))
            (work/"contract.html").write_text(contract.html(projection,back=True,replay=replay,product_costs=product_costs,cpc_summary_link=contract_cpc_summary,
                                                             product_costs_to_date=product_costs_to_date,
                                                             period_comparison_link=period_request is not None,
                                                             cost_forecast_panel=cost_forecast_panel,
                                                             product_changes=product_changes,product_shares=product_shares),encoding="utf-8")
            (work/"contract-variance.csv").write_bytes(contract.variance_csv(projection))
            if replay is not None:
                (work/"contract-replay.json").write_bytes(replay)
        container_peak_report = None
        if need_container_context:
            container_peak_report = container_peak_detail.build(result,model,container_peak_settings,adjusted,
                                                                 tenant_capture if monthly_tenant_capture else None,
                                                                 scaling_clocks,container_native)
        if monthly_container_peaks:
            (work/"monthly-container-peaks.json").write_text(json.dumps(container_peak_report,indent=2),encoding="utf-8")
            (work/"monthly-container-peaks.csv").write_bytes(container_peak_detail.csv_bytes(container_peak_report))
        if container_activity_input is not None:
            from monthly_container_activity_view import render as render_container_activity
            audit = container_activity.build(model,container_peak_settings,hourly,container_native,scaling_clocks,
                                             container_activity_source,container_activity_input,container_peak_report)
            structured, download = container_activity.json_bytes(audit), container_activity.csv_bytes(audit)
            (work/"container-activity-input.csv").write_bytes(container_activity_input)
            (work/"monthly-container-activity-max.json").write_bytes(structured)
            (work/"monthly-container-activity-max.csv").write_bytes(download)
            (work/"monthly-container-activity-max.html").write_text(
                render_container_activity(audit,container_activity_input,structured,download),encoding="utf-8")
        mvm_report = mvm.build(result, model)
        if mvm_report is not None:
            (work/"mvm-monthly.json").write_text(json.dumps(mvm_report,indent=2),encoding="utf-8")
            (work/"mvm-monthly.csv").write_bytes(mvm.csv_bytes(mvm_report, gross_before_reductions=adjusted is not None))
        plex_report = pricingplex.build(result, model, plexes, mvm_report=mvm_report, clock_evidence=plex_clocks)
        if plex_report is not None:
            (work/"pricing-plex-monthly.json").write_text(json.dumps(plex_report,default=str,indent=2),encoding="utf-8")
        (work/"capacity.json").write_text(json.dumps(result,default=str,indent=2))
        (work/"summary.html").write_text(dashboard.render(result,counts,work,include_prices=show_prices,
                                                         source_label=label,activity_trace=activity_trace,
                                                         product_planning=bool(product_planning),model=model,mvm_report=mvm_report,
                                                         exclusion_source_lines=commands.get("exclude89",(None,{}))[1].get("source_lines"),
                                                         no89_source_lines=commands.get("no89",(None,{}))[1].get("source_lines"),
                                                         reference_scope=reference_scope,adjustments=adjusted,plex_report=plex_report,
                                                         supplied_native_p5=supplied_native is not None,
                                                         contributor_identities=contributor_identities,
                                                         container_peak_report=container_peak_report if monthly_container_peaks else None,
                                                         cost_edit_operation=coefficient_report[2].get("operation") if coefficient_report else None,
                                                         job_group_operation=group_planner.operation(group_input) if group_input else None),encoding="utf-8")
        (work/"counts.json").write_text(json.dumps(counts,indent=2))
        files=sorted(p for p in work.iterdir() if p.is_file())
        if on_progress is not None:
            on_progress("writing")
        if progress:
            report_progress("Writing report ZIP")
        with ZipFile(work/"report.zip","w",compression=ZIP_DEFLATED) as archive:
            for path in files:
                archive.write(path,path.name)
        os.replace(work/"report.zip",output)
    if progress:
        report_progress(f"Published report: {output}")
    return counts

def argument_parser(cli=None):
    if cli is None:
        cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--progress", action="store_true", help="show cumulative record counts and report stages on stderr")
    cli.add_argument("inputs",type=Path,nargs="+")
    cli.add_argument("--out",type=Path,required=True)
    cli.add_argument("--merge-overlapping-inputs",action="store_true",
                     help="merge exact repeated RDW records and audit their original inputs")
    cli.add_argument("--model",type=Path,required=True)
    cli.add_argument("--map",type=Path)
    cli.add_argument("--activity",type=Path)
    cli.add_argument("--monthly-usage-efficiency",action="store_true",help="compare captured GP dispatch with concurrent raw R4HA by usage month")
    cli.add_argument("--monthly-reference",type=Path,help="normalized monthly hourly reference JSON for one CPC/product scope")
    cli.add_argument("--job-stc-suites",type=Path,help="explicit Job/STC Suite membership and one four-hour window (JSON)")
    cli.add_argument("--monthly-job-peak-comparison",type=Path,help="select two monthly product peak windows for measured Job/STC CPU comparison (JSON)")
    cli.add_argument("--monthly-wlm-contributors",type=Path,help="select two monthly raw product peak occurrences for measured WLM comparison (JSON)")
    cli.add_argument("--no89-commands",type=Path,help="BMC Model Builder NO89 text using explicit model site bindings")
    cli.add_argument("--exclude89-commands",type=Path,help="BMC Model Builder EXCLUDE89 text using model site bindings")
    cli.add_argument("--container-commands",type=Path,help="BMC task text with CONTAINER declarations and optional UPDATE CONTAINER, NO89 and EXCLUDE89 directives")
    cli.add_argument("--historical-peak-reference",type=Path,help="normalized published P5 example for --historical-caps")
    cli.add_argument("--recheck-scrt-evidence",type=Path,
                     help="verify one downloaded measure JSON against a fresh unified P5/N5/N7/E5 comparison")
    cli.add_argument("--native-scrt-p5",type=Path,help="original native IBM SCRT 28.2.3 CP037 export for --historical-caps")
    cli.add_argument("--native-scrt-p5-scope",type=Path,help="explicit CPC, product and site-clock binding JSON for the native P5 import")
    cli.add_argument("--native-scrt-n5",type=Path,help="original IBM SCRT 28.2.3 CP037 export for the hardware peak comparison")
    cli.add_argument("--native-scrt-n5-scope",type=Path,help="explicit CPC, machine, month and site-clock binding JSON for N5")
    cli.add_argument("--native-scrt-n7",type=Path,help="original IBM SCRT 28.2.3 CP037 export for the N7 dispatch comparison")
    cli.add_argument("--native-scrt-n7-scope",type=Path,help="explicit CPC, machine, month and site-clock binding JSON for N7")
    cli.add_argument("--native-scrt-e5",type=Path,help="original IBM SCRT 28.2.3 CP037 export for the E5 product comparison")
    cli.add_argument("--native-scrt-e5-scope",type=Path,help="explicit hardware scope and product-ID mapping JSON for E5")
    cli.add_argument('--monthly-evidence-readiness',action='store_true',help='show modeled usage-month coverage by CPC and LPAR')
    cli.add_argument('--native-scrt-coverage',type=Path,help='optional original IBM SCRT 28.2.3 CP037 M5/H4/H6 evidence')
    cli.add_argument('--native-scrt-coverage-scope',type=Path,help='explicit CPC, machine, month and site-clock binding for SCRT coverage')
    cli.add_argument("--historical-caps",action="store_true")
    cli.add_argument("--peak-jobs",action="store_true")
    interval = cli.add_mutually_exclusive_group()
    interval.add_argument("--job-hour", action="append", default=[], help="prepare an additional local product Job/STC endpoint (repeatable)")
    interval.add_argument("--all-job-hours", action="store_true", help="prepare every modelled product hour for offline selection")
    cli.add_argument("--input-format",choices=("rdw","bdw","sdw"),default="rdw")
    cli.add_argument("--profiles",type=Path,help="separate GP profile CSV for interactive planning")
    cli.add_argument("--derive-profiles",action="store_true",help="derive planning inputs from paired 70/72 records")
    cli.add_argument("--workload-rollup",action="store_true",help="compare captured WLM workloads across expected LPARs by UTC hour")
    cli.add_argument("--monthly-container-peaks",action="store_true",help="show declared containers, supplied reductions and mapped Tenant evidence at observed monthly peak hours")
    cli.add_argument("--container-activity-r4ha",type=Path,help="site-supplied hourly Container activity R4HA CSV (not reductions)")
    cli.add_argument("--tenant-report-classes",action="store_true",help="show independent tenant report-class evidence in eligible product windows")
    cli.add_argument("--workload-job-map",type=Path,help="explicit CSV of full Job/STC run identities with WLM workload and evidence")
    cli.add_argument("--job-group-plan",type=Path,help="JSON selection and target, factor or signed UTC hours for one measured Job/STC group operation")
    cli.add_argument("--lpar-migration",type=Path,help="JSON source LPAR, destination CPC, effective UTC hour, ceiling and licensing")
    cli.add_argument("--wlm-workload-removal",type=Path,help="JSON selecting a measured WLM workload on one LPAR and a UTC cutoff")
    cli.add_argument("--lpar-removal",type=Path,help="JSON source CPC and LPAR to exclude from a counterfactual starting at a UTC hour")
    cli.add_argument("--lpar-clone",type=Path,help="JSON source and new target LPAR, effective UTC hour and target product assumptions")
    cli.add_argument("--show-prices",action="store_true",help="include currency amounts in the HTML dashboard; the archive is internal")
    cli.add_argument("--adjust-cost-coefficients",dest="cost_coefficient_adjustment",type=Path,
                     help="apply a JSON percentage edit, clear pricing metrics or copy a product rule in one named scenario table")
    cli.add_argument("--svc-terms",type=Path,help="saved site-declared Single Version Charging terms JSON")
    cli.add_argument("--svc-edit",type=Path,help="link or clear one dated Single Version Charging declaration (JSON)")
    cli.add_argument("--cap",type=Path,help="capacity plan JSON")
    cli.add_argument("--reductions",type=Path,help="explicit disjoint hourly reductions CSV")
    cli.add_argument("--reduction-scaling-plan",type=Path,help="dated signed percent change to one supplied Mobile or zCAP reduction component")
    cli.add_argument("--label",help="show data provenance in the report")
    cli.add_argument("--contract",type=Path)
    cli.add_argument("--budget",type=Path)
    cli.add_argument("--contract-cpc-summary",action="store_true",help="chart independently measured raw CPC peaks by explicitly mapped billing month")
    cli.add_argument("--cpc-peak-projections",type=Path,help="separately supplied CPC peak values for the selected billing months")
    cli.add_argument("--contract-product-shares",action="store_true",help="compare product shares of actual and full-term contract costs")
    cli.add_argument("--contract-product-history",type=Path,help="comparable billed product history for 1/3/12 month changes")
    cli.add_argument("--contract-product-costs",type=Path,help="explicit product charge detail by contract billing month")
    cli.add_argument("--contract-period-comparison",type=Path,help="explicit same-contract billing period comparison JSON")
    cli.add_argument("--contract-comparison-budget",type=Path,help="billing ledger CSV for the declared second period")
    return cli


if __name__ == "__main__":
    cli=argument_parser()
    args=cli.parse_args()
    try:
        print(json.dumps(build(args.inputs,args.out,args.model,args.map,args.activity,profiles=args.profiles,derive_profiles=args.derive_profiles,show_prices=args.show_prices,label=args.label,contract_config=args.contract,budget=args.budget,input_format=args.input_format,cap=args.cap,credits=args.reductions,historical=args.historical_caps,job_windows=args.peak_jobs,job_hours=args.job_hour,all_job_hours=args.all_job_hours,exclude89_commands=args.exclude89_commands,monthly_reference=args.monthly_reference,historical_peak_reference=args.historical_peak_reference,workload_rollup=args.workload_rollup,
                                        merge_overlapping_inputs=args.merge_overlapping_inputs, progress=args.progress,
                                        recheck_scrt_evidence=args.recheck_scrt_evidence,
                                        native_scrt_p5=args.native_scrt_p5,native_scrt_p5_scope=args.native_scrt_p5_scope,
                                        native_scrt_n5=args.native_scrt_n5,native_scrt_n5_scope=args.native_scrt_n5_scope,
                                        native_scrt_n7=args.native_scrt_n7,native_scrt_n7_scope=args.native_scrt_n7_scope,
                                        native_scrt_e5=args.native_scrt_e5,native_scrt_e5_scope=args.native_scrt_e5_scope,
                                        monthly_evidence_readiness=args.monthly_evidence_readiness,
                                        native_scrt_coverage=args.native_scrt_coverage,native_scrt_coverage_scope=args.native_scrt_coverage_scope,
                                        no89_commands=args.no89_commands,workload_job_map=args.workload_job_map,job_group_plan=args.job_group_plan,lpar_migration=args.lpar_migration,lpar_clone=args.lpar_clone,lpar_removal=args.lpar_removal,wlm_workload_removal=args.wlm_workload_removal,monthly_usage_efficiency=args.monthly_usage_efficiency,tenant_report_classes=args.tenant_report_classes,
                                        cost_coefficient_adjustment=args.cost_coefficient_adjustment, contract_product_costs=args.contract_product_costs,
                                        contract_cpc_summary=args.contract_cpc_summary, cpc_peak_projections=args.cpc_peak_projections,
                                        reduction_scaling_plan=args.reduction_scaling_plan, svc_terms=args.svc_terms, svc_edit=args.svc_edit, contract_period_comparison=args.contract_period_comparison,
                                        contract_comparison_budget=args.contract_comparison_budget, container_commands=args.container_commands,
                                        monthly_container_peaks=args.monthly_container_peaks,
                                        monthly_wlm_contributors=args.monthly_wlm_contributors,
                                        monthly_job_peak_comparison=args.monthly_job_peak_comparison, job_stc_suites=args.job_stc_suites,
                                        contract_product_history=args.contract_product_history,
                                        container_activity_r4ha=args.container_activity_r4ha,
                                        contract_product_shares=args.contract_product_shares)))
    except (ValueError,ArithmeticError,OSError,KeyError,TypeError) as exc:
        cli.exit(2,f"error: {diagnostic(exc)}\n")
