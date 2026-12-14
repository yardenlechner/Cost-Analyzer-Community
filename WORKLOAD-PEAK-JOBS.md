# Job/STC evidence by WLM workload in a product window

Open **Job/STC details** on a product row in the Capacity & workloads report. Choose the product's peak or another prepared endpoint, then follow **Filter Job/STC runs by WLM workload**. The workload selector and the LPAR checkboxes above it filter the matched runs and the coverage table. The peak remains the configured product's peak. Filtering the observed workload does not recalculate product utilization, peak, or pricing. BMC's documented workflow selects a product and workload, then shows jobs on selected LPARs over the four hours ending at the selected endpoint. This implementation supports the measured scope and drill-down, not BMC's proprietary job assignment, Top 50 parity, TFP drill-down or cost attribution. [BMC 26.4 workload Job/STC drill-down](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Viewing-Job-STC-Reports-for-workloads/) · [BMC Job/STC measures](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Working-with-the-Job-STC-Report/)

## Run it

Use both `--peak-jobs` and `--workload-rollup` with a normal SID map and the UTC planning bounds required by the [WLM workload roll-up](WORKLOAD-ROLLUP.md). In the hosted Workbench, check the peak jobs and WLM workloads boxes. The optional run-membership file is `--workload-job-map` at the CLI and **Job/STC runs to WLM workload map** in the hosted form. Without the file, workload observations and captured unresolved SMF 30 counters still appear, but no run is assigned to a workload.

Use UTF-8 CSV input with one row per identified run. The full identity is CPC, LPAR, SID, job name, optional JES ID (blank if not recorded), and JES reader-start local timestamp. The CPC/LPAR/SID must agree with the configuration and ordinary SID map. Workload identity is the exact recorded sysplex, policy and workload name. Supply a nonempty source reference in `evidence` for every declaration. Duplicate run keys, even with identical values, are rejected. Repeat names or recycled JES identifiers with different reader timestamps are different runs. A declaration applies to the entire run, not a name pattern, an interval-specific change, or every job sharing a service class.

```csv
cpc,lpar,sid,job,jes_id,reader_start_local,sysplex,policy,workload,evidence
3931-02-0000000000000001,DEMOA1,DM01,BATCH001,JOB00001,2025-01-10T08:00:00,PLEX,POLICY,BATCH,Synthetic scheduler record A1
3931-02-0000000000000001,DEMOA1,DM01,BATCH001,JOB00001,2025-01-10T11:00:00,PLEX,POLICY,ONLINE,Synthetic restart assignment A2
```

## What qualifies and what remains unknown

- The validated product contributors at the selected local endpoint define the LPAR roster for all four local hours. The Job/STC interval engine deduplicates exact records and clips each interval at window and hour boundaries using TOD ticks. A crossing interval's counters are prorated assuming uniform activity within that interval. This is still not evidence that any individual job used the licensed product. [Job/STC interval scope and units](PEAK-JOBS.md)
- A declared workload qualifies for an observed job hour only if a unique WLM UTC hour aligns to the local whole hour on the same CPC, LPAR, and SID. The matched 70-1/72-3 evidence must measure that exact sysplex/policy/workload. Ambiguous, unaligned, missing or unmeasured evidence cannot confirm an assignment. The SMF 30 TOD clock must also agree with that UTC alignment within the local timer's 0.01-second precision.
- Optional SMF 30 subsystem system and sysplex identifiers (SMF30SYN and SMF30SYP) must agree with the WLM writer when present. A malformed subsystem section or any contradictory fragment withholds that run-hour from the workload. If either identifier is absent, the static site SID mapping still asserts that part of the writer identity; use distinct captures if a SID aliases writers. The classification into a workload is always the site declaration, not decoded SMF 30 WLM membership. The file digest is recorded in `input-digests.json`, and the original public `jobs.csv` stays unchanged.
- Matched rows retain separate observed CPT and CPS seconds, converted MSU where the contemporaneous writer rate and both timers qualify, and the observed one-quarter contribution to the four-hour average. A run can have both matched and withheld hours. A real measured zero remains numeric. Missing timers or conversion results stay unavailable, not zero.
- For each LPAR-hour, mapped SMF 30 counters are partitioned into confirmed selected workload, confirmed other workload, and unresolved residual. The residual includes known counters where a run identity or explicit mapping is absent or corroborating evidence is insufficient. It is a same-counter subtotal, not a claim about unobserved processor time. Invalid timers may leave only a known subtotal. Unmapped SIDs and map transitions that cannot be assigned to any selected LPAR are shown separately at window level. The independent WLM GP seconds are not subtracted from the SMF 30 counters. The panel does not compute product CPU or monetary amounts, even when the report's price visibility is enabled elsewhere.

The browser downloads the selected workload and LPAR subset as **jobs CSV** (one row per supported run-hour) and **coverage CSV** (one row per selected LPAR-hour, including those with no linked jobs). The ZIP includes both CSVs across all workload choices for each available product window. See the `workload_jobs` member of the window JSON for export names, identity provenance, hours withheld from partially matched runs and counter sample counts.

## Reproduce the hand check

```sh
python examples/make_workload_peak_jobs.py /tmp/workload-job-fixture
python cost_analyzer.py /tmp/workload-job-fixture/workload-peak-jobs.rdw \
  --model /tmp/workload-job-fixture/config.json --map /tmp/workload-job-fixture/map.csv \
  --peak-jobs --workload-rollup --workload-job-map /tmp/workload-job-fixture/workload-job-map.csv \
  --out /tmp/workload-job-fixture/report.zip
python -m unittest test_workload_peak_jobs
```

The generator extends the checked-in `gp-control.rdw` fixture with a second writer and explicitly declared synthetic runs. **DEMO &lt;REGISTERED&gt;** peaks at **11:00 local** and selects DEMOA1. BATCH shows the 08:00 reader start of BATCH001 plus CROSSJOB. ONLINE shows the started task ONLINE01 plus a separate 11:00 BATCH001 restart with the same JES ID. CROSSJOB's 10:55–11:10 interval has 90 CPT and 30 CPS seconds. The overlap allocates **30 CPT + 10 CPS sec** at 10:00 and **60 CPT + 20 CPS sec** at 11:00. At 0.1 MSU per second these are **4 and 8 MSU**, or **1 and 2 MSU** in the four-hour contribution columns. An exact duplicate does not double them.

At 11:00, BATCH-selected, other, and unresolved CPT/CPS are **60/20, 1,200/0, and 37/3 seconds**, respectively. The known mapped totals are **1,297/23 seconds**. BATCH's independently measured 800 WLM GP seconds are not a denominator or a residual. The 15:00 **B-ONLY** product peak uses DEMOA2 instead. Its mapped BATCH job has three supported zero-MSU hours. At 13:00 the missing service interval makes workload support unknown and withholds the fourth hour. Rebuild without `--workload-job-map` to see the same captured job counters but no job linked to either workload. The Chromium suite and hosted download check also exercise independent WLM and LPAR selection. No licensed vendor result was used.
