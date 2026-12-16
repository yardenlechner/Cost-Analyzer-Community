# Check RMF partition MSU ACT alongside SMF70LAC

Use this local diagnostic to investigate why the actual consumption printed for
a partition interval differs from its reported four-hour rolling average
(R4HA). A **paired** result confirms matching identity and timing. A positive
difference means the interval ACT exceeds the reported average. Equality is
not an acceptance criterion. No value enters the capacity, pricing or billing
pipeline.

## Prepare the inputs

Use the CP row for the writer partition in the [IBM RMF Partition Data Report](https://www.ibm.com/docs/en/zos/3.1.0?topic=report-using-information-in-partition-data).
Transcribe the MSU **ACT** column into a UTF-8 CSV with this exact header.
Exclude DEF, capping percentages, physical totals and specialty processors.
Use the writer SID from the matching system metadata. A report can show other
partitions, so never assign the report writer's SID to every row. Use one
measurement interval per row. An aggregate report covering several samples
cannot be split by copying the printed value. The command reads normalized
CSV, without parsing report text or screenshots.

Save this synthetic example as `act.csv`.

```csv
sid,cpc,lpar,timestamp,duration_seconds,msu_act
DM01,CPC-A,DEMOA1,2025-01-10T08:00:00,900,82.5
```

Use the same case-sensitive identities as the raw [70-1 decoder](smf70.py).
The optional `--map` applies only to SMF and supplies CPC and LPAR aliases
by SID. Use it only with an authoritative mapping for this capture. Specify
the full local start date and time to the second and positive elapsed seconds
with up to three decimal places. Separate captures across ambiguous clock
changes. Leave unavailable ACT blank. Zero is measured. ACT accepts unsigned
decimal notation up to 18 characters.

## Run from the repository root

```sh
python rmf_msu.py act.csv examples/synthetic70.rdw --map examples/synthetic70-map.csv
```

For the first DEMOA1 interval, ACT is 82.5, SMF70LAC is 67 and ACT minus LAC
is +15.5 MSU. The demo contains 48 samples. Only one has an ACT row here, so
the other 47 show `missing_rmf` and the command exits with code 1. To save
the CSV, redirect stdout to a fresh private path distinct from all inputs.

| Exit | Meaning |
| --- | --- |
| 0 | Every interval has both values, regardless of the signed differences. |
| 1 | Inspect `coverage` for `missing_rmf`, `missing_act`, `missing_smf` or `missing_act+missing_smf`. Unavailable values and differences stay blank. |
| 2 | Invalid or empty input, duplicate key, decoding error or file error. Check stderr. |

The comparison retains both sides of unmatched keys. A one-millisecond
duration difference yields two unpaired rows. There is no nearest-time
matching, averaging, interpolation or substitution. The diagnostic does
not reconstruct R4HA from ACT or independently validate either source.

## Capability and evidence

This supports investigation of M04, [comparing hourly MSUs to R4HA](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Comparing-average-hourly-MSUs-to-the-R4HA/),
at the measurement interval level. The hourly dispatch estimate remains
separate. Run `python -m unittest test_rmf_msu test_smf70` to check the
synthetic comparison and decoder. Independent validation still needs a
site-controlled RMF report, matching 70-1 records and the corresponding
hourly product output. Keep all three local.
