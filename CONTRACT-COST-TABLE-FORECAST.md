# Contract cost-table forecast

The normal **Contract and consumption** report shows **Cost-table forecast scenario** when the contract JSON contains `cost_table_forecast`. Use the ordinary full Workbench contract and budget inputs or the CLI below, with prices enabled. This panel is a separate what-if ledger. The submitted contract rows, budget changes, variance export, and software cost-by-product controls and to-date report continue to use the original operator input.

BMC documents a cost-table change event that overrides an active table for future projected costs from the chosen contract month without changing budget. At actual time, the new table has to be activated separately for BMC model builds. This local comparison uses an **explicit named default** rather than assuming any vendor active table. It uses no current-date inference, does not change the regular usage-effective cost tables, and never recalculates submitted actuals. [BMC 26.4 Cost table change event overview](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Manage-Software-Contracts/Cost-table-change-event-overview/)

## Inputs and eligibility

Add this shape to the existing contract configuration:

```json
"cost_table_forecast": {
  "default_cost_table": "Site scenario",
  "events": [
    {"effective_billing_month": "2024-05", "cost_table": "Site renewal"}
  ],
  "target_billing_months": ["2024-04", "2024-05"],
  "scopes": [{"cpc": "CPC-A", "product": "AT-TIER"}],
  "replace_supplied_projections": true
}
```

The events and target months must be distinct billing-month keys within the contract term. The most recent event applies from its effective billing month until the next event. Before the first event the **explicit named default** applies. Each named table must already exist in the model's `evaluation_cost_tables`. Existing table validation, including explicit usage events for composite tariffs, still applies to the pricing model. The forecast selects the table on **billing** dates, not the model's separate usage-based event calendar. Rate, breakpoint and fixed charge inputs used by the forecast must be exact plain quoted decimals or integers, not JSON floats. Currency must match the single explicit currency of both the contract and pricing model.

For each targeted nonactual row, there must be at most one usage month assigned by `model.billing_months`. This is an explicit usage-to-billing mapping, not an inferred offset or reuse of a nearby month. Duplicate raw JSON keys and duplicate billing labels cannot silently select one usage month. The regular Calendar or BMC usage boundaries remain unchanged when a billing label is applied.

The scope list identifies the complete **modeled** charge portfolio. The report sums only distinct configured CPC/product rows named there. Each must have a fully covered usage window, known eligible activity and an explicit tariff in the selected table. It uses the ordinary gross eligible monthly product peak, including modeled EXCLUDE89, before imported reductions. Known inactive or a complete zero rate may yield a real zero under the applicable tariff. Missing capacity or activity, fully excluded product scope, an unsupported MVM version, or known conflicting native CPC/partition or writer clock evidence prevents any charge for that target month. Unknown native data are not treated as proof of verified identities; otherwise the evidence follows the ordinary declared site-local pricing model. The standalone named tariffs never apply any SVC terms or waiver even if an SVC audit is supplied. The forecast does not infer MVM, PricingPlex, contract licensing, or aggregate discounts, and does not change the separate consumption or entitlement scenario.

By default only selected rows with blank charges can receive a modeled forecast. If `replace_supplied_projections` is true, a selected supplied projection can be replaced **in the scenario only** and only when the full selected pricing basis is available. Otherwise the supplied figure is displayed unchanged under its original source. No actual is replaced, including an actual zero. Unselected rows do not change. Missing basis does not supply a new charge or zero. Missing scenario-effective charges withhold cumulative scenario charges and variance from that month onward, while later known monthly amounts remain visible.

The new JSON and CSV in the archive show the supplied values, effective table and event, mapped month, scope coverage, exact scenario charges and variance. No modeled value is persisted as an operator-supplied product total. The in-report CSV is the complete evidence export; the separately downloadable `contract-cost-table-replay.json` can be used as the contract config with the original effective model, capture, SID map, resolved activity and budget input. The priced report requires `--show-prices`. The standalone `contract.py` lacks captured usage evidence and refuses this configuration.

## Reproduce

```sh
python examples/make_base_tier_pricing_demo.py /tmp/contract-forecast
python cost_analyzer.py /tmp/contract-forecast/base-tier-monthly.rdw \
  --model /tmp/contract-forecast/base-tier-monthly-model.json \
  --map examples/synthetic70-map.csv --activity /tmp/contract-forecast/base-tier-activity.csv \
  --contract examples/demo-contract-cost-table-forecast.json \
  --budget examples/demo-contract-cost-table-budget.csv --show-prices --out /tmp/contract-forecast/report.zip
```

The portable example is at `Start.html#contract-forecast-contract`. With BMC usage dates, the April billing target uses January's complete peak of 10 MSU at February 1 23:00 and the named default table, giving 120 DEMO. The May renewal uses February's peak of 11 at March 1 23:00 and gives 139.25, as a scenario replacement for submitted 80. June's actual zero and July's unrelated supplied 88 are retained, and August remains unknown. Generate the input with `--gap` to remove a required February capacity sample. May's modeled projection then stays blank and the submitted 80 is preserved. The tests also use a complete known zero tariff and an exact high-precision multi-scope total.

## Delay a tariff change

In **Cost-table forecast scenario**, use **Forecast event and new billing month** to preview one delay. Select **Site renewal · 2024-05 → 2024-06**. May keeps February's 11 MSU but uses Site scenario for one more billing month. Its base of 100 plus 10 × 2 plus 1 × 3 gives 123 DEMO alongside the original model's 139.25 and the submitted 80. April stays at 120 and June keeps its submitted actual zero. **Original schedule** resets the comparison.

A delay ends within the term and strictly before the next event. Every affected month uses the preceding table with the same scope and eligibility checks. With `--gap`, May has no modeled amount under either table. A missing tariff also withholds that table's projection. The comparison changes only the preview. The scenario ledger, exports, replay and usage pricing retain the configured schedule. The JSON includes the candidate `prior_table_preview` table and nullable projection for each month that a delay can affect.
