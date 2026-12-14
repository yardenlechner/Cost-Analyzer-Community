# Choose the monthly usage period

Omitting `usage_period` or setting it to `"calendar"` keeps the historical Workbench behavior. A month runs from the first day at 00:00 to the first day of the next month at 00:00, exclusive. To use the BMC/SCRT date convention in the Workbench model, set:

```json
{"usage_period":"bmc"}
```

In this mode, usage month **2024-02** starts February 2 at 00:00 and ends March 2 at 00:00, exclusive. Every hour on March 1 belongs to usage month **2024-02**, including 23:00. March 2 at 00:00 belongs to **2024-03**. The February 2024 window contains 696 hours on the Workbench's fixed site clock. The December 2023 window similarly includes all of January 1, 2024. [BMC 26.4 reporting-period definition](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Getting-started/Overview-of-BMC-AMI-Cost-Management/How-Cost-Management-works/) · [BMC 26.4 MVM setup](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Managing-Multiple-Version-Measurement-pricing/Setting-up-Cost-Management-to-support-MVM/)

The **MLC Monthly Summary** shows the basis and exact bounds in the browser, CSV and print view. The selected basis applies to ordinary monthly peaks and tied hours, MVM family/version rows, `mvm.cpc_months` applicability, monthly cost table events, and usage-month lookup in the SQLite model catalog. All use the label of the month **in which the window starts**. The record clock, model `start` and `end`, and EXCLUDE89 site-clock intervals do not move. The Capacity Overview still covers the configured capture period rather than the active monthly selection.

Billing is independent. Use `billing_months` to map a usage label to an invoice label. Without an explicit mapping, the billing month stays unspecified. Ordinary monthly scenario prices follow the usage label's table and show only when enabled and the evidence resolves for the whole usage period. Fully excluded hours are resolved but not rankable. A completely excluded series, unknown product activity, missing measurements or uncovered parts of a period do not produce a price. Separate MVM rules still withhold unsupported version or family charges. For catalog publication, a captured range covering only February 1 belongs to January in BMC mode. Older archives without a stored policy retain their calendar lookup.

## Reproduce the boundary

Open **BMC usage period** in `Start.html`, then choose **MLC Monthly Summary**. Or generate the short combined capacity/activity fixture and build the ordinary report:

```sh
python3 examples/make_usage_period_demo.py usage-period-demo
python3 cost_analyzer.py usage-period-demo/usage-period70.rdw usage-period-demo/usage-period89.rdw \
  --model usage-period-demo/usage-period-model.json --map examples/synthetic70-map.csv \
  --out usage-period-report.zip
```

On CPC-A, DEMO-REGISTERED peaks at 155 MSU on **February 1 at 23:00** in usage month January. The February BMC window instead peaks at 145 MSU on **February 2 at 00:00**. In calendar mode these hours compete in the same February report and 155 is the higher value. The January BMC report has one capacity hole and one separate unknown product-activity hour. The February report distinguishes a fully excluded product hour from both. January's modeled MVM family counts an LPAR that is excluded from one version but still eligible through the other.

The [MVM usage-period scope example](MVM.md#audit-the-bmc-boundary) shows both configured MVM months and exposes why another CPC is not opted in for January. Its filtered CSV is a subset of the archive MVM CSV.

This is a fixed, unambiguous **site-local** hour model. It does not convert time zones, infer DST folds or skips, or certify which hours a real site's SCRT run accepted. The short boundary capture and full grid tariff test are synthetic. A matching real-month capture, site rules and independent native report are still needed for numerical reconciliation. [Acceptance tests](test_usage_period.py)
