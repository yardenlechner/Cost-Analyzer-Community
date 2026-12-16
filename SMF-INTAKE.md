# Inspect and import SMF on this workstation

[Start local Studio](SITE-INSTALL.md) with `python start.py --store ../site-history`. Use a private directory for one site, SID map and EBCDIC code page. Sign in at the printed loopback address and open **Load SMF files** on Overview or Data sources, or use **History**. The browser-only edition has no History. One-time **Analyze SMF files** uses a separate route with an 8 GiB native request ceiling and its own input limits.

History checks DuckDB in the running Studio process before uploading an import or query. If the check fails, **Inspect files** still works. Activate the project environment and run `python -m pip install -r requirements.txt` using your approved package source. Verify with `python start.py --check-site` and restart Studio from the same environment and store. On Windows you can use the full path to the environment’s `Scripts\python.exe` for every command to avoid accidentally launching a different interpreter.

## Check a delivery

1. Choose files of any name or choose a folder. Folder selection includes subfolders and filters for `.smf`, `.rdw`, `.bdw`, `.sdw`, `.gz` and `.zip`. Check the count and total size.
2. Choose **Inspect files** for an optional full scan without a model or a catalog entry. Check framing, compression, record and span counts, header date range and types. Blank synthetic timestamps can leave dates unavailable. These are header observations before deduplication. Import still has to decode the sections. A date range alone cannot establish continuous coverage.
3. Look for 70-1 for capacity, 89-1 for registrations, 30-2/3 for jobs and 72-3 for workloads. Other types count in the inventory. A new store needs at least one decoded row. [History queries](STORE.md#query-scope) focus on capacity and usage.
4. In **Advanced settings**, override framing only if confirmed at the source. Auto checks each stream separately. **Auto (CP037)** always decodes as CP037. Suggestions use sampled names from up to 256 relevant records per file. Common identifiers can look identical under multiple code pages. Confirm the source encoding before selecting CP037, CP500, CP1047, CP424 or CP1140. Overrides cover the entire selection.
5. If native identities are insufficient, supply a UTF-8 CSV with header `sid,cpc,lpar` and one row per 70-1 writer SID. Reuse the same mapping on every import, including a consistent choice to omit it. Confirm local storage and choose **Import and analyze**. Leave the model blank for automatic capacity analysis. To save records without analysis, check **Import only**. Manual hourly activity requires a model.
6. Follow **Saved results**. After import, **Use saved records only** works with or without a model. **Complete** lets you open a result. If only analysis failed, correct the model or activity and query again. A failed import leaves the previous committed snapshot available.

## One import for capacity and activity

In local Studio select **Load SMF files**, choose a file or folder, confirm local storage and choose **Import and analyze**. Leave the model blank. Under **Saved results**, select **Open in Studio**. The Overview card **Captured activity** shows decoded row counts and links to the available tables. Expand **Unique records** for the deduplicated record inventory across all saved dates. These counts can differ because one record may contain several periods or no usable measurement.

Already imported a capture with an earlier release? Start the updated Studio against the same store, select **History → Use saved records only**, leave the model blank and choose **Analyze saved records**. Open the new result. Older results remain snapshots. Adding captures extends the same library and overlapping identical records are deduplicated.

| View | Source and scope |
| --- | --- |
| Capacity and Trends | SMF 70-1. Check the inferred roster, missing intervals and month coverage. |
| Workloads | SMF 72-3. Select a local hour and SID, or group service measurements by workload, service class or importance within each sysplex and policy. Report classes can overlap and are excluded from service totals. GP seconds require measured periods and the normalization fields used by the workload rollup. TCB and SRB service units are shown separately. Missing counters stay unavailable. |
| Jobs & STCs | SMF 30-2/3 step CPU plus SRB seconds by SID, job name, JES ID and interval start hour. Reused identifiers may combine runs. View step and job termination details (30-4/5) by local record write time. The first 5,000 available events in the selected window are shown. Ending records add no CPU. |
| Product registrations | SMF 89-1. The observation count includes records with no registrations. Only recorded registrations appear in the table. Product billing needs separate inputs. |

Without usable capacity records, choose **View activity** for an activity-only result. Automatic activity covers the saved library. An explicit site model limits activity by its local time window. Dashboard CPC, month and product selections do not restrict these tables. Use local start-hour filters for investigation. Intervals crossing an hour are credited to the start hour. No CPU or service-unit measurement here allocates MSU or charges to a product.

History keeps identifiers in local result files. Protect the store. Each table shows up to 5,000 hourly groups. When limited, filters apply to those groups only. Workload grouping uses separate full-selection service totals in that case, without detail filters. A grouping above 5,000 totals is unavailable. Record inventory shows up to 512 type/subtype pairs. Use a narrower model window to investigate more detail. The peak-hour shortcut matches the observed local hour across systems. It does not attribute CPU to the selected CPC, LPAR or product.

Overlapping intervals for the same step or class period can double-count work. Affected totals are withheld. Job checks use the recorded TOD range. WLM checks allow a subsecond overhang between distinct start times because the stored start clock is precise to seconds.

Older stores can supply WLM service units and job interval CPU. They lack the new GP seconds and termination details. Replaying duplicate records in the same store does not backfill those fields. For those details, import the original captures into a separate new store and keep the old one intact.

## Preserve boundaries during transfer

For a variable-length SMF data set, use Zowe CLI download **record mode** (`--record`) where supported. z/OSMF supplies a four-byte big-endian payload length before each record, excluding the prefix itself. History **Auto** and `site_store.py ingest --framing auto` accept this stream and normalize each verified record to RDW. Select the file directly or use a supported folder extension such as `.smf`. A truncated payload or a framing change within a stream invalidates the import. Do not force RDW for this format or use the browser-only raw counter.

Zowe `--binary` can concatenate data-set records without length prefixes. It is suitable for copying a byte stream that already contains descriptors, such as a previously framed USS file. For FTP, select binary mode and verify `SITE RDW` succeeded on the same control connection as `RETR`. A missing boundary cannot be inferred safely by changing the file extension. For AMATERSE output, run AMATERSE UNPACK on z/OS first and transfer the resulting SMF data set with boundaries preserved. Native TRS decoding is unavailable.

## Automatic capacity analysis

Studio uses all stored 70-1 measurements in the current library. It infers a fixed roster of observed CPCs and LPARs and includes the first and last observed hours. Use separate libraries for unrelated systems or periods. Confirm the roster against site records. Unseen LPARs cannot be inferred. A missing interval leaves the corresponding machine hour unavailable. Registration or workload files alone can be imported without producing a capacity report.

History aligns nominal interval starts within two seconds of a grid boundary. Durations must be within 2.1 seconds of a whole-minute interval that divides an hour. For exploratory automatic analysis only, a consistent displacement of up to 29 seconds requires a single regular cadence and phase, at least three adjacent pairs per CPC and LPAR, and a matching neighbor for each shifted reading. Review reported shifts and excluded partial or irregular readings. The automatic window is limited to 1,098 days and two million expanded LPAR grid slots. The original stored timestamps and durations are retained. Automatic analysis weights each reading by its nominal duration, including mixed 15-minute and 30-minute intervals. On an inferred 15-minute grid, consecutive 30-minute readings from the same partition starting at :15 or :45 contribute to the two quarters they cover. This exploratory weighting is disclosed in the report. Isolated staggered readings stay excluded. An explicit site model restricts the roster and requires one cadence. Ambiguous overlaps fail analysis. Review partial coverage, alignment notices and inferred membership before using a peak. Product eligibility, costs and billing require independent inputs and verification.

Keep every piece of a split measurement together. History checks section positions and repeated controls before decoding a measurement. It counts excluded incomplete pieces and allows a later complete capture to be imported. A new library still requires a usable row. If a binary SITE RDW transfer has segment flags, use Auto. If Auto cannot recover a stripped capture, repeat the transfer with SITE RDW enabled in the same binary session. A passive connection may help if the active data connection times out.

## Size, privacy and integrity

- History inspection and import each accept up to 64 GiB per request including metadata and controls, at most 4,096 files total and up to 16 MiB per control. Split larger deliveries at complete record or block boundaries, keeping spans together. Browser and disk limits can be lower.
- Both operations send full files to local Python. Inspection stages copies in the system temporary directory. Import uploads again and stages files under the store. Allow disk space for the copies, decoded CSVs, SQLite index, Parquet, results and DuckDB scratch space in the working directory. Protect all locations. Normal cleanup removes temporary uploads. Check for leftovers after interruption. Clearing the tab leaves submitted jobs and stored history intact.
- Use raw binary, gzip or a ZIP of captures only. ZIP accepts up to 256 entries, a 1 MiB directory and unencrypted stored or Deflate files. Each file member must be complete. Deflate validation checks the end marker using CPython zipfile internals. If that check is unavailable, Studio rejects the member. Use a supported CPython runtime or supply the verified raw file. Avoid nested archives. The expanded limit is 128 GiB per input across members. Each input allows 4,096 type/subtype combinations and inspection allows 65,536 summed across files.
- RDW means whole unblocked records. SDW allows unblocked spans. BDW accepts conventional blocks up to 32,767 bytes, including spans across blocks. The assembled limit is 65,535 bytes including RDW. History also assembles complete RMF 70-1 split groups within an input, separately from physical spans. Other application splits and extended blocks need upstream processing. An unblocked stream without spans appears as RDW.
- The reader checks descriptors, segment order, headers and archive integrity through end of input. On failure, use the reported member and byte offset in the expanded stream. Verify the transfer against the original size and digest where available. A valid shorter stream can still be missing records.
- The store hashes the ordered stream of complete RDWs. Renaming or repacking the same stream leaves inventory unchanged. Exact records count once even across overlapping files. Different 70-1 records for the same mapped CPC, LPAR and start conflict. Resolve conflicts at source. Keep originals for audit and rebuilds.

## Import directly from disk

Run from the source root with the [site dependencies](SITE-INSTALL.md). This avoids browser upload staging.

```sh
python site_store.py ingest ../site-history daily.zip next.smf.gz --framing auto --encoding cp037 --map sid.csv
python site_store.py inventory ../site-history
python site_store.py query ../site-history --model site.json --out ../new-report
```

Either intake option enables streaming checks. Omit both for the original unblocked RDW reader. Framing choices are `auto`, `rdw`, `sdw` and `bdw`. Encoding choices are `auto`, `cp037`, `cp500`, `cp1047`, `cp424` and `cp1140`. Use a new store for a different mapping, encoding or incompatible decoder.

## Missing record descriptors

Prefer a [fresh binary transfer](SMF-GETTING-STARTED.md). Verify that the z/OS FTP server accepted `SITE RDW` on the same control connection as `RETR`. For SFTP, preserve descriptors in the export before transfer. Avoid text conversion or padding.

History **Auto** and `site_store.py ingest --framing auto` can read a binary transfer with the RDWs removed, including gzip and ZIP members. Look for **Stripped RDW (inferred)**. Each member must consist entirely of supported layouts (dump records 2 and 3, 30 subtypes 1–5, 70-1/2, 72-3 and 89-1/2). The reader uses fixed dump header lengths and internal section directories from byte zero through EOF. An unknown layout, inconsistent section boundaries or trailing bytes invalidate the import. It never searches ahead for the next header.

For Type 30, the [IBM section directory](https://www.ibm.com/docs/en/zos/3.1.0?topic=rm-headerself-defining-section-17) must place the subsystem at offset 192, 219 or 228 (versions 1–3), counting the missing four-byte RDW. Active sections must be contiguous. Versions 2 and 3 include crypto and NNPI counter entries. Version 3 also allows one container section. Entries with a zero count and counts for subsequent records do not contribute to the current record length.

The reconstructed stream contains whole logical records. Original blocks and physical spans cannot be recovered. Inference cannot detect all changes to payload bytes or missing whole records. Compare against a trusted original whenever possible.

For an uncompressed binary copy with RDWs stripped, inspect possible header offsets in the first MiB. These guesses cannot establish boundaries.

```sh
python smf_intake.py stripped.bin --candidate-offsets
python smf_intake.py stripped.bin --restore recovered.rdw --sha256 ORIGINAL_SHA256 --lengths lengths.txt
```

Replace `ORIGINAL_SHA256` with the trusted 64-digit hex digest of the **original unblocked RDW file**. Supply one decimal length including the four-byte RDW per line in order. Without `--lengths`, recovery tries the supported internal layouts. A new output is published only on an exact digest match. Allow space for a full copy and use a destination filesystem supporting hard links. For a verified copy without a trusted digest, re-export.
