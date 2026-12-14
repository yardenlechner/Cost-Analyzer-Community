# Modeled PricingPlex utilization

The Workbench can combine the **same-hour** R4HA values of a modeled product or MVM family across the CPCs you explicitly assign to a PricingPlex. The report keeps each CPC contribution, including when more than one hour ties for the first or second distinct value. It never adds CPCs' maxima from different hours.

BMC 26.4 documents assigning CPCs to a PricingPlex through **Manage CPC Configurations** and selecting all CPCs of the PricingPlex in **Monthly Reporting** when Sysplex pricing is enabled. BMC's separate Country Multiplex Pricing reports show coincident utilization and CPC contributors. The model here implements the utilization comparison only. It does not turn on native Sysplex or CMP pricing, infer customer configurations, infer which products qualify as a licensed family, or derive base fees, factors or license charges. [CPC configuration](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Managing-CPC-Configuration/Using-the-Manage-CPC-Configurations-tool/) · [Monthly report selection](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Working-with-the-Monthly-Reporting-selection-panels/) · [CMP contribution analysis](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Managing-Country-Multiplex-Pricing/Understanding-Country-Multiplex-Pricing-reports/)

## Define membership in the model

```json
{
  "usage_period": "bmc",
  "pricing_plexes": [
    {
      "name": "Demo East",
      "product": "DEMO-REGISTERED",
      "membership": [
        {"start": "2025-01-02", "end": "2025-02-02", "cpcs": ["CPC-A", "CPC-B"]},
        {"start": "2025-02-02", "cpcs": ["CPC-A"]}
      ]
    }
  ]
}
```

Use CPC keys from the model and either one exact product key or one family key, never both. A site's membership snapshot starts at a whole local hour, inclusive. Its optional end is exclusive. Date-only values mean 00:00, and an omitted end carries the declared snapshot forward until the end of the report. Each interval must contain at least one distinct configured CPC. Intervals must not overlap in a plex/product, and a CPC cannot be assigned to two plexes for the same product at the same time. Different products and families are independent scopes. Gaps are explicit periods without modeled membership. Midmonth changes are supported as Workbench input intervals, not asserted to replicate BMC's native monthly configuration changes. All CPC observations must use the same unambiguous model site clock. Matching the displayed hour is not multi-time-zone alignment or reconciliation of daylight-saving changes.

The selected [usage policy](USAGE-PERIOD.md) controls grouping and denominators. In BMC mode, January includes every hour of February 1 and ends February 2 at 00:00. The PricingPlex report lists only membership in effect within the selected usage month, with displayed slices clipped to its bounds. The archive's `pricing-plex-monthly.json` also retains the original declared schedule. Hours covered by that schedule but outside the capture are counted separately from unresolved hours or hours with no membership.

## Read the comparison

In **MLC Monthly Summary**, select a usage month and all the relevant CPCs, then choose the **PricingPlex and product**. The whole scope stays fixed when you uncheck a CPC, and the associated plex view and export are withheld until all effective CPCs for the month are selected. Former members can remain visible in the hourly columns as **Not a member**. They never affect the aggregate for that hour. A one-CPC snapshot simply uses that CPC's eligible value.

The input to the sum is each member's ordinary scoped-gross product R4HA (hourly mean raw LAC after modeled EXCLUDE89). A partially excluded CPC can still contribute its eligible value. A fully excluded CPC has no contribution. If all expected CPCs are excluded, there is no candidate. If a member is expected but lacks capacity or resolved product activity, the aggregate is unresolved, though other CPC values remain visible for audit. A known inactive product can contribute a real zero. An absent membership or an unresolved observation does not. Altering the plex does not alter standalone product peaks, independent aggregate groups, MVM metrics, reductions or their existing scenario prices.

