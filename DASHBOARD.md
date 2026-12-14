# Reading the offline dashboard

Extract the report ZIP and open `summary.html` in a current browser with JavaScript enabled. All data for its local tables and chart are embedded. When the pipeline creates a scenario or contract report, leave the HTML files in the same directory to follow the links.

| View | Reading the output |
|---|---|
| Capacity overview | Select a CPC and then an LPAR or the complete CPC. Points show hourly raw mean LAC. Incomplete hours in the selected series appear as gaps. Select an hour to inspect LPAR means and missing members. The numeric table gives exact values. Product and group summaries include first and second *distinct* observed peaks, with tied times. |
| MLC Monthly Summary | Select a usage month and CPCs. The model chooses calendar boundaries or the day-two convention. The exact site-local period, coverage and selection stay visible in the CSV and print view. If imported reductions are supplied, a separate comparison shows gross and adjusted observed peaks without calculating adjusted prices. [Usage-period options](USAGE-PERIOD.md) |
| Coincident CPC groups | Configured groups show one product at the same hour across selected CPCs. Missing member values suppress that hour’s total. |
| SMF evidence | Search the first 250 decoded rows per family. The count shows preview size relative to the full archive. Input system IDs are preserved. The raw files cover all streams, including dates outside the configured capacity analysis period. The optional product activity audit exposes model decisions and their reasons. |
| Job ranking | Select step CPU seconds (CPT) or step SRB seconds (CPS), an optional system ID and an interval-start time range, start inclusive and end exclusive. The ranking orders individual decoded job/step intervals within the preview and excludes invalid values of the selected timer. Intervals are ranked at their native length; the output does not prorate jobs crossing a boundary. Production cost or total general-processor CPU cannot be inferred from these two timers. |
| Data quality | Inspect incomplete capacity LPAR-hours separately from product/CPC-hours with unresolved activity on otherwise complete measurements. The archive retains the decoded records and detailed coverage flags. |

The default HTML omits charge and currency values. `--show-prices` includes the configured estimates and enables generating a separate contract report when contract inputs are supplied. Independently manage access to ZIP files: the machine-readable files can contain prices, customer names, system IDs, job names and measured usage. Browser controls provide navigation, not authentication.

For a job-level investigation, check the same time window, writer identities, service rates and workload assignments before interpreting contributions.
