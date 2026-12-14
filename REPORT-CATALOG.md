# Report catalog

Start at the [two runnable examples](REFERENCE-RESULTS/README.md). **Capacity** and **Operations** below identify saved examples. Other rows describe conditional features. Use `python cost_analyzer.py --help` for argument syntax, [USAGE.md](USAGE.md) for commands and [the field dictionary](DATA-DICTIONARY.md) for units. Keep each extracted ZIP together. Open `summary.html` locally.

Each CLI build begins with one or more captures, `--model` and `--out`. Supply `--map` for explicit SID bindings and choose `--input-format` for the capture framing. Flags and prerequisites below are additions to that base. Names such as `jobs-peak-N` use a generated number for N. A stem followed by multiple formats means separate files with that stem. Some pages also offer interactive downloads.

## What happened on the machine?

| Question | Evidence or option | What to open and what to check |
| --- | --- | --- |
| What was analyzed? | Both examples | [summary.html](REFERENCE-RESULTS/capacity/summary.html) links to available views. [counts.json](REFERENCE-RESULTS/capacity/counts.json) counts records, decoded rows and decisions. [input-digests.json](REFERENCE-RESULTS/capacity/input-digests.json) identifies inputs and controls. |
| Where did the raw values come from? | 70-1, 72-3, 89-1, 30-2/3 as available | [intervals.csv](REFERENCE-RESULTS/capacity/intervals.csv), [workloads.csv](REFERENCE-RESULTS/operations/workloads.csv), [registrations.csv](REFERENCE-RESULTS/capacity/registrations.csv), [jobs.csv](REFERENCE-RESULTS/operations/jobs.csv). Check row counts. A header alone supplies no measurements. |
| What peaked together? | 70-1 and the fixed model roster | [capacity.json](REFERENCE-RESULTS/capacity/capacity.json) holds LPAR means, coincident peaks, ties, missing evidence and group results. Capacity expects CPC-A 155 and CPC-B 107 MSU. |
| How did hourly demand change? | [Hourly MSU](HOURLY-MSU.md), 70-1 and available dispatch evidence | [hourly-msu.html](REFERENCE-RESULTS/operations/hourly-msu.html) and [hourly-msu.json](REFERENCE-RESULTS/operations/hourly-msu.json) show the time series. Check clock, scope and missing values. |
| Why is a product included? | [Licensing](LICENSING.md), mapped 89-1 evidence and model rules, or explicit `--activity` | Derived [activity.csv](REFERENCE-RESULTS/capacity/activity.csv) and [product-audit.csv](REFERENCE-RESULTS/capacity/product-audit.csv) carry resolved states and reasons. Inspect unknown hours in capacity. |
| Which declarations changed eligibility? | [NO89](NO89.md) `--no89-commands` or [EXCLUDE89](EXCLUDE89.md) `--exclude89-commands` and site bindings | `no89-commands.txt` / `no89-import.json` and `exclude89-commands.txt` / `exclude89-import.json` preserve inputs and decisions. Check excluded hours separately. |
| Which containers were declared? | [Container commands](CONTAINER-DECLARATIONS.md) `--container-commands` | `container-declarations` HTML, JSON and CSV plus `container-input.txt` and `container-commands.txt` show source and resolved declarations. |
| Did captures overlap? | [Overlap reconciliation](OVERLAPPING-INPUTS.md) `--merge-overlapping-inputs` | `input-overlap-audit.json` identifies repeated logical records and source contributions. |
| What caps were in effect? | [Historical caps](HISTORICAL_CAPS.md) `--historical-caps` with supported 70 evidence and explicit planning_bounds_utc | `historical-caps` and `capacity-groups` HTML and JSON. Review observed settings, adjusted observations and unresolved group hours. The standalone `group_report.py` also accepts an explicit group-hour JSON. |

## Which work contributed?

