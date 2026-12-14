# Compare native SCRT E5 product values

Open **Native SCRT E5 product comparison** from the Capacity report after supplying an original SCRT CSV and an explicit scope JSON. In hosted Workbench, open Advanced, provide the capture, model, and both E5 inputs, then run the full report. The report ZIP and report page provide identical comparison CSV, structured JSON and original scope JSON.

## Read the comparison

The import supports the single-machine, CP037 SCRT 28.2.3 report structure and its **E5 PRODUCT SUMMARY INFORMATION** section. E5 MLC **Tool MSUs** are the value printed by SCRT, not a Workbench licensing result. The E5 rows do not print peak dates. The dates in the audit are modeled hours, not inferred SCRT times or imported P5 peak dates. Customer MSUs and Customer Comments are shown separately and never used in arithmetic. The report distinguishes a printed zero from a blank cell and lists IPLA values, including `(All)`, in their own table.

The scope declares the Workbench CPC, native machine serial and type/model, native usage month and clock basis. The report's C5 section identifies the supported SCRT version. Its `product_map` explicitly maps exact native MLC IDs to exact model product keys, one-to-one. When the mapped product uses `registration89`, its configured list must be that single native ID. Explicit manual activity and NO89 bindings are labeled separately. Unmapped native rows and mapped IDs not printed in E5 both remain visible; neither is treated as zero. No product is matched by its display name, nor is any IPLA row bound to a modeled MLC product.

The raw peak is the largest coincident hourly mean LAC sum across the product's modeled active LPARs with verified evidence. The eligible peak applies the model's EXCLUDE89. Neither includes imported reductions. A partially excluded hour retains the eligible subset; a fully excluded hour is removed from the eligible peak, not set to zero. Known inactivity and a measured zero both retain their numeric meaning. Missing capacity, missing clock evidence and unknown product activity are counted separately. The report lists all observed modeled peak times for each peak in the structured audit rather than choosing an inferred native time.

The audit validates B5/C5 machine and usage month, exact M5 writer roster with input, physical 70-1 machine and SYSID, and a single recorded local-to-UTC time basis. The audit shows the C5 reporting period, shorter M5 input span, H4 missing **LPAR-hours**, H6 missing **CPC-hours**, and M5 partitions without input. A difference is shown only for complete clock-bound modeled evidence over the matching M5 CPC span with no overlapping reported gap. It is the modeled **eligible** peak minus native **Tool** MSUs. The native run's licensing controls need not match the site model's eligibility rules, so a difference does not establish the cause, a rounding rule, full-month parity, or a charge.

## CLI template

Supply your own matching files in a private local directory. The names below are placeholders.

```sh
python cost_analyzer.py capture.rdw --model model.json --native-scrt-e5 report.csv --native-scrt-e5-scope scope.json --out comparison.zip
```
