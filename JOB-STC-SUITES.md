# Job/STC Suites from observed SMF 30

Group recorded Jobs and started tasks in one four-hour window. Open **Job/STC Suites** from the ordinary Capacity report or **Jobs in peak window** index. The hosted advanced analysis takes the same selection file and the offline demo opens at `Start.html#job-stc-suites`.

BMC describes Suites as user-defined groups of Jobs and STCs declared through UIE. This Workbench report accepts its own explicit site rules. It does not import UIE, verify BMC's workload accounting, or implement TFP planning, MLC product attribution, or charges. [BMC 26.4 workload groupings](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Getting-started/Overview-of-BMC-AMI-Cost-Management/Cost-Management-workloads/)

## Use a monthly window in Overview

Follow the [two-peak example](webapp/README.md#compare-activity-at-two-monthly-product-peaks) in a fresh analysis. Choose **Compare Job/STC runs** with February 1 and March 1 at 23:00. Above the comparison, select **reference** or **compared**. Check the site-local endpoint, CPC and eligible LPARs. Only modeled four-hour windows with eligible LPARs are offered.

Supply the [definitions array](examples/monthly-suite-definitions.json), the value of `suites` from the selection below, as a UTF-8 JSON file. Choose **Analyze Job/STC Suites**. The browser binds those exact declarations to the selected window and reruns the capture locally. The reference reproduces the table below. The March window has no match for the February reader starts. Supply the appropriate site definitions for that window to measure its runs.

**Back to Job/STC comparison** preserves both peaks. Changing either peak clears the definitions and preview. The original ZIP and usage-only export stay unchanged. Reopened reports have no capture for this action. Keep Suite downloads private because they include identities and site evidence. Run `node tests/overview-monthly-evidence.cjs` with Playwright and Chromium to reproduce the browser check.

## Select the window and its runs

Run normal full analysis with an explicit SID map, `--peak-jobs`, and `--job-stc-suites` pointing to a JSON file. In the hosted uploader use the Job/STC Suites file input and check peak jobs. A WLM map is not required.

Use the checked [selection](examples/job-stc-suites-selection.json) as a template. `workbench-job-stc-suites-v1` selects one modeled `cpc`, a nonempty list of its mapped `lpars`, and an `endpoint_local` whole site-local hour, with no UTC offset. The endpoint is the last included hour's start, and does not need to be a product peak. The entire four-hour window must fall within the model. Each Suite needs a distinct name and at least one exact Job/STC member. As in the [existing planning selector](JOB-GROUP-PLAN.md), the complete key is CPC, LPAR, SID, Job/STC name, JES ID (blank if not recorded), and site-local reader start. Each member also needs a nonempty `evidence` note. Different starts represent distinct runs, even if name and JES ID match. A full run key appearing twice is an input error, either within the same Suite or across Suites. The report never uses a wildcard, first-match precedence, or a fallback to the job name.

The report's downloadable normalized selection can be edited and passed back to the same entry point. The original selection digest is in `input-digests.json`. The ZIP has `job-stc-suites.json`, `job-stc-suites.csv`, `job-stc-suites-selection.json` and the HTML page. The CSV distinguishes Suite, member, member-hour, residual run-hour, LPAR/window and LPAR/hour records. Rows at different levels describe overlapping evidence and must not be added together.

## Read counters and the residual

- The existing Job/STC interval engine deduplicates exact SMF 30 subtype 2 and 3 records and apportions intervals that cross an hour or window edge by exact elapsed TOD ticks. Selection membership applies only to captured fragments of that specific run. `CPT + CPS` is available for a Suite only when both timers are valid for all its attributed fragments and every declared run has qualified observed evidence. An entirely absent run stays unobserved. Separate known CPT/CPS subtotals survive partial evidence, and an explicit zero remains numeric. An observed Suite does not prove complete collection or lifetime CPU for a member.
- The RMF 70-1 whole-hour writer corroborates the site-local to UTC relationship and the SMF 30 SID and TOD. If SMF 30 carries system or sysplex identifiers, they must agree with the RMF writer. A missing or contradictory clock or writer leaves the whole affected LPAR-hour in the unverified residual instead of attributing selected fragments in that hour. Incompatible recorded UTC offsets across the four-hour selection preclude combining those clocks. Raw counters remain visible with the reason. A missing timer alone does not erase another known timer.
- Each LPAR and hour shows a same-counter balance. **Captured mapped SMF 30 = Suite-assigned + residual** for the known CPT and CPS quantities. The residual includes identified runs outside every Suite, unidentified runs, and mapped records withheld because their writer or clock is unverified. Open the identified residual run-hours to inspect exact identities. Unmapped intervals cannot be assigned to the selected LPAR and are shown separately. Other mapped CPCs/LPARs remain outside the report. An empty bucket has no observed CPU value. These are partitions of **recorded SMF 30**, not total LPAR CPU, dispatcher overhead, a WLM workload balance or a cost. The gap against all processor activity on the partition remains unknown.

## Reproduce and hand-check

```sh
python examples/make_monthly_job_peak_demo.py /tmp/job-suites
python cost_analyzer.py /tmp/job-suites/contributors-capture.rdw \
  --model /tmp/job-suites/contributors-model.json --map /tmp/job-suites/contributors-map.csv \
  --activity /tmp/job-suites/contributors-activity.csv --peak-jobs \
  --job-stc-suites examples/job-stc-suites-selection.json --out /tmp/job-suites/report.zip
python -m unittest test_job_stc_suites
```

The same native-format synthetic capture used for the [two monthly peaks](MONTHLY-JOB-PEAK-COMPARISON.md) supplies 20:00 through 23:59 on 1 February 2024, CPC-A, in BMC January usage. There is one exact repeat and three apportioned intervals. The validated clock is local UTC+02:00.

| Scope | CPT sec | CPS sec | Combined sec |
|---|---:|---:|---:|
| ALPHA captured | 136 | 28 | 164 |
| Daily batch Suite, ALPHA initial run plus BETA observed zero | 76 | 16 | 92 |
| ALPHA identified residual from the unselected 23:00 restart | 60 | 12 | 72 |
| Spare monitor, SPARE | 0 | 0 | 0 |
| Expected but not observed | — | — | — |

ALPHA's 17:00 reader start yields hour pairs `(16,4)`, `(0,0)`, `(30,6)`, `(30,6)`. The separate restart with the same name and JES ID yields `(60,12)` at 23:00. Mapping that reader start into a separate Suite assigns those 72 recorded seconds exactly once. CPC-B has a different same-named 900/900-second record that contributes neither timer. For the March tie the BETA STC has 27 known CPT and 6 known CPS seconds, one hour without an SMF 30 record and one invalid CPS fragment, so the combined result remains unavailable. Dedicated CLI fixtures also show an unidentified mapped 7/2 seconds and an independently unmapped 11/3 seconds. No vendor result on the same input has been compared.
