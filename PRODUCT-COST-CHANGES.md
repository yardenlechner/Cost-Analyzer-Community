# Product cost changes by billing month

In the normal priced **Contract and consumption** report, choose **Product cost changes**, a billing month, a billed scope and a product. **MoM**, **QoQ** and **YoY** compare two individual billing months exactly one, three and twelve months apart. QoQ does not subtract quarter totals, and YoY does not subtract annual totals. The report does not select a month from the machine clock or use a usage-to-billing offset.

This is a local slice of BMC 26.4's [Accessing the Product Summary Report](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Quadrant-charts/Contract-Summary-quadrant/Accessing-the-Product-Summary-Report/). It reproduces the comparison offsets, not BMC's contributor links, expense shares, or computed invoices.

## Rank products by change

Choose **Billing month**, **Billed scope** and **Comparison**. **Largest changes by product** lists every product with two known actual charges in that scope, including unchanged products. It sorts by the exact absolute currency change, largest first, with product IDs breaking ties. The columns preserve the direction of the change and show the percentage separately. The count shows how many products qualify. You can still inspect missing or projected charges in **Product details**.

Select a product name in the ranking to jump to its details. The chosen comparison appears in bold and controls the quantity and tariff explanation. The CSV button still exports all three comparisons for that product. Ranking is local to the view and leaves the archive data unchanged.

For January 2026 versus December, contract-wide DEMO-DB (+20 DEMO) comes before DEMO-OS (+15 DEMO) even though the latter has a −75% rate. Switch to CPC-B for DEMO-DB (+10) followed by TINY (−1). Switch to YoY there and neither has a known prior charge.

## Inputs and scope

Keep the existing contract and its twelve consecutive budget/control rows. Supply the optional `--contract-product-history` CSV, extending the existing [Software Cost by Product](CONTRACT-PRODUCT-COSTS.md) columns. The first selectable billing month defaults to the beginning of the current term and can be set explicitly within it.

```json
"product_cost_changes": {
  "site_id": "Demo-Site",
  "contract_id": "Demo-MLC",
  "default_billing_month": "2026-01",
  "cpcs": ["CPC-A", "CPC-B"]
}
```

```csv
billing_month,product,currency,charge_source,amount,site_id,contract_id,cpc
2025-12,DEMO-DB,DEMO,actual,100,Demo-Site,Demo-MLC,
2025-12,DEMO-DB,DEMO,actual,20,Demo-Site,Demo-MLC,CPC-B
```

- The comparison joins exact site, stable contract ID across terms, product identifier, billed scope and contract currency. Blank CPC denotes contract-wide. Named CPC identifiers must be declared explicitly. They are supplied billing identifiers, not an inference from SMF or an instruction to allocate contract charges. No site, scope, product, or currency aliases are joined. A contract-wide and named-CPC charge are never summed together.
- History can predate the current term. Months beyond the current term are rejected. Missing intermediate months are allowed and never substituted for a required reference. Duplicate scope/product/month rows are errors. One plain signed decimal or blank for unknown is allowed per charge. The accepted phases are `actual` and `projected`.
- For contract-wide rows within the current term, phase must agree with a **known** actual/projected control. Existing `--contract-product-costs` rows can supply current-term contract-wide endpoints. If two submitted files claim the same endpoint, their phase and amount (including an explicit unknown) must agree. Any control reconciliation status is displayed when itemization exists, but no control total or residual supplies a product amount. A named CPC uses only its own independently supplied billed rows.
- Two known **actual** amounts are required, including a supplied zero or credit. An unknown actual, supplied projection or absent item remains visible and withholds the comparison. Neither an RMF-derived scenario nor a cost-table forecast is treated as actual. This local feature does not validate invoices.
- Currency change is current minus prior. Percentage is `100 × (current − prior) / prior`, using the signed prior value. A previous credit can reverse the percentage sign relative to the currency change. A zero reference keeps the currency change and has no percentage. Arithmetic is exact. Recurring percentages display four decimal places with half-even rounding and retain an exact percentage fraction. The operator can trace the source file(s), history line and previous billing month. The source digests identify the inputs for a repeat run, not external invoice authentication.

