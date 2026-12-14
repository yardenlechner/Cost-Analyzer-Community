# Tenant Report Class observations in a product window

Open **Job/STC details** for a product and CPC in the normal capacity report, then choose **View Tenant Report Class observations**. The existing window links select the endpoint, and the same LPAR checkboxes scope both the table and its CSV. The tenant selector can narrow the observations to one named report class. These are hourly observations shown in product context, **not CPU assigned to the product**.

BMC 26.4 shows Tenant Report Classes in the MLC product's **Workloads by Report Class** view. It identifies these classes separately and lets the operator select workloads and inspect an interval, starting at peak by default. Workbench implements a similar contextual drill-down using recorded SMF 72-3 tenant flags. It does not discover Collocated container membership, tenant identity, software license eligibility, discount entitlements or charges. [BMC tenant activity drill-down](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Managing-Container-Pricing/Viewing-Tenant-Report-Class-activity-related-to-Collocated-containers/)

## Build and select an interval

```sh
python3 cost_analyzer.py examples/tenant-report-classes.rdw \
  --model examples/tenant-report-classes-model.json --map examples/tenant-report-classes-map.csv \
  --derive-profiles --peak-jobs --tenant-report-classes \
  --job-hour 2025-01-10T14:00:00 --out tenant-report.zip
```

Extract the archive and open `summary.html`. The feature is opt-in. It requires derived GP profiles, product windows and an explicit SID inventory. The hosted full-analysis form has the equivalent three checkboxes and accepts additional site-local endpoint hours, separated by commas. The default product window uses the first verified peak. An explicit prepared hour can be opened even when incomplete evidence prevents a period peak. `Start.html` includes **Tenant Report Classes** with both prepared product windows. No SMF 30 rows are required for a tenant observation.

The selected hour and the preceding three site-local hours use the endpoint's eligible LPARs. Each LPAR must still have independently confirmed product activity and be eligible for that product at the individual hour. Inactive, modeled-excluded, and unresolved inputs remain distinct. A local hour must resolve unambiguously to the expected writer's UTC hour. Conflicting UTC clocks on otherwise eligible LPARs withhold the shared local-hour candidates. The archive includes per-window `*-tenant-report-classes.csv` and the matching product-window JSON. The archive CSV contains all scoped rows and the browser export follows the LPAR and class selection. The JSON preserves the interval-level status, timing and amounts.

## Evidence and accounting

- The tenant discriminator is the native WLM control flag `R723MFLG`, second byte bit 5 (`0x04`). These records are not ordinary report classes even when the ordinary report-class flag is also present. Each report period requires resource-consumption actuals (`R723CRCA` in `R723CADF`). Its GP seconds use processor accounting, removing normalized zIIP/zAAP amounts. Million SU use contemporaneous SMF 70-1 software service rates, not SMF70LAC or a product tariff.
- The tenant record must match the validated service and capacity interval by sysplex, system, SID, writer partition, UTC start, actual duration and observed local start. The WLM policy label must agree. When both sides supply `R723MIDN`, the service-definition name also has to agree. Conflicting named service definitions within the hour withhold that hour. With a blank name this remains an observation linked by writer, time and the observed policy label, not proof of a particular policy revision. The existing GP reader does not detect zCBP execution, which is outside the supported basis.
- A class name is listed only once it is observed somewhere in the eligible window for the same writer/policy context. There is no assumed tenant inventory. Absence is not inactivity. A missing period, duplicate interval, conflicting identity or unusable actual prevents a complete hourly value. When part of an hour has valid observations, those amounts appear only as a known subtotal. A confirmed zero is a fully measured zero on the same basis. No total is produced across tenants or across LPARs. Tenant, ordinary report and service evidence can overlap. Tenant rows never enter existing GP totals, ordinary report-class totals, peak calculations or imported reductions.

[IBM WLM control mapping, including the tenant flag](https://ibm.github.io/IBM-SMF-Explorer/mappings/smf72/SMF72S3/fields/r723mflg/) · [IBM APPLSEC and Workload Activity](https://www.ibm.com/docs/en/zos/2.5.0?topic=conditions-workload-activity-smf-record-type-72-3) · [IBM tenant report class definitions](https://www.ibm.com/docs/en/zos/2.5.0?topic=management-defining-tenant-report-classes)

## Hand check and limits

The example's registered product peaks at 11:00 site local. At 09:00 on DEMOA1, `AUX` contributes a tenant observation of 40 GP seconds and 6 million SU (four 10-second quarters at alternating 0.1 and 0.2 million SU per second). The ordinary `AUXRPT` view independently records 100 GP seconds. The service view is still 120 GP seconds and 18 million SU, including service class `AUX`. The overlapping observations are not added to it. DEMOA2's `AUX` records only 10 known GP seconds and 1 known million SU at 09:00. One quarter is unavailable and one is missing, so there is no whole-hour total. At 10:00 DEMOA1 has no `AUX` observation and DEMOA2 is excluded for this product. At 11:00 DEMOA1 has four measured zero quarters. At 08:00 DEMOA1 has tenant records, but the product is inactive there. Switching to the 14:00 endpoint selects DEMOA2 alone.

Regenerate the binary and model with `python3 examples/make_tenant_report_classes.py examples`. The records are invented using native SMF layouts and the repo's binary builders. No native BMC tenant view, named customer tenant, collocation designation, reduction, or licensing match has been verified. [Acceptance](test_tenant_report_classes.py)

With Playwright available, verify real hosted and portable product navigation and CSV downloads:

```sh
COST_ANALYZER_TENANT_CHROMIUM=/usr/bin/chromium node tests/tenant-report-classes-hosted.cjs
```
