"""Rebuild the portable demo's linked views from the bundled binary fixtures."""
from functools import partial
import base64
import gzip
import json
import re
import group_report
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cost_analyzer import build
from browser.build import build as build_browser
from examples.make_product_jobs import PRODUCT, build_capture, clock
from examples.make_workload_rollup import write as write_workload_capture
from examples.make_workload_peak_jobs import write as write_workload_jobs_capture
from examples.make_wlm_importance import write as write_importance_capture
from examples.make_lpar_migration import write_inputs as lpar_migration_inputs
from examples.make_lpar_removal import write_inputs as lpar_removal_inputs
from lpar_removal_view import render as render_lpar_removal
from wlm_workload_removal_view import render as render_workload_removal
from examples.make_base_tier_pricing_demo import write_planning as base_tier_planning_inputs, write_months as contract_forecast_inputs
from examples.make_monthly_usage_efficiency_demo import write_inputs as monthly_efficiency_inputs
from examples.make_contract_cpc_summary_demo import write_inputs as cpc_trend_inputs
from examples.make_monthly_container_activity_demo import write_portable_activity
from examples.make_monthly_container_peaks_demo import write_inputs as monthly_container_inputs
from examples.make_monthly_peak_contributors_demo import write_inputs as monthly_contributor_inputs
from examples.make_monthly_job_peak_demo import write_inputs as monthly_job_inputs
from examples.make_monthly_wlm_contributors_demo import write_inputs as monthly_wlm_inputs
from examples.make_historical_peak_demo import write_inputs
from examples.make_group_product_demo import write_inputs as group_product_inputs
from examples.make_product_cap_demo import write_inputs as product_cap_inputs
from examples.make_cpc_peak_demo import write_inputs as cpc_inputs
from examples.make_coverage_gap_demo import write_inputs as gap_inputs
from examples.make_usage_period_demo import write_inputs as usage_period_inputs
from examples.make_pricingplex_demo import write_inputs as plex_inputs
from examples.make_monthly_reference_demo import write_inputs as reference_inputs
from examples.make_tfp_usage_demo import write_inputs as tfp_inputs
from examples.make_tfp_plan_demo import write_inputs as tfp_plan_inputs


def linked_pages(archive, prefix, routes):
    """Include linked reports from this run without adding them all to the top navigation."""
    pending = list(routes)
    seen = set(routes)
    for route in pending:
        content = archive.read(route + ".html").decode()
        for target in re.findall(r'href="([A-Za-z0-9_-]+)\.html"', content):
            if target not in seen:
                pending.append(target)
                seen.add(target)
            dest = prefix + target
            action = f"parent.postMessage('jump:{dest}','*');return false;"
            content = content.replace(f'href="{target}.html"', f'href="#{dest}" onclick="{action}"')
        yield prefix + route, routes.get(route), content


def usage_peak_demo(archive, page):
    """Load the matching dashboard only on demand in the portable example."""
    # This sandbox omits sibling report pages and print dialogs.
    summary = archive.read("summary.html") + b"""<script>
document.querySelectorAll('a[href$=".html"]').forEach(link=>link.remove());
document.getElementById('monthPdf').hidden=true;
</script>"""
    compressed = base64.b64encode(gzip.compress(summary, mtime=0)).decode()
    return page.replace("</html>", """
<dialog id="usage-detail" style="width:94vw;height:90vh">
<button type="button" onclick="this.closest('dialog').close()">Back to charge</button>
<iframe title="Monthly usage evidence" style="width:100%;height:92%;border:none"></iframe>
</dialog>
<script>
document.addEventListener('click',async event=>{
  const link=event.target.closest('#product-changes-peak');
  if(!link)return;
  event.preventDefault();
  const bytes=Uint8Array.from(atob('""" + compressed + """'),c=>c.charCodeAt(0));
  const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
  const summary=await new Response(stream).text();
  const dialog=document.getElementById('usage-detail');
  const frame=dialog.querySelector('iframe');
  const url=URL.createObjectURL(new Blob([summary],{type:'text/html;charset=utf-8'}));
  frame.src=url+link.hash;
  dialog.onclose=()=>{frame.removeAttribute('src');URL.revokeObjectURL(url)};
  dialog.showModal();
});
</script></html>""")


