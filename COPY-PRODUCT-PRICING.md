# Copy a scenario product's pricing rule

BMC's MSU Cost Editor copies selected pricing metrics from one product or priced feature to another in the active table. Workbench adapts that operation to one complete supported product pricing rule in one named scenario table. It does not copy product definitions or automatically decide which products should share pricing. [BMC 26.4 Copying pricing metrics](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Editing-the-cost-coefficients/Using-the-MSU-Cost-Editor/Copying-pricing-metrics/)

```json
{
  "schema": "workbench-copy-product-pricing-v1",
  "table": "Site scenario",
  "source_product": "AT-TIER",
  "target_product": "ABOVE-TIER"
}
```

Both distinct product IDs must already have a rule in the named `evaluation_cost_tables` entry. Copy flat to flat, tier-only to tier-only, or fixed-base-plus-tiers to fixed-base-plus-tiers. For tiers the copy replaces all thresholds and rates, including the final unbounded tier. The products need not start with the same bracket count or widths. A flat rule copies its whole fixed amount, including an explicit zero. The operation accepts nonnegative plain decimal strings or exact JSON integers and rejects ambiguous operands or unsupported metrics. It does not add a new rule, edit the default model tariffs, convert tariff kinds, copy just one bracket, or combine this operation with a percentage edit in the same request.

Only the target rule changes. The original model file, source rule, product identities, labels, membership and eligibility settings, other products and tables, currency and applicable usage-month dates remain as supplied. The target keeps its own usage, never the source's usage. The copy cannot make a charge appear for incomplete data or a product that is ineligible under the ordinary monthly rules.

## Run, inspect and replay

```sh
python examples/make_base_tier_pricing_demo.py /tmp/pricing-copy --product-copy
python cost_analyzer.py /tmp/pricing-copy/base-tier-monthly.rdw \
  --model /tmp/pricing-copy/base-tier-monthly-model.json --map examples/synthetic70-map.csv \
  --activity /tmp/pricing-copy/base-tier-activity.csv --show-prices \
  --adjust-cost-coefficients examples/copy-product-pricing-monthly.json \
  --out /tmp/pricing-copy/copied.zip
```

In the hosted Workbench, upload the same files using the optional cost coefficient edit or product pricing copy field and enable prices. Choose **Copy product pricing** from the capacity report to review the old target and copied rules and download `adjusted-cost-model.json` and `cost-coefficients-input.json`. The archive also includes the before/after audit in `cost-coefficients.json`. Without prices the review and all three files are absent, and the ordinary price-masked view does not show the rule or its calculated scenario prices.

The downloaded model builds the revised monthly report by itself. To reproduce the audit, load the original model and pass the bound input instead. The bound input verifies the original model and normalized request. It does not bind the SMF or other inputs. Use the same capture, product activity file, and any separate Model Builder commands to reproduce the complete report. An unbound copy reapplied to an already matching target changes nothing. A bound copy applied to a different model is rejected.

In the synthetic January BMC usage month, the source stays at **120 DEMO** on its own 10 MSU/h peak, from a base of 100 and rate of 2. The target has its own 11 MSU/h peak. Before copying, it costs **108 DEMO** (55 + 8 × 4 + 3 × 7). After copying, it costs **123 DEMO** (100 + 10 × 2 + 1 × 3), because the threshold moves from 8 to 10 and the source rates replace the target's. The target's February renewal is unchanged. This verifies the supplied scenario arithmetic and replay, not licensed costs or BMC vendor pricing. The portable demo uses the same rule change in a smaller planning capture. [CLI acceptance](test_copy_product_pricing.py) · [Hosted acceptance](tests/copy-product-pricing-hosted.cjs)
