"""Portable view for a measured Job/STC group action and its replay evidence."""
from base64 import b64encode
from html import escape

from job_group_plan import RUN, bucket_components, operation
from tfp_production_plan_view import STYLE, table, value


def export(name, mime, data, title):
    return (f'<a download="{name}" href="data:{mime};base64,{b64encode(data).decode("ascii")}">'
            f'{escape(title)}</a>')


def render(report, replay, csv_data, placement_csv=None):
    kind = operation(report['plan'])
    scaling = kind == 'scale'
    shifting = kind == 'shift'
    placement_download = placement_summary = placement_table = source_windows = ''
    heading = f'Job/STC group {kind}'
    action = kind.capitalize()
    source = report['source']
    scope = f"{source['cpc']} / {source['lpar']}"
    if scaling:
        scope += f" × {report['plan']['scale']['factor']}"
        outcome = (f"Selected work changes from {value(report['selected_baseline_million_su'])} to "
                   f"{value(report['selected_scenario_million_su'])} million SU on its original LPAR.")
        method = ("Only the identified runs’ captured work in this horizon is multiplied. Elapsed-time shares of CPT and CPS "
                  "are converted at the original writer’s rate and then multiplied in the same workload and UTC hour. "
                  "Run timing and placement do not change. No capacity, queueing or product-license changes are modeled.")
    elif shifting:
        placement = report['placement']
        offset = placement['requested_hours']
        scope += f" · {offset:+d} UTC hour(s)"
        outcome = (f"{value(report['shifted_from_source_million_su'])} million SU removed from original hours and "
                   f"{value(report['shifted_within_lpar_million_su'])} million SU placed on the same LPAR at shifted hours.")
        method = ("Selected pieces retain their exact elapsed times, original source conversion, workload and LPAR. "
                  "Translated pieces add to resident work in the requested UTC hours. "
                  "The model does not test concurrency, scheduling feasibility, re-rating or changes to licenses.")
        placement_download = " · " + export("job-group-shift-placement.csv", "text/csv", placement_csv,
                                           "Download selected shift placement CSV")
        placement_summary = (
            f'<p id="shift-placement">Known proposed placement, in million SU: '
            f'{value(placement["known_eligible_million_su"])} in eligible hours, '
            f'{value(placement["known_outside_horizon_million_su"])} outside the model, '
            f'{value(placement["known_unresolved_receiving_million_su"])} with unresolved receiving evidence. '
            f'{placement["pieces_with_unknown_measured_service"]} piece(s) have unknown measured service. '
            f'{placement["original_outside_horizon_intervals"]} original interval(s) wholly outside the model were not selected for placement. '
            'These are known subtotals only, not applied amounts for a blocked plan.</p>')
        placement_table = table("Selected shift placement (before application)",
            ("Run", "JES ID", "Reader start", "Origin UTC start", "Requested UTC start", "Requested UTC end exclusive",
             "Known million SU", "Source evidence", "Receiving evidence", "Applied million SU"),
            ((row["applied_shift_million_su"] is None, (run["run"]["job"], run["run"]["jes_id"],
                run["run"]["reader_start_local"], row["start_utc"], row["shifted_start_utc"],
                row["shifted_end_exclusive_utc"], row["observed_million_su"], row["source_evidence_status"],
                row["placement_status"], row["applied_shift_million_su"]))
             for run in report["jobs"] for row in run["pieces"]))
    else:
        target = report['target']
        scope += f" → {target['cpc']} / {target['lpar']}"
        outcome = (f"{value(report['moved_from_source_million_su'])} million SU removed from the source and "
                   f"{value(report['added_to_target_million_su'])} million SU added to the target.")
        method = ("Only the identified runs’ captured work in this horizon moves. Elapsed-time shares of CPT and CPS are "
                  "converted at the original source writer’s rate. The target receives that same measured service quantity, "
                  "with no re-rating, queueing or product-license changes.")
    status = (f"{action} blocked. No part of the selected group was applied." if report['status'] == 'blocked' else
              f"{action} evaluated. {outcome}")
    chosen = table("Selected runs", (*RUN, "Assigned workload", "Evidence", "Accounting pieces", "Issues"),
                   ((bool(row['issues']), (*[row['run'][key] for key in RUN],
                     ' / '.join(row['workload'].values()) if row['workload'] else None, row['membership_evidence'],
                     len(row['pieces']), ", ".join(row['issues']) or None)) for row in report['jobs']))
    blockers = table("Group blockers", ("Reason", "Source interval UTC", "Workload", "Selected million SU", "Captured million SU"),
                     ((True, (row['reason'], row['interval_start_utc'], ' / '.join(row['workload'].values()),
                              row['selected_million_su'], row['captured_million_su']))
                      for row in report['blockers'] if 'reason' in row)) if any('reason' in row for row in report['blockers']) else ''

    def peak_fields(item):
        return (item['msu'], ', '.join(item['window_ends_exclusive_utc']) or None) if item is not None else (None, None)

    peaks = table("Modeled four-hour GP peaks", ("Scope", "CPC", "LPAR or product", "Baseline MSU", "Baseline UTC ends",
                  "Scenario MSU", "Scenario UTC ends", "Scenario evidence issues"),
                  ((row['scenario_peak'] is None, (row['scope'], row['cpc'], row['name'],
                    *peak_fields(row['baseline_peak']), *peak_fields(row['scenario_peak']),
                    ', '.join(sorted({window['scenario_status'] for window in row['windows']} - {'available'})) or
                    ('Fewer than four hours' if not row['windows'] else None))) for row in report['peaks']))
    if shifting:
        source_scope = next(item for item in report["peaks"] if
                            (item["scope"],item["cpc"],item["name"]) == ("LPAR",source["cpc"],source["lpar"]))
        source_windows = table("Original LPAR four-hour windows",
            ("UTC end exclusive", "Baseline MSU", "Scenario MSU", "Baseline evidence", "Scenario evidence"),
            ((window["scenario_msu"] is None, tuple(window[key] for key in (
                "window_end_exclusive_utc", "baseline_msu", "scenario_msu", "baseline_status", "scenario_status")))
             for window in source_scope["windows"]))
    columns = ("baseline_million_su", *bucket_components(kind), "scenario_million_su", "evidence_status")
    labels = {"scale": ("Selected measured", "Selected scaled", "Unchanged"),
              "move": ("Selected out", "Selected in", "Unmoved"),
              "shift": ("Selected out", "Selected in", "Unshifted")}[kind]
    hourly = table("Workload buckets (million SU in each UTC hour)", ("UTC hour start", "CPC", "LPAR", "Sysplex / policy / workload",
                   "Baseline", *labels, "Scenario", "Evidence"),
                   ((row['scenario_million_su'] is None, (row['hour_utc'], row['cpc'], row['lpar'],
                     ' / '.join(row[key] for key in ('sysplex', 'policy', 'workload')), *[row[key] for key in columns]))
                    for row in report['workload_hours']))
    lpar = table("LPAR totals (million SU in each UTC hour)", ("UTC hour start", "CPC", "LPAR", "Baseline", "Scenario", "Evidence"),
                 ((row['baseline_million_su'] is None, (row['hour_utc'], row['cpc'], row['lpar'],
                   row['baseline_million_su'], row['scenario_million_su'], row['evidence_status'])) for row in report['lpar_hours']))
    piece_fields = ("observed_million_su", "scaled_million_su") if scaling else ("observed_million_su",)
    piece_labels = ("Measured million SU", "Scaled million SU") if scaling else ("Million SU",)
    fragments = table("Interval accounting (exact source work split at captured interval boundaries)",
                      ("Run", "JES ID", "Reader start", "From UTC", "To UTC exclusive", "CPT s", "CPS s", "Source rate", *piece_labels),
                      ((row['observed_million_su'] is None, (run['run']['job'], run['run']['jes_id'], run['run']['reader_start_local'],
                        row['start_utc'], row['end_exclusive_utc'], row['cpt_seconds'], row['cps_seconds'],
                        row['source_million_su_per_second'], *(row[key] for key in piece_fields)))
                       for run in report['jobs'] for row in run['pieces']))
    product = ("Product quantities use fixed baseline membership at each verified endpoint." if
               report['plan'][kind]['product_membership'] == 'fixed' else
               "Scenario product peaks are withheld because unchanged membership was not asserted.")
    remainder = labels[-1]
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{heading}</title><style>{STYLE}.scroll{{max-height:23rem;margin:1rem 0}}th{{position:sticky;top:0;background:#edf3f5}}</style>
<p><a href="summary.html">Capacity report</a></p><h1>{heading}</h1><h2>{escape(scope)}</h2>
<p id="{kind}-status">{status}</p>
<p>Replay covers {value(report['start_utc'])} through {value(report['end_exclusive_utc'])}, exclusive.
{method}</p>
<p>{export('job-group-plan-input.json', 'application/json', replay, 'Download bound replay input')} ·
{export('job-group-plan.csv', 'text/csv', csv_data, 'Download workload bucket CSV')}{placement_download}. The report archive also contains
<code>job-group-plan.json</code> with exact TOD ticks, all bucket values and all rolling windows.</p>
{placement_summary}{chosen}{blockers}{placement_table}
<p>{product} Product and LPAR peak quantities are captured-GP scenarios, not observed LAC, vendor billing or licensed usage.
No charges are evaluated. A missing candidate window withholds the corresponding peak. All listed peak ends are exclusive and tied peaks are retained.</p>
{peaks}{source_windows}{lpar}{hourly}
<p>{remainder} work includes all unselected and unattributed GP service within the captured workload. It is not an estimate of unmeasured job service.
Job accounting capture completeness is unknown. A dash is unavailable, not zero. Recurring decimals are shown as exact fractions.</p>
{fragments}</html>"""
