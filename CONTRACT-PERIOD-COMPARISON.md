# Compare two billing periods of a contract

Open **Contract period comparison** from the priced **Contract and consumption** report. The Workbench compares the reference term supplied through the usual contract and budget inputs with a second term that the operator explicitly identifies as belonging to the same site contract. It does not infer that relationship from the name, solution, SMF or tariff metadata.

For the second term, attach a [comparison request](examples/demo-contract-comparison.json) and a [comparison billing ledger](examples/demo-contract-comparison-budget.csv). Use `workbench-contract-period-comparison-v1`, a nonempty `contract_scope` site label, distinct `reference_label` and `comparison_label`, and a `comparison_contract` using the ordinary contract JSON structure. Set both terms to the same Production or DevTest solution and use 12 consecutive billing months in each CSV. The terms may start in different calendar months or years, and may have a gap between them, but must not overlap. They are compared in the declared order.

The report aligns each term's first month with the other's first month, then its second with the second, and so on. It keeps both real billing dates. Choose **Monthly charge** or **Monthly variance**, then **Grouped** for adjacent pairs or **Stacked** for one chart per period. The tables show the exact amounts, actual or supplied projected source, budget events, and known coverage through each ordinal month. A zero amount is known. A negative amount is a signed, operator-supplied credit. A missing charge is a dash and withholds subsequent cumulative charge and variance, even when later monthly data is known. Each term uses its own effective budget events. Signed ledger credits are accepted in this opt-in comparison; the ordinary standalone contract retains its original input rules.

When the exact currency codes match, the delta is the comparison amount minus the reference amount. A delta for a missing operand is withheld. If the currencies differ, the separate currencies and amounts remain visible, but there is no shared monetary chart, delta, or currency conversion. Comparing an actual with a supplied projection is a comparison of two stated values, not two actuals. The report does not calculate or validate invoices, derive charges from SMF or scenario pricing, or aggregate unrelated contracts. A modeled cost-table forecast can appear beside this report for the reference contract. The comparison still reads that period's submitted billing ledger, never the modeled forecast. The second term accepts submitted charges only. The Workbench supports the first two views for the two declared periods. The sequential view is not implemented.

## Read stacked billing months

In **Stacked**, the two charts share an ordinal axis from 01 to 12. They appear in chronological order even if the later term is the reference. The reference/comparison labels and the direction of the grouped differences and exports do not change. Their actual billing month labels remain different when the terms start at different dates. A matching currency uses one symmetric vertical scale per metric, with zero in the middle, so bar heights can be compared. Different currencies use separately labeled scales, and the grouped monetary chart and monetary deltas remain unavailable. A dot means reported zero, × means an unavailable amount, and stripes mean a supplied projection. Negative charges or variances extend below zero. Bar heights are scaled for display. The values in the interval details and downloads retain the exact ledger amounts without rounding currency. A missing monthly charge is not filled from product itemization or forecast scenarios.

Select a month using its button, press Enter or Space, or use Left/Right Arrow, Home, or End when a month is focused. The two interval cards show the same ordinal month with each actual date, budget, charge, variance, source, and effective budget event. The selected interval persists when switching between charge and variance. All charts and details use the same submitted values that the exact CSV/JSON already export.

## Reproduce with the supplied demo inputs

```sh
python3 cost_analyzer.py examples/gp-control.rdw --model examples/committee-model.json \
  --map examples/committee-job-map.csv --show-prices \
  --contract examples/demo-contract-budget-events.json --budget examples/demo-budget.csv \
  --contract-period-comparison examples/demo-contract-comparison.json \
  --contract-comparison-budget examples/demo-contract-comparison-budget.csv \
  --out /tmp/contract-period-comparison.zip
```

The reference January 2025 month has budget 75 and actual charge 75. The comparison July 2026 month has budget 80 and actual charge 90. Variance changes from **0 to +10 DEMO** on their first ordinal row. August records a known **0**, September has no charge, and October uses the revised budget of **85** and a supplied projection of **79**. November's signed **−5** credit remains visible below zero in the charge chart. The September gap keeps the comparison's cumulative charge and variance unavailable.

In hosted Full Report, upload the same reference inputs, both comparison inputs, and enable prices. The packaged Start example provides the same report without uploading data at `Start.html#contract-events-contract-period-comparison`, or through its existing contract budget example. The priced archive includes `contract-period-comparison.csv`, `contract-period-comparison.json`, and the report page. CSV and JSON downloads are the same bytes as those members. A CSV row represents one ordinal pair. Currency, source and effective event remain separate by side, and amounts are not repeated in unrelated totals. JSON and the archive's input digests record the four source hashes for reproducibility. The source hashes identify supplied bytes, not proof of a commercial contract or invoice. To reproduce a priced comparison, resupply the same files, including the comparison request and ledger. The existing reference budget-event replay binding applies to its own budget file. If the nested second contract configuration is itself bound to a budget, that binding is also checked.

Without both opt-in inputs no comparison is included, and without the price display option no priced comparison is published.
