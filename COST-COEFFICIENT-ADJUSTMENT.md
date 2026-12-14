# Apply a percentage to selected scenario cost coefficients

Choose the source model, one named `evaluation_cost_tables` entry and the coefficients to edit. BMC's MSU Cost Editor applies a percentage to IBM groups or pricing metric selections in an open cost table. The Workbench adapts that workflow to explicit products and coefficients in an operator-supplied scenario table. It does not calculate vendor coefficients, change the default model tariffs, or import a BMC pricing metric. The same input field also accepts a separate [product rule copy](COPY-PRODUCT-PRICING.md). [BMC 26.4 cost editor](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Editing-the-cost-coefficients/Using-the-MSU-Cost-Editor/Modifying-cost-coefficients-by-a-specific-percentage/)

```sh
python3 examples/make_base_tier_pricing_demo.py /tmp/coefficient-demo
python3 cost_analyzer.py /tmp/coefficient-demo/base-tier-monthly.rdw \
  --model /tmp/coefficient-demo/base-tier-monthly-model.json --map examples/synthetic70-map.csv \
  --activity /tmp/coefficient-demo/base-tier-activity.csv --show-prices \
  --adjust-cost-coefficients examples/cost-coefficients-monthly.json --out /tmp/edited-prices.zip
```

The hosted **Full analysis** form accepts the same optional adjustment JSON. Enable **Include prices** to see the adjustment page and exports. Open **Scenario cost coefficient adjustment** from the ordinary report. **MLC Monthly Summary** displays the resulting scenario charges where the usage and eligibility rules allow them. The portable `Start.html` example uses a small separate GP planning fixture.

## Select exact coefficients

```json
{
  "schema": "workbench-cost-coefficients-v1",
  "table": "Site scenario",
  "percentage": "12.5",
  "targets": [
    {"product": "AT-TIER", "coefficient": "base_if_active"},
    {"product": "AT-TIER", "coefficient": "rate", "up_to": "10"},
    {"product": "ABOVE-TIER", "coefficient": "rate", "up_to": null},
    {"product": "LEGACY-FLAT", "coefficient": "flat_if_active"}
  ]
}
```

The percentage and finite thresholds take plain decimal strings or exact JSON integers. A rate is located by its exact upper MSU boundary, with `null` for the final unbounded tier. The change multiplies each selected coefficient by `1 + percentage / 100`. A factor derived from 0% leaves the input values unchanged. The smallest allowed percentage is −100%, which sets selected values to zero. An edit that names a missing, unsupported, or duplicate coefficient fails as a whole, as does a result outside the supported decimal range. Existing legacy named rates are interpreted as the model already interprets them. On the supported decimal basis, named monthly tier charges use exact decimal arithmetic. Existing display precision for legacy average ratios still applies.

The edit preserves currency, units, tier boundaries, unselected amounts, table names, and activation dates. When a usage-month activation selects the edited table, its new values apply until the next model event. Billing-month labels and legacy default pricing are not changed. The edit does not restore prices withheld because evidence is incomplete, modeled MVM covers the product, or all eligible hours were excluded.

## Save and reproduce

Download `adjusted-cost-model.json` from the adjustment page or extract it from the ZIP. Use it as `--model` without `--adjust-cost-coefficients` to rebuild the same monthly scenario results. Alternatively, keep the original model and pass the bound `cost-coefficients-input.json`. The bound request verifies the original model and the normalized edit, not the SMF data. Reuse the same SMF, arguments and supporting files for a whole-report comparison. If your run used separate NO89 or EXCLUDE89 commands, reuse them with the saved model. Those imports are not embedded in the saved model.

`cost-coefficients.json` records the selected before/after values and original activation starts. With prices hidden, the report omits the edit page, its audit and downloads, and named scenario price data. The adjusted model export includes the full model with its scenario coefficients. As in the normal build, separate legacy raw-capacity values obey the existing archive rules. No source file is modified.

At January's 10-MSU boundary, the sample changes `AT-TIER` from 120 to 135 DEMO. Its next-tier rate stays 3. The final rate change alone takes `ABOVE-TIER` from 123 to 123.375 DEMO at 11 MSU. The selected flat amount goes from 7 to 7.875 DEMO. February still uses the untouched renewal table, including its 139.25 DEMO charge for 11 MSU. Saving and reopening the model reproduces the results, not a BMC or IBM bill. [CLI acceptance](test_cost_coefficient_adjustment.py) · [Hosted downloads and reanalysis](tests/cost-coefficients-hosted.cjs)
