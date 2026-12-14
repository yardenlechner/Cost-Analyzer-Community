# Monthly product peak contributors

In the normal report ZIP, open `summary.html`, choose **MLC Monthly Summary**, then **Compare product peak contributors**. The Workbench full analysis shows the same panel and download. The selected CPC must be included in the monthly summary's **Included CPCs**. Choose one CPC and product, a compared usage month, and a reference usage month. The earliest observed maximum in each month is initially selected. Choose another tied hour to see its own LPAR distribution without adding or averaging ties.

The LPAR value is measured mean RMF 70-1 LAC in MSU for that hour, included in the ordinary monthly product peak according to known activity and modeled EXCLUDE89. The values are gross before optional imported reductions. A standalone MVM version is not a family result. Equal values get equal competition ranks (1, 1, 3). MSU change is compared minus reference. Rank move is reference rank minus compared rank, so a positive number means moving toward rank 1. The CSV uses canonical dates, signed numeric values and the same selected rows as the report, even if the UI uses a localized display.

A change is shown only if both whole **usage windows** have enough ordinary evidence to rank their peaks (explicitly fully excluded hours are counted separately), both selected peak hours have the identical nonempty set of eligible LPARs, and native evidence does not contradict the model's CPC/LPAR aliases or site-local clock. Keep a known measured zero separate from known inactive or excluded participation. A missing hour can move the peak, so a partial selection can show observed candidates and individual side ranks, but does not publish a month-to-month change. When modeled aliases lack complete native evidence, the report explicitly identifies the alias assumption. Contradictory native machine, partition or name evidence, overlapping writer UTC windows, or contradictory writer offsets at the same site-local hour withhold change. Different coherent site offsets in distinct months do not make the selected local peaks simultaneous or invalidate their comparison.

CPCs are compared individually. Independent CPC peaks are never summed. Usage window dates follow the model's Calendar or BMC day-two basis and billing labels come from an explicit mapping only. BMC's Top Contributors Report supports LPAR and workload analysis, compares billing periods and may use actual CPC cost. This comparison uses raw local usage only. It does not calculate BMC billing, assign MSU or cost to WLM workloads or Jobs/STCs, or combine multiple CPCs. [BMC 26.4 Top Contributors Report](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Quadrant-charts/Contract-Summary-quadrant/Accessing-the-Top-Contributors-Report/)

## Reproduce

```sh
python examples/make_monthly_peak_contributors_demo.py /tmp/peak-contributors
python cost_analyzer.py /tmp/peak-contributors/contributors-capture.rdw \
  --model /tmp/peak-contributors/contributors-model.json \
  --map /tmp/peak-contributors/contributors-map.csv \
  --activity /tmp/peak-contributors/contributors-activity.csv \
  --out /tmp/peak-contributors/report.zip
```

The portable example starts at `Start.html#monthly-contributors-summary`. Compare 2024-02 to 2024-01 on CPC-A for DEMO-PRODUCT. The elected BMC January peak is 100 MSU on February 1 at 22:00 site time. ALPHA contributes 70.5, BETA 29.5, and SPARE zero. The elected BMC February peak is 120 MSU on February 2 at 00:00. BETA moves from rank 2 to 1 with +50.5 MSU, ALPHA moves from rank 1 to 2 with −30.5 MSU, and SPARE remains measured zero. Select the January 23:00 tie for a different change (+40/−20 MSU), or the March 1 23:00 February tie for two equal 60 MSU contributions and ranks 1, 1, 3. CPC-B has distinct peaks and stays separate. The usage months map to April and May billing labels without changing either peak.

DEMO-CHANGED-SCOPE leaves SPARE inactive in January and measured zero but eligible in February, which withholds the comparison. Generate again with `--variant gap` for a missing February writer hour, or `--variant machine`, `--variant clock`, or `--variant rename` for affirmative evidence mismatch. The scope explanation and CSV identify why changes were withheld.
