# Monthly reference reconciliation

Build a normal modeled report with `--monthly-reference REFERENCE.json` and open **Monthly reference reconciliation** from **MLC Monthly Summary**. In hosted Workbench, provide the same file in the full model form's optional monthly-reference field. The link names the prepared comparison's usage month, CPC and product. It does not change scope when the unrelated Monthly Summary selectors change. The ZIP contains `monthly-reference.html` and `monthly-reference.json`, and records the supplied file's SHA-256 in `input-digests.json`. Prices are not part of either comparison output.

This is a normalized, user-supplied reference format, not a BMC or SCRT CSV importer. Normalize an independently obtained hourly series before running it. The source and alignment texts are the operator's attestations. The SHA-256 confirms which bytes were compared, not who produced them or whether the reference was accurate.

## Reference JSON

```json
{
  "format": "workbench-hourly-reference-v1",
  "scope": {
    "usage_period": "calendar",
    "usage_month": "2025-01",
    "cpc": "CPC1",
    "product": "zOS",
    "basis": "raw_product_r4ha",
    "lpar_roster": ["A", "B"]
  },
  "coverage": {
    "kind": "sample",
    "start_local": "2025-01-01T00:00:00",
    "end_local_exclusive": "2025-01-01T01:00:00"
  },
  "provenance": {
    "source": "IBM published arithmetic example, page 14, example hour 1",
    "alignment": "Example hour 1 mapped to a synthetic site-local recording clock."
  },
  "hours": [
    {
      "hour": "2025-01-01T00:00:00",
      "state": "measured",
      "msu": "100",
      "lpars": ["A", "B"]
    }
  ]
}
```

- **Scope.** Use the exact existing product and CPC keys and all modeled LPAR names for that CPC. The period is `calendar` (first day to first day) or `bmc` (second day to second day), according to the report model. All clocks are site-local whole hour starts without time-zone suffixes (use the same unambiguous clock, not a UTC conversion). Set `basis` to `raw_product_r4ha` when no applicable EXCLUDE89 rule is active in the comparison range, or `exclude89_product_r4ha` when one is. A rule elsewhere in the month does not change the basis of a sample it does not touch. Family, coincident CPC, cap-adjusted and price metrics are not accepted as ordinary product R4HA.
- **Range.** `sample` may span less than the usage period. To request a `full_period` comparison, use the exact full usage-period bounds computed by the model. The comparison begins inclusive and ends exclusive. A full-period declaration is not proof of coverage. Rows outside the usage period or duplicate hours are rejected. A reference row inside the usage period but outside the declared comparison range is reported as extra reference evidence; additional resolved Workbench hours outside the range are listed separately and never affect sample ranks.
- **States.** `measured` needs a nonnegative decimal string (not a JSON number) and an explicit list of eligible active LPARs for that hour. A known inactive hour is measured zero with an empty eligible list. For `excluded` (modeled EXCLUDE89 only), `unknown`, and `missing`, use null for both MSU and the eligible list. Omitted reference rows are counted separately. The Workbench side distinguishes missing capacity, unknown activity, and hours outside the modeled capture without turning any of them into zero.

Comparisons require the same declared basis and hourly eligible LPAR membership. The signed delta is exact Workbench minus reference for paired measurements. Differently scoped or unresolved rows have no delta. The first and second distinct levels and all tied hour starts are compared only if every hour in the declared range is resolved with matching coverage state and eligible LPARs, and at least one pair measures MSU. Agreeing excluded hours are resolved coverage but never take part in ranks. A sample match explicitly does not verify the month's peaks or bill. A full-period match in this tool is agreement with the supplied reference, not an audit of its source, licensed BMC output, or IBM eligibility.

## Reproduce the evidence

The repository's `examples/published-hours.csv` reconstructs the printed IBM LPAR contributions for example hours **1, 2, 3, 719 and 720**. The normalized z/OS reference independently transcribes the example arithmetic into five site-local synthetic hour starts. It verifies the 130-MSU point, and the second distinct level among only these five points is 110 MSU. The Db2 reference compares the three published measured points at 70, 75, and 50 MSU. The other Workbench hours are outside that sample; their modeled inactive zeros are not independently reported IBM measurements. No missing middle hours or original capture are inferred. [IBM public arithmetic illustration, page 14](https://www.ibm.com/about/software-licensing/assets/zsw_licensing/IBM-Z-Software-Webpages.pdf#page=14)

Run directly from prepared Workbench intervals:

```sh
python3 monthly_reference.py examples/published-hours.csv --model examples/model.json \
  --activity examples/presence.csv --reference examples/published-reference-zos.json \
  --out reconciliation.json --html reconciliation.html
```

For an ordinary binary-to-report build, reframe those same published LPAR input values as **synthetic**, quarter-hour, minimal-layout 70-1 records. This tests the Workbench entry point, not real z/OS or SCRT collection.

```sh
python3 examples/make_monthly_reference_demo.py /tmp/monthly-ref-demo
python3 cost_analyzer.py /tmp/monthly-ref-demo/published-hourly-synthetic70.rdw \
  --model /tmp/monthly-ref-demo/published-hourly-model.json \
  --map /tmp/monthly-ref-demo/published-hourly-map.csv --activity examples/presence.csv \
  --monthly-reference examples/published-reference-zos.json --out reference-report.zip
python3 -m unittest -v test_monthly_reference
```

In addition to the published samples, the tests use a **synthetic** 696-hour BMC February period with independently specified ties. They mutate a value beyond ordinary decimal context, exchange peak hours, move one reference hour outside the sample, omit hours, and vary coverage and eligible membership. Browser acceptance follows the comparison link in the normal Monthly Summary. Same-input authentic site SMF, agreed scope and an independently normalized complete customer-month report remain necessary for a real monthly comparison.

To exercise the hosted upload and its actual ZIP download, run the optional Playwright check (Playwright must be available to Node). It uploads the synthetic 70-1 file and a 1.125-MSU reference change, opens the linked reconciliation and reads the packaged evidence.

```sh
COST_ANALYZER_REFERENCE_CHROMIUM=/usr/bin/chromium node tests/monthly-reference-hosted.cjs
```