| Question | Evidence or option | What to open and what to check |
| --- | --- | --- |
| Which jobs ran around a machine peak? | [Peak jobs](PEAK-JOBS.md) `--peak-jobs`, map and 30 accounting | [peak-jobs.html](REFERENCE-RESULTS/operations/peak-jobs.html) indexes `jobs-peak-N` HTML and JSON. [First window](REFERENCE-RESULTS/operations/jobs-peak-1.json) covers 09:00–13:00 with BATCH001 first. |
| Which jobs ran on eligible product partitions? | `--peak-jobs` with product evidence. Add `--job-hour` or `--all-job-hours` for additional endpoints. | [product-job-windows.json](REFERENCE-RESULTS/operations/product-job-windows.json) indexes `product-jobs-N` HTML and JSON. Operations has two product pages. Check eligibility before interpreting contributions. |
| How much GP work is accounted for? | [Attribution](ATTRIBUTION.md) `--derive-profiles` with matched 70/72 and `planning_bounds_utc` | [gp-control.html](REFERENCE-RESULTS/operations/gp-control.html), `gp-control.json`, `gp-importance.csv`, `hourly-workloads.csv` and `attribution-quality.json`. Inspect captured seconds, dispatch, gaps and importance. Operations starts at 80% capture. |
| Which WLM workloads span partitions? | [Workload rollup](WORKLOAD-ROLLUP.md) `--workload-rollup` with the expected roster and matched intervals | `workload-rollup` HTML and JSON compare measured demand by UTC hour. Check member coverage. |
| Which runs belong to a workload? | [Workload jobs](WORKLOAD-PEAK-JOBS.md) `--workload-job-map`, map, peak jobs and rollup | Product pages include run-level evidence and `*-workload-*.csv` exports. Review unmatched identities before assigning work. |
| What did a tenant report class record? | [Tenant classes](TENANT-REPORT-CLASSES.md) `--tenant-report-classes` with supported 72 evidence and product windows | Product pages and `*-tenant-report-classes.csv` show independent class evidence. Keep service class totals separate. |
| What did a selected job or started-task suite consume? | [Job/STC suites](JOB-STC-SUITES.md) `--job-stc-suites` with explicit membership, map and peak jobs | `job-stc-suites` HTML, JSON and CSV plus `job-stc-suites-selection.json`. Compare selected runs in the specified window. |

## How did months and products change?

The monthly views in the [dashboard](DASHBOARD.md) use the selected usage period. They share the main report. A download from a chart may be created only when the operator requests it.

| Question | Evidence or option | Result |
| --- | --- | --- |
| When did the peak occur and who contributed? | [Monthly product and LPAR series](MONTHLY-PRODUCT-SERIES.md), [CPC and product series](MONTHLY-CPC-PRODUCT-SERIES.md), [peak details](MONTHLY-PEAK-CONTRIBUTORS.md) | Select the month, scope and occurrence in the report. Inspect ties, active LPARs, excluded observations and gaps. Use [chart export](MONTHLY-CHART-EXPORT.md) for the selected view. |
| Were versions counted together? | [MVM](MVM.md) family configuration | [mvm-monthly.csv](REFERENCE-RESULTS/capacity/mvm-monthly.csv) and `mvm-monthly.json` compare version and family peaks. Capacity expects 155 then 145 for DEMO FAMILY on A. |
| How did a pricing group peak? | [PricingPlex](PRICING-PLEX.md) model membership | `pricing-plex-monthly.json` and the monthly view distinguish coincident group demand and individual machine peaks. |
| Is the month ready to compare? | [Readiness](MONTHLY-EVIDENCE-READINESS.md) `--monthly-evidence-readiness`, optionally `--native-scrt-coverage` and `--native-scrt-coverage-scope` | `monthly-evidence-readiness` HTML, JSON and CSV show CPC and LPAR coverage with optional M5/H4/H6 evidence. |
| How does dispatch compare to raw capacity? | [Efficiency](MONTHLY-USAGE-EFFICIENCY.md) `--monthly-usage-efficiency` and comparable observations | `monthly-usage-efficiency` HTML, JSON and CSV show concurrent values and coverage by month. |
| What changed in peak work? | [Jobs](MONTHLY-JOB-PEAK-COMPARISON.md) `--monthly-job-peak-comparison` with peak jobs, or [WLM](MONTHLY-WLM-CONTRIBUTORS.md) `--monthly-wlm-contributors`. Supply the map and two selections. | `monthly-job-peak-comparison` or `monthly-wlm-contributors` HTML, JSON and CSV, plus `monthly-job-peak-selection.json` or `monthly-wlm-selection.json`. Compare measured changes only for compatible windows. |
| Which containers appear at peaks? | [Container peaks](MONTHLY-CONTAINER-PEAKS.md) `--monthly-container-peaks` with declarations and supporting evidence | `monthly-container-peaks` JSON and CSV plus monthly detail separate declarations, reductions and tenant activity. |
| What was the maximum declared activity? | [Container activity](MONTHLY-CONTAINER-ACTIVITY-MAX.md) `--container-activity-r4ha` with site-provided hourly CSV | `monthly-container-activity-max` HTML, JSON and CSV plus `container-activity-input.csv`. Keep activity distinct from credits. |
| How much did a solution use? | [TFP](TFP-MONTHLY.md) model `tfp_usage` and applicable dispatch evidence | `tfp-monthly` HTML, JSON and CSV plus `tfp-hourly.csv`. Check scope and consumption before pricing. |
| How does annual production compare to entitlement? | [Annual plan](TFP-PRODUCTION-PLAN.md) with `tfp_usage` and `tfp_production_plan` | `tfp-production-plan` HTML, JSON and CSV plus `tfp-production-cumulative.csv` distinguish observed, forecast and missing months. |

