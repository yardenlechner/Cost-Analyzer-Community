# Cost Analyzer Community

**Open-source mainframe cost management, capacity analysis and optimization**

Investigate z/OS software usage from System Management Facilities (SMF) records. Find a machine’s peak hour, see which logical partitions contributed and trace the work to jobs. Compare months or try a scenario using your own rates.

**Try the synthetic demo.** Download and extract the complete [Community source](https://github.com/yardenlechner/Cost-Analyzer-Community) with **Code → Download ZIP**. Open `Start.html` in a browser with JavaScript enabled. No site data is needed.

## Run local Studio

Use CPython 3.11+ and a current browser. [Create and activate a virtual environment](SITE-INSTALL.md#prepare-a-fresh-environment) in the directory containing `start.py`. With pip configured for an approved package index, run

```sh
python -m pip install -r requirements.txt
python start.py --check-site
python start.py
```

The check should report **48 intervals and 12 registrations**. Enter the temporary terminal code at the printed loopback address. Keep the terminal open until you finish, then press Ctrl+C.

In **Load SMF files**, import `examples/synthetic70.rdw` and `examples/evidence89.rdw` with **Advanced settings** inputs `examples/synthetic70-map.csv` and `examples/mvm-model.json`. Approve local storage, choose **Import and analyze** and wait for **Workspace updated**. Choose **Overview**. Look for machine peaks of **155 and 107 MSU**. [Check the arithmetic](REBUILD.md#check-the-baseline).

For your own captures, choose [**Load SMF files → Inspect files**](SMF-INTAKE.md) to review raw, gzip, ZIP or supported [TERSE](TERSE.md) inputs before import. Check the detected framing, record counts and header dates. Keep each site, SID map and EBCDIC code page in a separate store.

For a one-time check, select one extracted capture in **Load SMF files**, open **Advanced settings → One-time analysis** and choose **Diagnose SMF file**. See the [SMF guide](SMF-GETTING-STARTED.md) for JCL generation, transfer and framing checks.

**Privacy.** Studio sends selected files to Python on this computer. History persists under `~/.cost-analyzer`. Use a separate private store per site and mapping. Keep inputs, temporary files, reports, codes and screenshots out of shared folders, prompts and issues.

## Choose a workflow

**Reproduce a known result.** After setup, run `python verify_reports.py` from the source root. It regenerates two synthetic reports and checks all 46 files against the saved expectations. For a text-only copy, start with [the transfer checklist](AGENTS.md).

[Architecture](ARCHITECTURE.md) · [SMF fields and calculations](DATA-DICTIONARY.md) · [Report catalog](REPORT-CATALOG.md) · [Reference results](REFERENCE-RESULTS/README.md)

| Goal | Guide |
| --- | --- |
| Install offline or from source text | [Windows and Linux setup](SITE-INSTALL.md) · [Rebuild and verify](REBUILD.md) |
| Prepare a capture | [SMF, JCL and transfer](SMF-GETTING-STARTED.md) · [Validation](VALIDATION.md) |
| Build a report with `cost_analyzer.py` | [CLI example](USAGE.md#build-a-report-from-smf) · [Capacity](USAGE.md#capacity-and-caps) · [Jobs](USAGE.md#jobs-and-workloads) |
| Compare and plan | [Monthly reports](USAGE.md#monthly-reports) · [Costs](USAGE.md#planning-and-costs) · [Saved reports](USAGE.md#manage-saved-reports) |
| Explore without Python History | [Browser Workbench](webapp/README.md) · [Standalone viewer](browser/README.md) |

For the Python suite, run `python -m unittest discover` in a complete checkout after installation. Run `python offline_check.py` to check the CLI and browser packages.

## Read-only assistant access

Give the assistant read access to this public repository only. Replace REVISION with your approved commit in this prompt.

> Read AGENTS.md and SITE-INSTALL.md in yardenlechner/Cost-Analyzer-Community at REVISION. Guide me through an offline setup with synthetic data only. Give one command at a time with its expected result. Do not change files, request private data or claim to have run commands.

See [reconstruction instructions](AGENTS.md) for the source files to transfer.

## Community scope

Examples use synthetic data and selected public worked examples. Private captures, vendor reports and site-specific comparisons are excluded. Supply your own matching inputs locally for [SCRT comparisons](USAGE.md#scrt-comparisons). Partial captures can miss peaks. Estimates cannot certify license compliance or verify invoices. See [validation limits](RESULT-CHECKS.md) and the [project notice](NOTICE).

## License

The original Cost Analyzer Community code and documentation are available under the [MIT License](LICENSE). See [NOTICE](NOTICE) for third-party components and the source of the optional browser runtime.
