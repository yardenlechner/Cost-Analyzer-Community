# From your first SMF capture to a Cost Analyzer report

[Back to the README](README.md)

System Management Facilities (SMF) records measurements and events on z/OS. Every record has a type, and some also have a subtype. For example, `70-1` means type 70, subtype 1.

**Already have a dump containing all record types?** You can use it directly if your site allows the transfer, the file preserves record boundaries and it fits within the size limits below. If the file is already on your computer, skip to [step 4](#4-load-and-check-the-file-in-studio). To try Cost Analyzer without site data, [try the synthetic example](#try-it-locally-with-synthetic-data).

## 1. Choose what to measure

| Goal | Records to decode | What you can learn |
| --- | --- | --- |
| Capacity | RMF `70-1` | LAC measurements give the rolling four-hour average (R4HA) for each logical partition (LPAR). A site model specifies which LPARs to include on each machine (CPC) and over what period. |
| Product activity | [SMF `89-1`](SMF89.md) | Combine product registrations with 70-1 measurements and site rules to calculate product usage peaks. Registrations alone establish neither entitlement nor price. |
| WLM workloads | [RMF `72-3`](SMF72.md) | Inspect service classes, report classes, periods and service units. The two class views can overlap, so avoid adding their totals together. |
| Jobs and started tasks (STCs) | [SMF `30-2` and `30-3`](SMF30.md) | Measure CPU time across regular intervals and the final interval. Exclude step and job totals to avoid double counting. |

For your first run, collect consecutive full hours from every relevant LPAR over the same time window, such as one full day. For monthly comparisons, collect each entire reporting month using your site’s month boundaries and local clock. **Include each source only once.** Loading both a dump and its filtered copy, or daily files that overlap, can duplicate measurements.

## 2. Make a smaller copy on z/OS if needed

Both JCL templates use `IFASMFDP` to read an **existing sequential SMF dump**. In Studio, open **Data sources → Generate JCL**. Select Base or Full, enter the source and a new output data set name, review the preview and choose **Download JCL**. Studio cannot check whether the output name is available and does not submit the job. You can also download the templates directly.

- [CABASE.jcl](docs/smf/CABASE.jcl) selects `TYPE(70,89)` for capacity and product analysis.
- [CAFULL.jcl](docs/smf/CAFULL.jcl) selects `TYPE(30,70,72,89)` to include WLM and job analysis as well.

For a log stream, ask your z/OS team to create a sequential dump with `IFASMFDL` first. For active MAN data sets, use the output of your site's regular dump process. Never point these templates at an active data set.

1. Review the JOB card and permissions with your site team. Set the input data set name on `SMFIN` and choose a new, unique output name on `SMFOUT`. Adjust the space allocation, `UNIT`, SMS settings and VBS attributes for your site and expected output size before submitting the job.
2. Keep `DISP=SHR` and `OPTIONS(DUMP)` to read the source without resetting it. Keep `DISP=(NEW,CATLG,DELETE)` for the new output. The filter includes **all subtypes, dates and systems** for the selected types.
3. In JES, verify that the filter step succeeded (`RC=0000`) and check the messages. In `SYSPRINT`, save the output counts (`WRITTEN`) by type for comparison after transfer. The input counts (`READ`) include records the filter excluded. A type 70 count alone cannot tell you whether the file contains 70-1 records.

## 3. Download with FileZilla and preserve record boundaries

Check the protocol in **Site Manager** and the commands sent under **View → Message log**. The port number alone cannot identify the protocol. Use an encrypted connection approved by your site.

**FTP or FTPS to a z/OS FTP server that supports RDW**

1. Choose **Transfer → Transfer type → Binary** to prevent character conversion.
2. Once connected, choose **Server → Enter custom command…** and enter just `SITE RDW`. Check the log for the server's acceptance. A successful reply changes a setting on the current connection. **You still need to download the file.**
3. Select the output data set and choose **Download**. Verify in the log that the binary transfer succeeded. FileZilla may open another connection for the transfer. If you cannot confirm that `SITE RDW` applied to the control connection that issued `RETR`, use an approved client that can send both commands over the same control connection. Check the counts in step 4.

**SFTP** does not support `SITE RDW`. Ask for a binary export that already includes record headers and transfer it unchanged. If the headers were stripped, download a fresh export from the source. Renaming the file or putting it in a ZIP cannot restore them. For [supported stripped layouts](SMF-INTAKE.md#missing-record-descriptors), check inference against a trusted source. For unsupported packed files use [AMATERSE UNPACK](TERSE.md#external-recovery-on-zos) with a new destination.

## 4. Load and check the file in Studio

[Launch local Studio](README.md#run-local-studio) with `python start.py`. Enter the temporary code from the terminal. On a phone, open **More** to reach the menu. The [browser edition](webapp/README.md) uses **Analyze in browser** where this guide says **Analyze locally**.

To keep records for later queries, choose [**Load SMF files → Inspect files**](SMF-INTAKE.md). Inspection scans raw, gzip, ZIP or supported [TERSE](TERSE.md) inputs without saving a catalog entry. Check the framing and record counts before importing.

For a one-time analysis, choose **Load SMF files → Advanced settings → One-time analysis** for raw captures. For an existing report ZIP or usage-only JSON, use **Analysis results → Open saved report**.

Select one extracted capture and choose **Diagnose SMF file**. This local check reads the entire file in chunks and tests RDW, SDW and conventional BDW framing. It needs no model. Compare counts with the dump report. If the result is ambiguous or truncated, check the reported offset and verify your transfer. Counts alone cannot establish completeness or validate payloads.

For BDW or SDW, **Download normalized RDW** saves whole records. The optional 70-1 and 89-1 subset drops other record types. Save downloads under new names and protect them like the original. Each output must fit in 128 MiB. For larger files use the CLI commands below.

For raw captures, select files with the same record layout. Under **Framing and site inputs → Capture framing**, choose the layout used by the export. The z/OS setting `RECFM=VBS` alone cannot tell you which headers the file on your computer retained.

| Option | File contents |
| --- | --- |
| **RDW · unblocked** | Complete records, each preceded by a four-byte record descriptor word |
| **SDW · spanned** | A sequence of segments with segment headers and no block headers |
| **BDW · blocked** | Physical VB or VBS blocks with standard block headers. Extended BDWs are unsupported. |

Choosing SDW for a BDW file can silently skip records. ZIP compression preserves the underlying layout. For example, you can load a Deflate-compressed ZIP containing `.rdw` files.

**To check record counts**, use **History → Inspect files** with Auto for binary, ZIP, gzip or supported TERSE deliveries. For one-time counts, select raw RDW, BDW or SDW files and choose **Count SMF records**. Always compare the logical count with the source report.

**For automatic capacity analysis**, open **History**, select the original files, leave Auto and the model field unchanged, confirm local storage and choose **Import and analyze**. Review the observed roster and missing hours. See [the assumptions and limits](SMF-INTAKE.md#automatic-capacity-analysis).

Compare the totals by type with the output counts for the same source. Check the subtypes in step 1 separately. The one-time counter reads headers only. A single 89-1 record can contain zero or more registrations. If records are missing or you see a length error, check the filter, connection and framing before continuing.

## 5. Analyze the capture and check coverage

If you already have a model, select it under **Site model (JSON)**, add any required SID map or **Product activity (CSV)** and choose **Analyze locally**. Otherwise, follow the four steps in **One-time analysis**.

1. **Choose files.** Use the files and framing from step 4. Leave **Site model (JSON)** blank. To map system IDs (SIDs), use **SID → CPC / LPAR map (CSV)** to attach a UTF-8 file with the header `sid,cpc,lpar` and one row per SID from your site records.
2. **Check readiness.** Click **Analyze locally**. In **Analysis results → Capture readiness**, open a row for next steps. **Missing** means no headers for that subtype. **No rows** means records were present but yielded no entries for that measure. For example, an empty 89-1 record can document recording coverage without a product registration. For **Check errors**, verify framing and record layout. Even **Decoded** data can have gaps. Use **Change inputs** to correct the selection and analyze again.
3. **Review the model.** Under **Confirm your site and products**, check the CPCs, LPARs, local start, exclusive end and interval. Supply continuous 70-1 measurements for the same whole hours on every partition. Resolve conflicting identities before confirming.
   - Leave all products unchecked for capacity only. For product analysis, check **Include** for each owner and product ID you need. Give each selection a distinct **Local model name**.
   - Under **SMF 89 recording systems**, check each writer and supply 89-1 records for missing hours. Attest to completeness only if you know the extract includes every relevant entry in the hours it covers. Only then can an absent registration indicate inactivity in a fully covered hour. Gaps remain unresolved.
4. **Run analysis.** Check **I confirm the CPC and LPAR roster, local bounds and interval shown above.** Choose **Apply model and run** to reuse the captures, framing and SID map directly. To configure optional inputs first, choose **Use model in Configuration**. To save a copy before running, choose **Download site model JSON**. See [model checks and manual replay](SITE-MODEL-PROPOSAL.md).

After the modeled run, open **Trends**. Compare the period, LPARs and hours of coverage for each CPC and product with your site records. Treat missing hours as unknown. A peak from a partial sample may rise as you add hours. To verify billing, you also need licensing and pricing data and a comparison with an appropriate reference report.

**Large files.** The default limit for captures is 128 MiB in total, both before and after ZIP extraction. The model and supporting files have a combined limit of 32 MiB. For captures over the limit, extract the files, select **Read large captures directly**, choose an explicit framing option and supply a model. The results still need to fit in browser memory. You can also [filter RDW files or analyze them locally with Python](LARGE-CAPTURE.md).

**Privacy.** Browser analysis runs locally. Keep captures, maps, logs and reports in an authorized environment. Even filtered copies can contain identifying information. Never upload site data or reports to GitHub, including in issue reports.

## Try it locally with synthetic data

Use Python 3.10 or later. Before running this command from the repository root, make sure there is no existing `january.zip` there.

```sh
python3 cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw --map examples/synthetic70-map.csv --model examples/evidence-model.json --out january.zip
```

Expect 60 records and 48 measurement intervals. Open `january.zip` through **Load data → Browse files**. In **Trends**, select `CPC-A` and `DEMO-REGISTERED`. Check that the January 2025 row shows **Partial** with coverage of `4 / 744`. The observed peak is **155 MSU** at 10:00 on January 10, 2025. `DEMOA1` contributed 100 MSU and `DEMOA2` contributed 55 MSU. The example covers only four hours of January.
