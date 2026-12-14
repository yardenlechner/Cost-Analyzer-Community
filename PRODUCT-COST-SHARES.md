# Product Summary cost shares

Open **Contract and consumption** and choose **Product Summary: cost shares**. Select an actual-through billing month and optionally show fewer products. The contract controls and unallocated residuals do not change when products are hidden, including when **Clear products** is selected. The full-term comparison is independent of the selected actual-through month.

This is a local slice of BMC 26.4's [Accessing the Product Summary Report](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Quadrant-charts/Contract-Summary-quadrant/Accessing-the-Product-Summary-Report/). It reports the share of operator-supplied actual usage costs through the selected billing month and the share of total actual plus supplied projected costs through the contract end. It does not verify pricing or invoices, attribute a bill to RMF measurements, split a control across unknown products, or recalculate projected amounts.

## Basis and safeguards

- Use the ordinary priced [Software Cost by Product](CONTRACT-PRODUCT-COSTS.md) inputs and add `--contract-product-shares`. This report reuses the exact scoped product and control subtotals rather than a rounded ledger rollup. Inputs retain the original billed currency and phases. No usage-month join is inferred.
- **Actual through billing month** starts at the first month of the term. By default the report selects the last month of its initial contiguous run of actual controls, or the first month if no such run exists. Every scheduled month through the selected cutoff needs an actual control for a complete denominator. Forecast or unclassified months leave the actual-through view incomplete even when some earlier or later actual charges are known. The known actual subtotal and control-source coverage remain visible.
- **Full term** sums each of the twelve authoritative monthly controls. It uses actual and separately supplied projected figures and is incomplete if a monthly control is missing. A separate cost-table forecast, measured MSU, budget, annual entitlements, product histories or estimated overage never fill a missing control.
- For an individual product's share, both the control and that product's own matching numerator must be complete. Known partial amounts remain visible, distinguishing missing itemization, explicit unknown amounts and periods outside actual scope. A complete product's share can be valid even if other products are not fully itemized. Known totals and reconciliation status make positive or negative residuals visible. The residual is never assigned to a product or used as a denominator.
- A known zero numerator is 0% when the control is nonzero. When the control is zero the percentage is unavailable. The signed product amount is divided by the signed net control, times 100. Credits can produce negative percentages or values above 100%. They are signed fractions of net cost, not slices of a pie. The normal product detail accepts signed credits, but this option does not change what the contract ledger accepts. Negative monthly controls still require the existing [contract period comparison](CONTRACT-PERIOD-COMPARISON.md) input path. A recurring rate is shown rounded to four places, half to even, and the export retains its exact fraction.
- The archive holds `contract-product-cost-shares.json` and `contract-product-cost-shares.csv` with all through-month choices and the full term once. **Export selected shares CSV** includes the chosen actual prefix, the full term and only the visible product records. Each scope's authoritative data are present once on its `control` record. A `product` record joins by scope, currency and billing bounds, so control amounts are not repeated on product records or accidentally added by a product filter.

The optional report adds no files when off. The existing budget, reconciliation, cost-to-date, product change, contract period and scenario reports keep their own scopes. The normal Workbench price gate is required. A standalone `contract.py` run is its usual directly priced workflow.

## Reproduce

```sh
python cost_analyzer.py examples/gp-control.rdw --model examples/committee-model.json \
  --map examples/committee-job-map.csv --show-prices \
  --contract examples/demo-contract.json --budget examples/demo-budget.csv \
  --contract-product-costs examples/demo-contract-product-shares.csv --contract-product-shares \
  --out /tmp/product-cost-shares.zip
```

In the hosted Workbench use the same inputs, enable prices and check **Product share of contract costs**. In `Start.html`, select **Product Summary cost shares** for the portable view. In a contract-only run, use `contract.py` with `--product-costs`, `--contract-product-shares`, and optional `--product-shares-csv`.

Through March the actual control is 225 DEMO. DEMO-DB contributes 205, exactly 820/9%, displayed approximately 91.1111%. DEMO-CREDIT contributes −9 (−4%) and DEMO-ZERO is explicitly 0%. The March residual is 9. For the full term, DB contributes 756/945 or 80%. CREDIT is −9/945, approximately −0.9524%, with the exact percentage −20/21. The known itemized total is 837 and the residual 108. OS has 90 known in the full term but a blank May amount and no June item, so its full-term share is missing. Choosing April keeps known actual 225 but withholds an actual-through-April percentage. The full-term control stays at 945, including after product selection or clearing the filter.
