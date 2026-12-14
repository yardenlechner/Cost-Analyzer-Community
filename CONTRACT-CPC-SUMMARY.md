# Contract CPC summary

Open **Contract CPC summary** from the Capacity report, or from **Contract and consumption** when that report is also enabled. In Workbench's full analysis, check **CPC summary by billing month** and optionally upload **CPC peak projections by billing month**. In the CLI, use `--contract-cpc-summary` with optional `--cpc-peak-projections`. A priced contract configuration is not required. The report shows usage for selected billing months. Billing requires additional evidence.

BMC's Contract CPC Summary charts each CPC separately and lets an operator select which CPCs to view. Here each selected CPC has a separate chart with a shared vertical scale. Choose individual CPCs or use **Select all** and **Clear all**. Click a plotted point to focus its evidence row or read the listed local and UTC peak hours. The view has an exact selected-CPC CSV and an all-CPC CSV. The ZIP also contains `contract-cpc-summary.json` and the all-CPC CSV. It never adds the separate maxima of several CPCs. [BMC 26.4 Contract CPC Summary](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Quadrant-charts/Cost-Efficiency-Rating-quadrant/Accessing-and-working-with-the-Contract-CPC-Summary-chart/)

## Peak and coverage

The raw peak is the highest same-UTC-hour sum of validated writer `SMF70LAC` hourly means for one fixed, model-declared CPC roster. LAC is already rolling. The report neither rolls it again nor adds individual LPAR peaks. It uses the same denominator and evidence gates as [Monthly usage efficiency](MONTHLY-USAGE-EFFICIENCY.md). Each writer needs its nominal slots (interval duration strictly less than one second from nominal), native CPC and PR/SM partition identity, and compatible clock evidence. A complete peak does not require supported effective dispatch. No caps, reductions, EXCLUDE89, licensed meters or charges are applied.

Calendar months are the default. For BMC usage months, the local window runs from day 2 at 00:00 to the next month’s day 2 at 00:00 exclusive. The existing model's `billing_months` explicitly maps usage month to billing month without changing the usage window. Duplicate usage keys or multiple usages targeting the same billing month fail the opt-in analysis. A mapping may label future windows outside the capture. Observations from usage months without a mapping remain in the audit table and download, never on the billing trend.

A partial sample maximum summarizes only the observed concurrent hours when scope is otherwise verified. It is not plotted as a billing-month peak. Unknown or unverified observations are not zero and receive no observed point. Verified zero receives a point. Billing labels are chronological and only explicitly mapped labels are shown. The line breaks at missing or incomplete measurements, skipped billing months, or a change of verified physical CPC under the same model alias.

## Supplied projections

The optional UTF-8 CSV has exactly these columns:

```csv
cpc,usage_month,billing_month,projected_peak_r4ha_msu_per_hour
CPC-A,2024-01,2024-04,111
CPC-B,2024-01,2024-04,0
```

The CPC must be configured and the usage/billing pair must match the model mapping. Submit at most one nonnegative plain-decimal MSU/h value per CPC and billing month. Omit rows without a projection. Zero is a supplied value, not an omission. A supplied projection may coexist with an observation or stand alone during future or incomplete capture. It is plotted and exported separately, never substituted for measured usage. The Workbench does not infer, train, validate, or price these projections. The optional input's SHA-256 is reported in the archive.

## Reproduce

```sh
python examples/make_contract_cpc_summary_demo.py /tmp/cpc-summary
python cost_analyzer.py /tmp/cpc-summary/cpc-trend.rdw --model /tmp/cpc-summary/cpc-trend.json \
  --map /tmp/cpc-summary/cpc-trend.csv --contract-cpc-summary \
  --cpc-peak-projections examples/demo-cpc-peak-projections.csv --out /tmp/cpc-summary/report.zip
```

Open `Start.html#contract-cpc-contract-cpc-summary` to explore the same example. For billing April (BMC usage January), CPC-A observes 100 MSU/h on February 1 at 23:00 local and CPC-B observes 125 on January 3 at 12:00 local. CPC-C independently reports zero. The first two CPCs have supplied projections of 111 and zero for that billing month. Billing June has no observed hours and can display only explicitly supplied projections. The raw input deliberately cannot establish effective GP dispatch, which does not invalidate the observed raw peaks.

The generator's `--variant gap` drops an hour at CPC-A's February peak. Billing May then has a labelled partial maximum of 37 MSU/h, no observed point and the still-separate supplied value 42.5. `--variant clock` gives contradictory writer clocks. `--variant move` changes CPC-A's verified native identity between months. `--variant unmapped` leaves February without a billing label. In that case, omit the projection file or remove its February entry, since unmapped projections are refused.
