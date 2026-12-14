# Clear pricing metrics in a named scenario table

BMC's MSU Cost Editor opens the active cost table and lets an operator select a product or priced feature, choose one or more edited metrics, and confirm **Clear Selected**. The public instructions say those metrics are removed. They do not describe a tariff fallback after removal. The Workbench adapts the selection to explicit products and coefficients in one operator-supplied named table and applies its existing named-table pricing boundary. There is no inferred BMC coefficient, vendor default, or fallback to another table. [BMC 26.4 Clearing pricing metrics](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Editing-the-cost-coefficients/Using-the-MSU-Cost-Editor/Clearing-pricing-metrics/)

```json
{
  "schema": "workbench-clear-pricing-metrics-v1",
  "table": "Site scenario",
  "targets": [
    {"product": "AT-TIER", "coefficient": "base_if_active"},
    {"product": "ABOVE-TIER", "coefficient": "rate", "up_to": null},
    {"product": "LEGACY-FLAT", "coefficient": "flat_if_active"}
  ]
}
```

A rate selection must give its exact positive upper MSU boundary as a plain decimal string or exact integer, or identify the final unbounded tier with `null`. Missing, duplicate, or already cleared targets are rejected as a whole. A successful clear replaces only the selected coefficient's value with an explicit `null` in the saved named table, preserving the product, original rule shape and all other thresholds and amounts. A missing tariff and an explicit monetary zero are not interchangeable.

| Selected metric | Result in that named table |
|---|---|
| Fixed base | The intact named tier schedule remains usable, with no applied base charge. Normal activity, coverage and eligibility requirements still apply. |
| Flat amount | The product has no usable tariff in this table. Its scenario charge is withheld. |
| Any tier rate | The tariff schedule is incomplete. The scenario charge is withheld even for a peak below the affected tier. |

No usage-month activation, billing mapping, default product tariff or separate supplied actual/projected charge is overwritten. A scenario forecast with insufficient tariff evidence cannot replace a supplied projection. An untouched explicit zero still prices as zero when evidence permits.

## Build, review and replay

```sh
python3 examples/make_base_tier_pricing_demo.py /tmp/pricing-clear
python3 cost_analyzer.py /tmp/pricing-clear/base-tier-monthly.rdw \
  --model /tmp/pricing-clear/base-tier-monthly-model.json --map examples/synthetic70-map.csv \
  --activity /tmp/pricing-clear/base-tier-activity.csv --show-prices \
  --adjust-cost-coefficients examples/clear-pricing-monthly.json \
  --out /tmp/pricing-clear/cleared.zip
```

The hosted **Full analysis** form accepts the same file in the optional scenario pricing JSON input. Enable **Include prices**, then open **Clear scenario pricing metrics** from Capacity. The review shows the exact selection before and after and whether the remaining charge can use the named tier schedule. **MLC Monthly Summary** shows the scenario results for its effective table and carries the result into its existing CSV. The archive contains the same audit as `cost-coefficients.json`. Download `adjusted-cost-model.json` to reproduce the revised pricing without an edit, or replay `cost-coefficients-input.json` with the original, bound model and the same evidence inputs. Without prices the review, audit and edited-model/replay exports are absent.

In the synthetic January BMC usage month, the 10-MSU `AT-TIER` peak remains unchanged and the amount moves from 120 to 20 DEMO (10 × 2). The clear withholds `ABOVE-TIER`'s 123 DEMO at 11 MSU and `LEGACY-FLAT`'s 7 DEMO. February retains its original renewal pricing. The planner's smaller sample in [Start.html](Start.html) uses the remaining tiers to show 230 instead of 330 DEMO for DEMO-REGISTERED while DEMO-DECLARED has no price. The acceptance checks these local numbers, cohort isolation, a valid zero, withheld evidence and preservation of supplied charges. This is not a licensed BMC result or an invoice reconciliation. [Acceptance tests](test_clear_pricing_metrics.py)
