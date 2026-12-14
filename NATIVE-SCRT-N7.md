# Compare native SCRT N7 consumption and hourly dispatch

Upload the original native **IBM SCRT N7** report and its scope JSON under **Full analysis**, then open **Native SCRT N7 dispatch comparison** from the Capacity report. It is separate from the N5 rolling LAC comparison and P5 product comparison. It needs neither a product selector nor the **Historical caps** option.

The supported input is the single-machine SCRT **28.2.3** native MVM layout, encoded in CP037 with `0x15` record separators. The hardware scope names the modeled CPC, exact B5 machine serial and type/model, usage month for C5, and `clock_basis: "site_local"`. The model's roster must match M5's LPARs with input, and its local window must fit inside the M5 CPC span. The model also supplies explicit UTC bounds. The import checks B5 Machine MSU Consumed against the N7 CPC total, binds physical RMF machine, LPAR and SYSID, and corroborates one recorded RMF offset. An interval with a contradictory offset is rejected if it overlaps either modeled window, even when it starts outside. A neighboring interval that only touches the boundary on the nominal grid does not overlap. 

The report keeps **consumption in MSU** distinct from **hourly rate in MSU/h**. It uses the normal RMF 70-1 estimator. Effective shared GP CP dispatch time is multiplied by the physical CPU service rate for each interval. The resulting quantities are summed without rate normalization for total consumption. Hourly rates use the recorded interval durations and are normalized separately. Summing rounded hourly rates does **not** give the exact sampled volume.

## CLI template

Supply your own matching files in a private local directory. The names below are placeholders.

```sh
python cost_analyzer.py capture.rdw --model model.json --native-scrt-n7 report.csv --native-scrt-n7-scope scope.json --out comparison.zip
```
