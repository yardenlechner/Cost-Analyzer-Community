# Comparing gross and adjusted hourly MSUs

To compare a dated what-if change to one existing Mobile or zCAP series without changing this baseline, see [Reduction scaling plan](REDUCTION-SCALING.md).

Supply site-calculated, disjoint reduction components, each in the same **hourly R4HA MSU units** and site clock as the raw LPAR LAC series. Raw CPU seconds, percentages, instantaneous MSUs and total-month credits require prior conversion. The estimator accepts no defaults for missing credits. Supply explicit zero when the amount is known to be zero.

BMC documents combined Mobile/zCAP reduction reporting and an input method using workload-reduction files. This module is an independent scenario calculator. Its CSV has its own schema. Component names are local labels. The tool applies the eligibility sets that the operator defines. It does not infer an IBM discount rate, perform WLM classification, parse IBM/BMC reduction CSV formats, infer capacity caps or EXCLUDE89 policy, or certify use of a product-family rule or license agreement.

To reuse an exact Workbench reduction CSV in a model catalog build or scheduled retry, [attach it to the model and usage month](CATALOG-REDUCTION-INPUTS.md). Standalone ingestion still uses `--reductions`.

- [BMC combined MSU reduction reports](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Working-with-combined-MSU-reduction-data/)
- [BMC workload reduction input](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Defining-Model-Builder-Tasks/Adding-Workload-Reduction-CSV-files-to-Model-Builder-Tasks/)

## Inputs and evidence

Use columns `cpc,lpar,hour,component,reduction_msu`. Duplicate keys, negative components, values outside the roster/period, and total reductions exceeding the LPAR's known gross value are rejected. The sum bound catches impossible totals. It cannot determine whether two component inputs inadvertently contain the same eligible transactions. Disjointness must be established upstream.

In the JSON model's `reduction_policy`, declare the component names, the eligible `cpc_components` set and a separate `product_components` entry for every modeled product, including an empty list when none apply. For each hour the calculator subtracts the selected component amounts from each LPAR and aggregates the adjusted LPAR values using the same product activity and hourly aggregation code as the gross run. A NO89 declaration controls inclusion of an LPAR only. A separately configured reduction eligibility set governs whether that product receives each component.

Only contributing LPARs require the selected components. For a CPC total, this means all its modeled LPARs. For a product, it means the active LPARs still eligible after modeled EXCLUDE89. A missing component on an inactive or excluded LPAR does not create a product coverage gap, and components absent from the product's declared eligibility set are not required for that product. A required but missing value withholds the adjusted candidate for that scope and hour. A supplied zero, or a scope with nothing eligible to subtract, does not withhold the candidate. The estimator shows both gross and observed adjusted peaks, their timestamps, second distinct adjusted peaks and every hourly value. The difference between period peaks is available only when both period series are complete. The per-LPAR audit retains each component and gross observation. The module never computes a bill. Per-period gross and adjusted maxima can occur in different hours.

## Synthetic example

Run the archive entry point with the included binary fixtures, site mapping, model and component CSV. The synthetic example has 12 LPAR-hours and two component amounts per LPAR-hour.

```sh
python cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw --model examples/reductions-model.json --map examples/synthetic70-map.csv --reductions examples/reductions.csv --out adjusted.zip
```

For standalone recalculation using an existing extracted archive with the same settings:

```sh
python reductions.py report/capacity.json examples/reductions-model.json examples/reductions.csv --activity report/activity.csv
python -m unittest -v tests.test_reductions
```

CPC-A moves from a 155 MSU peak at 10:00 to 140 MSU at 09:00 and 11:00. Its registered product, eligible only for the synthetic Mobile component, moves from 155 to 145 MSU; its declared product has an empty eligibility set and remains at 100 MSU. See `examples/reductions-expected.json` for all six scope/peak comparisons.

## Compare in Monthly Summary

Open `summary.html` and select **MLC Monthly Summary**. The **Gross and adjusted monthly peaks** table and **Export summary CSV** follow the selected usage month and CPCs. The table ranks gross values before imported credits and adjusted values separately. It lists every tied adjusted peak hour, the second distinct adjusted value, and the reduction at the same hour as each first adjusted peak. The existing gross peak table, charts and scenario prices do not change. If prices are enabled, the CSV labels any existing scenario price as gross before reductions. No adjusted charge is modeled.

In the example, CPC-A's gross peak of 155 at 10:00 and adjusted peaks of 140 at 09:00 and 11:00 differ by 15 MSU. The **same-hour reduction** is 5 MSU at each adjusted peak because the CPC was at 145 MSU in those hours before the credits. For DEMO-REGISTERED, the two observed peaks differ by 10 MSU, but the reduction at the adjusted peak hour, 11:00, is an explicit zero. This is not a subtraction of the two maxima or a billing reduction.

The comparison uses the model's calendar or [BMC usage-month boundaries](USAGE-PERIOD.md), including the first day of the next month in BMC mode. Peak values are observed, not verified maxima for a partially covered month. Coverage distinguishes missing capacity, unknown activity, required but missing components, fully excluded hours, and hours outside the model. Blank numeric output for an unresolved or fully excluded scope is not zero. Workbench blanks do not have the same meaning as the native Combined MSU Reduction report's blank cell for absent qualifying activity. Independently adjusted MVM version products are not summed as a family. The MVM view stays gross before imported reductions.

