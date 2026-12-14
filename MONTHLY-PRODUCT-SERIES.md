# Chart an hourly product and its LPAR contributors

Open **MLC Monthly Summary**, choose a usage month and at least one CPC, then find **Hourly product and LPAR series**. Choose one CPC and product. The chart uses a shared site-local hourly axis and a common MSU scale. Two LPAR lines are initially selected. Use **Show LPAR series** to add or remove them. Click or tap the chart to inspect the nearest hour, or select the exact hour from **Inspect site hour**. Every occurrence of the first and second distinct eligible peaks is individually labeled in the selector.

The raw product line represents the simultaneous hourly mean LAC of all active LPARs for that product, before EXCLUDE89 or imported reductions. If a modeled exclusion affects the scope, the eligible product line shows the candidates used by the Monthly Summary peak table. LPAR lines show active, eligible contributions, not all raw CPC utilization or consumption attributable to the product. The detail shows exact raw and eligible totals and both raw-active and eligible values for each LPAR. Hiding an LPAR affects the chart and legend only. It does not remove the LPAR's evidence or change either total or the ranked peaks. The existing summary CSV follows its own month and CPC selectors. The hourly product CSV remains in Capacity overview and follows that grid's own selection, not the chart checkboxes.

The chart covers the modeled portion of the selected usage month and reports how many site hours that represents. Missing capacity and unknown activity break the lines and are not zero. An inactive LPAR has no contribution point, but a known inactive product total is zero. A measured active zero is plotted and its activity is preserved in the detail. A fully excluded product-hour has no eligible total, but its raw total remains available. These rules do not introduce new imputation or adjustment arithmetic.

## Reproduce on the supplied SMF

```sh
python3 cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw \
  --model examples/evidence-model.json --map examples/synthetic70-map.csv --out report.zip
unzip report.zip -d report
```

Open `report/summary.html`, choose **MLC Monthly Summary** and select CPC-A / DEMO-REGISTERED. At 10:00 on January 10, the chart and detail show 155 MSU with 100 on DEMOA1 and 55 on DEMOA2. Hide DEMOA2 and the chart loses its line, but the total stays 155 and the detail retains 55. With `examples/exclude89-model.json` in place of the evidence model, the raw 155 remains and the eligible total is 55 because DEMOA1 is withheld. On CPC-B / DEMO-DECLARED the raw and eligible totals are observed zero.

The same report can be opened from **Two-CPC example** in [Start.html](Start.html). The browser uploader builds the same panel in its generated summary. The acceptance test adds a missing hour, a full exclusion and a tie fixture with different contributors, and exercises both chart and keyboard-accessible hour selection controls.

```sh
COST_ANALYZER_TEST_BROWSER=/path/to/chromium-launcher python3 -m unittest -v test_monthly_product_series
```

This comparison follows the documented BMC workflow for comparing time series and selecting points. It is based on local synthetic evidence, not same-input validation against a licensed BMC installation. The chart has its own [visible series CSV and PNG downloads](MONTHLY-CHART-EXPORT.md). No cost, cap adjustment, family or multi-CPC calculation is included. [BMC charting area](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Working-with-the-charting-area/)