**Export PricingPlex hourly CSV** writes one aggregate row per modeled hour plus separate CPC evidence rows. The `Evidence scope` column identifies them, and `Aggregate MSU` is populated only on the aggregate row. CPC statuses and contributions are separate columns. The CSV includes the usage bounds, effective CPCs per hour, the peak indicators and their clock and coverage evidence, and native pricing status. The coverage fields are repeated scope metadata, not values to add across CSV rows.

### Read individual and multiplex peak indicators

The **Individual CPC peaks** table ranks each CPC's observed values only at hours when it is an effective member of the selected plex, product or family, and usage month. It lists all tied timestamps and identifies the earliest at that value. **CPC peak** marks one of those hours. **Multiplex peak** marks a contributing CPC at a highest rankable same-hour plex total. **Both** means the two occur at the same hour. The separate **CPC contributions at the Multiplex peak** table expands every tied multiplex first peak with the actual same-hour contributions. The previous second distinct aggregate remains a separate level and does not qualify for a first-peak marker. No independently observed CPC maximum is added to the plex or carried over from a different hour. These indicators do not establish native pricing or which peak IBM would bill. [BMC 26.4 peak indicators and CPC drill-down](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Managing-Country-Multiplex-Pricing/Working-with-Country-Multiplex-Pricing-reports/)

Coverage compares rankable hours with scheduled effective hours for the plex and for each individual CPC. The report separates missing member evidence, known exclusions, conflicting clocks, assumed site clocks and scheduled hours outside the modeled capture. A measured inactive zero can rank. An excluded or nonmember hour cannot. An individually valid CPC peak can still be marked when a peer is missing or disagrees on UTC timing. The aggregate for that hour is withheld. If a CPC's own writers conflict, its individual value is not ranked or presented as an evaluated contribution, even when the raw numeric source remains visible in the audit JSON. Recover a complete comparison by selecting all effective CPCs, supplying the missing capture or product evidence, and resolving actual site-clock contradictions before rebuilding. An observed peak with partial rank coverage is not a verified full-period maximum.

## Add a coincident MVM family scope

Use a configured [MVM family](MVM.md) instead of a product, with the same explicit membership schedule. A family and a product can share a label without referring to the same scope.

```json
{
  "pricing_plexes": [
    {
      "name": "Demo East",
      "family": "Demo Versions",
      "membership": [
        {"start": "2025-01-02", "end": "2025-02-02", "cpcs": ["CPC-A", "CPC-B"]},
        {"start": "2025-02-02", "cpcs": ["CPC-A"]}
      ]
    }
  ]
}
```

