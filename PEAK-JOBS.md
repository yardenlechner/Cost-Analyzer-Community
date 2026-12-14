# Job and started-task accounting during a selected peak

Decode local records and select an hour from the capacity report. This example uses only the synthetic file included in this package.

```sh
python smf30.py examples/committee.rdw job-intervals.csv
python peak_jobs.py job-intervals.csv --map examples/committee-job-map.csv --cpc 3931-02-0000000000000001 --peak-hour 2025-01-10T11:00:00 --html peak-jobs.html
```

The CLI emits JSON and optionally an offline HTML report. For the example, the window covers 08:00 inclusive through 12:00 exclusive on January 10, 2025. BATCH001 and ONLINE01 each record 1,600 CPT seconds, drawn from 16 intervals each. BATCH001 records all its measured CPU in the last two hours. The results describe the selected hour; another capacity series can have a different peak.

**Selection.** Use a local hour-start label in the source system's clock. Its four-hour window contains that hour and the three preceding hours, following the [BMC Job/STC report convention](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/AMICOSM33/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Working-with-the-Job-STC-Report/). Specify `--lpar` repeatedly to narrow the selected CPC. For an individual CPC/product peak, use the integrated report below. The standalone CLI takes the hour and LPARs you specify manually. Select `--rank-by srb` to order by observed CPS instead of CPT.

**Timing and identity.** The interval starts at SMF30IDT/IST and lasts the exact difference between its TOD timestamps SMF30ISS and SMF30IET. Accounting for a crossing interval assumes activity is uniform within that interval. Use captures on a common, unambiguous site clock. The tool detects inconsistent local/TOD offsets *between* included intervals of a SID; a single record alone cannot demonstrate clock stability across a daylight-saving transition. A static SID mapping is the operator's assertion that the mapping holds for the whole window. An alternative CSV schema adds `valid_from,valid_until` to `sid,cpc,lpar`. Local validity windows are start-inclusive, end-exclusive. Overlapping map entries fail. Intervals crossing a mapping boundary are reported separately. SIDs reused simultaneously across sources require separate mapped extracts.

