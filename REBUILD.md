# Rebuild offline from a read-only repository

## Local Python Studio with History

Follow [SITE-INSTALL.md](SITE-INSTALL.md) for the source launcher, including the text-only route. It needs CPython 3.11+ and a DuckDB wheel for History. A full checkout with an approved pip index needs just `pip install -r requirements.txt` and `python start.py`. For a synthetic check without a browser, run `python start.py --check-site`. Then run `python verify_reports.py` and compare the [two reference reports](REFERENCE-RESULTS/README.md). The minimal text transfer includes the expected hashes. The output directories are optional.

## Prepare the terminal


Before any steps, enable Python UTF-8 mode in each new terminal so that text reads use UTF-8 even on systems with a different default encoding.

- Bash — `export PYTHONUTF8=1`
- PowerShell — `$env:PYTHONUTF8 = '1'`

## Choose the available source

Use a fresh working directory. Obtain a trusted revision of [Cost Analyzer Community](https://github.com/yardenlechner/Cost-Analyzer-Community) and preserve the directory layout. For an isolated machine, transfer the verified source archive and matching wheelhouse through the approved channel. If limited to source text, follow [AGENTS.md](AGENTS.md) and [the installation guide](SITE-INSTALL.md). Install the dependency in your virtual environment from the approved wheelhouse first. Verify the manifest before generating any binary samples.

```sh
python verify_source.py
python native_setup.py
python start.py --check-site
```

Stop at the first error. A successful manifest check verifies the listed files against the supplied hashes. It cannot authenticate the manifest itself. The text-only path supports the native check and the CLI baseline below. Use a complete checkout with binary fixtures and browser runtime assets for the full suite and browser rebuild.

### Optional GP-Control demo from text

`python native_setup.py` restores `samples/gp-control.rdw`. The manifest already includes the model, map, cap, budget and contract files in `samples/`. From the source root, run the [report command](USAGE.md#build-a-report-from-smf).

### Optional standalone viewer from text

The manifest already includes the viewer source files under `browser/`. After `python native_setup.py` generates `examples/gp-control.rdw`, run `python -B browser/build.py` from the source root in a disposable copy. Open the generated `SMF-Workbench.html` in that root with JavaScript enabled to explore the embedded sample in the quick dashboard. Legacy browser-only Studio and browser-based Python validation still require the approved runtime assets. CLI validation works in the text-only copy.

If the browser blocks `file:` pages and local loopback is permitted, copy only the generated `SMF-Workbench.html` into a new empty `quick-view` directory. From its parent run `python3 -m http.server 8766 --bind 127.0.0.1 --directory quick-view` and open `http://127.0.0.1:8766/SMF-Workbench.html`. Never serve the project or site data directory. Stop with Ctrl+C.

## Check the baseline

`offline_check.py` runs this normal CLI in temporary storage and reads the resulting ZIP. For manual inspection with a new output file:

```sh
python3 -B cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw --model examples/mvm-model.json --map examples/synthetic70-map.csv --out demo.zip
python3 -m zipfile -e demo.zip demo-report
```

Expect 60 records, 48 intervals and 12 registrations. In `capacity.json` check the two peaks with null product. On January 10, 2025 CPC-A reaches **155 MSU at 10:00** (100 + 55 in that hour, independent LPAR maxima sum to 165). CPC-B reaches **107 at 11:00**. See `examples/synthetic70-expected.json`. These four synthetic hours test arithmetic only. They cannot establish complete monthly coverage, independently reconstruct rolling utilization, or verify BMC, SCRT or invoice agreement.

On a complete checkout, run `python offline_check.py`. The full check also compares runtime members against maintained source, checks pinned runtime assets and standalone viewer, builds both distributions in temporary storage and runs the extracted launcher with `--check`. Expect exit 0 and two PASS lines ending with `PASS runtime, viewer, hosted build and extracted portable bundle`. Missing files, changed checksums or stale generated content on an untouched copy mean stop and verify the import. Do not change expected hashes to make a test pass. No browser runs during this check.

## Replay a finding

First use [local validation](VALIDATION.md) privately. For a supported code, use only its name and a **new** directory. No site files, report or parameters are needed. The script verifies the four public fixture hashes, changes one condition, runs the validator, verifies the requested status and saves only four synthetic inputs. Other checks may also fire.

```sh
python3 -B replay_fixture.py RDW_BOUNDARIES case1
python3 -B validate_site.py case1/synthetic70.rdw case1/evidence89.rdw --model case1/mvm-model.json --mapping case1/synthetic70-map.csv --report case1-local.json
```

Expect `REPRODUCED RDW_BOUNDARIES FAIL` and exit 0 from replay. Direct validation of this broken example should exit 1 with a private report. Inspect the individual check locally. Exit 2 means invocation or output trouble. Use a fresh report path for every run.

| Code | Change | Expected check | Investigate locally |
| --- | --- | --- | --- |
| RDW_BOUNDARIES | Remove final byte | FAIL | Binary transfer, framing and truncation |
| DUPLICATE_INTERVALS | Repeat first RDW | WARNING | Overlap between extracts |
| CONFLICTING_INTERVALS | Repeat with changed LAC | FAIL | Which writer and extract are authoritative |
| SID_MAPPING | Remove DM01 mapping | FAIL | SID roster and effective CPC/LPAR assignment |
| MODEL_COVERAGE, MEASUREMENT_START or HOURLY_LAC | Remove 10:00 hour of 70-1 | WARNING | Expected intervals, clocks and missing writers |

The baseline already warns about the partial month in MODEL_COVERAGE. Missing-hour replay requires **all three** warnings, including internal gaps and incomplete LPAR means. Expect 3 incomplete LPAR-hours across 2 CPC-hours.

This recreates a diagnostic class. It cannot establish the cause at the site. For unsupported codes, use the relevant public tests or report the gap. Never send private JSON, console output or input-derived details to a model. Keep even a preview local unless release is specifically approved.

## Trace and rebuild after a local change

1. Start with `validate_site.py:validate` → `validation_engine.py:run` → `validation_capture.py:scan`. Follow RDW framing to `smf70.py:iter_records`, then the matching `smf*.py` parser. Resolve framing and mapping before interpreting totals.
2. Follow `cost_analyzer.py:build` and `extract` to `analyze.py:run`. Compare the same hour, roster, scope and coverage first. For product differences inspect `licensing.py`, then `monthly.py`. Missing evidence must stay unknown. Test a proposed change against the original baseline and a small synthetic regression.
3. If CLI passes but Studio differs, check `webapp/validation-center.js`, `webapp/validation-worker.js`, `webapp/analysis.js`, `browser/browser-workbench-worker.js` and the source list in `browser/build_runtime.py`. Use a disposable staging copy for the full rebuild. Ensure generated files are writable there or leave them absent for the build to create. Never change the original source permissions. For engine changes rebuild the runtime ZIP, for viewer changes rebuild HTML and worker, for demo changes refresh Start.html. The following sequence rebuilds all three and both distributions. It overwrites generated files. Use fresh destinations.

Linux

```sh
python3 -B browser/build_runtime.py
python3 -B browser/build.py
python3 -B refresh_demo.py
python3 -B webapp/build.py --mode hosted --out hosted
python3 -B webapp/build.py --mode bundle --out portable.zip
python3 -m zipfile -e portable.zip extracted
python3 -B extracted/Cost-Analyzer-Workbench/start.py --check
python3 -B offline_check.py
```

Windows

```powershell
py -3 -B browser/build_runtime.py
py -3 -B browser/build.py
py -3 -B refresh_demo.py
py -3 -B webapp/build.py --mode hosted --out hosted
py -3 -B webapp/build.py --mode bundle --out portable.zip
py -3 -m zipfile -e portable.zip extracted
py -3 -B extracted/Cost-Analyzer-Workbench/start.py --check
py -3 -B offline_check.py
```

Run the extracted launcher again without `--check`, enter the printed code locally, choose **Workbench → Analyze files → Check this workstation → Check engine** and verify the DEMO-REGISTERED product peaks of 155 and 85 MSU. These are product values, distinct from the whole-CPC results above. Stop with Ctrl+C. The hosted folder is build output only. See [hosting and access controls](webapp/README.md) before any deployment. Retain the source tree, local changes and test evidence for internal review.
