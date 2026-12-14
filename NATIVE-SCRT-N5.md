# Compare native SCRT N5 hardware peaks

Upload the original CP037 SCRT report and an explicit scope JSON under the hosted Workbench’s **Full analysis**. Open **Native SCRT N5 peak comparison** from the capacity report. This is independent of the P5 product comparison. An N5-only build does not require a product selector or the **Historical caps** option. The model must give explicit UTC bounds for the modeled local window, and the selected CPC roster must exactly match the M5 LPARs with input.

The supported layout is the IBM SCRT **28.2.3** native MVM report, encoded in CP037 with `0x15` record separators. The scope names the modeled `cpc`, exact B5 `machine_serial` and `machine_type_model`, BMC-style `usage_month` for C5, and `clock_basis: "site_local"`. The modeled local bounds must stay inside the M5 CPC input span, itself inside the C5 period. The engine corroborates the physical machine, native LPAR and M5 SYSID in SMF and uses the recorded RMF clock only for a single unambiguous alignment. With arbitrary input, source fingerprints and writer binding are not external authentication.

The first table preserves each N5 value, occurrence count, first printed local hour and source record. A measured raw value and signed difference appear only if that exact local hour has a complete aligned observation outside a conflicting printed gap. The difference is raw minus native. An unmatched printed result is kept, not converted to zero. The second table ranks exact raw values independently within the modeled window, using equal-weight complete LPAR LAC samples and a sum of simultaneous complete LPAR means for the CPC. The raw ranking requires all modeled hours in that scope. The CSV and JSON retain raw tie hours. N5 only prints the count and first hour, so other N5 tie hours are not reconstructed.

## CLI template

Supply your own matching files in a private local directory. The names below are placeholders.

```sh
python cost_analyzer.py capture.rdw --model model.json --native-scrt-n5 report.csv --native-scrt-n5-scope scope.json --out comparison.zip
```
