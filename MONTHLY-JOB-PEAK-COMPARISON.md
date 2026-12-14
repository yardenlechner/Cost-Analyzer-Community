# Monthly Job/STC peak window comparison

Compare recorded processor time on one CPC and product in two usage months. In the normal report ZIP or hosted Workbench, open **MLC Monthly Summary → Monthly Job/STC peak window comparison**. The ordinary **Jobs in peak window** index and matching product’s **Job/STC details** also link to the comparison. The portable example is `Start.html#monthly-job-peak-comparison`.

The [BMC 26.4 Job/STC report](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Working-with-the-Job-STC-Report/) documents four-hour interval selection, measured CPU and identifiable job rows. This Workbench report compares two such local measurement windows. It does not reproduce a BMC cross-month report, vendor measured coverage, product CPU, MSU attribution, cost, or WLM membership.

## Select two peaks

1. Use the normal model, an explicit SID map, and `--peak-jobs`. Pass a selection with `--monthly-job-peak-comparison`. In the hosted uploader use the new monthly Job/STC selection file field and check the peak-jobs box. A separate WLM mapping is not required.
2. Use the checked-in [selection example](examples/monthly-job-peak-selection.json) as a template. Set one exact modeled `cpc` and `product`, plus distinct `reference_usage_month` and `compared_usage_month` values. The usage period follows the model, not the billing label. Optional `reference_peak_hour` and `compared_peak_hour` select exact site-local tied maxima. Omission defaults to the first observed maximum on each side. A nonpeak cannot be substituted.
3. To revise an already generated report, open **Choose a different tied peak**, select the occurrence, download the revised selection, and rerun with that JSON. Selecting a tie doesn't change the current results until the input is rerun. The report also offers the exact resolved selection, the evidence CSV and the structured JSON in the ZIP.

## Read the comparison

- The ordinary monthly LAC peak establishes the endpoint, not the Job/STC CPU measure. At that endpoint, eligible product LPARs define the same four-hour trailing scope as the normal Job/STC report. The whole selected hour is included. Earlier hours need not have the same product presence. They can fall in the preceding usage month, so each window has explicit start, exclusive end, and separate peak and billing labels. When EXCLUDE89 is enabled, the peak uses the same eligible basis as Monthly Summary even if no rule changes this particular peak. An MVM version row is not a family result.
- The report uses observed SMF 30 subtype 2 and 3 CPT and CPS timer seconds. It deduplicates exact fragments, then apportions clipped or crossing intervals by elapsed TOD within each hour. Only mapped selected CPC/LPAR rows enter its totals. A run is identified by CPC, LPAR, SID, name, JES ID when present, and local reader start. Recycled identifiers are shown separately, and no runs are matched by name or as the same execution across the two windows. Identified run-hours are shown independently. Mapped records without a run identity can still contribute to the measured LPAR totals and are audited separately.
- A numeric zero is a timer observation. No observed accounting interval leaves the cell unavailable, and a missing timer does not become zero. Separate CPT and CPS columns can show known subtotals while `CPT + CPS` is withheld if a timer is missing. An observed complete-timer cell does not prove continuous SMF monitoring or the capture of all work. No absent run or portion of the interval is imputed.
- Changes are compared minus reference, by LPAR. Both peak usage months must be rankable, the four-hour windows must be modeled and nonoverlapping in local time and UTC, and the endpoint LPAR sets must match. Affirmative native CPC/partition/clock conflicts or unassignable intervals withhold the change. SMF 30 SID and its absolute TOD alignment must agree with each partition-hour's unique RMF writer. SMF 30 system and sysplex are corroborated when recorded. Stable writer identity and supported CPT/CPS observations in **all four** partition-hours on each side are required for that partition's change. Incomplete timer observations on one LPAR don't erase adequately supported observations on another. If physical identity is unrecorded, the ordinary model CPC/LPAR aliases still apply. The available observations remain visible when changes are not comparable.

## Reproduce the hand check

```sh
python examples/make_monthly_job_peak_demo.py /tmp/monthly-jobs
python cost_analyzer.py /tmp/monthly-jobs/contributors-capture.rdw \
  --model /tmp/monthly-jobs/contributors-model.json --map /tmp/monthly-jobs/contributors-map.csv \
  --activity /tmp/monthly-jobs/contributors-activity.csv --peak-jobs \
  --monthly-job-peak-comparison examples/monthly-job-peak-selection.json --out /tmp/monthly-jobs/report.zip
python -m unittest test_monthly_job_peak_comparison
```

The generator extends the existing native-format synthetic RMF 70-1 January and leap-February **BMC day-two** fixture with 32 synthetic SMF 30 records, including one exact duplicate. CPC-A's 100-MSU January peak ties at February 1 22:00 and 23:00 local. Its 120-MSU February peak ties at February 2 00:00 and March 1 23:00. The supplied selection picks the two 23:00 ties, one in each usage month. Both measured windows therefore start at 20:00 local. The RMF writer clock is UTC+02:00.

| Detail | Reference CPT/CPS sec | Compared CPT/CPS sec | Result |
|---|---:|---:|---|
| ALPHA | 136 / 28 | 68 / 10 | 164 to 78 combined seconds, a change of −86 |
| BETA | 0 / 0 | 27 / 6 known | Compared 21:00 has no SMF 30 record. Its 22:00 has two CPT observations but only one CPS observation. Combined total and all changes are unavailable. |
| SPARE | 0 / 0 | 0 / 0 | Both timers explicitly measure zero throughout. The change is zero. |

ALPHA's January `(CPT, CPS)` by hour is `(16,4)`, `(0,0)`, `(30,6)`, `(90,18)`. The 19:50–20:10 record contributes half of its 12/4 seconds, the 22:45–23:15 record contributes half of its 60/12 seconds to each of two hours (duplicate ignored), and the 23:30–00:30 record contributes half of its 80/16 seconds before the exclusive bound. The 23:00 hour also has an independent 20/4 record. The compared hours contribute `(8,1)`, `(10,2)`, `(20,3)`, `(30,4)`. Both months recycle `SAMENAME / JOB00001` with multiple reader starts. The same-named CPC-B record contributes neither of its 900-second timers to CPC-A. Selecting the 22:00 January tie instead gives 52/12 reference seconds and a combined change of +14 if the March 1 tie remains selected. Omitting both explicit endpoints selects two overlapping four-hour windows and withholds all changes.

Use `--variant gap`, `--variant machine`, or `--variant job-clock` on the fixture generator to break the usage coverage, native physical scope, or SMF 30 TOD corroboration. Browser acceptance drives the hosted advanced form through local Python, checks the Monthly Summary link and tie replay, compares the download bytes with the CLI, and opens the network-disabled portable demo. No same-input licensed vendor results are available.