Enable price visibility as for the base contract. Without the optional history file no change panel or archive members are added. The surrounding product reconciliation, cost-to-date, budget/comparison and forecast reports keep their existing meaning. The existing budget and forecast replay configurations remain scoped to their own inputs. Re-run this report with the same history and current product detail files.

## Reproduce

```sh
python cost_analyzer.py examples/gp-control.rdw --model examples/committee-model.json \
  --map examples/committee-job-map.csv --show-prices \
  --contract examples/demo-product-cost-changes-contract.json \
  --budget examples/demo-product-cost-changes-budget.csv \
  --contract-product-costs examples/demo-product-cost-changes-detail.csv \
  --contract-product-history examples/demo-product-cost-changes-history.csv \
  --out /tmp/product-cost-changes.zip
```

The fixture includes a full year of earlier contract-wide DEMO-DB charges and the new year's product detail. January 2026 DEMO-DB actual is 120 DEMO. December actual 100 yields +20 and +20%, October 80 yields +40 and +50%, and prior January 150 yields −30 and −20%. DEMO-OS actual −5 against December credit −20 yields +15 and −75%, October zero yields −5 and no percentage, and prior January is missing. CPC-A's February actual 4 versus January 3 yields +1 and exactly 100/3%, displayed ≈33.3333%. CPC-B never fills missing references from CPC-A or contract-wide figures.

In hosted Workbench upload the same files in the advanced form and enable prices. In `Start.html`, choose **Product cost changes by billing month**. The ZIP contains full comparison JSON and CSV. **Export selected changes CSV** writes the three exact rows for the chosen month, scope and product. For local contract-only runs, `contract.py` accepts the same history flag with `--product-costs` and optional `--product-changes-csv`.

## Check billed CPCs

Choose **Billing month** and scroll to **Contract-wide product actuals and billed CPCs**. With `cpcs` configured, the table covers every product submitted that month in any billed scope. The product, comparison and scope filters above it do not narrow the check.

In January 2026 DEMO-DB has a contract-wide actual of 120 DEMO and CPC-A and CPC-B actuals of 3 and 30. The known subtotal is 33 and the difference is 87. In February the contract-wide actual is 140 and only CPC-A supplies an actual (4). Missing, blank and projected amounts never count toward the subtotal. A dash means no known subtotal or no complete comparison. A reported zero counts, and a credit reduces the subtotal.

The difference requires the contract-wide actual and actuals for every configured CPC. It can be negative. The scopes may cover different charges, so the report never distributes a difference. Inspect `configured_cpcs` and `cpc_comparisons` in the product change JSON for the configured list, submitted evidence and results by billing month.

## Explain a change with mapped usage

