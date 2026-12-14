# Historical contributors at the reported SCRT peak hour

Open **Historical caps** in a normal modeled report. With an independent P5 row, its **Contributor comparison at the reported P5 hour** panel pins the breakdown to that row's date and hour. It does not pick the Workbench winning hour. Select the aligned UTC hour for the product record, or a writer name to inspect that writer's evidence. Separate rows show where each modeled stage actually peaks and how many hours support it. The comparison is also in `historical-peak-comparison.json` and in the historical report data.

The panel shows the reported P5 contributor columns alongside raw LAC, the individual cap candidate and the after-group candidate. The signed difference is **reported P5 minus unrounded after-group candidate**, with exact fractional deltas in the archive JSON. A P5 integer is not used to round a modeled candidate or infer a general SCRT rounding rule. The conditional historical stages use recorded settings and modeled product activity, not native pricing or eligibility decisions. Existing historical scope rules apply, including the distinction from ordinary modeled EXCLUDE89 product peaks. No charges are compared.

## Import an original native P5 report


The scope JSON names the modeled CPC and product, its single `registration89` IBM product ID, the printed B5 serial and type/model, a `YYYY-MM` C5 usage month, and the explicit clock basis `site_local`. The modeled key can differ from the printed serial, but the selected physical RMF writers must corroborate the CPC type, plant and serial. The B5 model suffix is checked against the scope declaration, not independently matched to the RMF hardware model. P5 LPAR columns must exactly match the CPC's modeled LPAR roster without remapping their names. The selected hour must be within the modeled span, and that span must stay inside the C5 usage period and the M5 input span. M5 SYSIDs and U5 group members are checked against the selected hour's observed writers. Without a uniquely corroborated RMF local-to-UTC match or complete contributor evidence, arithmetic deltas are withheld. The import does not read an offset from the P5 timestamp.

The supported file is an IBM SCRT 28.2.3 single-CPC MVM report in native CP037 CSV with byte `0x15` record separators. The importer does not accept spreadsheet/ASCII/UTF-8 conversions, other SCRT layouts, multi-CPC/Plex reports, native BMC reports, or P5 copied into a plain text file. Required sections are B5, C5, E5, M5 and P5, with U5 required for named group columns. The selected E5 MLC value must agree with the P5 peak. Optional H4 and H6 evidence retains printed gap intervals and totals in the JSON. An absent section or blank total is unknown, not zero. H4 counts missing LPAR-hours, H6 counts missing CPC-hours, and neither substitutes for the other. A literal 0 in a P5 contributor is distinct from a blank. A blank withholds deltas even if the printed numeric contributors happen to sum to the peak. Malformed sections, duplicate selected rows, or contradictory identity or coverage are rejected without creating a report.

## CLI template

Supply your own matching files in a private local directory. The names below are placeholders.

```sh
python cost_analyzer.py capture.rdw --model model.json --historical-caps --native-scrt-p5 report.csv --native-scrt-p5-scope scope.json --out comparison.zip
```
