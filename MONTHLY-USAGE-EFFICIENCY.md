# Monthly usage efficiency

For a billing-labeled trend of the raw R4HA denominator and separately supplied projections, see [Contract CPC summary](CONTRACT-CPC-SUMMARY.md).

Open **Monthly usage efficiency** in the Capacity report. In the full browser analysis, check **Monthly usage-to-R4HA ratio** before running the analysis. In the CLI, pass `--monthly-usage-efficiency`. `Start.html#usage-efficiency-monthly-usage-efficiency` demonstrates a deliberately partial period. The report offers the same CSV as the report ZIP. The ZIP's JSON also records tied peak hours and per-writer hourly evidence.

BMC describes average MSU Used divided by peak R4HA as a contract optimization indicator, with actual and projected values by billing month. The Workbench compares **local observed usage on one CPC**, not that contract series. It makes no statement about savings, optimization, projected use, product usage, or a bill. A billing label appears only for an explicit `billing_months` entry. That label does not change dates, measurements, or coverage. [BMC 26.4 Ratio chart](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Quadrant-charts/Cost-Efficiency-Rating-quadrant/Accessing-the-Average-MSU-Used-to-Peak-R4HA-Ratio-chart/)

## What is measured

- Each model-declared CPC is separate. Its configured LPAR roster is fixed within the report, not inferred from captured data or filtered by licensing. Writer timestamps must share one consistent site-to-UTC offset per usage month. Native RMF physical CPC and PR/SM partition evidence must agree within the roster. An LPAR may have a different site alias, but conflicting or duplicate native identities withhold the scope. The report does not repair daylight-saving changes or infer that an unobserved LPAR was idle.
- The numerator sums measured shared GP effective dispatch from accepted RMF 70-1 slots using their physical CPU adjustment factors. It divides exact measured MSU by the nominal number of usage hours. That is distinct from averaging normalized hourly rates. A 59:59.500 slot accepted as nominally hourly contributes its measured quantity only, never a guessed extra half-second. A zero or unavailable effective counter that the decoder cannot verify is not replaced with zero.
- For each eligible writer, the denominator uses the validated hourly mean of its already rolling raw `SMF70LAC`. It sums the roster's values at the **same UTC hour** and takes the largest simultaneous sum in the selected site-local period. It neither adds separate LPAR maxima nor rolls a second four-hour average. There are no reductions, EXCLUDE89, Mobile, caps, or licensed adjustments. A supported zero LAC is a real observation. A peak of zero has no defined ratio. Ratios above 1 are kept as diagnostic evidence from independent metering bases, not interpreted as a target.
- Both measures require every scheduled slot (interval length must differ from nominal by strictly less than one second), unique matching writer evidence, and clock coverage. Monthly figures use the full Calendar window (default) or BMC usage window (day 2 at 00:00 through next month day 2 at 00:00 exclusive). Missing/outside-model hours prevent a full-month ratio. When only a subset of hours has both complete measures, the separately labeled paired sample uses just those common hours, including for its denominator. It does not fill gaps or represent the full month. If scope evidence conflicts, even that sample is withheld. A repeating exact result is written as a fraction.

## Reproduce

```sh
python examples/make_monthly_usage_efficiency_demo.py /tmp/efficiency-example
python cost_analyzer.py /tmp/efficiency-example/efficiency.rdw \
  --model /tmp/efficiency-example/efficiency.json --map /tmp/efficiency-example/efficiency.csv \
  --monthly-usage-efficiency --out /tmp/efficiency-example/report.zip
```

The generated 2024 leap-year capture has two modeled CPCs covering two complete BMC usage months. CPC-A's 744-hour January averages 40 MSU/h and peaks at 100 MSU/h (90 + 10), for a ratio of 0.4. Its February 1 local hour at 23:00 is included in January even though the site explicitly mapped billing to April. One hour earlier the second writer reaches its own peak (80 MSU/h), which does not coincide with the first writer's peak. The first hour of BMC February begins on February 2 and sets the new peak of 40 MSU/h. February averages 60 MSU/h over 696 hours, for a diagnostic ratio of 1.5 without any billing label. CPC-B has positive measured dispatch and zero raw peak in both months, so its ratios are undefined.

Generate inputs again with `--gap` to remove the second writer at the February peak. This leaves 695 paired hours, no full February ratio for CPC-A, and a paired-only peak and ratio of 37 MSU/h and 60/37. Use `--short` for the portable demo's four modeled hours. Zero observed raw LAC does not establish effective dispatch.