Open **Product quantity and tariff changes** in [Start.html](Start.html#contract-product-usage), or build the priced report below and open **Contract and consumption → Product cost changes**. Choose MoM, QoQ or YoY under **Comparison**, then select a product to see **Quantity and tariff changes**. The original DEMO-DB example still shows +20 DEMO without assigning a cause. Contract-wide amounts do not identify a billed machine or a tariff.

```sh
python3 examples/make_base_tier_pricing_demo.py /tmp/product-usage
python3 cost_analyzer.py /tmp/product-usage/base-tier-monthly.rdw \
  --model /tmp/product-usage/base-tier-monthly-model.json \
  --map examples/synthetic70-map.csv --activity /tmp/product-usage/base-tier-activity.csv \
  --contract examples/demo-product-usage-contract.json --budget examples/demo-product-usage-budget.csv \
  --contract-product-history examples/demo-product-usage-history.csv \
  --show-prices --out /tmp/product-usage/report.zip
```

In the advanced Workbench form upload those same files with prices enabled. The [contract](examples/demo-product-usage-contract.json) explicitly links the billed CPC and product to the same identifiers in the supplied model for this site and contract. Add `"usage_scopes": [{"cpc":"CPC-A","product":"AT-TIER"}]` inside `product_cost_changes`. The model's `billing_months` maps usage to billing one-to-one. Its `monthly_cost_table_events` selects named tariffs by **usage month**. A forecast billing event does not select these rates. The standalone contract.py report has no usage capture and compares amounts only.

| BMC usage month | Billed | Gross eligible peak | Named table | Modeled and supplied actual (DEMO) |
|---|---|---|---|---|
| January 2024 | April | 10 MSU | Site scenario | 100 + 10 × 2 = 120 |
| February 2024 | May | 11 MSU | Site renewal | 110 + 10 × 2.50 + 1 × 4.25 = 139.25 |

Compare two ways to explain the same +19.25 DEMO change. Read each row independently.

| Order | Intermediate charge | First step | Second step |
| --- | --- | --- | --- |
| Quantity first | 11 MSU at the prior tariff gives 100 + 10 × 2 + 3 = 123 | Quantity +3 | Tariff +16.25 |
| Tariff first | 10 MSU at the current tariff gives 110 + 10 × 2.50 = 135 | Tariff +15 | Quantity +4.25 |

The extra MSU costs 3 under the old tariff and 4.25 under the new one. This accounts for the 1.25 difference between the quantity effects. The JSON `explanation` and both CSV exports keep `quantity_first` as the original success status. The original `current_at_prior_tariff`, `quantity_effect` and `tariff_effect` give the first row. Read `prior_at_current_tariff`, `tariff_first_tariff_effect` and `tariff_first_quantity_effect` for the second.

Both supplied actuals must match the modeled charges exactly in the same currency. Each month needs complete coverage, active product evidence and an uncleared named tariff with exact decimal strings or integers. Missing mappings, conflicting recorded CPC, partition or clock evidence, modeled MVM versions, or incomplete data withhold the split. Recreate the inputs with `--gap` to see February coverage fail while the billing difference remains visible. This uses the [forecast's eligibility and pricing rules](CONTRACT-COST-TABLE-FORECAST.md#inputs-and-eligibility) before reductions. The mapping and tables are operator assertions. A numerical match does not authenticate the invoice, prove causality or establish external BMC parity.

## Check a single actual against its tariff

In the priced report above, select **May 2024 → CPC CPC-A → AT-TIER**. The **Current tariff check** appears beside the current charge. To reproduce without a prior invoice, keep the header and only the May row in a copy of the history CSV. Rerun with that copy. The February peak of 11 MSU at Site renewal gives 139.25 DEMO. The supplied 139.25 yields zero. Change that amount to 140 to see **Actual minus model +0.75 DEMO**. The comparison windows still lack earlier actuals.

Each MoM, QoQ and YoY row repeats the same current check. Read it once per billing month, CPC and product. The JSON field is `tariff_check.actual_minus_model` and the CSV column is `current_actual_minus_model`. An unavailable difference is absent in JSON and blank in CSV. Only known actuals for explicitly linked CPC products qualify. The current usage month alone must meet the mapping, currency, tariff, activity, coverage and identity requirements above. The comparison uses gross usage before reductions and does not validate an invoice.

## Inspect the measured peak

In **Current tariff check**, choose **Inspect monthly peak and LPAR contributors**. The link carries only the usage month, CPC and product. It opens the first observed peak before reductions in the monthly hourly detail. Use **Inspect site hour** to examine other hours, including ties. For the May actual of 139.25 DEMO, the February BMC usage period includes March 1 at 23:00 site time. DEMOA1 supplies all 11 eligible MSU for AT-TIER on CPC-A.

Without a billing-month mapping the check offers no link. With `--gap`, the same peak is visible, but only 695 of 696 hours are rankable and the charge comparison is unavailable. In Start.html open **Product quantity and tariff changes** to try the full-coverage example offline.

## Review tariff checks across the contract term

In the [priced usage example](#explain-a-change-with-mapped-usage), open **Product cost changes** and find **Tariff checks across the contract term**. This table covers all billing months in the current term and all linked CPC products, independent of the detail selectors. Each known actual appears once across the three comparison windows. Missing amounts, projections and unlinked products are excluded. If no linked actual has a tariff check, the table stays hidden.

April and May match the modeled 120 and 139.25 DEMO. In a copy of the history CSV, change only May to 140 and rerun. May is the only difference (+0.75 DEMO). Select its billing month in the table to open the same CPC and product in **Product details**, keeping the selected comparison window. Follow **Inspect monthly peak and LPAR contributors** to check the measured usage.

A known actual with no mapping or insufficient coverage has an unavailable result and no numeric difference. With the original history and `--gap`, April still matches and May is unavailable. Only the modeled and actual amounts in a successful check determine a match or difference. This check cannot validate billed amounts independently.