Job runs are identified by mapped machine, SID, job name, optional JES ID and JES reader timestamp from SMF30RSD/RST. See the [IBM SMF 30 identification section](https://www.ibm.com/docs/en/zos/3.1.0?topic=rm-identification-section). Legacy CSVs without the optional reader timestamp remain usable for accounting. Such rows enter the missing-run-identity total. Exact repeat rows are counted once, conflicting copies or overlapping intervals in the same identified run/step fail. Equal observed counters receive equal rank.

**Interpreting totals.** Mapped captured counters include unidentified runs. The unknown-SID and map-transition buckets are separate from mapped totals. The report flags invalid timers, unobserved LPARs and prorating. A missing value differs from a recorded zero. A partially observed timer can rank on its observed subtotal, and missing inputs can change rankings. CPT and CPS retain their own seconds. Total unmeasured GP work, actual capture completeness, billable MSU and product savings all require additional evidence. Each result is rounded independently to nine decimal places.

## Observed peak contribution in an integrated report (0.6)

The report ZIP's Job/STC page combines the recorded job-step TCB and SRB seconds (SMF30CPT and SMF30CPS) with the contemporaneous classic software service rate for the mapped CPC, LPAR and SID. Each hour contributes one quarter of its observed million service units. The rate in million service units per CPU second is `16 × SMF70CPA_scaling_factor / SMF70CPA_actual`. Tied contribution ranks compare exact fractions before display rounding. The CPC figure is independently derived from the raw LAC peak.

The rate must cover the whole portion of each job interval assigned to an hour, with consistent identity and factor. A hole, overlap with competing evidence, skipped RMF samples, missing modern factor or invalid job timer leaves conversion unresolved. Prior decoded job CSVs remain usable for seconds-only reports. The join uses a shared, unambiguous local clock and the supplied SID map. Unobserved hours for a run have no hourly estimate. A displayed run subtotal covers its observed intervals only. Capture completeness, system overhead and unobserved jobs remain unknown; missing run identities cannot enter the identified sum. The difference from CPC LAC does not measure uncaptured CPU. The integrated product selection is described below. Allocation of all GP categories and cost attribution remain open.

Sources: [BMC Job/STC metrics](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm263/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Working-with-the-Job-STC-Report/), [IBM processor accounting](https://www.ibm.com/docs/en/zos/3.2.0?topic=mapping-processor-accounting-section), [IBM CPU control](https://www.ibm.com/docs/en/zos/3.1.0?topic=s1cpia-cpu-control-section).

## Product peak reports (0.8)

Run the ordinary binary analysis with `--map` and `--peak-jobs`. Open **Job/STC details** in the period peaks table, or use the product list in `peak-jobs.html`. The product report follows the first tied maximum of that product on the selected CPC, using the configured analysis period and the same product activity evidence as the capacity calculation. The selected peak hour and its three preceding hours use that peak hour’s LPAR roster. A zero-valued active LPAR still participates. If capacity or product presence is incomplete across the period, the detail page explains why it cannot choose a period peak. A complete zero peak with an empty roster has no accounting window.

Select LPARs in the Top 50 panel to update the ranking by observed MSU. The full accounting tables underneath retain all LPARs in the product scope. The machine-readable index is `product-job-windows.json`. Each entry links to a numbered HTML report and JSON detail with the LPAR set, tied hours and captured runs. Different products can legitimately show the same jobs on shared partitions. Adding those contributions across products would count the work repeatedly. Use the optional [WLM workload drill-down](WORKLOAD-PEAK-JOBS.md) for explicitly declared run membership and independent writer-hour corroboration.

## Comparing hourly metrics and exporting the selected ranking (0.9)

In a product report, choose the LPARs, change **Hourly metric**, then select **Export selected ranking to CSV**. Rows keep their rank by total observed four-hour contribution. Each exported row names the product, CPC, selected LPARs, peak hour, local window bounds and run identity. The three hourly choices are observed CPT+CPS seconds, GP MSU used, and contribution to peak in MSU. The total and rank always use the four-hour contribution. The last four fields include the displayed metric and the hour start. The CSV quotes fields, uses UTF-8 and prefixes formula-like text with an apostrophe for spreadsheet import. An empty hourly field means that a measurement is unavailable. A recorded zero is exported as zero. The export is unavailable for an empty selection.

The portable **Two-LPAR job ranking** example comes from a second binary fixture generated by `examples/make_product_jobs.py`. At noon, A0000026 uses 26 measured seconds and 2.6 MSU at its partition’s service rate. That hour contributes 0.65 MSU to the four-hour average. B0000026 uses 126 seconds and 1.26 MSU at the lower rate of its partition, contributing 0.315 MSU. Select DEMOA2 alone to bring B0000026 to rank 1. Both runs have no observed measurements in the other three hours.

[BMC Job/STC report metrics and CSV export](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm263/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Working-with-the-Job-STC-Report/)

## Selecting a historical four-hour window (0.12)

Pass a local time from the configured analysis period to the ordinary binary pipeline. Repeat `--job-hour` to prepare several endpoints, or use `--all-job-hours` to prepare every endpoint. The latter writes details for every configured product and hour and increases report size and runtime. The default still prepares the first verified peak per CPC and product.

```sh
python3 cost_analyzer.py examples/committee.rdw --model examples/committee-model.json --map examples/committee-job-map.csv --peak-jobs --job-hour 2025-01-10T14:00:00 --out selected.zip
```

After extracting the output ZIP, open **Job/STC details** on a product row or select the product in `peak-jobs.html`. The product overview plots its hourly raw LAC in MSU. The cross is its first verified maximum and the shaded band is the part of its default four-hour window within the displayed period. The line breaks at missing hours. Choose a prepared hour on the chart or in **Change interval**. The detail page links to adjacent prepared hours and back to the overview. All pages open offline.

An endpoint of 14:00 includes hourly buckets starting at 11:00, 12:00, 13:00 and 14:00. Accounting uses the LPARs active for the product at 14:00 across that whole window. If earlier buckets have no job measurements, the report leaves those measurements unavailable. Incomplete endpoint evidence and a known empty roster have separate statuses. A valid endpoint still gives a local accounting view when a different incomplete hour prevents verifying the period maximum.

`product-job-windows.json` lists the available HTML and JSON for each CPC and product under `interval_windows`. In a selected report, `selected_hour` and `selected_hour_msu` describe that endpoint. `peak_hour` and `raw_peak_msu` describe the first verified period maximum. The CSV carries both contexts. Existing machine-readable fields named `observed_peak_contribution_msu` calculate observed GP service divided by four for the displayed window. They can also describe a selected nonpeak window.

## GP coverage for the selected window

Build with both `--peak-jobs` and `--derive-profiles`, which requires paired 70-1 and 72-3 records and explicit UTC planning bounds. From a product's Job/STC details, choose an endpoint and select **View GP coverage for this window**. The panel follows the same LPAR checkboxes as the top-50 ranking. Each row shows its local label, its matched UTC label, WLM GP seconds, effective and total GP dispatch, the signed effective-minus-WLM difference and WLM capture as a percentage of total dispatch. Go to **Open full GP evidence and workloads** to see the detailed controls for the capture. The same hourly data are in `gp_coverage.rows` in the selected report's JSON, independent of any browser checkbox state.

In the offline demo, **Change Job/STC interval** opens the registered product at its 11:00 local peak. Choose 14:00 to move the scope from DEMOA1 to DEMOA2. The new scope has measured WLM service but unresolved dispatch in the last hour. Use **Two-LPAR job ranking** to try the linked LPAR filter. The fixtures are synthetic. A fully recorded UTC bucket must map to one whole, unique local hour before its measures can be displayed. No capture ratio is assigned to the jobs or the product.
