# Hourly product evidence and declared NO89 scope

Use the local archive builder with the internally aligned synthetic capacity and registration records. The values, product IDs and unit rates in this example are invented. The records use January 10, 2025 from 08:00 to 12:00 in one fixed site clock. Regenerate the product fixture with `python examples/make_evidence.py`.

```sh
python cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw --map examples/synthetic70-map.csv --model examples/evidence-model.json --out evidence.zip
```

The example has 24 product/LPAR-hours. Twelve are active and twelve are inactive. DEMO-REGISTERED reaches 155 MSU on CPC-A at 10:00 and 85 MSU on CPC-B at 08:00. DEMO-DECLARED is in scope only on DEMOA1 and reaches 100 MSU on CPC-A.

## Model configuration

- `registration_systems` binds each exact pair of SMFID and system name to one CPC/LPAR. Use one fixed, unambiguous local clock and one system identity per member during the model period. Separate or remap extracts before analysis when an identity is reused. Source filenames do not uniquely identify an LPAR.
- A product's `activity.type` of `registration89` uses its configured case-sensitive `owner` and exact list of `product_ids`. Check both against registrations from a representative sample. Leave embedded punctuation as actually registered. A matching registration establishes observed activity even with zero TCB/SRB seconds. This is an explicit scenario rule requiring site validation. IBM documented a product ID collision across vendors in APAR OA60126.
- `accepted_flags` defaults to the single hexadecimal byte `00`. A matching PID with any other/missing flag produces unknown unless another accepted registration establishes presence. This conservative default can leave legitimate registrations unresolved. Additional byte values should only be added as part of a site-reviewed registration model with known semantics.
- A product's `activity.type` of `no89` applies its `members` declaration over the entire selected reporting period. Use the strings `ALL` or `NONE`, or a list of CPC/LPAR objects. Match the list to the site's applicable IBM NO89 parameter product and scope. This scenario implementation does not contain the official eligible product catalog or interpret SCRT JCL.
- Set `registration_extract_complete` to true only when the supplied 89-1 data includes the full unfiltered record stream for every selected system and hour, including all continuation records. For every member/hour, the estimator also checks that the union of relevant recording intervals spans the whole hour before inferring absence or resolving a NO89 declaration. An attestation alone cannot fill a time gap. The raw decoder preserves usage and recording times separately. A missing continuation in an otherwise fully spanned hour cannot be discovered using interval coverage alone.
- The audit reports matching registrations, complete negative evidence, unreviewed flags, unmapped roster members, partial coverage and unconfirmed completeness as distinct outcomes. An observed matching registration can establish presence during an hour even if other evidence from that hour is missing. The status of one product never implies visibility into a different product.

Use [NO89 Model Builder import](NO89.md) to declare this same membership from a supported BMC command file or local browser paste. The import does not change the coverage policy or interpret SCRT/IBM eligibility.

## Simultaneous cross-CPC product peak

An `aggregate_groups` entry selects a single configured product and two or more CPCs. For each hour the estimator adds the member CPC values at that same hour, then finds the largest sum in the selected period. This preserves non-coincident peaks. The example's group is 155, 161, 155 and 145 MSU in the four consecutive hours. The peak of 161 differs from 240, the sum of each CPC's independent peak. Per-hour subtotals, tied peaks, distinct second peaks and coverage are available. Missing any member's product evidence or capacity leaves that hour unknown and suppresses the group charge and sensitivity amounts. Optional `bands` on the group define a separate illustrative group tariff. The report shows how the charge would change if the overall group peak increased or decreased by one MSU; these are changes to the peak itself, not guarantees for a one-MSU reduction in a particular hour. The group model has no product family union, MVM, CMP base factors or automatic mapping to IBM contracts.

## Interpretation and validation

The usage bucket must be the hour beginning at its recorded start and ending exactly at the next hour; recording coverage uses half-open intervals. Validate that convention against a sample captured at your installation before pricing. Each hour of a declared product requires complete SMF89-1 coverage as a conservative local evidence-quality policy. The IBM guide describes SMF 70-1 and both 89 subtypes as inputs and IBM reports missing 89 data. This implementation uses 89-1 registrations and site declarations; it does not replicate the SCRT subtype-2 product-state engine, official eligibility catalog, boost or container intersection rules, exclusions or every SCRT behavior around missing hours.

Compare every auto-derived product/LPAR/hour to a reference trace at the same service level. Test an absent hour, duplicate records, zero CPU registration, wrong owner, mixed registration flags, a losing product peak after a workload shift, two equal monthly peaks and an entire LPAR omitted. Check price separately against the contract's metric, effective date, groups and eligible adjustments. CMP needs multiplex membership, product families and contract base values. A TFP consumption estimate needs production/dev-test classification and entitlement data. Direct BMC comparisons require the same assigned workloads, agreement settings and simulation inputs.

Sources

- [IBM system ID section and usage hour](https://www.ibm.com/docs/en/zos/2.5.0?topic=rm-system-id-section)
- [IBM recording interval](https://www.ibm.com/docs/en/zos/3.2.0?topic=rm-record-product-section)
- [IBM subtype 1 usage entries](https://www.ibm.com/docs/en/zos/2.5.0?topic=data-subtype-1-usage-section)
- [IBM APAR OA60126 on validating product owner](https://www.ibm.com/support/pages/apar/OA60126)
- [IBM APAR OA54648 on missing paired SMF data](https://www.ibm.com/support/pages/apar/OA54648)
- [IBM Sub-Capacity Reporting Tool user guide](https://www.ibm.com/docs/en/SSLTBW_3.1.0/pdf/scrt-30-1-0.pdf)
- [BMC CMP configuration](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm263/Customizing-after-installation/Managing-Country-Multiplex-Pricing/Setting-up-Cost-Management-to-support-CMP/)
- [BMC TFP planning](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm252/Using/Developing-cost-reduction-plans/TFP-Planning-tool-overview/)

## Product peak exclusions

EXCLUDE89 rules are configured separately from activity derivation. They can withhold selected known contributions from peak ranking without editing the registration records or changing the activity audit. See the [model, verification example and evidence limits](EXCLUDE89.md).
