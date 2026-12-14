# Help someone run Cost Analyzer Community

Start with [README.md](README.md) and [SITE-INSTALL.md](SITE-INSTALL.md). The target is **local Python Studio with History**. Use synthetic data until the baseline passes.

## 1. Identify the approved source

Use one trusted commit of `yardenlechner/Cost-Analyzer-Community` throughout. Record the revision. Read-only GitHub access is enough to guide a user. Writing a local copy and installing packages require local access. If you only have a reader, give the operator one action at a time and wait for the outcome. Never claim that a command ran unless you have its result.

- **Complete source archive or clone** — extract into a private folder. Find the folder with `start.py`. Keep subdirectories intact.
- **Approved text transfer only** — copy [community-files.sha256](community-files.sha256) and every file named in it to an empty folder. Preserve the relative paths. Use the raw contents from the same commit. Each entry is a SHA-256 value, two spaces and a path. Skip the final count comment. The list includes the verifier. Use a file transfer tool where allowed. Never reconstruct truncated code by guessing. If transfer is unavailable, identify exactly which step needs an operator.

## 2. Check the copy and dependencies

1. Follow [environment setup](SITE-INSTALL.md#prepare-a-fresh-environment) for your OS. Use CPython 3.11 or later, UTF-8 mode and a fresh virtual environment. Run from the source root.
2. Run `python verify_source.py`. It checks the listed native text files, normalizing Windows line endings. It does not authenticate the manifest or check every file in a full distribution. Resolve missing or mismatched files from the same trusted commit.
3. For text-only copies run `python native_setup.py`. It creates the four missing synthetic RDW files. A text-only copy supports native Studio. The browser-only distribution and full regression suite need additional files from the complete checkout.
4. Install the pinned DuckDB wheel as described in [Install and launch](SITE-INSTALL.md#install-and-launch). Use the approved package index or offline wheelhouse. Studio needs no npm, PyArrow or Pyodide in this mode.
5. Run `python start.py --check-site`. Expect exit code 0 with 48 intervals and 12 registrations in Store and Studio. Stop on failure and explain the first failed stage.
6. Run `python verify_reports.py`. Expect `OK generated capacity (14 files)` and `OK generated operations (32 files)` with exit code 0. Report the first differing file on failure. Leave the expected hashes unchanged. The two saved output directories are optional for a text-only transfer.

Use [architecture](ARCHITECTURE.md) to locate the producer, [the dictionary](DATA-DICTIONARY.md) for calculation rules, [the catalog](REPORT-CATALOG.md) to check flags and [the examples](REFERENCE-RESULTS/README.md) to trace a mismatch. Copy the original implementation from the trusted revision. Never infer missing source from a screenshot or tune a calculation to match one sample.

## 3. Prove the workflow

Run `python start.py --store ../demo-history` with an unused private demo directory. The operator opens the printed loopback address and enters the temporary code locally. Use **History** and the four inputs in the [manual test](SITE-INSTALL.md#verify-before-using-private-data). Verify CPC-A at 155 MSU and CPC-B at 107 MSU. January 2025 covers only 4 of 744 hours. After a restart, reopen the result or choose **Use saved records only** and select the model again.

Keep demo and real stores separate. Never request access codes, traces, SMF records, real reports or contract data in a prompt. Report the tested revision, environment, checks that passed, failures and untested items. Passing the demo cannot establish site performance or billing accuracy.