def render_demo(destination):
    root=Path(__file__).resolve().parent
    ex=root/"examples"
    with TemporaryDirectory() as temp:
        directory=Path(temp)
        local_map=ex/"committee-job-map.csv"
        one,many=directory/"one.zip",directory/"many.zip"
        build([ex/"gp-control.rdw"],one,ex/"committee-model.json",mapping=local_map,
              derive_profiles=True,cap=ex/"defined-capacity.json",show_prices=True,
              contract_config=ex/"demo-contract.json",budget=ex/"demo-budget.csv",
              historical=True,job_windows=True,label="Synthetic · 8 hours")
        build([ex/"synthetic70.rdw",ex/"evidence89.rdw"],many,ex/"reductions-evidence-model.json",
              ex/"synthetic70-map.csv",credits=ex/"reductions.csv",show_prices=True,label="Synthetic · two CPCs")
        groups=directory/"groups.zip"
        build([ex/"group-observations.rdw"],groups,ex/"group-observations-model.json",
              historical=True,label="Synthetic · two group writers")
        pages=[]
        for archive, routes in [
            (one,{"summary":"Capacity & workloads","gp-control":"GP capture & workloads","hourly-msu":"Hourly MSU vs R4HA","historical-caps":"Historical capacity","capacity-groups":"Group coverage","peak-jobs":"Peak windows","jobs-peak-1":"Peak jobs","planning":"Workload planning","cap":"Defined Capacity","contract":"Contract"}),
            (groups,{"capacity-groups":"Group changes","summary":"Group example overview","historical-caps":"Group example LPARs","hourly-msu":"Group example hourly MSU"}),
            (many,{"summary":"Two-CPC example","adjustments":"Reductions","hourly-msu":"Two-CPC hourly MSU"})]:
            prefix="one-" if archive==one else ("group-" if archive==groups else "two-")
            with ZipFile(archive) as z:
                if archive == one:
                    for window in json.loads(z.read("product-job-windows.json")):
                        routes[Path(window["html"]).stem] = window["product"]
                pages.extend(linked_pages(z, prefix, routes))
        reduction_plan_archive = directory/"reduction-scaling.zip"
        build([ex/"synthetic70.rdw",ex/"evidence89.rdw"],reduction_plan_archive,ex/"reductions-model.json",
              ex/"synthetic70-map.csv",credits=ex/"reductions.csv",
              reduction_scaling_plan=ex/"demo-reduction-scaling-plan.json",
              label="Synthetic · scale only the selected LPAR Mobile reduction")
        with ZipFile(reduction_plan_archive) as z:
            pages.extend(linked_pages(z, "scaling-plan-", {"reduction-scaling":"Reduction scaling plan",
                                                           "summary":"Reduction scaling capacity report"}))
        forecast_capture,forecast_model,forecast_map,forecast_activity = contract_forecast_inputs(directory/"contract-cost-table")
        forecast_archive = directory/"contract-cost-table.zip"
        build([forecast_capture],forecast_archive,forecast_model,forecast_map,forecast_activity,
              show_prices=True,contract_config=ex/"demo-contract-cost-table-forecast.json",
              budget=ex/"demo-contract-cost-table-budget.csv",label="Synthetic · named table event and explicit billing join")
        with ZipFile(forecast_archive) as z:
            # Only the scoped contract page belongs in Start. Keep the full captured usage
            # dashboard in the ordinary archive rather than nesting another large frame.
            page = z.read("contract.html").decode().replace('<a href="summary.html">Capacity report</a> · ', "", 1)
            pages.append(("contract-forecast-contract","Contract cost-table forecast",page))
        product_cost_report = directory/"contract-product-costs.zip"
        build([ex/"gp-control.rdw"],product_cost_report,ex/"committee-model.json",mapping=local_map,
              show_prices=True,contract_config=ex/"demo-contract.json",budget=ex/"demo-budget.csv",
              contract_product_costs=ex/"demo-contract-product-costs.csv",
              label="Synthetic · operator-supplied actual and projected product charges")
        with ZipFile(product_cost_report) as z:
            pages.extend(linked_pages(z, "contract-products-", {"contract":"Contract product costs",
                                                                "summary":"Contract product costs capacity report"}))
        product_changes_archive = directory / "product-cost-changes.zip"
        build([ex/"gp-control.rdw"],product_changes_archive,ex/"committee-model.json",mapping=local_map,
              show_prices=True,contract_config=ex/"demo-product-cost-changes-contract.json",
              budget=ex/"demo-product-cost-changes-budget.csv",
              contract_product_costs=ex/"demo-product-cost-changes-detail.csv",
              contract_product_history=ex/"demo-product-cost-changes-history.csv",
              label="Synthetic · actual product charges across billing years")
        with ZipFile(product_changes_archive) as z:
            from contract_product_changes_view import page as product_changes_page
            pages.append(("contract-product-changes","Product cost changes by billing month",
                          product_changes_page(json.loads(z.read("contract-product-cost-changes.json")))))
        usage_archive = directory / "product-usage.zip"
        build([forecast_capture],usage_archive,forecast_model,forecast_map,forecast_activity,
              show_prices=True,contract_config=ex/"demo-product-usage-contract.json",
              budget=ex/"demo-product-usage-budget.csv",
              contract_product_history=ex/"demo-product-usage-history.csv")
        with ZipFile(usage_archive) as z:
            page = product_changes_page(json.loads(z.read("contract-product-cost-changes.json")))
            pages.append(("contract-product-usage","Product quantity and tariff changes",usage_peak_demo(z,page)))
        product_shares_archive = directory / "product-cost-shares.zip"
        build([ex/"gp-control.rdw"],product_shares_archive,ex/"committee-model.json",mapping=local_map,
              show_prices=True,contract_config=ex/"demo-contract.json",budget=ex/"demo-budget.csv",
              contract_product_costs=ex/"demo-contract-product-shares.csv",contract_product_shares=True,
              label="Synthetic · actual and full-term product cost shares")
        with ZipFile(product_shares_archive) as z:
            from contract_product_shares_view import page as product_shares_page
            pages.append(("product-cost-shares","Product Summary cost shares",
                          product_shares_page(json.loads(z.read("contract-product-cost-shares.json")))))
        budget_events_report = directory/"contract-budget-events.zip"
        build([ex/"gp-control.rdw"],budget_events_report,ex/"committee-model.json",mapping=local_map,
              show_prices=True,contract_config=ex/"demo-contract-budget-events.json",budget=ex/"demo-budget.csv",
              contract_period_comparison=ex/"demo-contract-comparison.json",
              contract_comparison_budget=ex/"demo-contract-comparison-budget.csv",
              label="Synthetic · effective billing-month budget changes")
        with ZipFile(budget_events_report) as z:
            pages.extend(linked_pages(z, "contract-events-", {"contract":"Contract budget changes",
                                                              "summary":"Contract budget changes capacity report",
                                                              "contract-period-comparison":"Contract period comparison"}))
        importance_input, importance_report = directory/"wlm-importance.rdw", directory/"wlm-importance.zip"
        write_importance_capture(importance_input)
        build([importance_input], importance_report, ex/"committee-model.json", mapping=local_map,
              derive_profiles=True, label="Synthetic · recorded and unknown WLM importance")
        with ZipFile(importance_report) as z:
            pages.extend(linked_pages(z, "wlm-importance-",
                {"gp-control":"WLM Importance", "summary":"WLM Importance capacity report"}))
        exclusions=directory/"exclusions.zip"
        build([ex/"synthetic70.rdw", ex/"evidence89.rdw"], exclusions, ex/"exclude89-model.json",
              ex/"synthetic70-map.csv", label="Synthetic · EXCLUDE89 withholds DEMOA1 at 10:00")
        with ZipFile(exclusions) as archive:
            pages.extend(linked_pages(archive, "exclusions-",
                {"summary":"Product peak exclusion", "hourly-msu":"Raw hourly MSU"}))
        planner_exclusion = directory / "planner-exclusion.zip"
        build([ex/"gp-control.rdw"], planner_exclusion, ex/"planning-exclude89-model.json", mapping=local_map,
              derive_profiles=True, show_prices=True, label="Synthetic · GP planning baseline and replay")
        with ZipFile(planner_exclusion) as z:
            pages.extend(linked_pages(z, "planning-exclusion-",
                {"summary":"EXCLUDE89 planning baseline", "planning":"EXCLUDE89 planner"}))
        peak_capture, peak_model, peak_map, peak_activity = monthly_contributor_inputs(directory / "monthly-contributors")
        peak_archive = directory / "monthly-contributors.zip"
        build([peak_capture], peak_archive, peak_model, peak_map, peak_activity,
              label="Synthetic · two BMC months with tied peaks and changing LPAR leaders")
        with ZipFile(peak_archive) as archive:
            pages.extend(linked_pages(archive, "monthly-contributors-", {"summary":"Monthly peak contributors"}))
        wlm_capture, wlm_model, wlm_map, wlm_activity = monthly_wlm_inputs(directory / "monthly-wlm", exclude_spare=False)
        wlm_archive = directory / "monthly-wlm.zip"
        build([wlm_capture], wlm_archive, wlm_model, wlm_map, wlm_activity,
              monthly_wlm_contributors=ex/"monthly-wlm-selection.json",
              label="Synthetic · measured WLM contributions at two monthly raw product peaks")
        with ZipFile(wlm_archive) as archive:
            content = archive.read("monthly-wlm-contributors.html").decode().replace('href="summary.html"',
                'href="#monthly-contributors-summary" onclick="parent.postMessage(\'jump:monthly-contributors-summary\',\'*\');return false;"')
            pages.append(("monthly-wlm-contributors", "Monthly WLM workload contributors", content))
        job_capture, job_model, job_map, job_activity = monthly_job_inputs(directory / "monthly-jobs")
        job_archive = directory / "monthly-jobs.zip"
        build([job_capture], job_archive, job_model, job_map, job_activity, job_windows=True,
              monthly_job_peak_comparison=ex/"monthly-job-peak-selection.json", job_stc_suites=ex/"job-stc-suites-selection.json",
              label="Synthetic · observed SMF 30 counters across two monthly product peak windows")
        with ZipFile(job_archive) as archive:
            content = archive.read("monthly-job-peak-comparison.html").decode().replace('href="summary.html"',
                'href="#monthly-contributors-summary" onclick="parent.postMessage(\'jump:monthly-contributors-summary\',\'*\');return false;"')
            pages.append(("monthly-job-peak-comparison", "Monthly Job/STC peak window comparison", content))
            suites = archive.read("job-stc-suites.html").decode().replace('href="summary.html"',
                'href="#monthly-contributors-summary" onclick="parent.postMessage(\'jump:monthly-contributors-summary\',\'*\');return false;"')
            suites = suites.replace('<a href="peak-jobs.html">Jobs in peak window</a>',
                '<a href="#monthly-job-peak-comparison" onclick="parent.postMessage(\'jump:monthly-job-peak-comparison\',\'*\');return false;">Monthly Job/STC peak windows</a>')
            pages.append(("job-stc-suites", "Job/STC Suites", suites))
        trend_capture, trend_model, trend_map = cpc_trend_inputs(directory / "contract-cpc-summary")
        trend_archive = directory / "contract-cpc-summary.zip"
        build([trend_capture], trend_archive, trend_model, trend_map, contract_cpc_summary=True,
              cpc_peak_projections=ex/"demo-cpc-peak-projections.csv",
              label="Synthetic · distinct CPC peaks and supplied projections on mapped billing labels")
        with ZipFile(trend_archive) as archive:
            pages.extend(linked_pages(archive, "contract-cpc-",
                {"contract-cpc-summary":"Contract CPC summary", "summary":"Contract CPC summary capacity report"}))
        efficiency_capture, efficiency_model, efficiency_map = monthly_efficiency_inputs(directory / "monthly-efficiency", short=True)
        efficiency_archive = directory / "monthly-efficiency.zip"
        build([efficiency_capture], efficiency_archive, efficiency_model, efficiency_map, monthly_usage_efficiency=True,
              label="Synthetic · four hours across the day-two usage boundary")
        with ZipFile(efficiency_archive) as archive:
            pages.extend(linked_pages(archive, "usage-efficiency-",
                {"monthly-usage-efficiency":"Monthly usage efficiency", "summary":"Monthly usage efficiency capacity report"}))
        priced_capture, priced_model, priced_map = base_tier_planning_inputs(directory / "base-tier-planning")
        base_tier_archive = directory / "base-tier-planning.zip"
        build([priced_capture], base_tier_archive, priced_model, priced_map, derive_profiles=True, show_prices=True,
              label="Synthetic · fixed base plus progressive usage tiers")
        with ZipFile(base_tier_archive) as archive:
            pages.extend(linked_pages(archive, "base-tier-",
                {"planning":"Dated base plus tiers planner", "summary":"Base plus tiers capacity report"}))
        coefficient_archive = directory / "cost-coefficients.zip"
        build([priced_capture], coefficient_archive, priced_model, priced_map, derive_profiles=True, show_prices=True,
              cost_coefficient_adjustment=ex/"cost-coefficients-planning.json",
              label="Synthetic · selected cost coefficients adjusted by 12.5%")
        with ZipFile(coefficient_archive) as archive:
            pages.extend(linked_pages(archive, "cost-coefficients-",
                {"cost-coefficients":"Scenario coefficient adjustment", "summary":"Adjusted coefficient capacity report",
                 "planning":"Adjusted coefficient planner"}))
        copy_smf, copy_model, copy_map = base_tier_planning_inputs(directory / "copy-pricing", product_copy=True)
        copy_archive = directory / "copy-pricing.zip"
        build([copy_smf], copy_archive, copy_model, copy_map, derive_profiles=True, show_prices=True,
              cost_coefficient_adjustment=ex/"copy-product-pricing-planning.json",
              label="Synthetic · one scenario tariff copied to another product")
        with ZipFile(copy_archive) as archive:
            pages.extend(linked_pages(archive, "copy-pricing-",
                {"cost-coefficients":"Copy product pricing", "summary":"Copied pricing capacity report",
                 "planning":"Copied product pricing planner"}))
        clear_archive = directory / "clear-pricing.zip"
        build([priced_capture], clear_archive, priced_model, priced_map, derive_profiles=True, show_prices=True,
              cost_coefficient_adjustment=ex/"clear-pricing-planning.json",
              label="Synthetic · explicit named pricing metrics cleared")
        with ZipFile(clear_archive) as archive:
            pages.extend(linked_pages(archive, "clear-pricing-",
                {"cost-coefficients":"Clear scenario pricing metrics", "summary":"Cleared pricing capacity report",
                 "planning":"Cleared scenario pricing planner"}))
        migration_capture, migration_model, migration_map, migration_plan = lpar_migration_inputs(directory / "lpar-migration")
        migration_archive = directory / "lpar-migration.zip"
        build([migration_capture], migration_archive, migration_model, migration_map, lpar_migration=migration_plan,
              label="Synthetic · whole partition relocation with an explicit destination ceiling")
        with ZipFile(migration_archive) as z:
            pages.extend(linked_pages(z, "lpar-migration-",
                {"lpar-migration":"LPAR migration plan", "summary":"LPAR migration capacity report"}))
        clone_archive = directory / "lpar-clone.zip"
        build([migration_capture], clone_archive, migration_model, migration_map, lpar_clone=ex/"lpar-clone-plan.json",
              label="Synthetic · captured LPAR service copied without removing the source")
        with ZipFile(clone_archive) as z:
            pages.extend(linked_pages(z, "lpar-clone-",
                {"lpar-clone":"LPAR clone plan", "summary":"LPAR clone baseline capacity report"}))
        removal_capture, removal_model, removal_map = lpar_removal_inputs(directory / "lpar-removal")
        removal_archive = directory / "lpar-removal.zip"
        build([removal_capture], removal_archive, removal_model, removal_map, lpar_removal=ex/"lpar-removal-plan.json",
              label="Synthetic · one captured LPAR removed only in the plan")
        with ZipFile(removal_archive) as z:
            evidence = z.read("lpar-removal.json")
            html = render_lpar_removal(json.loads(evidence), z.read("lpar-removal-input.json"),
                                       z.read("lpar-removal.csv"), evidence, back=False)
            pages.append(("lpar-removal-lpar-removal", "LPAR removal plan", html))
        workload_removal_archive = directory / "wlm-workload-removal.zip"
        build([removal_capture], workload_removal_archive, removal_model, removal_map,
              wlm_workload_removal=ex/"wlm-workload-removal-plan.json", label="Synthetic · one WLM workload removed from one LPAR")
        with ZipFile(workload_removal_archive) as z:
            evidence = z.read("wlm-workload-removal.json")
            html = render_workload_removal(json.loads(evidence), z.read("wlm-workload-removal-input.json"),
                                           z.read("wlm-workload-removal.csv"), evidence, back=False)
            pages.append(("wlm-workload-removal", "WLM workload removal plan", html))
        for kind, prefix, label in (("move", "job-group-", "one measured Job and STC moved between LPARs"),
                                    ("scale", "job-scale-", "one measured Job and STC scaled on its original LPAR")):
            group_plan = directory / f"job-group-{kind}.zip"
            build([ex/"job-group-capture.rdw"], group_plan, ex/"job-group-model.json", ex/"job-group-sid-map.csv",
                  workload_job_map=ex/"job-group-workload-map.csv", job_group_plan=ex/f"job-group-{kind}.json",
                  label=f"Synthetic · {label}")
            with ZipFile(group_plan) as z:
                routes = {"job-group-plan":f"Job/STC group {kind}", "summary":f"Job/STC {kind} capacity report"}
                for slug, title, content in linked_pages(z, prefix, routes):
                    if slug == "job-group-summary":
                        marker = '<nav aria-label="Report sections">'
                        shift_link = """<a href="#job-shift-job-group-plan" onclick="parent.postMessage('jump:job-shift-job-group-plan','*');return false;">Job/STC group shift ↗</a>"""
                        content = content.replace(marker, marker + shift_link, 1)
                    pages.append((slug, title, content))
        shift_archive = directory / "job-group-shift.zip"
        build([ex/"job-group-capture.rdw"], shift_archive, ex/"job-group-model.json", ex/"job-group-sid-map.csv",
              workload_job_map=ex/"job-group-workload-map.csv", job_group_plan=ex/"job-group-shift.json",
              label="Synthetic · one measured Job and STC shifted one UTC hour")
        with ZipFile(shift_archive) as z:
            content = z.read("job-group-plan.html").decode().replace(
                'href="summary.html">Capacity report', """href="#job-group-summary" onclick="parent.postMessage('jump:job-group-summary','*');return false;">Captured baseline Capacity (shared example)""")
            pages.append(("job-shift-job-group-plan", "Job/STC group shift", content))
        for prefix, generator, title in [
            ("hist-", write_inputs, "Historical peak shift"),
            ("gap-", gap_inputs, "SMF coverage gaps"),
            ("cpc-", cpc_inputs, "CPC peak · SCRT N5"),
            ("p5-", product_cap_inputs, "Product peaks · SCRT P5"),
            ("gcap-", partial(group_product_inputs, tied_demo=True), "Group-capped product peaks"),
        ]:
            example_dir = directory / prefix
            example_dir.mkdir()
            capture, config = generator(example_dir)
            report = example_dir / "report.zip"
            build([capture], report, config, historical=True,
                  historical_peak_reference=ex/"scrt-figure277-db2-reference.json" if prefix == "gcap-" else None)
            routes = {"historical-caps": title, "summary": title + " overview",
                      "capacity-groups": title + " groups", "hourly-msu": title + " hourly MSU"}
            with ZipFile(report) as z:
                for route, heading, content in linked_pages(z, prefix, routes):
                    if route == "cpc-historical-caps":
                        note = ("<p>Synthetic reconstruction of IBM SCRT 30.1.0, Figure 96. "
                                "Compare the individual-cap candidates with the published N5 rows. "
                                "The interval data, raw usage and cap settings were constructed for this example.</p>")
                        content = content.replace("</h1>", "</h1>" + note, 1)
                    if route == "p5-historical-caps":
                        note = ("<p>IBM SCRT 30.1.0, Figure 33: Db2 and COBOL peak contributors. "
                                "The binary inputs, clock convention and individual capacity settings are synthetic. "
                                "Compare each product at its own peak in the product section below.</p>")
                        content = content.replace("</h1>", "</h1>" + note, 1)
                    if route == "gcap-historical-caps":
                        note = ("<p>Synthetic reconstruction of hour 80 in IBM SCRT Table 61 and Figure 277. "
                                "Open “How Db2 reached its peak” under Product peak contributors. At 08:00 the group supplies 70 MSU. At the invented 09:00 tie, "
                                "LPAR2 and LPAR3 supply 26 and 44 MSU. "
                                "LPAR3 uses a synthetic individual limit of 44 MSU to represent the published effective limit.</p>")
                        content = content.replace("</h1>", "</h1>" + note, 1)
                    pages.append((route, heading, content))
        mvm_archive = directory / "mvm.zip"
        build([ex/"synthetic70.rdw", ex/"evidence89.rdw"], mvm_archive, ex/"mvm-model.json",
              ex/"synthetic70-map.csv", label="Synthetic · monthly MVM union")
        with ZipFile(mvm_archive) as z:
            pages.extend(linked_pages(z, "mvm-", {"summary":"MVM monthly family", "hourly-msu":"MVM fixture hourly MSU"}))
        usage_archive = directory / "usage-period.zip"
        usage_smf, usage_config = usage_period_inputs(directory / "usage-period")
        build(usage_smf, usage_archive, usage_config, ex/"synthetic70-map.csv",
              label="Synthetic · day-one rollover at the February BMC boundary")
        with ZipFile(usage_archive) as z:
            pages.extend(linked_pages(z, "usage-period-",
                {"summary":"BMC usage period", "hourly-msu":"BMC usage period hourly MSU"}))
        mvm_audit_archive = directory / "mvm-usage-period.zip"
        mvm_audit_smf, mvm_audit_config = usage_period_inputs(directory / "mvm-usage-period", mvm_audit=True)
        build(mvm_audit_smf, mvm_audit_archive, mvm_audit_config, ex/"synthetic70-map.csv",
              label="Synthetic · MVM configuration and the January/February BMC boundary")
        with ZipFile(mvm_audit_archive) as archive:
            pages.extend(linked_pages(archive, "mvm-usage-", {"summary":"MVM usage-period scope",
                "hourly-msu":"MVM usage-period fixture hourly MSU"}))
        svc_link, svc_clear, svc_saved = (directory / name for name in ("svc-link.zip", "svc-clear.zip", "svc-terms.json"))
        build(mvm_audit_smf, svc_link, mvm_audit_config, ex/"synthetic70-map.csv",
              svc_terms=ex/"svc-prior-terms.json", svc_edit=ex/"svc-link.json",
              label="Synthetic · declare a dated SVC relationship")
        with ZipFile(svc_link) as archive:
            svc_saved.write_bytes(archive.read("svc-terms.json"))
        build(mvm_audit_smf, svc_clear, mvm_audit_config, ex/"synthetic70-map.csv",
              svc_terms=svc_saved, svc_edit=ex/"svc-clear.json",
              label="Synthetic · clear the exact dated SVC relationship")
        # These two declaration audits use the exact same capture and model as the MVM fixture.
        # Link to its existing Capacity page instead of embedding two identical capacity reports.
        for outcome, title in ((svc_link, "Single Version Charging declaration"), (svc_clear, "Clear an SVC declaration")):
            with ZipFile(outcome) as archive:
                page = archive.read("svc-audit.html").decode()
                page = page.replace('href="summary.html"',
                    'href="#mvm-usage-summary" onclick="parent.postMessage(\'jump:mvm-usage-summary\',\'*\');return false;"')
                pages.append((outcome.stem+"-svc-audit", title, page))
        ref_archive = directory / "monthly-reference.zip"
        ref_smf, ref_config, ref_map = reference_inputs(directory / "monthly-reference")
        build([ref_smf], ref_archive, ref_config, ref_map, ex/"presence.csv",
              label="IBM published arithmetic · synthetic clocks and binary reconstruction",
              monthly_reference=ex/"published-reference-zos.json")
        with ZipFile(ref_archive) as z:
            pages.extend(linked_pages(z, "reference-", {"monthly-reference":"Monthly reference reconciliation",
                "summary":"Reference sample capacity", "hourly-msu":"Reference sample hourly MSU"}))
        plex_archive = directory / "pricing-plex.zip"
        plex_smf, plex_config = plex_inputs(directory / "pricing-plex")
        build(plex_smf, plex_archive, plex_config, ex/"synthetic70-map.csv", label="Synthetic · PricingPlex membership change")
        with ZipFile(plex_archive) as z:
            pages.extend(linked_pages(z, "pricing-plex-", {"summary":"PricingPlex membership"}))
        family_plex_archive = directory / "pricing-plex-mvm.zip"
        build([ex/"pricingplex-mvm-70.rdw", ex/"pricingplex-mvm-89.rdw"], family_plex_archive,
              ex/"pricingplex-mvm-model.json", ex/"synthetic70-map.csv", label="Synthetic · coincident MVM family R4HA")
        with ZipFile(family_plex_archive) as z:
            pages.extend(linked_pages(z, "pricing-plex-mvm-", {"summary":"PricingPlex MVM family"}))
        history_archive = directory / "mvm-version-history.zip"
        build([ex/"pricingplex-mvm-70.rdw", ex/"pricingplex-mvm-89.rdw"], history_archive,
              ex/"mvm-version-history-model.json", ex/"synthetic70-map.csv", label="Synthetic · MVM version history")
        with ZipFile(history_archive) as z:
            pages.extend(linked_pages(z, "mvm-history-", {"summary":"MVM version history"}))
        no89_archive = directory / "no89.zip"
        build([ex/"synthetic70.rdw",ex/"evidence89.rdw"], no89_archive, ex/"no89-command-model.json",
              ex/"synthetic70-map.csv", no89_commands=ex/"no89-commands.txt", label="Synthetic · scoped NO89 import")
        with ZipFile(no89_archive) as z:
            pages.extend(linked_pages(z, "no89-", {"summary":"NO89 command scope", "hourly-msu":"NO89 hourly evidence"}))
        container_archive = directory / "container.zip"
        build([ex/"synthetic70.rdw", ex/"evidence89.rdw"], container_archive, ex/"container-command-model.json",
              ex/"synthetic70-map.csv", no89_commands=ex/"no89-commands.txt", container_commands=ex/"container-names-commands.txt",
              label="Synthetic · declared LPAR containers, no inferred reductions")
        with ZipFile(container_archive) as archive:
            content = archive.read("container-declarations.html").decode().replace('href="summary.html"',
                'href="#no89-summary" onclick="parent.postMessage(\'jump:no89-summary\',\'*\');return false;"')
            pages.append(("container-declarations", "LPAR container declarations", content))
        tfp_smf, tfp_config, tfp_map = tfp_inputs(directory / "tfp-usage")
        tfp_archive = directory / "tfp-usage.zip"
        build([tfp_smf], tfp_archive, tfp_config, tfp_map, label="Synthetic · TFP solution usage across a BMC month boundary")
        with ZipFile(tfp_archive) as z:
            pages.extend(linked_pages(z, "tfp-", {"tfp-monthly":"TFP monthly solution usage",
                "summary":"TFP example capacity", "hourly-msu":"TFP example hourly evidence"}))
        fee_smf, fee_model, fee_map = tfp_inputs(directory / "devtest-fee", devtest_fixed_cost=True)
        fee_archive = directory / "devtest-fee.zip"
        build([fee_smf], fee_archive, fee_model, fee_map, show_prices=True,
              label="Synthetic · site-supplied DevTest fixed monthly cost")
        with ZipFile(fee_archive) as z:
            pages.extend(linked_pages(z, "devtest-fee-", {"tfp-monthly":"DevTest fixed monthly cost",
                                                         "summary":"DevTest fixed cost capacity report"}))
        tfp_binary, tfp_plan, tfp_plan_map = tfp_plan_inputs(directory / "tfp-plan")
        tfp_plan_archive = directory / "tfp-plan.zip"
        build([tfp_binary], tfp_plan_archive, tfp_plan, tfp_plan_map, show_prices=True,
              label="Synthetic · twelve supplied usage months for Production")
        with ZipFile(tfp_plan_archive) as z:
            pages.extend(linked_pages(z, "annual-tfp-", {"tfp-production-plan":"TFP Production plan",
                "summary":"TFP Production plan capacity", "tfp-monthly":"TFP plan monthly capture"}))
        # Keep the complete example navigable while exposing one starting view in the demo menu.
        workload_source, workload_model, workload_map = write_workload_capture(directory / "rollup")
        workload_report = directory / "workload-rollup.zip"
        build([workload_source], workload_report, workload_model, workload_map,
              workload_rollup=True, label="Synthetic · two LPARs and missing WLM evidence")
        with ZipFile(workload_report) as archive:
            pages.extend(linked_pages(archive, "rollup-", {"workload-rollup":"Cross-LPAR workloads",
                                                            "summary":"Cross-LPAR example capacity"}))
        wf_binary, wf_model, wf_sids, wf_assignments = write_workload_jobs_capture(directory / "workload-peak-jobs")
        wf_archive = directory / "workload-peak-jobs.zip"
        build([wf_binary], wf_archive, wf_model, wf_sids, job_windows=True, workload_rollup=True,
              workload_job_map=wf_assignments, label="Synthetic · workload-selected Job/STC evidence")
        with ZipFile(wf_archive) as archive:
            routes = {"summary":"Workload job example capacity", "peak-jobs":"Workload job example peak index"}
            for window in json.loads(archive.read("product-job-windows.json")):
                title = "Job/STC by workload" if window["product"] == PRODUCT else window["product"] + " · job evidence"
                routes[Path(window["html"]).stem] = title
            pages.extend(linked_pages(archive, "workload-jobs-", routes))
        example_starts = set()
        tenant_archive = directory / "tenant-report-classes.zip"
        build([ex/"tenant-report-classes.rdw"],tenant_archive,ex/"tenant-report-classes-model.json",
              ex/"tenant-report-classes-map.csv",derive_profiles=True,job_windows=True,tenant_report_classes=True,
              job_hours=(clock(14),),label="Synthetic · Tenant Report Class evidence")
        with ZipFile(tenant_archive) as z:
            windows = json.loads(z.read("product-job-windows.json"))
            entry = next(Path(w["html"]).stem for w in windows if w["product"] == PRODUCT)
            routes = {Path(name).stem:"Tenant product example · "+Path(name).stem
                      for name in sorted(z.namelist()) if name.endswith(".html")}
            routes[entry] = "Tenant Report Classes"
            example_starts.add("tenant-" + entry)
            pages.extend(linked_pages(z,"tenant-",routes))
        container_sample, container_model, container_commands, container_credits = monthly_container_inputs(
            directory / "monthly-container")
        container_peaks = directory / "monthly-container-peaks.zip"
        build([container_sample],container_peaks,container_model,ex/"tenant-report-classes-map.csv",
              derive_profiles=True,container_commands=container_commands,credits=container_credits,
              monthly_container_peaks=True,
              container_activity_r4ha=write_portable_activity(directory / "container-activity-input.csv"),label="Synthetic · tied gross peaks, Container and mapped Tenant evidence")
        with ZipFile(container_peaks) as z:
            # Only the compact fixture's monthly dashboard, not all of the run's artifacts.
            page = {"summary":"Container detail at monthly peaks",
                    "monthly-container-activity-max":"Monthly Container activity MAX R4HA"}
            pages.extend(linked_pages(z,"monthly-container-",page))
        for prefix, ranking, product, title in [
            ("rank-", True, "DEMO-DECLARED", "Two-LPAR job ranking"),
            ("interval-", False, PRODUCT, "Change Job/STC interval"),
        ]:
            report_dir = directory / prefix
            report_dir.mkdir()
            endpoints = [clock(8), clock(14)] if ranking else [clock(8), clock(12), clock(14)]
            with ZipFile(build_capture(report_dir, ranking=ranking, job_hours=endpoints,
                                       derive_profiles=True)) as z:
                windows = json.loads(z.read("product-job-windows.json"))
                entry = next(Path(w["html"]).stem for w in windows if w["product"] == product)
                routes = {Path(name).stem: "Two-LPAR report · " + Path(name).stem
                          for name in sorted(z.namelist()) if name.endswith(".html")}
                routes[entry] = title
                example_starts.add(prefix + entry)
                pages.extend(linked_pages(z, prefix, routes))
    ibm_hour=json.loads((ex/"ibm-group-hour.json").read_text())
    evidence_view=group_report.html(group_report.evaluate(ibm_hour)).replace(
        "<h1>Product group capacity</h1>",
        "<h1>IBM group capacity example</h1><p>SCRT 30.1.0, Table 61 and Figure 277, hour 80. The UTC date is illustrative. This example is independent of the synthetic workload run.</p>")
    # Internal anchor navigation inside srcdoc inherits the outer document's URL.
    evidence_view=evidence_view.replace("</html>", """<script>document.addEventListener('click',e=>{const link=e.target.closest('a[href^="#"]');if(link){const target=document.getElementById(link.hash.slice(1));if(target){e.preventDefault();target.scrollIntoView()}}})</script></html>""")
    pages.append(("ibm-group-cap","IBM group capacity",evidence_view))
    pages.append(('smf-upload', 'SMF file upload · Analyze files', build_browser()))
    nav=''.join(f'<a href="#{name}">{escape(title)}</a>' for name,title,_ in [pages[-1], *pages[:-1]] if title and name != "planning-exclusion-planning" and (not name.endswith("-hourly-msu") or name == "one-hourly-msu") and (not name.startswith(("rank-", "interval-", "tenant-", "hist-", "gap-", "cpc-", "p5-", "gcap-")) or name in example_starts or name in {"hist-historical-caps", "gap-historical-caps", "cpc-historical-caps", "p5-historical-caps", "gcap-historical-caps"}))
    def sandbox_flags(route):
        return "allow-scripts allow-downloads" + (" allow-modals" if route.endswith("-summary") or route == "smf-upload" else "")

    views=''.join(f'<iframe id="{name}" title="{escape(title or name.replace("-", " "),quote=True)}" sandbox="{sandbox_flags(name)}" srcdoc="{escape(content,quote=True)}"'+('' if i==0 else ' hidden')+'></iframe>' for i,(name,title,content) in enumerate(pages))
    destination.write_text('''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Cost Analyzer · Offline demo</title><style>*{box-sizing:border-box}html,body{height:100%;margin:0}body{display:flex;flex-direction:column;font:14px system-ui;color:#fff;background:#132b38}nav{display:flex;gap:4px;flex-wrap:wrap;padding:6px;max-height:38vh;overflow:auto;flex-shrink:0}a{color:#e0ebec;text-decoration:none;padding:5px 8px}a[aria-current=page]{background:#24665e;border-radius:4px}iframe{border:0;width:100%;flex:1;min-height:0;background:white}[hidden]{display:none}</style><nav>'''+nav+'</nav>'+views+'''<script>const frames=[...document.querySelectorAll('iframe')];function show(){const f=frames.find(x=>x.id===location.hash.slice(1))||frames[0];frames.forEach(x=>x.hidden=x!==f);document.querySelectorAll('a').forEach(a=>a.setAttribute('aria-current',a.hash==='#'+f.id?'page':'false'))}onhashchange=show;onmessage=e=>{if(frames.some(f=>f.contentWindow===e.source)&&typeof e.data==='string'&&e.data.startsWith('jump:')&&frames.some(f=>f.id===e.data.slice(5)))location.hash=e.data.slice(5)};show()</script></html>''',encoding="utf-8")


if __name__=="__main__":
    render_demo(Path(__file__).resolve().with_name("Start.html"))
