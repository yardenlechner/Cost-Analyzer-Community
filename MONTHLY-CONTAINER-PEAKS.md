# Container detail at monthly peaks

Open **MLC Monthly Summary**, select a usage month and the CPCs in scope, then choose a CPC total or a standalone product and one of its observed peak hours in **Container detail at the gross monthly peak**. The first-ranked gross value and its tied hours are exactly the existing Monthly Summary candidates. The member list is recomputed at every occurrence and uses the product's activity and modeled EXCLUDE89 decisions. CPC scope uses the raw members at the hour. An observed maximum in partial capture is not a complete-month maximum. Coverage counts modeled site-hour labels, not verified physical concurrence. Recorded clock conflicts anywhere on the CPC in the usage month are flagged even when the selected occurrence is elsewhere. A product with observed inactivity can have zero and no eligible LPARs, unlike a product with no rankable hour.

This is a local slice of BMC 26.4's [Working with Container Pricing in MLC Monthly Summary Reports](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Managing-Container-Pricing/Working-with-Container-Pricing-in-MLC-Monthly-Summary-Reports/). It separates **Container R4HA at Peak** from **Combined MSU Reduction** and distinguishes whole-LPAR containers from explicitly mapped Collocated Tenant activity. The Workbench anchors this detail on observed **gross** peaks selected in its own report. It does not claim the same BMC peak election. The adjusted maxima remain in the separate gross and adjusted monthly peaks panel.

## Inputs and trust

The report is off unless `--monthly-container-peaks` is passed (enable **Container details at the monthly peak** in the advanced Workbench form). At least one declaration is required. Use `--container-commands` for [whole-LPAR declarations](CONTAINER-DECLARATIONS.md), the following optional model object for Collocated evidence, or both for disjoint LPARs.

```json
{
  "container_peak_detail": {
    "reduction_component": "Container",
    "collocated": [
      {"cpc": "MY-CPC", "lpar": "MY-LPAR", "solution_id": "Site-Tenant",
       "policy": "POLICY", "tenant_class": "AUX"}
    ]
  }
}
```

- The declared scope covers the receiving model's effective start/end, with no inferred renewals or dates. Aliases are exact and CPC-scoped. A modeled LPAR can have one solution and kind. A Collocated solution can specify several exact WLM policy and Tenant class pairs on that LPAR. Duplicate class mappings or competing solutions or kinds on one LPAR are rejected. The site's single LPAR reduction is shown once and is never divided between or repeated across the classes.
- `reduction_component` defaults to the exact component name `Container`. Use the same ordinary [reduction policy and CSV](REDUCTIONS.md) as other monthly reports. The Container amount is the named site-supplied value, in R4HA MSU, at this CPC/LPAR and site-local hour, only when enabled for the selected scope. If the component is scoped out, an available source value appears separately as **not applied**. Combined uses only enabled components at this very LPAR/hour and is blank if one is missing. Explicit zero is preserved, including a zero Container value while Combined is partial. Neither turning on the detail nor a declaration changes any existing reduction policy, gross peak or prices.
- Whole-LPAR audit metadata is compared with recorded machine type, serial and image when available. A positive identity contradiction or positive recorded CPC clock conflict withholds affected reductions. Missing affirmative identity is labeled site-declared only. Raw LPAR R4HA remains separate. It is gross modeled usage, not a container reduction or Collocated-only activity.
- To show [Tenant observations](TENANT-REPORT-CLASSES.md), supply the normal `--derive-profiles` inputs with explicit SID map and matched service/capacity evidence. A mapped class is admitted only on its exact matched writer and clock hour. GP seconds and million SU come from native SMF 72-3 Tenant service with a matching 70-1 rate. Missing evidence cannot supply zero, and a partial observation shows only known intervals and quantities. Mapping without derived capture is visible as such. Ordinary report classes with the same name do not qualify. Tenant observations never supply or validate an R4HA amount and are not added to service-class totals.

The report does not derive an annual or total container consumption metric, infer whole-LPAR/Collocated license eligibility, convert Tenant units to reductions, or calculate discounts, charges or bills.

## Reproduce

```sh
tmp=$(mktemp -d)
python examples/make_monthly_container_peaks_demo.py "$tmp"
python cost_analyzer.py "$tmp/monthly-container-demo.rdw" \
  --model "$tmp/monthly-container-demo.json" --map examples/tenant-report-classes-map.csv \
  --container-commands "$tmp/monthly-container-demo.txt" --reductions "$tmp/monthly-container-demo.csv" \
  --derive-profiles --monthly-container-peaks --out "$tmp/report.zip"
```

The fixture is derived from the checked-in native Tenant demo. In BMC January 2025 (mapped billing label March), product `DEMO <REGISTERED>` ties at 69.75 MSU at 10:00 and 11:00 on January 10. At 10:00 only `DEMOA1` is eligible, with an explicit zero Container amount and missing zCAP, so Combined is blank. At 11:00 both members are eligible. A's Container amount is missing. B's Container amount is 0.125 R4HA MSU and Combined is 0.875. B's explicitly mapped AUX has separately observed 80 GP seconds and 12 million SU. OTHERTR is partial at 6 known GP seconds, and NOCLASS is missing. The `B-ONLY` product does not enable Container, even though a source amount exists.

The ZIP includes `monthly-container-peaks.json` and `monthly-container-peaks.csv` across all scopes and occurrences. **Export selected peak CSV** downloads matching records for the selected occurrence only. CSV has one peak record and separate LPAR and Tenant records, so exports do not repeat reductions on each class row. The file carries the actual usage bounds and the billing label only if explicitly mapped. The bundled `Start.html` opens the same report under **Container detail at monthly peaks**.

For an independent hourly site activity series and the monthly maximum, see [Container MAX R4HA](MONTHLY-CONTAINER-ACTIVITY-MAX.md). The MAX is not the reduction at a product peak.
