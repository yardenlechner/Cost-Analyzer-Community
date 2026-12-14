# Contract budget variance

For a separate what-if scenario using billing-effective named tariffs, see [Contract cost-table forecast](CONTRACT-COST-TABLE-FORECAST.md). It leaves this submitted control ledger unchanged.

For optional operator-supplied amounts by product, see [Software cost by product](CONTRACT-PRODUCT-COSTS.md). Product reconciliation does not change the monthly or cumulative control ledger.

Open **Contract and consumption** in a priced Workbench report, or use **Contract** in the synthetic Start demo. **By billing month** shows one month's actual or projected charge against that month's budget. **To date** compares the sum of charges against the sum of budgets from the configured first billing month through the selected month. Select a month on either chart to focus its exact table row. Actual and projected charges are separate columns. The chart uses solid marks for actual-only values, stripes for values that use projections, and a cross for unavailable variance. The CSV and JSON retain all exact values.

The arithmetic is **charge minus budget**, in the currency named in the contract model. Positive means over budget, negative means under, and zero means on budget. These are supplied billing months, not SMF usage months or labels inferred from a capacity report. The separate annual consumption and Production overage scenario is unchanged and does not calculate the monthly projected charges.

BMC's 26.4 monthly and cumulative charts also distinguish actual from projected variance and describe values relative to budget from the contract start. The Workbench report covers one 12-month operator-supplied budget and does not import native BMC contract reports, reconstruct invoices, reproduce native Cost Table change events, or combine multiple contract periods. [BMC Cost Variance by Billing Month](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Quadrant-charts/Cost-Variance-by-Billing-Month-quadrant/) · [BMC Cost Variance to Date](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Quadrant-charts/Cost-Variance-by-Billing-Month-quadrant/Accessing-the-Cost-Variance-to-Date-chart/)

## Apply a budget change from a billing month

Add `budget_change_events` to the ordinary contract JSON, alongside the original billing-month CSV. Each event names an inclusive `effective_billing_month` inside the 12-month contract and an absolute, nonnegative `monthly_budget`. Use a decimal string for exact amounts (or an integer); zero is valid. An optional `label` identifies the decision in the report. The latest event replaces the CSV budget for that billing month and each following month until the next event or the end of the term. It is not an amount to add to a previous event. Duplicate months and dates outside the term are rejected. Events can be provided in any order. With no events or an empty list, the report and CSV retain their existing format.

```json
{
  "budget_change_events": [
    {"effective_billing_month": "2025-04", "monthly_budget": "82.50", "label": "April budget revision"},
    {"effective_billing_month": "2025-07", "monthly_budget": "70.25", "label": "July budget revision"}
  ]
}
```

Earlier billing months are unchanged. The CLI and browser charts and table calculate charge minus the effective budget, and they sum the effective budgets from the original contract start without resetting at an event. CSV and JSON identify the original budget, the monthly difference, the original budget to date, and the active event. Event-enabled ledger arithmetic preserves decimal amounts and rejects amounts outside the supported exact range rather than treating a very small nonzero value as zero. Supplied actual, projected, and unknown charges do not change. A missing charge still withholds the corresponding monthly variance and all cumulative charge/variance figures from that point onward, even across later events. The annual consumption and illustrative overage calculations are separate.

BMC's documented *Cost Table* change selects a software cost table from the start of a stated month until another change or term end. Workbench uses that date and replacement pattern for an **operator-declared budget comparator**, not for software ratings or invoice charges. The effective month is the billing ledger's `YYYY-MM`, regardless of the SMF usage-month mode or the modeled usage-to-billing mapping. [BMC 26.4 change events](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Manage-Software-Contracts/Adding-a-change-event-to-the-software-contract/)

### Reproduce, check and replay

Use **Contract budget changes** in `Start.html`, or open **Contract and consumption** from the ordinary report below. The separate **Contract** demo remains unchanged.

```sh
python3 cost_analyzer.py examples/gp-control.rdw \
  --model examples/committee-model.json --map examples/committee-job-map.csv \
  --contract examples/demo-contract-budget-events.json --budget examples/demo-budget.csv \
  --show-prices --out budget-events.zip
```

| Billing scope | Charge | Effective budget | Variance |
|---|---:|---:|---:|
| March to date, before either event | 225 | 225 | 0 |
| April monthly, first event | 80 | 82.50 | −2.50 |
| April to date | 305 | 307.50 | −2.50 |
| July monthly, next event | 80 | 70.25 | +9.75 |
| July to date | 545 | 542.75 | +2.25 |
| December to date | 945 | 894.00 | +51.00 |

Under **Budget change events**, compare **Variance against original and revised budgets** and select a month for its ledger row. April's +5 against the original budget becomes −2.50. December's 945 DEMO to date is +45 against the original 900 and +51.00 against the revised 894.00. CSV and JSON include `baseline_variance` and `cumulative_baseline_variance` alongside the effective series. Both use the same charge source and gap rules.