## What would change under a plan?

| Decision | Evidence or option | Result |
| --- | --- | --- |
| Shift work or adjust volume | [Planning](SCENARIO.md) with `--profiles` CSV or `--derive-profiles` | [planning.html](REFERENCE-RESULTS/operations/planning.html) supports interactive changes against baseline demand. |
| Apply Defined Capacity | [Cap plan](CAP_PLAN.md) `--cap` plus profiles | [cap.html](REFERENCE-RESULTS/operations/cap.html), `cap-evaluation.json` and `cap-after.csv`. Operations projects 80 to 65 MSU with zero end backlog. |
| Change one job group | [Job group](JOB-GROUP-PLAN.md) `--job-group-plan`, map and workload/job bindings | `job-group-plan` HTML, JSON and CSV, `job-group-plan-input.json` and, for shifts, `job-group-shift-placement.csv`. Review placement and peak change. |
| Change the machine roster | [Clone](LPAR-CLONE.md) `--lpar-clone`, [move](LPAR-MIGRATION.md) `--lpar-migration` or [remove](LPAR-REMOVAL.md) `--lpar-removal` with explicit SID map and plan | `lpar-clone`, `lpar-migration` or `lpar-removal` HTML, CSV and JSON plus the corresponding `-input.json`. Check the effective UTC hour and licensing assumptions. |
| Remove a workload | [WLM removal](WLM-WORKLOAD-REMOVAL.md) `--wlm-workload-removal` with map, measured workload and cutoff | `wlm-workload-removal` HTML, JSON and CSV with `wlm-workload-removal-input.json`. Review the retained work. |
| Apply or scale reductions | [Credits](REDUCTIONS.md) `--reductions` and optionally [scaling](REDUCTION-SCALING.md) `--reduction-scaling-plan` | `adjustments` HTML and JSON compare gross and adjusted values. `reduction-scaling` HTML, CSV and JSON plus `reduction-scaling-plan.json` and `reduction-scaling-effective.csv` document the change. |

## How do costs compare?

Use site-approved inputs. `--show-prices` enables amounts on the dashboard. The ZIP can contain pricing and sensitive details even if the dashboard hides them.

