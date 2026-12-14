# Hourly MSU vs R4HA

For the opt-in same-roster monthly comparison, see [Monthly usage efficiency](MONTHLY-USAGE-EFFICIENCY.md). It uses measured dispatch volume rather than averaging the hourly chart rates.

Open **Hourly MSU vs R4HA** from the ordinary modeled capacity report (`summary.html`). Choose a CPC and LPAR, or add a product context to see only hours when that product is known active on the selected LPAR. The values are still LPAR-wide. Product activity that is inactive or unresolved leaves both product-context chart points blank. A missing observation on a different LPAR does not prevent comparing the selected LPAR.

The chart and table show the same hours. A blank means missing, unsupported, or outside the selected product context, not measured zero. The raw R4HA can remain visible when the aligned hourly dispatch estimate is unavailable. The archive also includes `hourly-msu.json` with the hour keys, units, activity evidence and reasons.

## What the two curves mean

- **Estimated hourly GP consumption (MSU/h).** For each validated RMF 70-1 interval, multiply the writer partition's effective dispatch seconds on supported shared general-purpose CPs (`SMF70EDT`) by `16 × SMF70CPA_scaling_factor / SMF70CPA_actual`. Sum the resulting million service units, then divide by the total measured duration in hours to get the rate normalized to one hour. Specialty dispatch and partition-management time are excluded. No 72-3 subset is substituted for the total estimate. This is a dispatch-derived estimate, not a direct billed or product-specific utilization figure.
- **Raw R4HA (MSU/h).** Take the arithmetic mean of the writer's `SMF70LAC` samples from the same nominal hour. Each sample is already a rolling measurement. This is the same raw mean as the capacity report when the observations align. It is not averaged over four more hours. Mobile reductions, cap adjustments and license-specific rules are not applied.

The model defines a fixed interval grid and one unambiguous site-local clock. The equivalent UTC start comes from the signed writer offset and can be at a nonzero UTC minute. The hour must contain every scheduled interval and the durations must pass the existing nominal-grid check (within one second per interval). The dispatch estimate uses the measured duration, not an extra inferred sample in a sub-second gap. A writer clock or identity conflict, contradictory duplicate, or skipped measurement leaves the comparison unresolved. Both hours are withheld when their observed intervals overlap in UTC for the same LPAR, including when one of the modeled hours has missing intervals or mixed writer offsets. Unsupported processor configurations, inconsistent dispatch fields or an unusable conversion factor can withhold the estimate even when the raw rolling values align. Identical relevant interval observations are counted only once. The comparison does not resolve site clock ambiguity, shared SIDs across separate identity domains or out-of-grid captures.

BMC 26.4 presents **Average Hourly MSU** alongside **Actual LPAR R4HA MSU** after drilling from a product to an LPAR. Its Actual LPAR R4HA may include applicable Mobile reductions. This report covers a narrower, raw comparison. Defined Capacity overlays, adjusted curves and verified matching BMC values are not part of this view. [BMC comparison documentation](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Comparing-average-hourly-MSUs-to-the-R4HA/)

[IBM RMF CPU control fields](https://www.ibm.com/docs/en/zos/3.1.0?topic=s1cpia-cpu-control-section) · [IBM PR/SM logical processor fields](https://www.ibm.com/docs/en/zos/3.1.0?topic=s1cpia-prsm-logical-processor-data-section) · [IBM on reported rolling samples, pages 2–3](https://www.ibm.com/support/pages/system/files/inline-files/Are_You_Using_the_Right_4-Hour_Rolling_Average%3F.pdf#page=2) · [IBM software service conversion, page 9](https://www.ibm.com/support/pages/system/files/inline-files/TailoredFit_and_SCLC_NewApp.pdf#page=9)

## Reproduce the evidence

```sh
python3 cost_analyzer.py examples/gp-control.rdw --model examples/committee-model.json --map examples/committee-job-map.csv --out hourly.zip
python3 -m unittest -v test_hourly_msu
```

The synthetic capture supplies eight site hours on DEMOA1, with seven supported pairs and a dedicated-CP case where the estimate is withheld. At 11:00 local (09:00 UTC), four 300-second dispatch counters at 16/160 produce 120 MSU/h, while the recorded rolling samples average 68.75. At 12:00 local (10:00 UTC), four 25-second dispatch counters yield 10 MSU/h, while the rolling samples average 75. The acceptance test also changes a single quarter's service rate, removes a quarter, changes a writer offset within an hour and then across two hours, and introduces matching and conflicting duplicates. A browser test, enabled by `COST_ANALYZER_TEST_BROWSER`, follows the normal report link and exercises both product and LPAR scope changes.
