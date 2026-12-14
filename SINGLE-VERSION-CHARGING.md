# Record or clear a Single Version Charging declaration

BMC links two MLC product versions in the MSU Cost Editor. The operator edits the row for the newer version, selects the older product ID, and can later clear the association. Workbench records a site declaration with explicit dates. It does not infer which version is newer, decide whether the contract allows the relationship, waive a fee, or calculate a charge. [BMC 26.4 Specifying Single Version Charging](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Editing-the-cost-coefficients/Using-the-MSU-Cost-Editor/Specifying-Single-Version-Charging-for-specific-MLC-products/)

Supply the state with `--svc-terms` and/or submit one change with `--svc-edit` during a normal report build. In the hosted Workbench these are the saved declaration and link/clear file fields under Full analysis. Open **Single Version Charging declarations** from Capacity and choose a usage month. The audit works with prices hidden. When prices are separately enabled, the ordinary report still shows only its original standalone scenario prices and labels them as not SVC-adjusted.

## State and edits

A state file has schema `workbench-svc-terms-v1`, the model's `usage_period` and a `terms` list. For the first link you can omit the state file. A saved file is portable as data and contains no model tariff or usage amounts. The optional edit file takes this form:

```json
{
  "schema": "workbench-svc-edit-v1",
  "usage_period": "bmc",
  "action": "link",
  "term": {
    "newer_product": "DEMO-REGISTERED",
    "older_product": "DEMO-DECLARED",
    "start_usage_month": "2024-01",
    "end_usage_month_exclusive": "2024-02"
  }
}
```

The site chooses both exact configured product IDs. The scope is site-wide as a declaration, not established separately on any CPC. Bounds are whole usage-month labels, start inclusive and end exclusive, on the model's `calendar` or `bmc` basis. These are not billing-month labels. Adjacent or disjoint terms are allowed, but each product can take part in at most one link in a given month, in either role. A duplicate, overlapping, self-link, unknown ID, or duplicate JSON key is rejected. To clear a term, set `action` to `clear` and supply the exact existing pair and bounds. Clearing is not a partial split, and it leaves disjoint terms untouched. A failure leaves input files and any previous report intact.

If the model explicitly places the products in different MVM families, the tools reject the contradictory association. For [dated MVM families](MVM.md#change-versions-by-usage-month), both products must appear in that month’s roster to corroborate a shared family. This does not verify IBM product equivalence. Without a shared family the grouping is not corroborated. The audit flags CPCs where modeled MVM for either product coincides with a declared term, including in the before state of a clear. It does not resolve MVM/SVC contract interaction, treat PricingPlex evidence as CMP licensing, or change MVM or PricingPlex calculations.

## Reproduce the transition

```sh
python examples/make_usage_period_demo.py /tmp/svc-example --mvm-audit
python cost_analyzer.py /tmp/svc-example/usage-period70.rdw /tmp/svc-example/usage-period89.rdw \
  --model /tmp/svc-example/usage-period-model.json --map examples/synthetic70-map.csv \
  --svc-terms examples/svc-prior-terms.json --svc-edit examples/svc-link.json --out /tmp/svc-example/linked.zip
unzip -p /tmp/svc-example/linked.zip svc-terms.json > /tmp/svc-example/linked-terms.json
python cost_analyzer.py /tmp/svc-example/usage-period70.rdw /tmp/svc-example/usage-period89.rdw \
  --model /tmp/svc-example/usage-period-model.json --map examples/synthetic70-map.csv \
  --svc-terms /tmp/svc-example/linked-terms.json --svc-edit examples/svc-clear.json --out /tmp/svc-example/cleared.zip
```

The example links January 2024, whose usage period ends at local midnight on February 2, and keeps a separately declared March term. In the audit, February is after the edited term and neither link applies there. The January record becomes not linked when cleared, leaving March in the saved state. The January CPC-A MVM overlap does not determine a charge or establish a waiver. Rows distinguish modeled usage labels from extra term boundaries outside capture. Neither means usage is complete. The portable `Start.html` includes the link and clear examples.

Download `svc-terms.json` to reopen the saved state without an edit. Download `svc-edit-input.json` to reproduce the operation with the prior terms and original model. If the run used a coefficient adjustment or NO89/EXCLUDE89 commands, repeat those model-changing inputs too. The replay is bound to the effective model, normalized prior terms and requested change. It does not depend on the contents of the SMF capture. The archive and interactive report both offer `svc-audit.json` and `svc-audit.csv` with bounded before/after states, family evidence, and unverified eligibility. [CLI acceptance](test_single_version_charging.py) · [Hosted and portable downloads](tests/single-version-charging-hosted.cjs)
