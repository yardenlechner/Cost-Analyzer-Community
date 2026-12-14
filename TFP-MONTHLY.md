# TFP monthly solution usage

The Workbench can report modeled usage for site-declared Tailored Fit Pricing (TFP) solutions. Open **TFP monthly solution usage** from the generated Capacity & workloads report, then select a usage month. The same page is available in the hosted SMF Workbench after supplying the binary capture, model and SID map in its normal full report workflow. Start.html has a separate synthetic example. None of these views are metered vendor totals or prices, and they do not change the separate contract forecast. A complete Production observation can optionally feed the [annual Production plan](TFP-PRODUCTION-PLAN.md), which requires its own inputs.

## Model input

Add `tfp_usage` to a normal report model. The CPC and LPAR strings must match its `cpcs` roster. Solution IDs are unique, and each solution is either `Production` or `DevTest`. The model supports multiple Production solutions and at most one DevTest solution. Assignments are whole site-local usage months, inclusive at the start, exclusive at the end. No CPC/LPAR can occupy more than one assignment in a given month. An empty assignment list is valid. Unallocated members of the model roster are always shown as **Unassigned**, without any entitlement.

```json
{
  "tfp_usage": {
    "solutions": [
      {"id":"PRD", "name":"Core production", "kind":"Production",
       "entitlement":{"unit":"MSU", "monthly":{"2025-01":"100"}}},
      {"id":"DT", "name":"Development and test", "kind":"DevTest",
       "entitlement":{"unit":"MSU/h", "monthly":{"2025-01":"30"}}}
    ],
    "assignments": [
      {"cpc":"CPC-A", "lpar":"PROD1", "solution":"PRD",
       "start_usage_month":"2025-01", "end_usage_month_exclusive":"2025-03"},
      {"cpc":"CPC-A", "lpar":"TEST1", "solution":"DT",
       "start_usage_month":"2025-01", "end_usage_month_exclusive":"2025-03"},
      {"cpc":"CPC-B", "lpar":"TEST2", "solution":"DT",
       "start_usage_month":"2025-01", "end_usage_month_exclusive":"2025-03"}
    ]
  }
}
```

Entitlement is optional. The operator can enter monthly Production allotments in **MSU** and/or monthly DevTest thresholds in **MSU/h**. The keys follow the model's calendar or BMC usage-period basis. Values are nonnegative, finite decimals. The report shows usage minus supplied entitlement in the same unit only for a complete month and nonempty solution roster. Positive values mean above the supplied threshold. An unset or incomplete result stays blank, including when an observed subtotal or peak already exceeds the threshold. This report does not distribute annual entitlements, carry balances, infer entitlements from historic R4HA or calculate contract charges. See the [annual Production plan](TFP-PRODUCTION-PLAN.md#distribute-the-annual-entitlement) for a separate distribution of supplied annual MSU.

## What the report measures

- **Production and Unassigned in MSU.** For a supported writer hour, sum the observed Type 70-1 interval effective shared-GP dispatch time in seconds multiplied by `16 × SMF70CPA scaling factor / actual SMF70CPA`. This is a quantity. A clock-aligned 899.5-second interval contributes only the quantity measured in that interval. We do not multiply a normalized hourly rate by an assumed one-hour duration, use SMF70LAC as consumption, read zIIP time as GP, or substitute systemwide capacity when individual dispatch fails the existing evidence checks. Unsupported shared-engine evidence stays unknown, not zero. These guarded observations are an estimate of consumed GP MSU, not the complete licensed TFP meter.
- **DevTest in MSU/h.** For each comparable hour, sum the writers' hourly means of already rolling raw `SMF70LAC` readings. Rank those simultaneous totals and retain tied hours. Do not add individual maxima or use the rolling rate as a quantity. The raw rate can remain comparable when the clock and sample grid are complete but a dedicated GP disqualifies the dispatch estimate. Known zero `SMF70LAC` from all assigned writers is distinct from missing writers.
- **Coverage.** A known consumption value is a subtotal over accepted member-hours. A known DevTest peak covers only hours with evidence for all its members. The report separates unresolved LPAR-hours within the model from hours outside the captured model window. A complete value needs the entire labeled usage month and all modeled solution LPARs. Assignment applicability follows the site-local usage calendar. The calendar mode is first-to-first and BMC mode is second-to-second. Each comparable writer hour must align to UTC. Conflicting aligned writer offsets withhold all modeled values rather than guess at time-zone or DST changes. This slice does not implement offset transitions.
- **Downloads.** The report page exports all modeled months to `tfp-monthly.csv`. The archive has the same CSV, the structured `tfp-monthly.json` (including per-LPAR per-hour evidence) and `tfp-hourly.csv` showing local/UTC hours, the two different metrics and evidence issues. Unsupported numeric cells are empty. A report without `tfp_usage` adds nothing.

