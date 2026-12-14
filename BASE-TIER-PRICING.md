# Dated scenario charges with a fixed base and progressive tiers

A named scenario cost table can add a fixed base once per active CPC/product usage month and a progressive charge for its peak MSU. The **MLC Monthly Summary** and its scoped CSV show the applied base, tiered usage charge, total, one-MSU increment, and the reason a charge is unavailable. These are operator-supplied scenario rules, not commercial terms inferred from SMF or a vendor bill. BMC's editor documents a base charge plus MSU-range coefficients for several pricing metrics, with flat-only FWLC as a separate option. Its active-table workflow also differs from the Workbench's explicit historical usage-month mapping. [BMC pricing metrics](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Editing-the-cost-coefficients/Using-the-MSU-Cost-Editor/Pricing-Metric-types/) · [BMC active tables](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Editing-the-cost-coefficients/Using-the-MSU-Cost-Editor/Setting-a-cost-table-as-active/)

## Model the rule

Use the existing model currency and configured product names. Each table that uses the composite rule needs an explicit `monthly_cost_table_events` usage-month entry. The event applies from its usage label until the next event. A named table replaces the default model tariff set for the selected usage month. Products omitted from that table do not fall back to another rule.

```json
{
  "currency": "DEMO",
  "products": {"P": {}},
  "evaluation_cost_tables": {
    "Site scenario": {
      "P": {"base_if_active": "100", "bands": [
        {"up_to": "10", "rate": "2"},
        {"up_to": null, "rate": "3"}
      ]}
    },
    "Site renewal": {
      "P": {"base_if_active": "110", "bands": [
        {"up_to": "10", "rate": "2.50"},
        {"up_to": null, "rate": "4.25"}
      ]}
    }
  },
  "monthly_cost_table_events": {"2024-01":"Site scenario", "2024-02":"Site renewal"},
  "billing_months": {"2024-01":"2024-04","2024-02":"2024-05"}
}
```

The composite rule requires `base_if_active` and `bands`. Its amounts are nonnegative plain decimal strings or exact JSON integers. Do not use JSON floats, exponents, signs or digit separators. Tier ends are absolute, strictly increasing MSU bounds, with only the last `up_to` equal to `null`. Only the amount of peak MSU **inside** each tier is multiplied by its rate. Legacy `bands` and `flat_if_active` by themselves still work. The composite rule is not allowed in those baseline product or aggregate-group definitions, or combined with a flat-only rule.

Use the [percentage edit](COST-COEFFICIENT-ADJUSTMENT.md) to change explicitly selected coefficients without moving the tier boundaries or activation dates, and to save a reusable scenario model.

Pricing uses the Workbench's [selected local usage-period basis](USAGE-PERIOD.md). Billing labels are display and export metadata, not the effective date of the scenario rule. With BMC periods, February 1 at 23:00 still uses January's rule. A calendar model instead puts that hour in February.

| Evidence | Applied base | Tiered usage |
|---|---:|---:|
| Fully covered, eligible active product with positive peak MSU | Supplied base once | Progressive charge on peak MSU |
| Fully covered, eligible active product with measured zero peak MSU | Supplied base once | 0 |
| Known inactive during all supported eligible hours | 0 | 0 |
| Unknown activity, missing capacity, incomplete usage coverage, all hours excluded, or applicable modeled MVM | Unavailable | Unavailable |

The +1 MSU increment does not change activity. It charges only the additional progressive amount for an already active scope and is zero for known inactivity. A zero peak has no average cost per MSU. Amounts and terminating averages use exact decimal arithmetic. A recurring average is rounded to 28 significant digits. The reported scenario prices use eligible original peak evidence before any separate imported reductions, never adjusted peaks or family charges.

## Reporting and visibility

Enable `--show-prices` on the CLI or **Include prices** in the hosted full report. When disabled, the monthly screen, CSV and their embedded payload omit applied components, totals, rate-table names, pricing status and currency but preserve MSU and coverage. The planner omits cost tables, raw coefficients and currency while keeping its modeled GP data. With prices enabled, the planner must have known captured GP windows and endpoint activity. It uses the same dated rule or an explicit what-if override, but prices its **captured window**, not a verified full month. Scale and move amounts in the composite planner retain their decimal spelling when a plan is saved or opened.

The flag is a report display control, not an archive redaction promise or role-based access control. The full archive's existing machine-readable `capacity.json` retains separately calculated legacy, full-report-period default-tariff charges and currency for products and aggregate groups even when the dashboard masks them. Those are not the new dated monthly charges. The new named coefficients and event tables are not copied into that raw file. The ordinary model input is not copied into the archive. `input-digests.json` records a model digest, not the scenario pricing model. Separate contract and adjustment reports retain their own existing scope and controls.

## Inspect the monthly charge

Open **summary.html → MLC Monthly Summary**, select the usage month and included CPCs, then choose **CPC and product for pricing** under **Monthly charge breakdown**. The panel follows the usage month and keeps the selected pair while it remains in scope. Each tier shows its lower and upper bounds, charged MSU, rate per MSU and amount in the model currency. A peak exactly on a boundary leaves the following tier at zero. The lower bound is excluded and the upper bound included.

For **CPC-A / AT-TIER**, switch from January to February in the example below. The second tier moves from 0 to 1 MSU. February’s two amounts are 25.00 and 4.25, giving 29.25 in usage plus the 110 base. **CPC-B / ACTIVE-ZERO** retains the base with zero tier quantities. **CPC-A / INACTIVE** incurs zero. A flat fee has no tier rows. When coverage or the applicable rule is missing, the panel withholds the breakdown. The summary CSV retains its existing aggregate columns. The usage-only JSON omits rates and charges.

## Compare cost tables for one peak

