# Compare a CPC with several product time series

Open **MLC Monthly Summary**, select a usage month and the included CPCs, then find **Hourly CPC and selected products**. Choose one CPC for the chart and check the product lines to display. The first two are visible to start. You can hide all products and keep the CPC line alone. Click a point or use **Inspect site hour** to see the exact hourly values. Each tied first and second distinct raw CPC peak has its own labeled hour, and the product table marks the corresponding eligible peaks separately.

Each complete CPC hour sums its raw LPAR mean LAC values once. Product lines independently show raw R4HA for active LPARs. When a modeled EXCLUDE89 rule affects a product in the displayed window, it also gets an eligible line that follows the product peak scope. Products can share an LPAR, so the plot neither stacks product lines nor uses them to calculate the CPC total. Toggling a line changes the plot and legend, not the hourly readings, peak rankings or existing summary CSV. The separate **Hourly product and LPAR series** panel remains available for individual LPAR contributions. [LPAR detail](MONTHLY-PRODUCT-SERIES.md)

The chart follows the selected usage month's site-clock window and identifies how many hours fall inside the model. An incomplete CPC measurement leaves a gap. Unknown activity on one product can leave that product blank even when the CPC and another product still have measured values. A fully excluded product keeps its raw value but has no eligible value. Known inactivity and a measured zero both display a numeric zero, with different statuses. None of the lines include imported reductions or predict a charge.

## Reproduce with the supplied SMF

```sh
python3 cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw \
  --model examples/evidence-model.json --map examples/synthetic70-map.csv --out report.zip
unzip report.zip -d report
```

Open `report/summary.html` and inspect CPC-A at 10:00 on January 10, 2025.

| Series | Observed MSU | Scope |
|---|---:|---|
| Raw CPC total | 155 | DEMOA1 (100) and DEMOA2 (55), each once |
| DEMO-REGISTERED | 155 | Active on both LPARs |
| DEMO-DECLARED | 100 | Active on DEMOA1, also used by DEMO-REGISTERED |

Hide either or both products and the raw CPC line stays at 155. The **Two-CPC example** in [Start.html](Start.html) opens the same report view. The acceptance also exercises a separate native-record fixture across the BMC day-two boundary. It checks tied peaks, a missing CPC hour, one unknown product with another still known, a true zero, and full and partial exclusions. At a tied raw CPC peak, 155 remains raw and the registered product's eligible value is 65. At a fully excluded hour in the next month, its raw 40 is still visible and eligible is blank. [Browser acceptance](test_monthly_cpc_product_series.py)

The feature follows the public workflow for inspecting several product series together at CPC level. The synthetic captures test this implementation, not a same-input run in a licensed BMC installation. Separate chart downloads, multi-CPC combining and licensed charges are outside this slice. [BMC Monthly Summary drill-down](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/) · [BMC charting area](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Working-with-the-charting-area/)

Use the chart’s own [visible series CSV and PNG downloads](MONTHLY-CHART-EXPORT.md) to save the selected lines.