## Reproduce

```sh
python examples/make_tfp_usage_demo.py /tmp/tfp-fixture
python cost_analyzer.py /tmp/tfp-fixture/tfp-usage.rdw \
  --model /tmp/tfp-fixture/tfp-usage.json --map /tmp/tfp-fixture/tfp-usage.csv \
  --out /tmp/tfp-fixture/report.zip
python -m unittest test_tfp_usage
```

The fixture is invented on the checked-in synthetic GP record layout, not a customer or vendor export. For BMC usage month **2025-01**, the February 1 hours contribute **48 MSU** to Production (four intervals each at 40 and 80 effective CP seconds, scaled by 16/160), a simultaneous DevTest peak of **38 MSU/h** at 23:00 (8 + 30, not 20 + 30), and **8 MSU** to Unassigned. On February 2, the next usage month shows a Production subtotal of **48 MSU** with a dedicated writer hour withheld, an observed DevTest peak of **0 MSU/h** with a missing sample in the later hour, and Unassigned **8 MSU**. Neither month is complete. A separate synthetic full-month test checks signed differences, exact tied peaks, and withholding after a missing hour.

## Show a dated DevTest fixed cost

BMC asks the operator for the IBM-defined fixed cost separately from the monthly peak entitlement, and replaces Production's cost-per-MSU field when the solution is selected for DevTest. Workbench accepts the fee as a site declaration. Add a `fixed_cost` object to the existing `"kind": "DevTest"` solution in the model, alongside any optional entitlement. Do not put it on a Production solution. [BMC 26.4 Selecting a solution for DevTest](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Managing-TFP-configurations/Using-the-Manage-TFP-Configurations-tool/Setting-a-distribution-period/)

```json
"fixed_cost": {
  "usage_period": "bmc",
  "periods": [
    {"start_usage_month": "2025-01", "end_usage_month_exclusive": "2025-02",
     "currency": "USD", "amount": "1250.75"},
    {"start_usage_month": "2025-02", "end_usage_month_exclusive": "2025-03",
     "currency": "USD", "amount": "1375.20"}
  ]
}
```

Use the model's `calendar` or `bmc` usage basis, not the billing month or the raw date printed on an RMF observation. A fee applies each month from the start through the month before the exclusive end. A period can span multiple months. Adjacent terms are allowed, overlapping terms and duplicate keys are rejected, and an ended term is not carried forward. Currency is an uppercase three-letter code supplied by the site. Amounts are nonnegative decimal strings, including explicit zero. Workbench preserves those strings exactly and does not convert currencies. If no term applies, the amount is unavailable, not zero.

Generate and load the example, then open **TFP monthly solution usage** from the capacity report and select a usage month. In the browser, upload the same model and SID map under the advanced controls and enable **Include prices in the report** before building. The portable demo has a **DevTest fixed monthly cost** example.

```sh
python examples/make_tfp_usage_demo.py /tmp/tfp-fee --devtest-fixed-cost
python cost_analyzer.py /tmp/tfp-fee/tfp-usage.rdw \
  --model /tmp/tfp-fee/tfp-usage.json --map /tmp/tfp-fee/tfp-usage.csv \
  --show-prices --out /tmp/tfp-fee/report.zip
python -m unittest test_devtest_fixed_cost
```

At the February 2 site-local boundary, the example changes from **1250.75 USD** for January usage to **1375.20 USD** for February usage. The unselected prior term does not appear. Observed DevTest peaks remain **38** and **0 MSU/h**, both with incomplete coverage, and Production remains unchanged. The fee is not usage-based, prorated, or withheld for a missing writer. An empty assignment roster also does not prove the fee is zero or payable. The monetary declaration is not an authenticated bill or entitlement verification.

With prices enabled, the selected month displays its fixed cost separately. The all-months CSV adds DevTest fixed-cost columns, and `tfp-monthly.json` records the matched term under the DevTest row. `tfp-hourly.csv` has no fee. With prices disabled, the fixed-cost panel, export fields and term data are absent. The input model digest still records provenance, and models without a fixed-cost configuration retain the ordinary monthly usage projection.

Production annual entitlement distribution is separate from this report. IBM licensed-meter adjustments and reconciliation with authenticated site usage and billing remain outside this slice. [BMC 26.4 Monthly Summary](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Using-the-MLC-and-TFP-Monthly-Summary-Reports/) · [IBM Tailored Fit and SCLC measurement paper](https://www.ibm.com/support/pages/system/files/inline-files/TailoredFit_and_SCLC_NewApp.pdf)
