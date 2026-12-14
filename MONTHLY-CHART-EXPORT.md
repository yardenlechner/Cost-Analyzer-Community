# Export visible hourly chart series

In **MLC Monthly Summary**, choose the usage month and CPC, then use either **Hourly CPC and selected products** or **Hourly product and LPAR series**. Choose which lines to show and click **Export visible series CSV** or **Save chart PNG** under that chart. This works in a normal CLI report’s `summary.html`, in the hosted Workbench’s full analysis, and in the offline **Two-CPC example**. The existing summary CSV, PDF, peak distribution images and Capacity overview hourly CSV keep their own scopes.

The CSV contains only the visible series, in legend order within each modeled site-local hour. It records the usage month and full calendar or BMC usage bounds, the CPC and applicable chart product, each series’ kind and identifiers, exact `value_msu`, and a `state`. A blank means the line has no point. Missing capacity, unknown activity and exclusion are distinct, and an actual zero is written as zero. An excluded product can retain its raw total while the eligible line is blank. A hidden contributor or product never changes the CPC or product total that stays on the chart.

`hour_local` and `value_msu` are canonical and do not change with **Reporting format**. `hour_display` and `value_display` preserve the selected presentation without time-zone conversion or numeric rounding. The CSV is UTF-8 with a BOM, and potentially formula-like labels are neutralized for spreadsheets. Labels, not file paths or formulas, are exported.

The PNG is a raster of the current chart, including the inspection cursor, the visible legend and the selected usage scope. It contains no hidden lines, report pricing, or browser interface. It can be opened outside the Workbench.

## Reproduce a short BMC boundary

```sh
python3 examples/make_monthly_chart_export_demo.py /tmp/chart-export-demo
python3 cost_analyzer.py /tmp/chart-export-demo/chart-export.rdw \
  --model /tmp/chart-export-demo/chart-export.json --map /tmp/chart-export-demo/chart-export.map.csv \
  --activity /tmp/chart-export-demo/chart-export.activity.csv --out /tmp/chart-export-demo/report.zip
unzip /tmp/chart-export-demo/report.zip -d /tmp/chart-export-demo/report
```

Choose **February 2025**, **CPC-A**, and the product named `=R&D "Équipe", DB2`. February 2 at 00:00 has **155.25 MSU** raw, **55 MSU** eligible and a withheld LPAR. At 01:00, the product’s raw **145 MSU** remains while the eligible value is blank. At 02:00 capacity is missing, and at 03:00 both active LPARs measure zero. At 04:00 the total **1230.25 MSU** displays as **1 230,25** in `fr-FR`. February 1 at 23:00 belongs to the January BMC usage month and is not in this export.

In the CPC chart, hide the first product and keep **OVERLAP**. At 00:00 the raw CPC remains **155.25 MSU** and OVERLAP remains **100.25 MSU**. The data and raster reflect only the retained lines. The evidence compares the Workbench display and exports, not a BMC file byte for byte or a vendor bill. This implements PNG, not the other image formats offered by BMC. [BMC chart actions](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Working-with-the-charting-area/) · [CLI, hosted, and offline Chromium acceptance](tests/monthly-chart-export-hosted.cjs)