| Decision | Evidence or option | Result |
| --- | --- | --- |
| Review a product tariff | Model prices and [base and tier rules](BASE-TIER-PRICING.md) | Capacity and planning views show scenario estimates where supported. Check currency and peak coverage. |
| Edit a named table | [Coefficient adjustment](COST-COEFFICIENT-ADJUSTMENT.md) `--adjust-cost-coefficients`, including [copy](COPY-PRODUCT-PRICING.md) or [clear](CLEAR-PRICING-METRICS.md) requests | `cost-coefficients` HTML and JSON, `cost-coefficients-input.json` and `adjusted-cost-model.json` preserve the edit and result. |
| Review version links | [Single Version Charging](SINGLE-VERSION-CHARGING.md) `--svc-terms` or `--svc-edit` as applicable | `svc-audit` HTML, JSON and CSV, `svc-terms.json` and optional `svc-edit-input.json` record site declarations. |
| Compare charges with budget | [Variance](CONTRACT-VARIANCE.md) `--contract` and `--budget` | [contract.html](REFERENCE-RESULTS/operations/contract.html), `contract.json`, [contract-variance.csv](REFERENCE-RESULTS/operations/contract-variance.csv) and conditional `contract-replay.json`. Operations shows January charge 75 against budget 75. |
| Review tariff forecasts | [Forecast](CONTRACT-COST-TABLE-FORECAST.md) with contract cost-table configuration | `contract-cost-table-forecast` JSON and CSV plus `contract-cost-table-replay.json`. Check the table and month behind each projection. |
| Compare contract periods | [Period comparison](CONTRACT-PERIOD-COMPARISON.md) `--contract-period-comparison` and `--contract-comparison-budget` as required | `contract-period-comparison` HTML, JSON and CSV give aligned charge and budget measures. |
| Compare machines by billing month | [CPC summary](CONTRACT-CPC-SUMMARY.md) `--contract-cpc-summary` and optional `--cpc-peak-projections` | `contract-cpc-summary` HTML, JSON and CSV separate observed peaks and supplied projections. |
| Explain a product charge | [Product costs](CONTRACT-PRODUCT-COSTS.md) `--contract-product-costs` with billing detail | `contract-product-costs` and `contract-product-cost-to-date` JSON and CSV link individual months to running totals. |
| Explain mix or change | [Shares](PRODUCT-COST-SHARES.md) `--contract-product-shares` or [changes](PRODUCT-COST-CHANGES.md) `--contract-product-history` with comparable product charges | `contract-product-cost-shares` and `contract-product-cost-changes` JSON and CSV distinguish proportions from 1, 3 and 12 month changes. |

## Does it agree with independent evidence?

For native SCRT supply the supported original IBM SCRT 28.2.3 CP037 export and matching scope file for each selection. Use the matching `--native-scrt-…-scope` option. Scope includes hardware, period, clock and product bindings where applicable. [Comparison workflow](USAGE.md#scrt-comparisons)

| Check | Selection | Output |
| --- | --- | --- |
| Normalized product hours | [Monthly reference](MONTHLY-REFERENCE.md) `--monthly-reference` | `monthly-reference.html` and `monthly-reference.json` compare one CPC/product scope by hour. |
| Historical peak | [P5](HISTORICAL-PEAK-REFERENCE.md) `--historical-caps` with either `--historical-peak-reference` or `--native-scrt-p5` and its scope | `historical-peak-comparison.json` and historical cap pages show peak comparison evidence. |
| Hardware peaks | [N5](NATIVE-SCRT-N5.md) `--native-scrt-n5` | `native-scrt-n5` HTML, JSON and CSV show peak values and occurrences. |
| Dispatch | [N7](NATIVE-SCRT-N7.md) `--native-scrt-n7` | `native-scrt-n7` HTML, JSON and CSV plus `native-scrt-n7-hours.csv` and `native-scrt-n7-scope.json` retain hourly context. |
| Product peaks | [E5](NATIVE-SCRT-E5.md) `--native-scrt-e5` | `native-scrt-e5` HTML, JSON and CSV plus `native-scrt-e5-scope.json` retain product mapping and comparisons. |
| Combined evidence | All four native sections and their scopes. Use `--recheck-scrt-evidence` with a previously downloaded measure to check it again. | `native-scrt-comparison.html` brings the distinct measures together. Review source coverage and differences separately. |

## Local tools outside the ZIP

- [History](STORE.md) returns counts through `site_store.py inventory`. A query exports `model.json`, `capacity.json`, `monthly.json`, `counts.json` and `provenance.json` to a new directory. Studio can reopen retained capacity results.
- [Validation](VALIDATION.md) writes a private report to `--report`. Inspect the `--preview` before choosing an optional `--export`. A warning can accompany a successful run.
- [Saved comparisons](SAVED-MONTH-COMPARISON.md) use `model_catalog.py compare` to create a named HTML comparison from published months. Review input [completion](MODEL-INPUT-COMPLETION.md), [late files](MODEL-LATE-INPUTS.md), [reduction inputs](CATALOG-REDUCTION-INPUTS.md), [schedules](MODEL-BUILD-SCHEDULE.md) and [local notifications](MODEL-BUILD-NOTIFICATIONS.md) when operating recurring builds.
- [Studio](README.md) provides interactive inspection, including trends and evidence navigation. The [site model proposal](SITE-MODEL-PROPOSAL.md) needs operator review. Verify the UI separately from the CLI file check.
