# Reproduce two complete reports

These are synthetic inputs and saved outputs from the Community CLI. Use the same Git revision for code, inputs and expectations. All dates below are 10 January 2025, site local unless marked UTC. No site capture, customer price or external bill is needed.

| Question | Inputs | Read online | Open locally after download |
| --- | --- | --- | --- |
| Can I reproduce the coincident peak and product eligibility? | [70 sample](../examples/synthetic70.rdw), [89 sample](../examples/evidence89.rdw), [map](../examples/synthetic70-map.csv), [model](../examples/mvm-model.json) | [Counts](capacity/counts.json) · [Intervals](capacity/intervals.csv) · [Peaks](capacity/capacity.json) · [Family](capacity/mvm-monthly.csv) | [Capacity summary](capacity/summary.html) |
| Can I trace work, simulate a cap and compare a budget? | [Mixed sample](../samples/gp-control.rdw), [model](../samples/committee-model.json), [map](../samples/committee-job-map.csv), [cap](../samples/defined-capacity.json), [contract](../samples/demo-contract.json), [budget](../samples/demo-budget.csv) | [Counts](operations/counts.json) · [Jobs](operations/jobs-peak-1.json) · [Dispatch](operations/gp-control.json) · [Cap](operations/cap-evaluation.json) · [Budget](operations/contract-variance.csv) | [Operations summary](operations/summary.html) |

GitHub shows HTML source. To use the links between pages, keep each directory together and open its `summary.html` locally in a browser. For a text-only transfer, generate the same pages with the commands below. The reference directories contain 46 files across two reports. Some names occur in both.

## Verify a reconstruction

Use [the installation steps](../SITE-INSTALL.md) first. Run from the source root in the active environment. A text-only copy needs `python native_setup.py` after source verification to recreate the binary samples.

```sh
python verify_source.py
python start.py --check-site
python verify_reports.py
```

Expect the site check to pass with 48 intervals and 12 registrations. The last command independently runs both CLI builds in temporary directories. Look for these two lines and exit code 0.

```text
OK generated capacity (14 files)
OK generated operations (32 files)
```

A full checkout also prints `OK published` for each saved directory. The minimal manifest includes [the expected member hashes](expected.json) and skips the two bulky output directories. You can leave both out. If you copy either directory, copy all its files and keep notes and editor backups elsewhere.

The [verifier](../verify_reports.py) compares filenames and SHA-256 for the complete text of every member, including HTML, with CRLF converted to LF. ZIP timestamps, compression and entry order do not matter. It stages original line endings for the supplied controls so raw input digests remain comparable after Windows text transfer. It never overwrites the originals or updates expectations.

- `generated capacity/intervals.csv SHA-256 mismatch` means the decoded rows differ. Compare sample hashes, map, time conversion and interval lengths before investigating prices.
- `published operations/...` means a saved file differs from this revision's inventory. Restore that file. If only `input-digests.json` differs, check exact control bytes and revision.
- A missing or unexpected member usually indicates different flags, an incomplete copy or a changed report contract. Compare the commands below. Keep the original inventory until a maintainer has reviewed any intentional change.
- A pass covers these inputs and paths. Manually check the Studio workflow in [AGENTS.md](../AGENTS.md). Use [site validation](../VALIDATION.md) for local files. Evidence for a billing comparison must come from the same site, period and contract.

## Generate your own copies

Choose unused output names and extract into two separate empty directories. These commands assume the original control-file endings. The automated check above handles line-ending conversions.

```sh
python cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw --model examples/mvm-model.json --map examples/synthetic70-map.csv --out capacity.zip
python cost_analyzer.py samples/gp-control.rdw --model samples/committee-model.json --map samples/committee-job-map.csv --peak-jobs --derive-profiles --cap samples/defined-capacity.json --contract samples/demo-contract.json --budget samples/demo-budget.csv --show-prices --label "Synthetic demo" --out operations.zip
```

### Capacity from 08:00 to 12:00

1. Check 60 records, 48 intervals, 12 registrations. Three LPARs × four hours × four samples give 48. [Product audit](capacity/product-audit.csv) covers two products × three LPARs × four hours, yielding 12 active, 12 inactive and zero unknown decisions.
2. At 10:00 DEMOA1 has 97, 99, 101 and 103 MSU. DEMOA2 has 52, 54, 56 and 58. The means are 100 and 55. CPC-A peaks at **155 MSU**. Adding independent LPAR maxima would give 165 and fail this test. CPC-B peaks at **107** at 11:00.
3. DEMO-REGISTERED peaks at 155 on A and 85 on B. DEMO-DECLARED peaks at 100 on A and is zero across all four hours on B. Inspect [registration evidence](capacity/registrations.csv) and [decisions](capacity/activity.csv) to see why.
4. DEMO FAMILY on A has 155 and 145 as its two highest distinct values. Only 4 of 744 hours are rankable. The other 740 fall outside the model. Never present this as a complete January peak.

### Operations from 08:00 to 16:00

1. Check 200 records, 32 intervals, 96 workload rows, 64 job rows and 8 registrations. In [capacity](operations/capacity.json), the machine peak is **75 MSU at 12:00**. DEMO-REGISTERED peaks at 68.75 at 11:00 and DEMO-DECLARED at 75 at 12:00.
2. Inspect [the machine window](operations/jobs-peak-1.json). The four hours are 09:00 through 12:00, ending before 13:00. BATCH001 ranks first with 40 MSU of observed peak contribution.
3. At 08:00 local (06:00 UTC), 400 seconds captured divided by 500 seconds dispatched gives **80%** and a gap of 100 seconds. The corresponding quantities are 40 and 50 million SU. Using total dispatch of 508 seconds gives the separate 78.74015748% indicator.
4. [Defined Capacity](operations/cap-evaluation.json) uses the [workload profiles](operations/hourly-workloads.csv). Modeled peak execution falls from **80 to 65 MSU**. The queue reaches 60 million SU and ends at zero. The measured machine peak of 75 belongs to a different calculation.
5. The January [variance row](operations/contract-variance.csv) uses synthetic currency DEMO. Budget 75 and actual charge 75 give variance 0. These amounts are illustrative.

See [field definitions](../DATA-DICTIONARY.md) and [other report options](../REPORT-CATALOG.md) for interpretation and coverage beyond the two examples.