The family row reuses the [MVM per-CPC evidence](MVM.md) for the selected usage month. A [dated version roster](MVM.md#change-versions-by-usage-month) changes the contributing versions independently of the hourly CPC membership schedule. The screen, JSON and family CSV list the selected month’s versions. Apply modeled EXCLUDE89 separately to each version and take the union of surviving eligible LPARs on each CPC. An LPAR contributes its raw hourly mean LAC once, even if two versions remain active. Next, sum the family contributions across the CPCs effective at the **same** site hour. Do not add version values or independent CPC maxima. A member not opted in to MVM for that usage month, missing expected LPAR/CPU evidence, or unresolved activity withholds the aggregate hour. A known inactive member contributes zero. A fully excluded member contributes no amount, and if all members are excluded there is no candidate. A removed CPC is not a member, even if its data are still present. These are observed levels from the rankable window set, not certified whole-period maxima if evidence is incomplete.

When writer clock evidence is available, all modeled LPARs of effective CPCs must have the same recorded UTC start to verify the coincidence. Conflicting or ambiguous clocks withhold the product or family's aggregate candidate, even if one member reports inactive zero. Nonmembers are ignored. If the available evidence does not conflict but some writer clocks cannot be corroborated, the report labels the value as relying on the common site-local clock declaration and leaves the equivalent UTC label blank. This is not time-zone normalization. Clock conflicts and modeled-clock counts appear in the screen and export for both types of PricingPlex. This does not change the standalone single-CPC product or MVM utilization reports.

Choose the **MVM family** in **MLC Monthly Summary → Modeled PricingPlex utilization**. As for a product, all CPCs that are effective at any time in the selected period must be checked to view or export the scope. The family CSV identifies the family and versions, contains the equivalent UTC start if verified, and includes each CPC’s distinct eligible LPAR contributions. Unresolved or nonmember contributions remain blank. The archive's `pricing-plex-monthly.json` retains the full hourly evidence including the writer UTC candidates. The standalone single-CPC MVM rows are unchanged. No pricing, license entitlement, CMP eligibility, SVC decision, or imported-reduction family calculation is produced. BMC documents comparing simultaneous MLC family utilization with the sum of the CPC first peaks and drilling down to the contributors. Nothing here verifies native BMC or IBM SCRT output. [BMC CMP family and contributor reports](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Managing-Country-Multiplex-Pricing/Understanding-Country-Multiplex-Pricing-reports/)

### Reproduce the family peak

Open **PricingPlex MVM family** in `Start.html` and select **MLC Monthly Summary**, or run the normal CLI on the checked-in synthetic inputs.

```sh
python3 cost_analyzer.py examples/pricingplex-mvm-70.rdw examples/pricingplex-mvm-89.rdw \
  --model examples/pricingplex-mvm-model.json --map examples/synthetic70-map.csv \
  --out plex-mvm.zip
```

Under the BMC usage period, February 1 is in January's report. The CPC-A family series at 20:00–23:00 is **70, 85, 155, 145**. CPC-B is **130, 115, 100, 0**. The coincident first peak is **255 at 22:00 site local**, not the **285** sum of the separate CPC maxima. The second distinct value is **200**, tied at 20:00 and 21:00. The first peak includes 100 from DEMOA1, 55 from DEMOA2 and 100 from DEMOB1. CPC-A is marked **Both** there at 155. CPC-B is marked **Multiplex peak** with its 100 contribution, and separately marked **CPC peak** with its own 130 at 20:00. DEMOA1 has both versions active and is counted once. At the February 2 boundary CPC-B leaves; CPC-A reaches **155 at 02:00**. The ordinary product scope reaches **200** in January and **145** in February, a separate calculation. The normal-path tests remove an included LPAR sample, remove activity, change MVM applicability, test zero and exclusions, and make the writer clocks disagree. [Acceptance and fixture rebuild](test_pricingplex_mvm.py)

With Playwright available, exercise the same built-in fixture through the real hosted upload and offline demo downloads.

```sh
COST_ANALYZER_MVM_CHROMIUM=/usr/bin/chromium node tests/pricingplex-mvm-hosted.cjs
```

## Reproduce the product boundary

Open **PricingPlex membership** in `Start.html` then select **MLC Monthly Summary**, or generate the synthetic comparison using the same defined 70-1/89-1 patterns as the checked-in evidence inputs:

```sh
python3 examples/make_pricingplex_demo.py pricing-plex-demo
python3 cost_analyzer.py pricing-plex-demo/pricing-plex70.rdw pricing-plex-demo/pricing-plex89.rdw \
  --model pricing-plex-demo/pricing-plex-model.json --map examples/synthetic70-map.csv \
  --out pricing-plex-report.zip
```

The February 1 CPC-A values are 70, 85, 155 and 145. CPC-B contributes 85, 76, 0 and 0. The coincident January report peaks at **161 at 21:00**, not the 240 sum of CPC-A's and CPC-B's separate maxima. The second level is 155 at 20:00 and 22:00. At the February 2 BMC boundary CPC-B leaves, so the February report uses CPC-A alone and peaks at **155 at 02:00**. The same CPC-B measurements remain available in the separate ordinary views. This is synthetic evidence, not reconciliation against licensed BMC or IBM SCRT output. [Acceptance](test_pricingplex.py)
