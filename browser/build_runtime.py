"""Rebuild the Python Workbench sources embedded in the local browser runtime."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

PROJECT = Path(__file__).resolve().parents[1]
SOURCES = """validation_capture.py validation_engine.py validate_site.py analyze.py attribution.py cap_plan.py contract.py contract_view.py contract_products.py contract_products_view.py contract_product_changes.py contract_product_changes_view.py contract_product_shares.py contract_product_shares_view.py contract_cost_table_forecast.py contract_cost_table_view.py contract_cpc_summary.py contract_cpc_summary_view.py contract_period_comparison.py contract_period_comparison_view.py cost_analyzer.py coverage_gaps.py
dashboard.py activity-evidence.js cost_tables.py cost_coefficient_adjustment.py cost_coefficient_view.py exclude89.py exclude89_commands.py monthly.py monthly_reference.py monthly_reference_view.py usage_period.py monthly-view.js monthly-panel.html monthly-series.js monthly-chart-export.js monthly-contributors-panel.html monthly-contributors.js
model_commands.py no89_commands.py container_commands.py container_declarations_view.py mvm.py mvm-panel.html mvm-view.js single_version_charging.py single_version_charging_view.py pricingplex.py pricingplex-panel.html pricingplex-view.js framing.py gp_control.py gp_control_view.py group_evidence_view.py group_history.py
historical_cap_hours.py historical_caps.py historical_products.py historical_view.py historical_peak_reference.py historical_peak_view.py native_scrt_comparison.py native_scrt_p5.py native_scrt_n5.py native_scrt_n5_view.py native_scrt_hardware.py native_scrt_n7.py native_scrt_n7_view.py native_scrt_e5.py native_scrt_e5_view.py scrt_native_csv.py hourly_msu.py hourly_msu_view.py hourly-msu-view.js monthly_evidence_readiness.py monthly_evidence_readiness_view.py monthly_usage_efficiency.py monthly_usage_efficiency_view.py monthly_wlm_contributors.py monthly_wlm_contributors_view.py monthly_job_peak_comparison.py monthly_job_peak_comparison_view.py job_stc_suites.py job_stc_suites_view.py job_rates.py
job_group_plan.py job_group_plan_view.py lpar_migration.py lpar_migration_view.py lpar_clone.py lpar_clone_view.py lpar_removal.py lpar_removal_view.py wlm_workload_removal.py wlm_workload_removal_view.py
licensing.py peak_jobs.py planning-template.html planning-policy.js planning-exact.js planning.py product_gp_coverage.py product_interval_chart.py
product_jobs.py workload_peak_jobs.py workload_peak_jobs_view.py workload-peak-jobs-view.js raw_groups.py reductions.py reductions_view.py reduction_scaling_plan.py reduction_scaling_view.py scenario.py scenario_pricing.py scrt-case-reference.json scrt_reference.py
monthly_container_activity.py monthly_container_activity_view.py monthly_container_peaks.py monthly-container-peaks-panel.html monthly-container-peaks.js
smf_encoding.py smf30.py smf70.py smf72.py tenant_report_classes.py tenant_report_view.py tenant-report-classes-view.js
smf89.py workload_rollup.py workload_rollup_view.py workload-rollup-view.js tfp_usage.py tfp_usage_view.py tfp-usage-view.js tfp_production_plan.py tfp_production_plan_view.py tfp-forecast.js""".split()

def build(path=PROJECT / "runtime-assets/workbench-python.zip"):
    destination = path.with_suffix(".tmp")
    try:
        with ZipFile(destination, "w") as archive:
            for name in sorted(SOURCES):
                archive.writestr(ZipInfo(name), (PROJECT / name).read_bytes(),
                                 compress_type=ZIP_DEFLATED, compresslevel=9)
        destination.replace(path)
    finally:
        destination.unlink(missing_ok=True)

if __name__ == "__main__":
    build()