If June's projection is removed, June's budget to date stays 472.50, July's monthly variance remains +9.75, and June onward's cumulative variance remains unknown. That ledger still reports 865 DEMO in known charges without treating them as an annual total.

Download `contract-replay.json` from the priced report or extract it from the ZIP and pass it to `--contract` with the same original billing CSV. The file contains the calculation settings and normalized budget events, bound by SHA-256 to the CSV's original bytes. It does not contain a copy of the ledger or read its values from the output report. An edited ledger needs an unbound source config. Standalone `contract.py` accepts the same config and CSV and can write its replay input with `--replay-out`. In the ordinary archive and hosted Workbench the existing prices switch gates the HTML, CSV, report JSON and replay configuration together. [Checks](test_contract_budget_events.py)

With Playwright available, verify the hosted price gate and real CSV and replay downloads from both the hosted upload and portable example.

```sh
COST_ANALYZER_CONTRACT_CHROMIUM=/usr/bin/chromium node tests/contract-budget-events-hosted.cjs
```

## Remaining forecast

Open **Contract** in Start.html or the priced contract report with `examples/demo-contract.json` and `examples/demo-budget.csv`. Under **Reduction needed in the remaining forecast**, the effective annual budget less every actual charge leaves the allowance for projected months. The required reduction is the excess of total projections over that allowance, with a minimum of zero. The report and `contract.json` (`forecast_reduction`) leave the submitted ledger unchanged.

January–March actuals of 225 DEMO leave 675 of 900 for April–December projections of 720. Closing the gap requires 45, or 6.25% of 720. In **Contract budget changes**, the revised 894 leaves 669. The exact gap is 51. For a uniform cut expressed in 0.01% steps, round 51 ÷ 720 × 100 upward to 7.09%. This assumes no per-month rounding or changes to actuals, even if an actual follows a projection.

Any missing charge or projected credit withholds the target. If actuals alone exceed budget, even removing all projected charges cannot close the gap. A zero forecast has no percentage target. The calculation does not apply discounts, model changes to consumption or establish achievable savings.

## Missing and mixed charges

Supply 12 consecutive `billing_month` rows starting at `first_billing_month` in the contract JSON. Each row must have a budget. Supply at most one of `actual_charge` or `projected_charge`. For an unavailable charge, keep the billing-month row and budget, but leave both charge fields blank. An omitted or incomplete structural row is invalid, not an invitation to invent a month or budget. An explicit 0 is a supplied charge and retains its source.

A blank charge leaves that month's variance unknown. Budget-to-date remains known, but charge and variance to date stay unknown at and after the first gap. Later supplied monthly charges and monthly variances are still displayed, and the annual known-charge subtotal is still available. The annual variance remains unknown if any monthly charge is missing. A complete cumulative prefix is actual-only only if every charge in it is actual. Once a supplied projection is used, later cumulative values include projections even if a subsequent monthly charge is actual.

## Reproduce the demo

```sh
python3 contract.py examples/demo-contract.json examples/demo-budget.csv \
  --html contract-variance.html --csv contract-variance.csv > contract-variance.json
python3 -m unittest -v test_contract test_contract_variance
```

March ends at 225 DEMO of both cumulative budget and actual charges, so the actual-only variance is 0. April's projected charge is 80 against a budget of 75, taking charge to date to 305 against a budget to date of 300. Both April variances are +5 DEMO. December's expected to-date value is +45 DEMO (945 charges less 900 budget) and includes projections. If the June projected charge is removed from the CSV, May remains +10 to date, June onward's cumulative variance is unknown, and July's monthly variance remains +5. The known annual subtotal falls to 865 DEMO, but it is not compared against the full annual budget as if June had cost zero.

For the normal archive, add `--contract examples/demo-contract.json --budget examples/demo-budget.csv --show-prices` to a modeled Workbench build. Hosted Workbench uses the same contract and budget files and explicit prices checkbox. The archive includes `contract.html`, `contract.json`, and `contract-variance.csv`. The page's native CSV download has the same bytes as the archive, including signed numeric variance and blank unknown fields. These files contain the report's price data.

The optional hosted test uses Playwright with an installed Chromium. It checks the prices gate, chart drill-down and focus within the report frame, the altered gap, and exact CSV export bytes in both hosted and portable views.

```sh
COST_ANALYZER_CONTRACT_CHROMIUM=/usr/bin/chromium node tests/contract-variance-hosted.cjs
```

## Forecast discount

In **Try a forecast discount**, select the first and last billing months and enter a percentage from 0 through 100 with up to 12 decimal places. Reset clears the local comparison. Only supplied projections within the inclusive range receive the discount. The experiment keeps actual charges fixed, applies no monthly rounding and uses the effective annual budget. It leaves the charts, cost-table scenario and downloads unchanged. Missing charges or projected credits block the comparison.

With the demo inputs above, choose July through December 2025 and enter 10. Three actuals total 225 DEMO, April through June stay at 240 combined and the last six projections total 432. The result is 897 against 900, a variance of −3 DEMO.
