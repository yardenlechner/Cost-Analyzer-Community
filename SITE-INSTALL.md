# Install local Python Studio on Windows or Linux

Use an approved CPython 3.11+ installation with pip, venv, SQLite and a compatible **DuckDB 2.0.1 wheel**. You need a current browser with JavaScript, loopback access and private writable space for temporary files and history. No npm, Node.js, PyArrow, Pyodide or compiler is required.

## Get the source

Use a complete source checkout or extracted source archive at one approved commit. Work in the folder containing `requirements.txt` and `start.py`. Verify transferred files against trusted hashes. The portable Workbench ZIP and `webapp/serve.py` launch the separate browser-only version without History.

For a text-only transfer, follow [the reconstruction instructions](AGENTS.md). Copy the exact paths listed in `community-files.sha256`, the manifest itself and `verify_source.py` from the same trusted revision. Use raw file contents. Preserve directory names, case and encoding. Only run code you have verified through your approved source channel. The DuckDB wheel is transferred separately.


## Prepare a fresh environment

Run one block from the source root. Use a Python version for which your site has the wheel. In each new terminal repeat the first and last lines to enable Python UTF-8 mode and activate the existing environment before running generators, CLI tools or Studio.

Windows PowerShell

```powershell
$env:PYTHONUTF8='1'
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Linux Bash

```sh
export PYTHONUTF8=1
python3 -m venv .venv
source .venv/bin/activate
```

Check `python --version` and `python -m pip --version`. The latter should point into `.venv`. If PowerShell activation is blocked, use `.\.venv\Scripts\python.exe` for `python` and its `-m pip` for `pip`.

For the **text-only copy**, run `python verify_source.py` first. Stop on errors and restore the approved files. Then run `python native_setup.py` once to generate and check the missing synthetic RDWs in `examples/` and `samples/`.

## Install and launch

With pip configured to use only the approved internal index, run

```sh
python -m pip install -r requirements.txt
python start.py
```

The requirements pin `duckdb==2.0.1` and enforce `--only-binary=:all:`. If specifying Artifactory explicitly, replace the example URL with its approved Simple API endpoint and use this install line before running `python start.py`. Keep credentials in the site's approved credential system. Ensure no extra indexes are configured.

```sh
python -m pip install --only-binary=:all: --index-url https://artifactory.example.org/artifactory/api/pypi/python/simple -r requirements.txt
```

**Fully offline alternative.** On an approved staging machine matching the target OS, CPU, Python version and ABI (including compatible Linux libc), use the same requirements and approved pip index. From the directory containing `requirements.txt`, download into an empty `wheelhouse/` subdirectory.

```sh
python -m pip download --only-binary=:all: --dest wheelhouse -r requirements.txt
```

Transfer the entire `wheelhouse/` directory through the approved channel. On the isolated target, place it beside `start.py` and `requirements.txt`, with the `.whl` file directly inside `wheelhouse/`. Verify the wheel against its trusted SHA-256 value. From the source root run

```sh
python -m pip install --no-index --find-links=wheelhouse --only-binary=:all: -r requirements.txt
python start.py
```

If pip reports no matching distribution, check the platform, Python version and wheel availability with your package administrator. Keep the pin and binary requirement. For a busy port or a browser that fails to launch, use `python start.py --port 0 --no-browser`. Open the printed 127.0.0.1 URL on this machine and enter the temporary terminal code. Press Ctrl+C to stop.

## Verify before using private data

Run `python start.py --check-site` from the activated environment. Expect exit 0 and **Site check passed · 48 intervals, 12 registrations in Store and Studio**. This checks a synthetic example. It cannot establish production throughput, complete monthly coverage or billing accuracy.

After the site check, run `python verify_reports.py` from the source root. Require exit code 0 and both generated cases (14 and 32 files). [Reference results](REFERENCE-RESULTS/README.md) explains the expected numbers and how to diagnose a mismatch. Continue with the manual test below.

For a manual test, launch `python start.py --store ../demo-history` with a fresh private demo directory. Choose **Load SMF files**, select `examples/synthetic70.rdw` and `examples/evidence89.rdw`, open **Advanced settings**, supply `examples/synthetic70-map.csv` and `examples/mvm-model.json`, agree to local storage and choose **Import and analyze**. Wait for **Workspace updated** and choose **Overview**. Use **Open in Studio** to revisit a saved result. Expect CPC peaks of 155 and 107 MSU. Restart with the same store to reopen the result, or choose **Use saved records only** and supply the model to query again.

## Keep history private and recover safely

- For real inputs, run Studio and CLI tools from a private local working directory. DuckDB can write temporary data to `.tmp/` under the current working directory even if you set `--store` or redirect the operating system's temporary directory. Keep private analysis and its files out of shared or synced folders.
- [History inspection and import](SMF-INTAKE.md) accept raw, gzip, ZIP or supported [TERSE](TERSE.md) captures up to 64 GiB per request including controls. Protect the system temporary directory used for inspection. One-time analysis has a separate 8 GiB request limit. Keep the same SID mapping and EBCDIC code page across imports. Changing the site, mapping, code page or decoder requires a fresh directory, for example `python start.py --store ../site-b`.
- The default cache in your home directory (`.cost-analyzer`) persists after sign-out and shutdown. Protect its SQLite catalog, Parquet records, saved results, temporary uploads and backups with local permissions. Keep original inputs and controls separately. Never send captures, reports, screenshots, credentials or access codes to a model.
- A failed import leaves the previous committed records available. If only analysis failed, retry with **Use saved records only**. For rollback, stop all writers, preserve the current directory, restore a complete backup to a separate location and point the matching code version at it with `--store`. See [storage and recovery](STORE.md).
- History covers capacity, usage and [captured activity](SMF-INTAKE.md#one-import-for-capacity-and-activity). Use the [report CLI](USAGE.md#build-a-report-from-smf) for detailed workload, job and contract reports.

## Short prompts for a read-only assistant

> Read SITE-INSTALL.md at APPROVED_SHA. I use Windows PowerShell and an offline wheelhouse. Give one step at a time with its expected outcome. Use only the listed files. Do not invent missing source or claim commands ran.

> Trace --check-site at APPROVED_SHA using only the synthetic example. Explain the first failed stage and one local check. Ask only for a public stage name. Do not request logs, paths, secrets or site data.


> Read AGENTS.md at APPROVED_SHA. Help me reproduce local Studio with History from that revision. Verify the source, site check and both reference reports. Stop at the first mismatch and identify its producer from ARCHITECTURE.md. Use only synthetic data.
