# Inspect and import SMF on this workstation

[Start local Studio](SITE-INSTALL.md) with `python start.py --store ../site-history`. Use a private directory for one site, SID map and EBCDIC code page. Sign in at the printed loopback address and open **Load SMF files** on Overview or Data sources, or use **History**. The browser-only edition has no History. For an unsaved model proposal or full report ZIP, choose **Advanced settings → One-time analysis** inside this same screen. The same captures, framing and code page carry over. Model and CSV edits made in one-time analysis persist until you change captures or replace those inputs in History. Check the other options before running. Native one-time analysis uses the selected code page and common capture decoder. The native request limit is 8 GiB. Model proposals are limited to 128 MiB of normalized data. For hourly WLM, enable **Include WLM workloads** and supply matching 70-1 and 72-3. Use **Open report** for a saved report ZIP or usage JSON.

History checks DuckDB in the running Studio process before uploading an import or query. If the check fails, **Inspect files** still works. Activate the project environment and run `python -m pip install -r requirements.txt` using your approved package source. Verify with `python start.py --check-site` and restart Studio from the same environment and store. On Windows you can use the full path to the environment’s `Scripts\python.exe` for every command to avoid accidentally launching a different interpreter.

## Check a delivery

1. Choose files of any name or choose a folder. Dropping files replaces the selection. Folder selection includes subfolders and filters for `.raw`, `.lengths`, `.normalized.sha256`, `.smf`, `.rdw`, `.bdw`, `.sdw`, `.gz`, `.gzip`, `.zip`, `.trs` and `.terse`. Check the count and total size.
2. Choose **Inspect files** for an optional full scan without a model or a catalog entry. Check framing, compression, record and span counts, header date range and types. Blank synthetic timestamps can leave dates unavailable. Inspect checks each member through EOF and previews supported decoders without a SID map or deduplication. Check the reported type counts, layouts, preview rows and any decoder issues. A verified stream may contain inventory-only records or unusable measurements. A date range alone cannot establish continuous coverage.
3. Look for 70-1 for capacity, 89-1 for registrations, 30-2/3 for jobs and 72-3 for workloads. Other types count in the inventory. A new store needs at least one decoded row. [History queries](STORE.md#query-scope) focus on capacity and usage.
4. In **Advanced settings**, override framing only if confirmed at the source. Auto checks each stream separately. **Auto (CP037)** always decodes as CP037. Suggestions use sampled names from up to 256 relevant records per file. Common identifiers can look identical under multiple code pages. Confirm the source encoding before selecting CP037, CP500, CP1047, CP424 or CP1140. Overrides cover the entire selection.
5. If native identities are insufficient, supply a UTF-8 CSV with header `sid,cpc,lpar` and one row per 70-1 writer SID. Reuse the same mapping on every import, including a consistent choice to omit it. Confirm local storage and choose **Import and analyze**. Leave the model blank for automatic capacity analysis. To save records without analysis, check **Import only**. Manual hourly activity requires a model.
6. Follow **Saved results**. After import, **Use saved records only** works with or without a model. **Complete** lets you open a result. If only analysis failed, correct the model or activity and query again. A failed import leaves the previous committed snapshot available.

## One import for capacity and activity

In local Studio select **Load SMF files**, choose a file or folder, confirm local storage and choose **Import and analyze**. Leave the model blank. The latest successful analysis in this tab activates automatically. Wait for **Workspace updated**, then use the sidebar. Choose **Open in Studio** under **Saved results** to revisit a previous snapshot. The Overview card **Captured activity** shows decoded row counts and links to the available tables. Expand **Unique records** for the deduplicated record inventory across all saved dates. These counts can differ because one record may contain several periods or no usable measurement.

For a split delivery, select all files together or add them to the same store in batches. For example, import SMF 30-2 first to inspect interval CPU. Add SMF 70-1 for capacity and SMF 72-3 for service classes. Each automatic analysis covers the saved library. Opening an older result intentionally shows its earlier data. Inspection alone never activates a result.

**Costs** can show peaks and registrations. **Optimization** can show jobs and workloads active in the same hour. Timing alone cannot establish product charges, assign a job to an LPAR or predict savings. Supply the appropriate model, attribution and pricing evidence for those calculations.

Already imported a capture with an earlier release? Start the updated Studio against the same store, select **History → Use saved records only**, leave the model blank and choose **Analyze saved records**. Open the new result. Older results remain snapshots. Adding captures extends the same library and overlapping identical records are deduplicated.

| View | Source and scope |
| --- | --- |
| Capacity and Trends | SMF 70-1. Check the inferred roster, missing intervals and month coverage. |
| Workloads | SMF 72-3. Select a local hour and SID, or group service measurements by workload, service class or importance within each sysplex and policy. Report classes can overlap and are excluded from service totals. GP seconds require measured periods and the normalization fields used by the workload rollup. TCB and SRB service units are shown separately. Missing counters stay unavailable. |
| Jobs & STCs | SMF 30-2/3 step CPU plus SRB seconds by SID, job name, JES ID and interval start hour. Reused identifiers may combine runs. View step and job termination details (30-4/5) by local record write time. The first 5,000 available events in the selected window are shown. Ending records add no CPU. |
| Product registrations | SMF 89-1. The observation count includes records with no registrations. Only recorded registrations appear in the table. Product billing needs separate inputs. |

Without usable capacity records, **Jobs & STCs**, **Workloads** and **Product registrations** remain available directly. Capacity-dependent views explain why they need SMF 70-1. **View activity** also previews a saved activity-only result in History. Automatic activity covers the saved library. An explicit site model limits activity by its local time window. Dashboard CPC, month and product selections do not restrict these tables. Use local start-hour filters for investigation. Intervals crossing an hour are credited to the start hour. No CPU or service-unit measurement here allocates MSU or charges to a product.

History keeps identifiers in local result files. Protect the store. Each table shows up to 5,000 hourly groups. When limited, filters apply to those groups only. Workload grouping uses separate full-selection service totals in that case, without detail filters. A grouping above 5,000 totals is unavailable. Record inventory shows up to 512 type/subtype pairs. Use a narrower model window to investigate more detail. The peak-hour shortcut matches the observed local hour across systems. It does not attribute CPU to the selected CPC, LPAR or product.

Overlapping intervals for the same step or class period can double-count work. Affected totals are withheld. Job checks use the recorded TOD range. WLM checks allow a subsecond overhang between distinct start times because the stored start clock is precise to seconds.

Older stores can supply WLM service units and job interval CPU. They lack the new GP seconds and termination details. Replaying duplicate records in the same store does not backfill those fields. For those details, import the original captures into a separate new store and keep the old one intact.

## Follow a record through History

Expand **Imported files and members** for one upload or **Record coverage by stage** for the library at the time of the result. Open the analysis for the final two columns. The library counts can differ from the upload totals.

| Stage | Counting rule |
| --- | --- |
| Observed | Physical records across distinct normalized sources, including overlap between different captures. An identical source replay adds nothing. |
| Decoded | Unique contributing records. In a member preview or upload, a split measurement gets credit where assembly completes. Import skips duplicates. |
| Stored | Rows retained in the library. A record can yield several rows. |
| Selected | Rows in the local analysis window before output limits. Capacity includes intervals subsequently excluded from analysis. |
| Displayed | Source rows represented in the returned detail before interactive filters, or accepted capacity intervals for 70-1. Several source rows can share an hourly group. |

Legacy stores may lack separate 30-2 and 30-3 counts. A dash marks unavailable evidence. Saved job detail covers up to 1,024 member/type combinations and stage lists show up to 512 type/subtype combinations. For omitted member detail, inspect smaller batches.

If **Workloads** is empty, check 72-3 first. Capacity records alone cannot supply WLM data. For missing records, import the matching RMF workload activity extract. If records were observed but no rows were saved, inspect the affected member and check its class-period sections. If the model excluded the rows, widen its local time window or analyze saved records without a model. If returned groups are hidden by filters, choose **Reset filters**. Choose **Hourly detail** for report classes. A measured zero and an unavailable GP value have different meanings.

## Preserve boundaries during transfer

For a variable-length SMF data set, use Zowe CLI download **record mode** (`--record`) where supported. z/OSMF supplies a four-byte big-endian payload length before each record, excluding the prefix itself. History **Auto** and `site_store.py ingest --framing auto` accept this stream and normalize each verified record to RDW. Select the file directly or use a supported folder extension such as `.smf`. A truncated payload or a framing change within a stream invalidates the import. Do not force RDW for this format or use the browser-only raw counter.

Zowe `--binary` can concatenate data-set records without length prefixes. It is suitable for copying a byte stream that already contains descriptors, such as a previously framed USS file. For FTP, select binary mode and verify `SITE RDW` succeeded on the same control connection as `RETR`. A missing boundary cannot be inferred safely by changing the file extension. For sequential AMATERSE PACK v2 or SPACK v5, transfer the compressed file in binary mode with its FB 1024 records intact. Auto accepts either plain records or a four-byte RDW on every compressed record. See [TERSE formats and recovery](TERSE.md) for supported headers and limits. For unsupported packed formats, including native binary SPACK, run AMATERSE UNPACK on z/OS into a **new** data set. Verify SYSPRINT, RECFM and LRECL before transferring the restored records with boundaries preserved. Compare against a trusted source. TERSE alone cannot establish integrity.

## Automatic capacity analysis

Studio uses all stored 70-1 measurements in the current library. It infers a fixed roster of observed CPCs and LPARs and includes the first and last observed hours. Use separate libraries for unrelated systems or periods. Confirm the roster against site records. Unseen LPARs cannot be inferred. A missing interval leaves the corresponding machine hour unavailable. Registration or workload files alone can be imported without producing a capacity report.

History aligns nominal interval starts within two seconds of a grid boundary. Durations must be within 2.1 seconds of a whole-minute interval that divides an hour. For exploratory automatic analysis only, a consistent displacement of up to 29 seconds requires a single regular cadence and phase, at least three adjacent pairs per CPC and LPAR, and a matching neighbor for each shifted reading. Review reported shifts and excluded partial or irregular readings. The automatic window is limited to 1,098 days and two million expanded LPAR grid slots. The original stored timestamps and durations are retained. Automatic analysis weights each reading by its nominal duration, including mixed 15-minute and 30-minute intervals. On an inferred 15-minute grid, consecutive 30-minute readings from the same partition starting at :15 or :45 contribute to the two quarters they cover. This exploratory weighting is disclosed in the report. Isolated staggered readings stay excluded. An explicit site model restricts the roster and requires one cadence. Ambiguous overlaps fail analysis. Review partial coverage, alignment notices and inferred membership before using a peak. Product eligibility, costs and billing require independent inputs and verification.

Keep every piece of a split measurement together. History checks section positions and repeated controls before decoding a measurement. It counts excluded incomplete pieces and allows a later complete capture to be imported. A new library still requires a usable row. If a binary SITE RDW transfer has segment flags, use Auto. If Auto cannot recover a stripped capture and [trusted controls](#verified-recovery-in-history) are unavailable, repeat the transfer with SITE RDW enabled in the same binary session. A passive connection may help if the active data connection times out.

## Size, privacy and integrity

- History inspection and import each accept up to 64 GiB per request including metadata and controls, at most 4,096 files total and up to 16 MiB per control. Split larger deliveries at complete record or block boundaries, keeping spans together. Browser and disk limits can be lower.
- Both operations send full files to local Python. Inspection stages copies in the system temporary directory. Import uploads again and stages files under the store. Allow disk space for the copies, decoded CSVs, SQLite index, Parquet, results and DuckDB scratch space in the working directory. Protect all locations. Normal cleanup removes temporary uploads. Check for leftovers after interruption. Clearing the tab leaves submitted jobs and stored history intact.
- Use raw binary, gzip, supported TERSE or a ZIP of captures. ZIP accepts up to 256 entries, a 1 MiB directory and unencrypted stored or Deflate files. Each file member must be complete. Deflate validation checks the end marker using CPython zipfile internals. If that check is unavailable, Studio rejects the member. Use a supported CPython runtime or supply the verified raw file. Avoid nested archives. The 128 GiB expansion limit is cumulative across all inputs and members in one inspection or import. Each input allows 4,096 type/subtype combinations and inspection allows 65,536 summed across members.
- RDW means whole unblocked records. SDW allows unblocked spans. BDW accepts conventional blocks up to 32,767 bytes, including spans across blocks. The assembled limit is 65,535 bytes including RDW. History also assembles complete RMF 70-1 split groups within an input, separately from physical spans. Other application splits and extended blocks need upstream processing. An unblocked stream without spans appears as RDW.
- The reader checks descriptors, segment order, headers and archive integrity through end of input. On failure, use the input number, member number in physical ZIP order, zero-based expanded byte offset, verified count and unread remainder where available. A compressed stream can have an unknown remainder. Discard partial output, correct the source and retry the whole delivery. A probe or a valid prefix cannot establish completeness. Verify the transfer against the original size and digest where available. A valid shorter stream can still be missing records.
- The store hashes the ordered stream of complete RDWs. Renaming or repacking the same stream leaves inventory unchanged. Exact records count once even across overlapping files. Different 70-1 records for the same mapped CPC, LPAR and start conflict. Resolve conflicts at source. Keep originals for audit and rebuilds.

## Import directly from disk

Run from the source root with the [site dependencies](SITE-INSTALL.md). This avoids browser upload staging.

```sh
python smf_intake.py daily.zip --inspect
python site_store.py ingest ../site-history daily.zip next.smf.gz --encoding cp037 --map sid.csv
python site_store.py inventory ../site-history
python site_store.py query ../site-history --model site.json --out ../new-report
```

The CLI defaults to `--framing auto` for both commands. The standalone inspection prints framing and header diagnostics after complete validation. Use Studio inspection for a decoder preview. CLI framing choices are `auto`, `rdw`, `sdw`, `bdw` and `nordw`. Use `nordw` only for confirmed stripped layouts. Direct Python calls to `site_store.ingest` retain the legacy RDW reader when both framing and encoding are omitted. Encoding choices are `auto`, `cp037`, `cp500`, `cp1047`, `cp424` and `cp1140`. Use a new store for a different mapping, encoding or incompatible decoder.

## Missing record descriptors

Prefer a [fresh binary transfer](SMF-GETTING-STARTED.md). Verify that the z/OS FTP server accepted `SITE RDW` on the same control connection as `RETR`. For SFTP, preserve descriptors in the export before transfer. Avoid text conversion or padding.

History **Auto** and `site_store.py ingest --framing auto` can read a binary transfer with the RDWs removed, including gzip and ZIP members. Look for **Stripped RDW (inferred)**. Each member must consist entirely of supported layouts (dump records 2 and 3, 30 subtypes 1–6, 70-1/2, 72-3, 89-1/2 and 113-1/2). The reader uses fixed dump header lengths and internal section directories from byte zero through EOF. An unknown layout, inconsistent section boundaries or trailing bytes invalidate the import. It never searches ahead for the next header.

For Type 30, the [IBM section directory](https://www.ibm.com/docs/en/zos/3.1.0?topic=rm-headerself-defining-section-17) must place the subsystem at offset 192, 219, 228 or 240 (versions 1–4), counting the missing four-byte RDW. Active sections must be contiguous. Versions 2–4 include crypto and NNPI counter entries. Versions 3–4 also allow one container section. Version 4 adds an LE statistics entry. Subtype 6 is inventory only. Entries with a zero count and counts for subsequent records do not contribute to the current record length.

For type 113 subtypes 1 and 2, the [IBM header](https://www.ibm.com/docs/en/zos/3.2.0?topic=mapping-header-section) must specify `SMF113SDL=24` at offset 26. The [three directory entries](https://www.ibm.com/docs/en/zos/2.5.0?topic=rm-self-defining-section-based-address-smf-record-type-113-length-header-section-1) at offsets 28, 36 and 44 must describe one nonempty subsystem, identification and data section each, contiguous in that order starting at offset 52. All offsets include the missing RDW. History counts these records in inventory only.

The reconstructed stream contains whole logical records. Original blocks and physical spans cannot be recovered. Inference cannot detect all changes to payload bytes or missing whole records. Compare against a trusted original whenever possible.

### Verified recovery in History

If you have trusted record lengths and a digest, select these three files together in **History** with framing set to **Auto**. Use the same filename stem for all three. When selecting a folder, keep each set in one directory.

| Example file | Contents |
| --- | --- |
| `capture.raw` | Uncompressed binary payloads in original logical record order, with RDWs removed. |
| `capture.lengths` | One decimal length per line, including the four-byte RDW, 18–65,535 bytes per record. Maximum file size 16 MiB. |
| `capture.normalized.sha256` | SHA-256 of the original ordered, unblocked whole RDWs after reassembling spans. Supply 64 ASCII hex digits with an optional final newline. Omit filenames. |

Choose **Inspect files** and look for **Verified RDW recovery**. The controls provide the boundaries even when a layout is unknown. History stages a reconstructed copy, checks that the lengths cover the entire input and verifies the digest before inspection or import. Allow disk space for this additional copy. Incomplete or duplicate control sets and mismatches stop the operation. A lone `.raw` file still uses normal framing detection. Native one-time analysis also verifies the matching lengths and digest before processing the selection.

### Command-line recovery

For an uncompressed binary copy with RDWs stripped, inspect possible header offsets in the first MiB. These guesses cannot establish boundaries.

```sh
python smf_intake.py stripped.bin --candidate-offsets
python smf_intake.py stripped.bin --restore recovered.rdw --sha256 ORIGINAL_SHA256 --lengths lengths.txt
```

Replace `ORIGINAL_SHA256` with the trusted 64-digit hex digest of the **original unblocked RDW file**. Supply one decimal length including the four-byte RDW per line in order. Without `--lengths`, recovery tries the supported internal layouts. A new output is published only on an exact digest match. Allow space for a full copy and use a destination filesystem supporting hard links. If the layout is unknown and trusted lengths or the original digest are missing, obtain a fresh framed export.
