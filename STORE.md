# Local SMF history

Use a private directory per site, SID mapping and EBCDIC code page. Python's standard SQLite module maintains the catalog and deduplication index. Install DuckDB in the same interpreter as the analyzer. The examples were tested with DuckDB 2.0.1. The ordinary ZIP analyzer does not need it.

```sh
python -m pip install --only-binary=:all: duckdb==2.0.1
python site_store.py ingest ./demo-store examples/synthetic70.rdw --map examples/synthetic70-map.csv
python site_store.py ingest ./demo-store examples/evidence89.rdw --map examples/synthetic70-map.csv
python site_store.py inventory ./demo-store
python site_store.py query ./demo-store --model examples/mvm-model.json --out ./demo-result
```

The ingest CLI defaults to `--framing auto` for [per-member detection](SMF-INTAKE.md), including gzip, ZIP and supported TERSE. Use `python smf_intake.py capture.smf --inspect` to check framing before an import. The expanded limit is 128 GiB across the batch. Use `--encoding` for a confirmed code page. Auto retains CP037. Progress goes to stderr and the cumulative inventory goes to stdout. The example retains 60 distinct records with 48 intervals and 12 registrations. The CPC peaks are 155 and 107 MSU. The DEMO-REGISTERED peaks are 155 and 85. The included models and captures are synthetic.

## Query scope

Use an unused output directory. The five JSON files contain the effective model, capacity analysis, monthly summary, selected row counts and provenance. To query a different window, change the model's start and end and run query again with a fresh output path. Supply the complete CPC and LPAR roster for that window. For models requiring manual hourly activity, pass `--activity FILE.csv` with each query. Keep manual activity separate from models with automatic registration or NO89 rules.

The interval start, job interval start, WLM interval start or registration usage-hour start determines membership in the half-open local window. Times must use one unambiguous local clock with whole-hour boundaries. DuckDB reads only the relevant calendar-month partitions and applies the exact time filter. Usage months follow the model's existing calendar rules and can span multiple storage partitions.

The query reuses the analyzer's SMF 89 activity derivation, hourly LPAR means, coincident CPC and group peaks, MVM price withholding and monthly aggregation. Check missing intervals, unknown product hours and coverage flags before using observed peaks. The store adds no tariff or billing assumptions. Model prices in capacity are illustrative period estimates. This command does not reproduce the ZIP analyzer's optional native, workload, job attribution or billing reports.

## Storage and recovery

- The catalog records source basenames, byte lengths, SHA-256 digests, physical and distinct record counts, the normalized mapping fingerprint, decoder hashes and format version. Query provenance adds fingerprints for the model and any manual activity. Keep the original inputs and controls separately for independent verification or a future rebuild.
- Source bytes and SHA-256 refer to the complete normalized RDW stream. Reimporting that stream leaves inventory unchanged, including after a rename or recompression. The physical record total counts each distinct stream once, after span assembly. The exact-record union uses SHA-256 over each complete RDW, including the header, across and within files. Two different records for the same mapped SMF 70-1 CPC, LPAR and start are a conflict. Resolve it at the source before retrying. Other families use byte identity only. The audit includes unsupported types such as 89-2 without interpreting them as registrations.
- Each committed batch contains immutable Zstandard Parquet files under a unique directory, partitioned by decoded family and local calendar month. Fields preserve the decoder CSV representation plus a typed `local_start`. The private store also contains `catalog.sqlite`. Read through the catalog, since a stopped process may leave uncommitted directories on disk. Avoid glob characters in the store path.
- One SQLite write transaction covers every file in an ingest. Publication writes and syncs the new files before committing their catalog entries. A failed import leaves the previous snapshot available. Retry the same inputs after correcting the problem. A query failure after successful import only requires repeating the query. Back up the whole directory with writers stopped, and restore all parts together. Use a new store for a different mapping, encoding or incompatible decoder. Recognized legacy CP037 stores can upgrade on a matching import.
- Ingest streams RDWs, keeps the record index on disk and stages decoded CSVs temporarily. Allow local space for staging, the index, Parquet and database scratch files. The Python analysis uses memory proportional to the selected model window and roster. Keep the store and reports on protected local storage. They can contain sensitive names, product evidence and model terms.

## Python entry points

`site_store.ingest(root, inputs, mapping=None, progress=None, *, scratch=None, framing=None, encoding=None)` takes an iterable of paths and an optional mapping CSV path. The callback receives a dictionary containing stage, name, bytes and records. Per-file counters reset at each input and end at staged or duplicate. Only successful return confirms the commit. Both ingest and `site_store.inventory(root)` return the cumulative inventory.

`site_store.query(root, model, output=None, *, activity=None)` accepts a JSON path or model dictionary. It returns a JSON-compatible dictionary with keys `model`, `capacity`, `monthly`, `counts` and `provenance`. Omitting output leaves the report in memory. Query needs no original captures or mapping file.

Run `python -m unittest -v test_site_store` with DuckDB installed. Coverage includes the CLI, comparison against the regular ZIP, four decoded families, rollback and retry, and a late day spanning two usage months. These fixtures do not establish production throughput or agreement with independent site results.

## History in Studio

Run `python start.py --store ../demo-history` with DuckDB 2.0.1 installed. Open the printed address on the same workstation, sign in with the terminal code and select **History**. Use a new private directory for each site. The default is `~/.cost-analyzer`.

1. Choose the files `examples/synthetic70.rdw` and `examples/evidence89.rdw` or a folder containing only the intended RDWs. Review the [folder filters and limits](SMF-INTAKE.md). Choose **Inspect files** to check for 48 capacity records and 12 registrations. History allows 64 GiB per inspection or import and at most 4,096 files including controls.
2. Under **Advanced settings**, add `examples/synthetic70-map.csv` and `examples/mvm-model.json`. Confirm local saving and select **Import and analyze**. Monitor the upload, processing and final status.
3. Open **Trends** for the saved result. January 2025 has four known hours out of 744. Restart with the same store to reopen it. Choose **Use saved records only** with the model to create another result without the captures or map.

History stores decoded site records and reports after sign-out. It stages temporary uploads on disk. After an interruption, return to History to trigger cleanup and check the job status. If import succeeded, retry the query with corrected controls. Retain original captures separately. To retire a store, stop all writers and follow your site's retention policy for the entire directory and its backups.
