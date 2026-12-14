# Validate a capture locally

Use the repository root, Python 3.10 or later and its standard library. Choose an approved local directory for inputs, temporary storage and new output files. Keep a stable copy of every input throughout the run. Validation may read each file several times. The CLI does not upload results, contact a service or overwrite existing files.

If the machine's default text encoding differs from UTF-8, enable Python UTF-8 mode before running the commands below. In a POSIX shell run `export PYTHONUTF8=1`. In PowerShell run `$env:PYTHONUTF8 = '1'`. This keeps locale-dependent text reads consistent.

## First run with synthetic data

```sh
python3 validate_site.py examples/synthetic70.rdw examples/evidence89.rdw \
  --model examples/mvm-model.json --mapping examples/synthetic70-map.csv \
  --report private-demo.json
python3 -m json.tool private-demo.json
```

Open **private-demo.json** locally. Expect **WARNING** with exit code 0. The scan sees 48 type 70-1 intervals and 12 type 89-1 records. The model produces 12 registration rows. MODEL_COVERAGE warns because the data covers only part of January. R4HA_REBUILD, EXTERNAL_REFERENCE, SCRT_REFERENCE and MONTHLY_REFERENCE are NOT_TESTED. All other checks pass. Under `metrics.peaks`, the observed CPC peaks (null product) are 155 MSU for CPC-A and 107 for CPC-B. DEMO-REGISTERED peaks at 155 and 85 respectively. The sample cannot establish a full month's peak.

The diagnostic code `EXTERNAL_REFERENCE` means independent site evidence needs a separate review. The preview command also accepts the older code for this check and exports the current name.

## At the site

1. Start with one or more **unblocked binary RDW** files, including each four-byte record descriptor. Preserve the original order and boundaries. Use a binary transfer and remove blocking at the source. Supply a CSV with `sid,cpc,lpar` if needed to resolve 70-1 writers. For a quick first pass run `python3 validate_site.py day1.rdw day2.rdw --mapping writers.csv --scan-only --report scan.json`. Omitting the model also runs only the scan.
2. Inspect `checks` in the private JSON. Each code includes its status, local evidence in `detail`, a recommended `action` and the `source` of the check. Address boundary and decode errors first. File numbers start at one and byte offsets at zero. A broken boundary truncates that file's inventory. Unsupported layouts can remain opaque. Check the source roster and expected time window separately. Internal gaps use consecutive starts and preceding duration. A missing writer or missing edge of the capture can escape this test. Duplicate and conflict checks compare records at the same writer and measurement start. The scan indexes up to 100,000 distinct writer and start-time pairs. Beyond that limit, gap, duplicate and conflict checks are partial (WARNING unless a failure is detected). A separate limit of 100,000 distinct writer SIDs applies. Exceeding it causes SID_MAPPING to fail and blocks model checks.
3. Repeat the first command above with your own files, model, writer map and a fresh report name. Check site-local usage period, expected LPAR roster, product rules and registration system names. If using manual product activity, include `--activity presence.csv`. Scan failures block model checks. With automatic activity and registration evidence, the validator compares each configured registration target with the 70-1 writer's CPC and LPAR for that SID. A mismatch fails REGISTRATION_MAPPING and withholds peaks, even without an external writer map. Correct the writer identity or `registration_systems` and rerun. Full validation builds a temporary analyzer ZIP with prices hidden and audits the modeled results. Ensure sufficient temporary disk space and protect the temporary directory as private.
4. For an independent comparison, optionally add `--monthly-reference reference.json` to the full run. Follow [Monthly reference reconciliation](MONTHLY-REFERENCE.md) for the normalized hourly JSON, exact product, CPC, basis, local hours, usage month and eligible LPARs. Investigate differences or invalid references (FAIL). A sample match or unresolved coverage gives WARNING. A full-period match passes only for that supplied series. Source provenance remains unverified. Independent site checks and native SCRT comparisons remain NOT_TESTED.

### Read the outcome

- **FAIL** means a check failed or could not complete. Check VALIDATION_RUN for an engine failure. A PASS on that row only confirms that the engine returned the check list.
- **WARNING** calls for review, including incomplete evidence or partial coverage. Unknown hours must remain distinct from zero.
- **PASS** means the tested condition held within the indicated scope. Reported SMF70LAC means, eligible component sums and tied peaks use Workbench inputs and share decoder or model logic. They do not independently reconstruct a rolling four-hour average or certify a bill.
- **NOT_TESTED** identifies unavailable, skipped or blocked evidence. The overall status prioritizes FAIL, then WARNING, then PASS among the substantive checks. It is NOT_TESTED when none ran successfully and no failure or warning occurred. Always inspect skipped rows even after an overall PASS.

Exit codes are 0 for a completed command without a failed validation check (including warnings), 1 for a written failure report and 2 for usage, file or preview errors or a declined export. Previewing a failure report successfully returns 0.

`metrics.records_read` counts whole records. `elapsed_seconds` measures the scan and `seconds` the engine including any analysis. `validation_seconds` includes validator setup through engine processing, excluding final file writing. `records_per_second` divides whole input records by validation time, counting each once even on a multipass build. `process_peak_rss_bytes` is the process lifetime high-water mark on Linux and macOS where available. A shared process can include previous work. Null means unavailable. Compare like-for-like fresh processes and run modes. Neither the scan index limit nor these measurements guarantee that a large month fits memory.

### Reproduce a discrepancy inside the site

Keep the repository revision, Python version, original immutable input copies and private report together. Read `replay_arguments` as separate arguments to Python from this repository, preserving file order, then append `--report second-run.json`. Verify paths first. Never execute untrusted report text as shell commands. Compare check codes, statuses, details and tied peak hours. Time and memory will vary. For a second view of the worked example run

```sh
python3 cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw \
  --model examples/mvm-model.json --map examples/synthetic70-map.csv --out local-review.zip
```

Use the same site substitutions, including optional activity and reference files. Extract the ZIP locally and compare Monthly Summary to the private peaks for the same period and CPC. If investigating a failure, isolate one affected writer or input at a time on copies, rerun the scan, then restore the full roster before comparing totals. Keep any reduced capture on site.

## Optional diagnostic export

The private report, analyzer ZIP, screenshots, logs and command history may expose identifiers, times, paths, model details, measurements and errors. Keep them internal. To inspect the diagnostic alone run

```sh
python3 validate_site.py --preview private-demo.json
```

This prints JSON and creates no file. To request a local file run

```sh
python3 validate_site.py --preview private-demo.json --export diagnostics.json
```

Review the exact preview again. Type **EXPORT** at the prompt to create the file. Any other answer cancels. The CLI rebuilds this JSON from a fixed schema version and an ordered list of unique allowed check codes and statuses. Unknown, missing or duplicate checks, invalid statuses and inconsistent summaries stop export. It never copies free text, dynamic fields, raw values, paths, dates, hashes, counts, timings, prices or site identifiers into the diagnostic, including after failures.

Statuses still reveal which checks ran and which failed. Review them under site policy before sharing anything. No transmission is performed. A diagnostic cannot reproduce a private dataset, verify provenance or substitute for local investigation.

Run `python3 -m unittest test_validate_site` to exercise the CLI, error handling and disclosure boundary.
