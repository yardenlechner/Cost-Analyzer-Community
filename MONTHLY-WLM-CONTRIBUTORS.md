# Compare captured WLM work at two monthly product peaks

The BMC Top Contributors workflow compares product usage across periods and can show a workload under its CPC and LPAR. Actual cost and cost change are not calculated for workloads or LPARs. Workbench compares the **captured GP seconds at two selected raw product peak occurrences**, without estimating a workload's R4HA, product consumption or cost. [BMC 26.4 Top Contributors Report](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Quadrant-charts/Contract-Summary-quadrant/Accessing-the-Top-Contributors-Report/)

## Select two actual occurrences

Pass `--monthly-wlm-contributors selection.json` with the model, an explicit SID map and the ordinary SMF capture. If your model needs a separate product-activity file, supply it as usual. In hosted Workbench, upload the selection under Full analysis and open **Monthly WLM workload contributors** from Capacity. The report does not require prices, derived planning profiles or a job drill-down.

```json
{
  "schema": "workbench-monthly-wlm-contributors-v1",
  "cpc": "CPC-A",
  "product": "DEMO-PRODUCT",
  "reference_usage_month": "2024-01",
  "compared_usage_month": "2024-02",
  "reference_peak_hour": "2024-02-01T22:00:00",
  "compared_peak_hour": "2024-02-02T00:00:00"
}
```

The two labels are the model's usage months (calendar or BMC day-two), not mapped billing labels. Each occurrence is the **site-local start of the endpoint hour** of an ordinary raw first peak at the chosen CPC, not a second distinct peak or a reduced peak. Omit the occurrence fields to use the earliest tied hour. If you supply an hour, it must exactly match an actual tying occurrence. The HTML lists the tied occurrences and lets you download an alternate selection to rerun against the same model and capture. It does not display alternate numbers without rebuilding. Each audited window includes the endpoint and the three preceding site hours, even across a usage-month boundary.

## Read the evidence and limits

- The eligible roster at the product peak defines the window's possible contributors. Eligibility is rechecked in each prior hour. An endpoint outsider is not counted and is not asserted to have been inactive earlier. Known inactive and EXCLUDE89-excluded cells are distinguished from unresolved scope.
- Workload values sum GP seconds for matched RMF 72-3 service-class periods by recorded sysplex, policy and workload name. UTC start, native site-local start, writer and interval must agree across 70-1/72-3. Intervals must cover a whole hour. Missing intervals, duplicate readings, unmeasured workload periods, inconsistent service definitions or contradictory clocks do not become zero. Ordinary and tenant report classes are excluded from the sum. A 70-1 hardware conversion factor is not used to measure GP seconds.
- Known subtotals remain visible separately, including when the total is unavailable. A zero workload reading is known only when every required cell recorded it. A name absent from a required cell is not an inferred zero. Shares use captured service-class GP seconds only, not the whole partition, the product's raw peak or the difference from dispatch. Zero denominators leave shares blank. Exact rational GP values are retained in JSON; decimal diagrams and CSV round to nine places.
- A signed change or rank move requires complete ordinary raw month coverage for both selections, matched and rankable workload coverage, the same eligible LPARs and per-relative-hour scopes, compatible WLM service rosters and no affirmative native or clock contradiction. Independent fully covered windows can still have valid own totals and ranks when their months or comparison aren't complete. Rank is by captured GP seconds with equal results at a shared rank. Positive rank move means a better rank in the compared window. Matching labels are not proof of unchanged WLM policy revisions or business criteria.

Use the workload selector to display and export one workload or all rows. The archive CSV contains all recorded workload rows for the audited pair and its period and occurrence context. The structured audit JSON includes individual LPAR-hour evidence, eligibility, clock status and unavailable peak information even if there are no workload rows. The input digest refers to the original uploaded selection JSON, not the saved audited selection with resolved endpoint defaults.

## Reproduce the hand oracle

```sh
python examples/make_monthly_wlm_contributors_demo.py /tmp/monthly-wlm
python cost_analyzer.py /tmp/monthly-wlm/monthly-wlm-capture.rdw \
  --model /tmp/monthly-wlm/contributors-model.json --map /tmp/monthly-wlm/contributors-map.csv \
  --activity /tmp/monthly-wlm/contributors-activity.csv \
  --monthly-wlm-contributors examples/monthly-wlm-selection.json --out /tmp/monthly-wlm/audit.zip
```

The complete synthetic BMC months reach ordinary raw product peaks of 100 MSU in January and 120 in February, two tied occurrences in each. At the default endpoints, BATCH falls from 120 to 48 GP seconds and ONLINE rises from 48 to 120, while the ZERO workload records zero in both. SPARE is excluded from the CLI fixture. Choosing January's later tie gives 84 seconds each for BATCH and ONLINE with the same raw peak. A missing 72 interval leaves the raw peak alone but makes comparative GP changes unavailable. The portable demo uses the same raw Capacity fixture with SPARE included at measured zero workload. These are invented measurements in native layouts, not licensed BMC contributor values. [CLI tests](test_monthly_wlm_contributors.py)
