# Inspect and import SMF on this workstation

[Start local Studio](SITE-INSTALL.md) with `python start.py --store ../site-history`. Use a private directory for one site, SID map and EBCDIC code page. Sign in at the printed loopback address and open **History** or **Data sources → Import SMF in History**. The browser-only edition has no History. One-time **Analyze SMF files** uses a separate route with an 8 GiB native request ceiling and its own input limits.

## Check a delivery

1. Choose files of any name or choose a folder. Folder selection includes subfolders and filters for `.smf`, `.rdw`, `.bdw`, `.sdw`, `.gz` and `.zip`. Check the count and total size.
2. Choose **Inspect files** for an optional full scan without a model or a catalog entry. Check framing, compression, record and span counts, header date range and types. Blank synthetic timestamps can leave dates unavailable. These are header observations before deduplication. Import still has to decode the sections. A date range alone cannot establish continuous coverage.
3. Look for 70-1 for capacity, 89-1 for registrations, 30-2/3 for jobs and 72-3 for workloads. Other types count in the inventory. A new store needs at least one decoded row. [History queries](STORE.md#query-scope) focus on capacity and usage.
4. In **Advanced settings & transfer tips**, override framing only if confirmed at the source. Auto checks each stream separately. **Auto (CP037)** always decodes as CP037. Suggestions use sampled names from up to 256 relevant records per file. Common identifiers can look identical under multiple code pages. Confirm the source encoding before selecting CP037, CP500, CP1047, CP424 or CP1140. Overrides cover the entire selection.
5. If native identities are insufficient, supply a UTF-8 CSV with header `sid,cpc,lpar` and one row per 70-1 writer SID. Reuse the same mapping on every import, including a consistent choice to omit it. Confirm local storage and choose **Import records** or add a site model and choose **Import and analyze**. Manual hourly activity requires a model.
6. Follow **Saved results**. **Imported** means records are ready for **Use saved records only** with a model. **Complete** lets you open a result. If only analysis failed, correct the model or activity and query again. A failed import leaves the previous committed snapshot available.

## Size, privacy and integrity

- History inspection and import each accept up to 64 GiB per request including metadata and controls, at most 4,096 files total and up to 16 MiB per control. Split larger deliveries at complete record or block boundaries, keeping spans together. Browser and disk limits can be lower.
- Both operations send full files to local Python. Inspection stages copies in the system temporary directory. Import uploads again and stages files under the store. Allow disk space for the copies, decoded CSVs, SQLite index, Parquet, results and DuckDB scratch space in the working directory. Protect all locations. Normal cleanup removes temporary uploads. Check for leftovers after interruption. Clearing the tab leaves submitted jobs and stored history intact.
- Use raw binary, gzip or a ZIP of captures only. ZIP accepts up to 256 entries, a 1 MiB directory and unencrypted stored or Deflate files. Each file member must be complete. Deflate validation checks the end marker using CPython zipfile internals. If that check is unavailable, Studio rejects the member. Use a supported CPython runtime or supply the verified raw file. Avoid nested archives. The expanded limit is 128 GiB per input across members. Each input allows 4,096 type/subtype combinations and inspection allows 65,536 summed across files.
- RDW means whole unblocked records. SDW allows unblocked spans. BDW accepts conventional blocks up to 32,767 bytes, including spans across blocks. The assembled limit is 65,535 bytes including RDW. Extended blocks and application-level split records need upstream processing. An unblocked stream without spans appears as RDW.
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

For an uncompressed binary copy with RDWs stripped, inspect possible header offsets in the first MiB. These guesses cannot establish boundaries.

```sh
python smf_intake.py stripped.bin --candidate-offsets
python smf_intake.py stripped.bin --restore recovered.rdw --sha256 ORIGINAL_SHA256 --lengths lengths.txt
```

Replace `ORIGINAL_SHA256` with the trusted 64-digit hex digest of the **original unblocked RDW file**. Supply one decimal length including the four-byte RDW per line in order. Without `--lengths`, recovery tries section ends for 70-1 and 89-1 only. A new output is published only on an exact digest match. Allow space for a full copy and use a destination filesystem supporting hard links. Without a trusted digest, re-export.
