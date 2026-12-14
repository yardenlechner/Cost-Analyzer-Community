# Cost Analyzer Community architecture

The recommended deployment runs Studio and the analyzer on the operator's own computer. The terminal starts a loopback server. A browser displays the interface. CPython reads the selected files. DuckDB and SQLite provide local History. Start with [the installation guide](SITE-INSTALL.md) and use [the two reference runs](REFERENCE-RESULTS/README.md) before importing site data.

## Choose the execution path

| Need | Entry point | Output and lifetime |
| --- | --- | --- |
| Analyze a capture interactively | `python start.py` → Studio | A local request produces report pages and a downloadable ZIP. Save the ZIP to retain it. |
| Keep records across sessions | Studio **History** or `python site_store.py` | Explicit imports append to a private store. Subsequent queries reuse the selected records. |
| Reproduce a report or process a larger capture | `python cost_analyzer.py` | A model and explicit inputs produce a report ZIP. Use the CLI for the two reference builds. |
| Check site evidence | `python validate_site.py` | Private diagnostic report and a separate optional reviewed export. |
| Explore a complete distribution | `Start.html`, [viewer](browser/README.md) or [browser-only Studio](webapp/README.md) | Browser assets and limits depend on the distribution. Browser-only analysis uses its own runtime. |

For the native path use CPython 3.11+ and the pinned [DuckDB dependency](requirements.txt). The browser connects to local Python. This path works from the approved text inventory without the Pyodide runtime, WebAssembly bundle, npm or PyArrow. The two CLI reference builds use the standard library. Keep the complete checkout for the browser-only distribution and the full test suite.

## Follow one request

```text
Browser UI                      Terminal
  |                                |
  +-- native-worker.js             +-- cost_analyzer.py
  |       |                               |
  |   native_server.py                    |
  |       +-- native_engine.run ----------+-- build -> report.zip
  |                                               |
  |                                         extract and decode
  |                                               |
  |                                         model and evidence
  |                                               |
  |                                         hourly calculations
  |                                               |
  |                                         optional analyses
  |                                               |
  |                                         JSON, CSV and HTML
  |
  +-- site-history.js -> native_history.History -> site_store.ingest
                                  |                    |
                                  |              SQLite + Parquet
                                  |                    |
                                  +------------> site_store.query
                                                       |
                                               capacity and months
```

1. [start.py](start.py) calls [webapp/build.py](webapp/build.py) in native mode. It assembles a temporary site, creates a temporary access code and starts [native_server.py](native_server.py) on loopback. Port 8765 is the default. `--port 0` lets the OS choose an available port. Stop with Ctrl+C.
2. [webapp/app.js](webapp/app.js) and [webapp/studio.js](webapp/studio.js) coordinate the interface. [native-worker.js](webapp/native-worker.js) connects analysis to the native handler. [site-history.js](webapp/site-history.js) handles retained imports and queries. The temporary code protects local access. It does not implement an enterprise identity service. Keep the listener local.
3. [native_engine.run](native_engine.py) separates hashing, validation, interval tracing and full builds. For a build it resolves controls, handles framing and calls [cost_analyzer.build](cost_analyzer.py). The CLI uses the same builder. Studio receives counts and HTML pages from the resulting archive. Original unblocked RDW inputs are needed for tracing.
4. The builder reads the site model and controls. [framing.py](framing.py) and `input_records` handle logical records. `extract` routes supported records to the four readers below. [overlap_inputs.py](overlap_inputs.py) handles explicitly requested overlap reconciliation. Keep input order and framing in your run log.
5. [licensing.py](licensing.py) derives product activity from coverage, registrations and declarations when configured. [analyze.py](analyze.py) applies the model grid, coverage and product rules. [monthly.py](monthly.py) groups observations using [usage_period.py](usage_period.py). [mvm.py](mvm.py) handles version families. [pricingplex.py](pricingplex.py) handles configured pricing groups.
6. Optional branches use the evidence they require. [attribution.py](attribution.py) reconciles 70/72. [peak_jobs.py](peak_jobs.py) and [product_jobs.py](product_jobs.py) inspect work at selected peaks. [cap_plan.py](cap_plan.py) simulates execution. [contract.py](contract.py) evaluates supplied terms. The [report catalog](REPORT-CATALOG.md) maps the options to output files.
7. [dashboard.py](dashboard.py) and report-specific renderers build the local pages. Keep the output tree intact. Read `counts.json` and `input-digests.json` before comparing two runs. Match model, period, mapping, evidence and control fingerprints before treating a change as a change in usage.

## Reader boundaries

| Raw input | Reader | Intermediate evidence | Interpretation |
| --- | --- | --- | --- |
| RMF 70-1 | [smf70.py](smf70.py) | `intervals.csv` | Writer LPAR, machine, time, duration and reported rolling MSU |
| RMF 72-3 | [smf72.py](smf72.py) | `workloads.csv` | WLM service, report and tenant class periods |
| SMF 89-1 | [smf89.py](smf89.py) | `registrations.csv` | Product identity and recording coverage |
| SMF 30-2/3 | [smf30.py](smf30.py) | `jobs.csv` | Per-run accounting intervals and timer validity |

See [the data dictionary](DATA-DICTIONARY.md) for the join keys and arithmetic. A record can yield multiple rows. Missing evidence can suppress a result. Preserve both the reason and the missing value when adapting a renderer.

## History and recovery

- [native_history.py](native_history.py) records job state and retained capacity results under `studio-history`. Only the explicit import operation appends records. Use `--store` to isolate each site and mapping.
- [site_store.ingest](site_store.py) reads unblocked RDW files, fingerprints complete records, deduplicates exact repeats and rejects conflicting mapped 70 samples. It stages decoded rows and writes compressed Parquet by family and local month using DuckDB. SQLite indexes files, record identities and committed partitions. Read through the catalog. A directory on disk can belong to an incomplete write.
- `site_store.query` selects the model window and reuses the capacity, licensing and monthly logic. The CLI query exports five JSON files. History alone cannot regenerate every optional ZIP report. Retain original binary files, model and controls for reanalysis.
- A failed import leaves the prior snapshot available. If import succeeded and analysis failed, retry the query. Back up the whole store with writers stopped. Changing decoder versions or writer mappings requires a fresh store. See [STORE.md](STORE.md) for commands.

## Acceptance and troubleshooting

| Check | Evidence to keep locally | First place to look on failure |
| --- | --- | --- |
| `python verify_source.py` | All listed text hashes match one trusted revision | Incomplete transfer, editor conversions, mixed revisions |
| `python native_setup.py` for text copies | Synthetic RDWs match pinned hashes | Missing fixture generator or changed example controls |
| `python start.py --check-site` | Store and Studio accept 48 intervals and 12 registrations | Interpreter, DuckDB wheel, temporary storage, missing assets |
| `python verify_reports.py` | 14 capacity files and 32 operations files match | First differing member, then its producer in the tables above |
| [Manual History test](SITE-INSTALL.md#verify-before-using-private-data) | Open results and recover them after restart. Verify 155 and 107 MSU. | Access code, store path, selected model and map |
| [Local validation](VALIDATION.md) | Input and coverage findings reviewed by an operator | RDW framing, unknown writers, conflicting intervals and unavailable evidence |

A read-only assistant can guide this sequence. It needs an approved local copy or an operator to execute it. Copy source from the same revision and preserve paths. If the reader truncates a file, restore it from the trusted source before continuing. Keep raw records, retained stores and report contents inside the site. A synthetic match establishes reproducibility for the tested cases. Independent site records, contracts and period-matched external results are required for financial acceptance.
