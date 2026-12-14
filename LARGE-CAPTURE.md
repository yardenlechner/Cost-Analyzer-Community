# Processing a month-sized capture locally

For modeled RDW, BDW or SDW captures above 128 MiB, choose [direct browser analysis](#direct-browser-analysis) or the normal Python CLI. A synthetic January capture of **1,121,523,456 bytes** (1.04 GiB) took **210.3 MiB** of peak process memory after compacting the in-memory RMF slots, down from **504.3 MiB** on the same capture. The two runs produced the same contents in all 12 report archive members.

## Filter an RDW capture before transfer

From the checkout, run the local Python CLI on one unblocked capture.

```sh
python3 filter_rdw.py examples/committee.rdw --keep 70-1 89-1 --out subset.rdw
```

The command streams whole records in source order, including duplicates. It copies the original bytes and identifiers. Apply site sharing rules before transferring the result. Allow room beside the destination for a temporary copy of the selected records. Success replaces the destination. An input alias, invalid RDW, missing subtype in a recognized family or zero matches fails without publishing a file.

Supply one or more exact type-subtype pairs. Types 30, 70, 72 and 89 use the two-byte subtype at offset 22. Other types are omitted and counted by type only. The filter checks framing and reads header fields without validating the payload. Normalize blocked or segmented data with `framing.py` first.

The JSON summary for this example shows 32 records of 70-1 and 8 of 89-1 kept from 200. The output is 24,288 bytes, down from 151,136. Omitting 96 WLM records (72-3) and 64 Job/STC records (30-2) removes their workload and job evidence. Include `72-3 30-2 30-3` in the selection when those details matter. Counts describe records, which may contain multiple observations.

## Reproduce

```sh
python -B examples/benchmark_month_capture.py --scratch /dev/shm \
  --baseline /path/to/existing/baseline-checkout
```

The opt-in benchmark uses Python 3.10 or later on Unix. Supply an existing scratch directory on a volume with enough free space for the capture and the decoded reports. Add `--hours 4 --writers 4` for a quick check. `--interval-minutes` defaults to five and `--no-registrations` selects a simpler 70-1-only capture. The script generates one source and uses the normal `cost_analyzer.py` entry point for each checkout. It removes the temporary source and reports when it exits. It checks known synthetic values on each run and compares archive member names and streamed SHA-256 hashes when given a baseline. ZIP timestamps can differ between runs.

## Workload and evidence

The fixture has 34 mapped LPARs, 744 site-local hours, 303,552 distinct five-minute SMF 70-1 records, and 25,296 SMF 89-1 records. Every LPAR has its own modeled writer with recorded UTC+02:00. At hour index `h` starting from zero, writer `i` starting from one has raw LAC `h + i`. The CPC peak is `34 × 743 + 595 = 25,857` at January 31 23:00. Its second level is 25,823 at 22:00.

The product has a matching registration when writer and hour parity agree. At 22:00, the 17 even-numbered LPARs contribute `17 × 742 + 306 = 12,920`. At 23:00, the 17 odd-numbered LPARs contribute `17 × 743 + 289 = 12,920`. The second level of 12,886 ties at 20:00 and 21:00. The script checks all 25,296 partition-hours, the product's hourly eligible roster, the recorded UTC hours and both levels with every tie. These are explicit synthetic activity rules and raw usage measurements.

| Measured on Linux x86-64, Python 3.12.14 | Baseline `0a212ff` | Compact slots |
|---|---:|---:|
| Peak CLI resident memory | 504.3 MiB | 210.3 MiB |
| Sampled allocated CLI scratch | 39.0 MiB | 39.0 MiB |
| Input plus sampled CLI scratch | 1.083 GiB | 1.083 GiB |
| Elapsed seconds under shared load | 32.309 | 41.237 |

Peak resident memory is from Unix `wait4`. The scratch figure samples allocated file blocks every 50 ms and represents a lower bound. The elapsed figures reflect concurrent activity on the machine. The largest dense capture measured in this CLI comparison is 1.04 GiB. Testing a dense 10 GiB file requires a larger scratch volume.

## Why memory fell

A separate 70-1 phase probe found the process already at 295.9 MiB after reading 303,552 intervals. Joining the decoded LAC CSV into hourly capacity raised its peak to 409.4 MiB while those intervals were still resident. Most timestamp slots contained one RMF observation and every such slot owned a set. The compact representation stores that observation directly. Slots with distinct measurements still retain their alternatives, and native identity evidence retains its own alternatives. A bounded per-capture cache lets unchanged writers share immutable metadata. LAC values are grouped by CPC/LPAR so that member names and composite keys need not be retained for every sample. The regression tests cover equal Decimals with different written precision, conflicting duration, and multiple native identities under a single measurement. [Run the focused tests](test_capture_storage.py)

## Open the month in Overview

Keep the verified report with `--save-report` and a new filename. With Playwright and Chromium installed, the second command exercises the portable app at a 390 × 844 viewport for the month checks. Set `COST_ANALYZER_TEST_BROWSER` if using a system Chromium executable.

```sh
python -B examples/benchmark_month_capture.py --scratch /dev/shm --save-report month.zip
COST_ANALYZER_MONTH_ZIP=month.zip node tests/private-webapp.cjs
```

In the [local app](webapp/README.md#open-a-saved-report), open `month.zip` and check 744/744 hours and 25,857 MSU for BENCH. Choose **BENCH REGISTERED** in the product table. Under **LPAR contributions**, **Jump to observed peak** narrows 744 hours to the two first-level times. Select January 31 at 22:00 and 23:00. The test checks each of the 17 contributors against the formula above at each hour, then downloads the usage-only JSON and repeats the checks on that file. Both formats retain the full hourly series.

On December 12, 2026 the 1,121,523,456-byte synthetic capture took 16.664 seconds in the CLI with 225,685,504 bytes peak RSS. The 1,919,281-byte ZIP contained a 915,610-byte summary page. The usage JSON occupied 556,528 bytes. With the demo already loaded in local Chromium at 390 × 844, three opens per format took 160–192 ms for the ZIP and 100–121 ms for JSON until the result was ready. Sampled used JavaScript heap after navigation ranged from 7.7 to 15 MiB across both formats. This excludes other browser memory. Before the picker, three ZIP opens took 136–198 ms. The change saves searching through hourly choices or chart points. These timings do not establish a processing speedup or predict site performance.

## Blocked and spanned captures

Select `--input-format bdw` for ordinary VB/VBS blocks or `--input-format sdw` for unblocked segments. The normal build reassembles one logical record at a time for extraction. Each file must end at a logical record boundary. Leave space beside the destination for decoded tables and the report. With `--historical-caps`, `--native-scrt-n5`, `--derive-profiles`, `--peak-jobs` or `--monthly-wlm-contributors`, allow additional space for a complete normalized RDW copy because these options reopen the source. Overlap merging still requires RDW.

From the streaming change's checkout, use its parent as the pre-streaming baseline. For a later checkout, substitute the revision immediately before that change for `HEAD^`. Use a fresh worktree path and a scratch directory with room for both raw and wrapped inputs plus CLI scratch.

```sh
git worktree add --detach ../before-streaming HEAD^
python3 -B examples/benchmark_framing.py --baseline ../before-streaming --scratch /dev/shm
git worktree remove ../before-streaming
```

The generator uses 96 hours, 34 writers, five-minute intervals and registrations. It splits each of 42,432 logical records into two segments, each in its own block for BDW. All five CLI runs reproduced the CPC peak of 3,825 MSU and the product peak of 1,904 MSU, with matching SHA-256 digests for all 12 ZIP members.

| Linux, Python 3.12.14 | Input bytes | Sampled CLI scratch bytes | Peak RSS bytes | Seconds |
|---|---:|---:|---:|---:|
| RDW reference | 144,712,704 | 5,246,976 | 46,215,168 | 3.472 |
| BDW before | 145,221,888 | 150,065,152 | 46,104,576 | 4.573 |
| BDW streaming | 145,221,888 | 5,316,608 | 46,219,264 | 3.469 |
| SDW before | 144,882,432 | 149,962,752 | 46,014,464 | 4.022 |
| SDW streaming | 144,882,432 | 5,382,144 | 46,022,656 | 2.610 |

Scratch counts allocated file blocks in the CLI run directory including the log and report, excluding the inputs. Sampling every 50 ms can miss brief peaks. RSS measures the child process. These single runs used shared compute and memory-backed storage. Measure throughput, memory and space again on site hardware.

## Direct browser analysis

Follow [Read large captures directly](webapp/README.md#read-large-captures-directly) for unblocked RDW, ordinary BDW blocks or unblocked SDW segments. The worker mounts the selected files read-only via Pyodide WORKERFS. The Python reader uses a 1,000,000-byte buffer. It counts offsets as records pass, avoiding random seeks and whole-capture copies into WebAssembly. Browser file buffers, decoded tables, analysis and output can still consume substantial memory.

From the repository root with Python, Playwright and Chromium installed, run one case at a time. Set `COST_ANALYZER_TEST_BROWSER` to a system Chromium binary if needed. Use a `TMPDIR` with space for the hosted build, generated source, CLI scratch and downloads. Allow at least 1.3 GB free for the optional month test.

```sh
node tests/webapp-direct.cjs
node tests/webapp-direct.cjs dense
node tests/webapp-direct.cjs framed
node tests/webapp-direct.cjs 1GB
node tests/webapp-direct.cjs 5GB
node tests/webapp-direct.cjs 10GB
node tests/webapp-direct.cjs month
```

The first, dense and month cases use 4, 96 and 744 hours from `examples/benchmark_month_capture.py`. The first splits the input across two same-named files and truncates the last record on a second run. The tests compare the hourly oracle and SHA-256 of each of 12 archive members with the CLI using the same label. The dense case has 39,168 intervals and 3,264 registration records. BENCH peaks at 3,825 MSU on January 4 at 23:00. BENCH REGISTERED peaks at 1,904 MSU at 22:00 and 23:00.

The first case and the optional `framed` case also wrap the 4-hour and 96-hour RDW inputs respectively using `examples/benchmark_framing.py`. Keep one framing per run. Direct BDW and SDW reading passes the selected framing to the CLI engine without staging a normalized capture. The test compares each ZIP member against the RDW analysis and moves the final segment to another file to check rejection. Direct BDW and SDW exclude options that reopen normalized files, including historical capacity, derived GP profiles, Job/STC peak windows, native N5 and monthly WLM contributors.

The decimal GB cases assemble one browser File from `synthetic70.rdw`, type 255 padding records and `evidence89.rdw`. They reuse a 32 MB file-backed block of 1,000 records and a short tail. The model is `evidence-model.json` with `synthetic70-map.csv`. Each run reads 48 intervals and 12 registration records, including the final record. DEMO-REGISTERED peaks at 155 MSU on CPC-A and 85 on CPC-B. Add `COST_ANALYZER_TEST_TRUNCATED=1` to repeat a case with the last byte missing and check the record offset. These runs exercise large sequential offsets with little decoded data. They cannot predict dense month performance. An earlier experiment using a repeated, unaligned memory-backed block stalled during the 5 GB run and was stopped.

The hosted form runs at 390 × 844. The test checks the Overview, downloads and reopens the ZIP, and checks observed browser requests for same-origin GETs without query strings or request bodies. Time starts before clicking Analyze in browser and ends at the new ZIP link. On Linux the test samples summed resident memory of the test process's descendants, excluding the HTTP server, every 500 ms during that interval. This includes Chromium subprocesses and the sampler, counts shared pages more than once and can miss brief peaks. Times include shared machine load.

| Chromium 156 on Linux | Input bytes | Records | Seconds | Sampled RSS sum (KiB) | ZIP bytes |
|---|---:|---:|---:|---:|---:|
| 4 hours | 156,416 | 208 | 3.951 | 792,828 | 37,717 |
| 96 hours | 144,712,704 | 42,432 | 17.904 | 864,248 | 275,865 |
| 1 GB padded | 1,000,000,000 | 31,310 | 30.179 | 1,192,924 | 38,205 |
| 5 GB padded | 5,000,000,000 | 156,310 | 85.792 | 2,289,720 | 38,208 |
| 10 GB padded | 10,000,000,000 | 312,560 | 143.589 | 3,221,556 | 38,210 |