In the priced breakdown, expand **Compare cost tables for this peak**. Choose **Site scenario** as A and **Site renewal** as B. For **CPC-A / AT-TIER** the same January peak of 10 MSU costs 120 and 135.00 DEMO, a difference of +15. Switch to February to compare the two tables at 11 MSU. B minus A is 139.25 − 123 = +16.25. The main breakdown and summary CSV continue to use the effective table for each usage month.

Choose **Model tariffs** and **Site renewal** for January’s **CPC-A / NOT-IN-NAMED-TABLE**. Only the model charge of 70 DEMO is available. A missing rule or cleared rate leaves its side and the difference blank. Incomplete coverage, full exclusion and modeled MVM withhold the comparison. The comparison uses gross usage before imported reductions. The priced report embeds results for all configured tables, including ones outside their effective dates. Hidden-price reports and usage-only JSON omit these results.

## Check a spending ceiling

In **MLC Monthly Summary** with prices shown, choose February 2024 and **CPC-A / AT-TIER** in the monthly charge breakdown. Open **Find a peak within a spending ceiling** and enter **135**. The highest whole peak within budget is **10 MSU**, down 1 from the measured 11. Site renewal charges 110 + 10 × 2.50 = 135 DEMO. At **109** no target is feasible because the product stays active and the 110 base still applies at zero. At **139.25** the full measured peak fits.

Enter a nonnegative plain decimal with a point for fractions (up to 128 characters). Clear it to remove the result. The same input is reevaluated when switching months or products. The calculation uses the effective tariff before imported reductions, independently of the comparison selectors. Flat fees and zero rates still allow the largest whole MSU at or below the measured peak when affordable. Only active products with complete evidence and a supported exact price qualify. The model rejects negative rates and unordered tier bounds. The ceiling stays in the page and leaves the summary CSV unchanged.

This is a planning target only. It does not establish whether reducing a workload can achieve the peak, enforce a cap or predict an invoice.

## Compare all products on one CPC

In the priced **Monthly charge breakdown**, select February 2024 and **CPC-A / AT-TIER**. Expand **Compare products under one LPAR limit**, choose **DEMOA1**, enter **10** MSU and press **Compare products**. Each row uses the selected CPC, including products with no tariff. The limit applies to the LPAR's eligible contribution in each observed hour before ranking the product's monthly peak. Activity, exclusions and the effective rates stay fixed. Use a nonnegative decimal with a point for fractions (up to 28 significant digits and 128 characters). Hours within the limit keep the measured value. Changed hours sum eligible terms in their original order with the engine’s 28-digit round-half-even arithmetic after each addition. A small reduction may leave a rounded peak unchanged. Editing the scope or limit clears the comparison.

AT-TIER falls from 11 to 10 MSU and from 139.25 to 135 DEMO (−4.25). LEGACY-FLAT also falls to 10 MSU and still costs 8. ABOVE-TIER on DEMOA2 stays at 10 MSU and 135 DEMO. NOT-IN-NAMED-TABLE has no charge. Missing hours allow a comparison of observed peaks only. The table shows individual changes without a combined savings figure. This exercise leaves the summary and its CSV unchanged and does not predict cap enforcement or an invoice.

## Compare savings before a renewal

In the priced February 2024 summary, select **CPC-A / AT-TIER**. Open **Compare products under one LPAR limit**, choose DEMOA1, enter 10 MSU and click **Compare products**. Open **Compare cost tables for this peak** and choose **Site scenario** and **Site renewal**. The savings table prices the same 11 → 10 MSU change twice.

| Table | Observed charge (DEMO) | Limited charge (DEMO) | Savings (DEMO) |
| --- | ---: | ---: | ---: |
| Site scenario | 123 | 120 | 3 |
| Site renewal | 139.25 | 135 | 4.25 |

Changing either table updates the comparison. Rerun **Compare products** after changing the limit or product. The report and CSV keep the effective Site renewal table. A zero limit retains the active base. Missing activity or capacity prevents a monthly comparison. An omitted or cleared rule leaves that table unpriced. The priced report embeds the applicable tier coefficients for alternate tables so it can calculate savings offline.

## Reproduce

```sh
python examples/make_base_tier_pricing_demo.py /tmp/composite-pricing
python cost_analyzer.py /tmp/composite-pricing/base-tier-monthly.rdw \
  --model /tmp/composite-pricing/base-tier-monthly-model.json --map examples/synthetic70-map.csv \
  --activity /tmp/composite-pricing/base-tier-activity.csv --show-prices --out /tmp/composite-pricing/monthly.zip
python cost_analyzer.py examples/gp-control.rdw \
  --model /tmp/composite-pricing/base-tier-planning-model.json --map examples/committee-job-map.csv \
  --derive-profiles --show-prices --out /tmp/composite-pricing/planning.zip
python -m unittest test_base_tier_pricing
```

The complete synthetic BMC January window charges **100 + 10 × 2 = 120 DEMO** at the tier boundary and **100 + 10 × 2 + 1 × 3 = 123 DEMO** at 11 MSU. The next usage month uses the renewal rule to charge **110 + 10 × 2.50 + 1 × 4.25 = 139.25 DEMO** at 11 MSU. The active zero product shows its base, and a known inactive product shows a numeric zero. Regenerate with `--gap` to keep the February 11-MSU observed value but withhold that CPC's February charge. The two independent billing labels remain April and May.

In the separate captured-GP example, the starting 80-MSU modeled window gives 330 DEMO. Shifting BATCH three hours drops the registered product to a modeled 40 MSU and 210 DEMO with the same base. Changing both workloads to zero leaves product activity fixed and shows the 100-DEMO base. **Dated base plus tiers planner** in `Start.html` opens this example. No genuine invoices, vendor eligibility rules, or production bills were used.
