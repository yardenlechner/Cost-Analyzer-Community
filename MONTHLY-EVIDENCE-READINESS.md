# Monthly evidence readiness

Open **Monthly evidence readiness** from Capacity Summary and select a usage month, CPC, and optionally an LPAR. The report audits input coverage before a monthly comparison. It includes the full usage period, the model’s intersection with that period, individual RMF writer spans, and hour-by-hour evidence. The HTML includes summary CSV and detailed JSON downloads that can also be read directly from the report ZIP. Each LPAR’s detailed JSON includes observed native machine, partition name and partition number in `physical_partitions`. The saved-month comparison uses these fields to check separately archived months.

## Run a synthetic check

```sh
python cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw --map examples/synthetic70-map.csv --model examples/mvm-model.json --monthly-evidence-readiness --out readiness.zip
```

Expect partial monthly coverage. For an independent comparison with your own matching capture and model, add `--native-scrt-coverage report.csv --native-scrt-coverage-scope scope.json`.


The native control is an original single-CPC IBM SCRT 28.2.3 CP037 file and a JSON object with `cpc`, `machine_serial`, `machine_type_model`, `usage_month`, and `clock_basis: "site_local"`. The selected machine must match B5. The C5 period and native source/scope SHA-256 remain in the JSON. The comparison uses C5 as printed and flags disagreement with the selected model’s usage window.

## Read the evidence

- The local model uses its configured usage-period policy. The SMF 70 span retains recorded subsecond endpoints for records starting within the modeled window. UTC model and observed hour labels require a consistent RMF offset. Missing capacity leaves the rate empty, and a measured zero remains numeric. Records and expected slots are separate counts.
- The input-wide SMF 89 count includes physical records by subtype. Only validated 89-1 registration records contribute writer-hour windows or registration entries. Repeated 89-1 records can increase the physical record count without increasing the number of writer-hour buckets. Declared NO89 membership and manual activity appear separately. A conflicting explicit writer binding or 89 partition/machine identity blocks readiness even when raw recording windows are present.
- Native M5 shows the CPC input span and each listed LPAR/SYSID. It distinguishes a printed no-input row from a missing section or missing modeled LPAR row. H4 shows missing LPAR-hours, distinguishing unmatched SMF 70/89 from active LPARs with no input. H6 shows missing CPC-hours. Both apply to the printed C5 scope. An absent section or blank total remains unknown. A printed zero remains zero.
- Scope, local/UTC clock, or writer identity disagreement blocks readiness. A native gap that contradicts local observed input is shown explicitly. The report describes input evidence coverage and does not adjudicate licensing, cost, or IBM/BMC reporting results.
