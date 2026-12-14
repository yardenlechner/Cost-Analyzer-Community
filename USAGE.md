# Community usage guide

Start with [local Python Studio](README.md) for persistent History. The browser-only options below require a complete distribution.

## Legacy browser-only Studio

These launchers run analysis in the browser and do not offer local Python History. The portable ZIP has its own `start.py`. Use Python 3.10 or later and a current browser. Run the command for your installation from the folder you extracted or cloned.

| Installation | macOS or Linux | Windows |
| --- | --- | --- |
| Repository checkout or source ZIP | `python3 webapp/serve.py` | `py -3 webapp/serve.py` |
| Portable Workbench ZIP | `python3 start.py` | `py -3 start.py` |

Enter the access code printed in the terminal. Leave the terminal open while you work. Press `Ctrl+C` to stop the server. See the [startup and hosting guide](webapp/README.md) for portable packages and corporate deployments.

Both the hosted and local apps open in **Studio**. In [Trends](webapp/README.md#explore-trends-in-studio), select a CPC or product to compare monthly peaks. [Investigate a peak in Capacity](webapp/README.md#investigate-a-peak-in-studio) to see which LPARs contributed, then [compare illustrative reductions in Optimization](webapp/README.md#compare-reductions-in-studio-optimization). These scenarios leave job schedules unchanged. **Workbench** includes the detailed **Overview**, analysis tools and original report downloads.

- Choose **Load data → Start with raw SMF files** to analyze captures in your browser. [Check the framing and record counts](SMF-GETTING-STARTED.md#4-load-and-check-the-file-in-studio) before interpreting peaks. If you have no site model, leave it blank, review **Capture readiness** and [confirm a model from the capture](SITE-MODEL-PROPOSAL.md). Choose **Apply model and run** to calculate usage for Trends.
- Choose **Load data → Browse files** to open a Cost Analyzer report ZIP or usage-only JSON. Studio loads usage by default. Before choosing a report ZIP, you can [include workload and job identifiers or supplied billing amounts](webapp/README.md#inspect-local-evidence-in-studio).

**Privacy and coverage.** Browser analysis keeps your files on your computer. Treat captures and report ZIPs as sensitive. The original ZIP can contain amounts and job identifiers even when you leave them out of Studio. [Usage-only JSON](webapp/README.md#download-a-usage-only-copy) omits that evidence but retains site and product names. Anyone with the extracted report can read it without signing in. Check coverage before drawing conclusions. A partial sample can miss the highest hour, and billing verification requires licensing, pricing and independent reference data.

### Use the standalone SMF viewer

Open `SMF-Workbench.html` or choose **SMF file upload · Analyze files** in `Start.html`. Select **Choose SMF files** to replace the synthetic example with RDW, SDW, BDW or ZIP files. The viewer charts RMF 70-1 and 72-3 measurements, SMF 89-1 registrations and SMF 30-2/3 accounting data, and checks coverage.

When served with the bundled engine, **Full analysis with a model** also produces the original Workbench report and `report.zip`. Scenarios and pricing require suitable model inputs. See the [browser guide](browser/README.md) for supported formats and limits.

## Build a report from SMF

Run the examples from the repository root with Python 3.10 or later and its standard library. Use a fresh output filename for each report you want to keep. If you have only source text, [generate the GP-Control demo first](REBUILD.md#optional-gp-control-demo-from-text). Expect 200 records, 32 intervals, 96 workloads, 8 registrations and 64 jobs.

```sh
python cost_analyzer.py samples/gp-control.rdw --model samples/committee-model.json --map samples/committee-job-map.csv --peak-jobs --derive-profiles --cap samples/defined-capacity.json --contract samples/demo-contract.json --budget samples/demo-budget.csv --show-prices --label "Synthetic demo" --out report.zip
```

Extract `report.zip` and open `summary.html`. In the scenario view, select **BATCH**, enter 3 hours and choose **Apply**. The calculated peak across workloads falls from 80 to 57.5. With fixed product activity hours and a fictional rate, the price impact is 40 DEMO units for the complete windows covered by the simulation. The simulation uses general-purpose processor (GP) usage attributed to workloads. The measurement report reads LAC values directly from type 70 records.

The source reports include hourly data, raw measurements, jobs, Workload Manager (WLM) classes, software registrations, coverage and evidence for product activity or inactivity. Add `--derive-profiles` for GP usage by workload. See [attribution](ATTRIBUTION.md) and [licensing](LICENSING.md).

### Input formats and large captures

The default input is RDW. For VB or VBS with standard block headers, specify `--input-format bdw`. For a segment stream without block headers, use `--input-format sdw`. The engine normally assembles records directly. [Options that reread the input](LARGE-CAPTURE.md#blocked-and-spanned-captures) may require space for an RDW copy. Extended BDWs, application-level splits of logical RMF records and full daylight saving transition handling in the LAC layer remain unsupported.

For large captures, try the local Python engine. A 1.04 GiB mixed monthly sample used 210.3 MiB of peak memory and produced the same report file contents as the previous build. See the [benchmark](LARGE-CAPTURE.md) and [RDW filtering instructions](LARGE-CAPTURE.md#filter-an-rdw-capture-before-transfer).

Add `--progress` to `cost_analyzer.py` to follow extraction every 10,000 records and at each file end, then processing and archive creation. Progress goes to stderr. The **Published report** message appears once publication succeeds. The JSON summary goes to stdout.

## Capacity and caps

Open the named examples in `Start.html`. The inputs in this section are synthetic, including the records and caps used to reproduce published IBM examples.

- **SMF coverage gaps** shows a gap in DEMOA1’s 70-1 records from 23:45 UTC to 00:30 the next day. The partial hours show 15 and 30 missing minutes. Open an hour to inspect its measurements. RMF flags skipped samples on DEMOA2 even though intervals cover the period. A third LPAR appears because the model includes it, despite having no records.
- **Hourly MSU vs R4HA** shows estimated GP usage dropping from 120 to 10 MSU/h while the raw rolling four-hour average (R4HA) rises from 68.75 to 75. Select the CPC, LPAR and product in the demo or Capacity report. The filter identifies hours of known product activity. CPU attribution requires separate evidence. Hours without supporting evidence remain unknown. [Hourly calculations](HOURLY-MSU.md)
- **Historical peak shift** shows DEMOA1 peaking at 120 MSU before individual caps and 80 MSU at a later hour after comparison with those caps. Open the first hour in each row to inspect measurements. Use `--historical-caps` to compare LAC with recorded individual caps. [Historical caps and IBM N5 checks](HISTORICAL_CAPS.md)
- **Product peaks · SCRT P5** reproduces IBM Figure 33 after individual caps and before group caps. Db2 peaks at 71 MSU on October 3 at 14:00, with 34 from LPAR3 and 37 from LPAR2. COBOL peaks the next day at 10:00 with all 39 MSU from LPAR2.
- **Group-capped product peaks** reproduces IBM Table 61 and Figure 277. The two Db2 partitions contribute 72 MSU after individual caps. The group cap reduces this to 70 in the group column. Domino runs only on LPAR3, so its 44 MSU appear in the partition column.
- **CPC peak · SCRT N5** reproduces IBM Figure 96. Open 17:00 to see how 1,594 and 1,619 MSU yield a simultaneous peak of 3,213. Adding the individual peaks would give 3,230 because one LPAR peaked an hour earlier.

### Reproduce a group cap by product

Open **IBM group capacity** or run the report on hourly evidence.

```sh
python3 group_report.py examples/ibm-group-hour.json --html group.html > group.json
```

Specify one CPC, a UTC range with an exclusive end, LPARs, active products, group membership and eligibility, group capacity and MSU after individual caps. The example uses hour 80 of IBM Table 61 with an illustrative date. Each product shows its observed peak, contributors and period coverage. A missing or unresolved hour prevents a final peak for that product. [Assumptions and checks](PARITY.md)

### Inspect group changes from SMF

In **Group changes**, select an hour to see what each LPAR reported. Reproduce the example with the synthetic capture.

```sh
python3 cost_analyzer.py examples/group-observations.rdw --model examples/group-observations-model.json --historical-caps --out groups.zip
```

Extract the archive and open `capacity-groups.html`. See `capacity-groups.json` for reasons behind unresolved hours. The group cap describes a setting observed on modeled LPARs. Determining the billing impact also requires product and LPAR eligibility and hourly usage.

## SCRT comparisons

Supply your own original report, matching model and explicit scope. See [P5 contributors](HISTORICAL-PEAK-REFERENCE.md), [N5 hardware peaks](NATIVE-SCRT-N5.md), [N7 consumption](NATIVE-SCRT-N7.md), [E5 product summary](NATIVE-SCRT-E5.md) and [monthly evidence readiness](MONTHLY-EVIDENCE-READINESS.md).

## Jobs and workloads

### Inspect a four-hour peak window

In **Peak jobs**, the synthetic CPC peak at 12:00 shows four-hour average contributions of 40 MSU for BATCH001 and 32.5 for ONLINE01 alongside an LAC peak of 75 MSU. Open the individual hours to see how CPT and CPS times from SMF 30-2/3 combine with the matching 70-1 conversion factor. The difference between the totals cannot quantify unattributed CPU.

```sh
python3 cost_analyzer.py examples/committee.rdw --model examples/committee-model.json --map examples/committee-job-map.csv --peak-jobs --out jobs.zip
```

Use `--peak-jobs` with a system ID (SID) to CPC and LPAR map to rank runs at each CPC and product peak. The report separates CPT and SRB time, splits intervals across hours by overlap and identifies runs by identifiers and reader start time. It reports residuals with insufficient identity separately.

In **Period peaks**, choose **Job/STC details** on a product row to open its peak window. DEMO-REGISTERED peaks at 11:00 and the CPC at 12:00. ONLINE01 contributes 40 and 32.5 MSU respectively. Filter the top 50 by LPAR. The ranking locates jobs and started tasks (STCs) by time and partition. Establishing product attribution requires additional evidence.

### Compare hours and export a ranking

- **Change Job/STC interval** shows a raw product peak of 68.75 MSU at both 11:00 and 14:00. At 11:00, measured runs on DEMOA1 contribute 80 MSU across the window. Select 14:00 to see 37.5 MSU on DEMOA2. At 12:00 the product has no active LPAR. Choose **Change interval · overview** to return to the chart.
- **View GP coverage for this window** uses the same four hours and LPAR checkboxes as the ranking. The ratios compare WLM measurements with total GP dispatch time. They cannot assign CPU to a product or run. Build with `--peak-jobs --derive-profiles`. [Coverage details](PEAK-JOBS.md#gp-coverage-for-the-selected-window)
- **Two-LPAR job ranking** starts with 50 of 52 runs with convertible measurements. Deselect DEMOA1 to see all 26 runs on DEMOA2. For B0000026 at 12:00, switch from usage (1.26 MSU) to peak contribution (0.315 MSU). **Export selected ranking to CSV** saves visible rows, four hourly columns for the selected measure and calculation context.

Prepare additional hours with `--peak-jobs --job-hour 2025-01-10T14:00:00` and the SID map. Repeat `--job-hour` or use `--all-job-hours` for the full model period. The report and CSV retain both peak and selected hours.

**Job/STC Suites** groups runs by explicit site rules and shows measured CPT/CPS seconds and the remainder from decoded SMF 30 records. [Suite inputs and example](JOB-STC-SUITES.md)

### Check GP coverage by partition and hour

In **GP capture & workloads**, select a UTC hour and LPAR. Break down GP seconds and millions of service units by WLM workload, service class or importance. The importance CSV distinguishes recorded zero from unknown importance. Report classes appear separately with observed interval counts. They may overlap service classes, so avoid adding the totals.

Coverage uses total shared CP dispatch time. The effective dispatch gap can be negative and stays unknown when comparable dispatch data is missing. [Breakdown definitions](ATTRIBUTION.md#workload-breakdowns-in-a-selected-lpar-hour)

```sh
python3 cost_analyzer.py examples/gp-control.rdw --model examples/committee-model.json --derive-profiles --out gp.zip
```

Extract `gp.zip` and open `gp-control.html` to check service class coverage. Recreate the synthetic input with `examples/make_gp_control.py`. Assigning a gap to a job or billable product requires additional evidence.

To follow one workload across a CPC, use `--workload-rollup` and open **Cross-LPAR workloads**. Select a UTC hour and workload to see the source and contribution for each expected LPAR. Missing evidence yields a partial total. [Rollup example](WORKLOAD-ROLLUP.md)

## Monthly reports

Start in **MLC Monthly Summary** for product and workload comparisons. Check that the usage period, site clock and LPAR roster match the question you want to answer.

| Example or report | What to check |
| --- | --- |
| [Compare product peak contributors](MONTHLY-PEAK-CONTRIBUTORS.md) | Choose a peak hour for the same product in each of two usage months and download the CSV. Changes require two complete months with matching LPAR scope. |
| [Monthly Job/STC peak window comparison](MONTHLY-JOB-PEAK-COMPARISON.md) | Choose a CPC, product and two usage months. Compare CPT/CPS seconds on contributing partitions. Check measured zeros, missing measurements and repeated run names separately. |
| [Monthly usage efficiency](MONTHLY-USAGE-EFFICIENCY.md) | Enable **Monthly usage-to-R4HA ratio** in full analysis. The ratio uses observed usage on the same CPC and time window. Partial months show a separate sample. Download the CSV for analysis. No billing estimate is included. |
| [NO89 command scope](NO89.md) | Inspect BMC Model Builder product and partition mappings. DEMO-DECLARED peaks at 100 MSU on CPC-A, entirely on DEMOA1. Upload or paste commands in the model form or use the CLI. Missing records cannot confirm activity. |
| [MVM monthly family](MVM.md) | At 10:00 on CPC-A the versions show 155 and 100 MSU. Counting the shared LPAR once gives a family total of 155. Export a filtered CSV of measurements for the modeled usage period. |
| [PricingPlex MVM family](PRICING-PLEX.md#reproduce-the-family-peak) | Select a family to combine CPCs at the same site hour using effective membership. The peak is 255 MSU. Summing independent peaks gives 285. The CSV separates Plex, CPC and partition values. CMP eligibility and charges require separate checks. |
| [Monthly reference reconciliation](MONTHLY-REFERENCE.md) | Supply a normalized hourly reference with a modeled run or `--monthly-reference`. Compare MSU by usage month, CPC, product and eligible partitions. The IBM z/OS example shows 130 MSU over five hours. The full monthly peak remains unverified. |

## Planning and costs

In the [scenario tools](SCENARIO.md), shift work in time, change its volume, move it to another LPAR, undo changes or export a plan. The [Defined Capacity model](CAP_PLAN.md) carries excess work forward by explicit priorities and checks the remaining queue. Adding `--cap` at build time produces a scenario view, adjusted hourly series and full JSON.

- [LPAR clone plan](LPAR-CLONE.md) adds a copy of an LPAR’s work to a target CPC at the selected hour and preserves the source. Download the CSV and replay request.
- [WLM workload removal](WLM-WORKLOAD-REMOVAL.md) removes one workload on one LPAR from a chosen UTC hour in the scenario. Compare hours and four-hour windows. Measured zeros, planned removals and missing measurements remain distinct. Other workloads and original reports remain intact.
- [Job/STC group move or scale](JOB-GROUP-PLAN.md) moves measured work to another partition or scales it on the original partition. Supply `--job-group-plan`, a SID map and WLM workload mappings. Compare results and download replay inputs. This plan covers usage only.

### Aggregate product peaks and apply reductions

```sh
python3 cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw --model examples/reductions-model.json --map examples/synthetic70-map.csv --reductions examples/reductions.csv --show-prices --label "Synthetic two-CPC demo" --out multi.zip
```

The shared product peaks at 161 MSU. The individual peaks of 155 and 85 occur at different hours. In **Hourly reductions**, compare the raw CPC peak of 155 with the adjusted peak of 140. The CSV supplies precalculated reductions. Check the site’s contract terms for eligibility.

### Compare a budget with charges

In [Contract](CONTRACT-VARIANCE.md), switch between monthly and cumulative budget variance. Select a chart month to open the exact row. The report separates actual and forecast charges and leaves missing charges unknown. Supply a contract configuration, budget CSV and permission to show prices.

Price simulations need an explicit rate. The standalone consumption forecast averages at least three months. Production supports overage estimates and DevTest shows forecast consumption.

The [TFP Production annual plan](TFP-PRODUCTION-PLAN.md) compares a baseline and a scenario over 12 usage months, distinguishing observations, forecasts and missing months. It shows supplied annual entitlement separately, allocated to dated months using default or site percentages. Simulated overage costs require a complete series, matching annual entitlement, an explicit price and price display enabled.

## Manage saved reports

| Command | Use |
| --- | --- |
| [`model_catalog.py compare`](SAVED-MONTH-COMPARISON.md) | Compare peaks, coverage and archive fingerprints for published usage months. Choose **Compare LPARs by hour** on the first peak row for partition measurements at each pair of peak hours. |
| [`model_catalog.py schedule`](MODEL-BUILD-SCHEDULE.md) | Save a recurring build for a local timer. The example builds one month twice, preserves the last valid report on failure and records a retry. |
| [`model_catalog.py notify`](MODEL-BUILD-NOTIFICATIONS.md) | Subscribe locally to build completion events. Filter by model, month, result, source or task and read events from the catalog without sending email. |
| [`model_catalog.py reduction attach`](CATALOG-REDUCTION-INPUTS.md) | Store a Workbench reductions file by model name and usage month. A new task pins the input for repeat runs and retries. |
