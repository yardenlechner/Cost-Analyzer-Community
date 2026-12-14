# Software cost by product

Supply product charges alongside the existing contract configuration and monthly budget CSV. The **Contract and consumption** report links to **Software cost by product** when the optional file is present. The Workbench's full analysis accepts the file in **Contract costs by product** and uses the existing price-display option. The panel filters product detail by product and billing month without changing any of the twelve authoritative control rows. The portable demo is at `Start.html#contract-products-contract`.

BMC reports the actual and projected contributions of individual MLC products by contract billing month and keeps the total independent of product selection. This panel reconciles **operator-supplied** monthly evidence and rolls it up from the start of the contract. It does not model invoices, allocate the control's remaining balance to products, use scenario tariffs or measured MSU, or read native BMC exports. The separate budget-variance report is unchanged. [BMC 26.4 Software Cost by Product](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Quadrant-charts/Cost-by-Billing-Month-quadrant/Accessing-and-working-with-the-Software-Cost-by-Product-view/)

## Input and arithmetic

Use the UTF-8 CSV columns `billing_month,product,currency,charge_source,amount`. Each product identifier is a trimmed, printable, case-sensitive operator code, not a mapping to an SMF product. A product can appear once per billing month. To report a product with charges and credits in the same month, submit the signed net amount as one line. A signed negative amount is a credit, zero is an explicitly reported zero, and a blank amount means the product was listed but its amount is unknown. An omitted product is not itemized, never assumed to be zero. A header-only input is allowed and reports no product detail.

Use exactly the contract's currency and a billing month within its twelve-month term. Use a single `actual` or `projected` source per billing month, matching any known control. If there is no control, consistent supplied detail can still be shown under its own declared source, but no residual can be computed. Conflicting sources, out-of-term months, duplicate product lines and wrong currencies fail the analysis without publishing a replacement archive.

The known subtotal sums only numeric submitted amounts, without rounding; it stays blank if none were provided. The residual is the known control total minus that known subtotal, or the entire control total if no component amounts are known. A positive residual remains unallocated and a negative one flags over-itemization. The residual is never assigned to a product. A zero residual with a blank product amount is not a complete reconciliation. Even when all known submitted amounts match, unlisted products are not inferred to be zero.

The priced archive adds `contract-product-costs.json` and `contract-product-costs.csv`. The CSV has one **control** row per billing month and one **product** row per listed product and month, including the `not_itemized` state. This prevents a control total from being repeated and added once per product. The in-report download is the same complete CSV, independent of the active filters. The raw optional input is not copied into the archive; its SHA-256 is recorded in `input-digests.json`. With the option omitted, the contract archive and its price handling are unchanged. The entire contract report, including the detail and export, requires `--show-prices` in the main CLI or the corresponding Workbench checkbox. These priced archives are not an access-control boundary.

## Change in actual billing controls

In **Software cost by product**, choose two different months with actual control totals. The latest two are selected initially. Each change is the **To** amount minus the **From** amount. The comparison uses only the contract-wide product detail CSV. A product contributes only when both actual amounts are known, including credits and explicit zeroes. The unexplained balance is the control change minus the sum of those contributions. Without any comparable pair the entire change remains unexplained. The product filter affects only the displayed rows. The monthly CSV and JSON contain the original evidence for both sides.

To reproduce, run the command below under **Reproduce** with the contract, budget and detail files replaced by `examples/demo-product-cost-changes-contract.json`, `examples/demo-product-cost-changes-budget.csv` and `examples/demo-product-cost-changes-detail.csv`. In January and February 2026, controls rise from 115 to 140 DEMO. DEMO-DB rises from 120 to 140. DEMO-OS has a January credit of 5 and an unknown February amount. Both monthly controls equal the respective known subtotals, yet only 20 of the 25 increase is explained. The remaining 5 cannot be assigned to DEMO-OS.

## Products: Cost to Date

Open **Products: Cost to Date** from the priced contract report. Choose the last billing month to include, then **Actual**, **Supplied projection**, or **Combined**. The start is always the first billing month of the contract, including terms that cross the new year. Filtering to a product does not change the control or the all-product itemized subtotal. No currency conversion or extra rounding is applied.

- **Known subtotal** sums the numeric amounts available for the scope, including reported zero and signed credits. It is blank if none are known.
- **Complete amount** requires numeric evidence for every scoped month. Product completeness is independent of the ledger control and of the other products. A blank submitted amount and a month with no product entry remain separate. No earlier missing product month is treated as a zero. An empty phase has no applicable month, not an amount of zero.
- A known ledger control sets the phase for that month. When its amount is missing, a consistent submitted product source can still identify the phase, but it cannot fill the control. A month with neither is unclassified and can belong to either phase, so it prevents a complete total in both. The combined scope counts it once as part of the billing term. The phase can change in either direction based on the supplied records.
- **Known itemized subtotal** covers all numeric product amounts in the scope. The difference from that subtotal is reported only when the control is complete. A zero difference can hide offsets between months. The submitted-reconciliation count shows which scoped months individually had control, matching known submitted amounts, and no blank product amounts. It does not prove that all products were listed or that the contract was fully invoiced.

The report downloads `contract-product-cost-to-date.csv`; the archive includes the same CSV and `contract-product-cost-to-date.json`. Exports include every through-month and scope in the contract currency, independent of filters. Each scope has one `control` row and one `product` row per submitted code, with no control values repeated on product rows. Null JSON values and empty CSV fields represent unavailable or inapplicable amounts. Use the coverage fields to distinguish the two. Each through-month and scope is an overlapping prefix, not a set of rows to sum across dates or scopes. The original monthly CSV and JSON are unchanged. The existing optional budget-event replay configuration does not bind the product file. To reproduce product amounts, also supply the original product-detail CSV, whose digest is in the archive.

## Reproduce

```bash
python cost_analyzer.py examples/gp-control.rdw --model examples/committee-model.json \
  --map examples/committee-job-map.csv --show-prices \
  --contract examples/demo-contract.json --budget examples/demo-budget.csv \
  --contract-product-costs examples/demo-contract-product-costs.csv --out /tmp/product-costs.zip
```

January 2025 actual 75 is split between DEMO-DB at 50 and DEMO-OS at 25. April projected 80 includes known detail of 60 and an unallocated residual of 20. Filtering to DEMO-OS in April shows **Not itemized** and does not change the 80 or the residual. The same fixture shows a reported zero in February, a signed credit in March, a blank component in May despite the known lines matching the control, and an over-itemization of 1 in June.

Through March, actual costs to date are **205** for DEMO-DB and **20** for DEMO-OS, including February's explicit zero and March's −5 credit. Through April, DEMO-DB's combined amount is **265** after the supplied projection of 60. The combined control is **305**, with **285** known itemization and **20** unallocated. DEMO-OS has a known subtotal of 20 but no complete combined amount because April is not itemized. The report and downloads use the fixture's **DEMO** currency.

The standalone priced CLI also accepts `python contract.py examples/demo-contract.json examples/demo-budget.csv --product-costs examples/demo-contract-product-costs.csv --product-csv /tmp/product-costs.csv --product-to-date-csv /tmp/cost-to-date.csv --html /tmp/contract.html`.