The existing `adjustments.json` preserves each hourly pair and the LPAR/component details for any withheld credit adjustment. Hosted Workbench users can upload the same CSV in the full-analysis form. Offline users can open **Two-CPC example** in `Start.html` and switch to **MLC Monthly Summary**. [Scope and browser tests](test_monthly_reductions.py)

## Site references

Use the same CSV with a model that supplies references for each component.

```sh
python cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw --model examples/reductions-evidence-model.json --map examples/synthetic70-map.csv --reductions examples/reductions.csv --out referenced.zip
python -m unittest -v test_reduction_evidence test_monthly_reductions tests.test_reductions
```

Extract the archive and follow **Hourly reductions** from `summary.html`. In `Start.html`, open **Reductions** for the same synthetic example. The full-analysis form accepts the same model and CSV. Expand **CPC-A · 2025-01-10T10:00:00**. DEMOA1 supplies 35 Mobile and 0 zCAP, DEMOA2 supplies 0 Mobile and 5 zCAP. From 155 gross, the CPC retains 115 MSU and DEMO-REGISTERED retains 120 because only Mobile applies to that product. DEMO-DECLARED remains at 100. At 09:00 and 11:00 the CPC retains 140 from 145. Remove just DEMOA2's 11:00 zCAP row and rerun. The CPC then has only the 09:00 observed peak and its period change is withheld. The registered product still peaks at 145 at 11:00 with a supplied Mobile total of zero.

The optional `reduction_policy.evidence` object maps **every** declared component by exact name to one rule. The [example](examples/reductions-evidence-model.json) uses these five fields.

| Field | Meaning |
|---|---|
| `source` | Site evidence locator, for example an extract and revision shared by several series |
| `population_id` | Distinct credited workload population for this entire component series, across all modeled CPCs, LPARs and hours |
| `valid_from` | First valid local hour, inclusive |
| `end_exclusive` | First invalid local hour |
| `approval_ref` | Site approval record or review ticket to check, which may cover multiple populations |

Use nonempty printable strings with no surrounding whitespace. Population IDs start with an ASCII letter or digit and may also contain periods, underscores, colons and hyphens. Reusing an ID across components, even with a different case or source, rejects the build. Use local `YYYY-MM-DDTHH:00:00` timestamps for both endpoints and CSV hours. Each rule must cover the entire model period, including missing and zero observations. Split the analysis at a rule change. Moving the example's exclusive end to 11:00 or changing zCAP to population `M-01` rejects the archive. Duplicate JSON keys, partial rules and extra evidence fields are invalid. Referenced inputs require exactly the five CSV columns above, with ordinary decimal or scientific notation. Calculations use the scaling plan's bounded exact arithmetic for supplied reductions.

In `adjustments.json`, select a row in `hours` by CPC, local hour and product (null for the CPC). For a resolved scope, match `contributing_lpars` and `applied_components` to `lpar_hours[].components` at the same CPC and hour. Null means missing, while zero is supplied. Look up each component in `component_evidence` for the rule and `site_reference_unverified` status. Without the entire evidence block the legacy calculation remains available and all components are `unattested`. The input file digest is `credits_sha256` in `input-digests.json`. References describe the baseline only. A modeled scaling change carries no site approval.

### Independent evidence still required

The operator must confirm approval, dates, contractual scope and disjoint populations. Distinct identifiers cannot detect overlapping transactions assigned different labels. Keep references suitable for disclosure to anyone receiving the archive. For each comparison supply a matched full usage month, site clock, CPC and native image mapping, complete gross LAC and product activity with exclusions, contract version and site review. Include an independent BMC export for the same run with per-component hourly values, gross and adjusted product and CPC series, peak ties, and examples of zero and missing coverage.

* **[Mobile and zCAP](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Working-with-combined-MSU-reduction-data/)** — Supply original Mobile and cloud workload classifications and measurements, native reduction files, dated conversion and overlap rules, eligible product families and separate expected Mobile, zCAP and combined R4HA credits for the same LPAR-hour.
* **[Container](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Managing-Container-Pricing/Overview-of-Cost-Management-support-for-Container-Pricing/)** — Supply a whole-LPAR solution and a collocated solution with dated IDs, Tenant mappings, workload measurements, eligible products and the applicable contract terms. Include separately calculated activity R4HA and Container-only credits for each, including an hour with another reduction.
* **[Integrated Workload Pricing](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/UIE-and-SCRT-commands/Adding-Integrated-Workload-Pricing-command-to-Model-Builder-Tasks/)** — Supply the site's IWP command and options, covered products and workload assignments, measured service, effective rule and expected per-product results with and without IWP, including an overlapping population and an ineligible product.

These inputs are needed to validate native discount calculations. The Workbench subtracts supplied R4HA amounts and does not derive a discount or certify an invoice. Set `COST_ANALYZER_TEST_BROWSER` to a local browser executable to include the linked-page test.
