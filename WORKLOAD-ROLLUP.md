# Cross-LPAR WLM workloads

Use this report to see how much a named WLM workload contributed on each configured LPAR on one CPC in the same UTC hour. The report keeps an unexplained or missing contribution visible beside the known subtotal. This workflow is inspired by the BMC Workload Views interval breakdown across listed LPARs. The Workbench does not reproduce BMC's MLC-product or TFP-solution scope, R4HA peak allocation, or proprietary workload derivation. [BMC Workload Views](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm2401/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Viewing-aggregated-workloads-across-LPARs/)

## Reproduce the report

```sh
python examples/make_workload_rollup.py /tmp/workload-example
python cost_analyzer.py /tmp/workload-example/workload-rollup.rdw \
    --model /tmp/workload-example/config.json --map /tmp/workload-example/map.csv \
    --workload-rollup --out /tmp/workload-example/report.zip
```

Open **Cross-LPAR workloads** in the capacity overview. In the hosted browser, upload the binary and model (and the optional SID map) and select the cross-LPAR WLM option in full analysis. The assembled `Start.html` includes the same example and selector for offline viewing. To connect this evidence to product peak windows with a run-membership map, see the [workload Job/STC drill-down](WORKLOAD-PEAK-JOBS.md).

The model's `cpcs` is the expected LPAR roster. `planning_bounds_utc.start` and `end` must identify increasing whole UTC hours. The end is exclusive. This is separate from `--derive-profiles`. The roll-up alone accepts incomplete member evidence and reports it. The planning profile option still requires complete matching capture. If both are selected, incomplete input can still stop the planning report.

## What contributes

- Same CPC and exact whole UTC hour. Subtract the recorded GMT-to-local offset from each local start to obtain UTC rather than assuming two writer-local hours coincide. The writer-local clock is shown only when it aligns to one hour, with any touched local-hour candidates shown separately.
- Each member's RMF 70-1 and 72-3 observations must pair by sysplex, system, SID, writer partition number, UTC start and actual elapsed duration. A whole hour must have no gaps, overlaps, duplicate source evidence or unresolved writer identity. The WLM policy and the observed service-period directory must be stable within that hour. The directory is validated against its declared count and consecutive period identifiers.
- One axis only. The selector uses the recorded sysplex, policy and WLM workload name. A WLM workload can include several service classes. Equal recorded labels do not verify the same policy revision or business classification. Ordinary and tenant report classes, standalone service-class totals, Importance, Suites, subsystem activity and dispatch are not added. When a supplied SID map aliases distinct observed writer identities, the affected SID is withheld across the selected analysis range. [IBM WLM terminology](https://www.ibm.com/docs/en/cics-ts/6.x?topic=manager-terms-used-in-zos-workload-management)
- GP seconds use the existing documented WLM conversion. The subtotal in million SU multiplies each interval's GP seconds by that writer's matching 70-1 software rate before addition. Values are rounded to nine decimal places for export/display after accumulation. Do not interpret them as a bill, R4HA, or whole-LPAR utilization. This conversion removes zIIP and zAAP execution. The reader does not detect zCBP execution. Captures with zCBP execution are outside this calculation's supported scope. [Attribution field definitions](ATTRIBUTION.md#calculation)
- A numeric zero requires available resource-consumption evidence (`R723CADF`) for every observed period of that member's selected workload in the paired hour. Missing periods, an absent workload label, or no writer capture are not zero. Stable observed periods cannot prove a vendor report or a complete WLM roster. The known subtotal and measured-member count describe the received evidence only. [IBM 72-3 period fields](https://www.ibm.com/docs/en/zos/3.1.0?topic=activity-servicereport-class-period-data-section)

The ZIP's `workload-rollup.json` contains `cpcs[]`, each with the full `expected_lpars`, `workloads[]`, and `hours[]`. Each hour provides `lpars` (status, writer, local clock and pair count) and `observations` keyed by the zero-based index in `workloads[]`. An observation contains the measured-member count, known GP seconds and million SU subtotals, and a sparse map of contributions by LPAR. A missing contribution key is unknown. An explicit `null` contribution identifies a received workload with an unmeasured period. When a scope/hour has no measured contribution for a selected workload, the subtotal is unknown. No report-class or product values share these totals.

## Evidence

The case is reconstructed reproducibly from the checked-in `examples/gp-control.rdw`, retaining the original records for the first writer and constructing the second writer's independently calculated test measurements. At 08:00 UTC, `BATCH · POLICY · PLEX` adds four quarters of 200 GP seconds on DEMOA1 and four quarters of 25 seconds on DEMOA2. Their rates produce 80 and 1.5 million SU, giving 900 seconds and 81.5 million SU. At 09:00 UTC a missing service quarter on DEMOA2 leaves a known subtotal of 800 seconds and 80 million SU from DEMOA1 only. At 10:00 UTC both writers measure zero. Other hours discriminate a policy mismatch, an entirely unobserved member hour and a raw zero that lacks measurement evidence.

```sh
python -m unittest test_workload_rollup -v
COST_ANALYZER_ROLLUP_CHROMIUM=/usr/bin/chromium node tests/workload-rollup-hosted.cjs
```
