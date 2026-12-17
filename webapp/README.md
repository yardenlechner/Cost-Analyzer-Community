# Cost Analyzer Workbench

Analyze IBM z/OS SMF captures, trace a measured peak to its contributing LPARs, and open or download original Workbench reports. The browser does the analysis. Neither your SMF nor your model, cost inputs or generated reports are uploaded to the server. Refresh the page, sign out, or choose **Clear files and results** to remove them from the workspace. Downloads remain wherever you saved them.

## Navigate Studio

Use **Data sources** to open a capture or generate JCL. **Configuration** edits the same inputs. **Analysis results** shows detailed evidence and **Reports** provides exports. Open **More** on a phone.

In the [local Python edition](../README.md#run-local-studio), use **Load SMF files** on Overview or Data sources to open [History](../SMF-INTAKE.md). Select captures there for all local analyses. Successful imports update the workspace automatically, even for activity without capacity. Inspection and import send selected files to Python on this workstation. History handles raw, gzip, ZIP and supported [TERSE](../TERSE.md) captures up to 64 GiB per request. Import saves records on disk. For the **Analyze SMF files** procedures in this browser guide, choose **Load SMF files → Advanced settings → One-time analysis** locally and choose **Analyze locally** where this guide says **Analyze in browser**. The native one-time request ceiling is 8 GiB. Use **Open report** for saved reports.

## System Validation Center

Choose **Validation** in Studio. **Validate synthetic demo** checks the packaged sample and leaves your inputs and open report alone. To check your own data, select unblocked RDW files (128 MiB combined) and optionally a SID map. **Basic scan** checks capture integrity. For **Full validation**, add a site model and any required activity CSV under **Framing and site inputs**. You can also select a normalized monthly reference JSON in the center. Optional files used together must fit in 32 MiB. Extract ZIPs first. For larger files, use `validate_site.py` from the source repository. Instructions are in `VALIDATION.md` at the repository root.

Expand checks for evidence and next steps. Untested checks provide no confirmation. Keep private JSON on site. Its replay paths refer to temporary browser files in selection order. Preview the sanitized JSON before downloading it. Only check codes, statuses and the schema are included. Nothing downloads automatically.

## Start from the ZIP

1. Extract the entire ZIP into a folder you can read. Open a terminal in the extracted `Cost-Analyzer-Workbench` folder.
2. Run one command with Python 3.10 or newer and a current Chrome, Edge or Firefox. No `pip`, npm, container, Internet connection or administrator rights are needed for local use.

   | Platform | Command |
   | --- | --- |
   | Windows (PowerShell or Command Prompt) | `py -3 start.py` |
   | macOS and Linux | `python3 start.py` |

   If Python is available as `python` instead, use `python start.py`.
3. The browser opens `http://127.0.0.1:8765`. Enter the temporary access code printed in the terminal. Leave the terminal open while using Workbench. Press `Ctrl+C` to stop it. Use `--port 8766` if the default port is in use, `--no-browser` if you prefer to open it yourself, or `--help` for options. The local launcher does not bind to other machines.

If you already checked out the repository, use `python3 webapp/serve.py` (Windows `py -3 webapp/serve.py`) instead. Keep the packaged runtime files present. Do not open `index.html` directly with `file:` because workers and the Python engine need a local HTTP server.

## Explore Trends in Studio

Studio opens after sign-in on both the hosted site and the local launcher. In **Portfolio demo**, choose **Trends** and view the whole CPC-01 for the three months ending in January 2025. The synthetic peaks for November, December and January are 1,210, 1,198 and 1,284 MSU. Select a month to inspect days, then a day to inspect hours. Open an hour in **Capacity** for the contributors.

Use **Range** for a preset or custom dates and **Group by** for hours, days, weeks or usage months. **Compare with** uses the preceding period or the same period last year. A percentage change requires complete coverage and a nonzero baseline.

To use your own data, choose **Load data**.

- **Browse files** opens a [saved report ZIP](#open-a-saved-report) or [usage-only JSON](#download-a-usage-only-copy). A successful import replaces the current workspace. Use one report spanning the months you want to compare.
- **Start with raw SMF files** opens **Analyze SMF files**. If you have a site model, select the captures, model JSON and any required SID map or product activity CSV, then choose **Analyze in browser**. Otherwise, [build a model from your captures](#build-a-model-from-your-captures). Once the modeled run succeeds, select **Studio → Trends** from Analysis results.

Choose a CPC and either the whole CPC or a product. Usage months follow the model’s site clock and month boundaries. Peak and average describe the reported hourly readings of LAC, already a rolling four-hour measure. Check coverage before comparing months. A partial peak can rise as more hours arrive.

### Compare CPCs

For a report with several machines, choose **Trends → Compare CPCs**. The CPC at the top stays selected. Check the other machines to include and choose one product or **Whole CPC**. The usage month at the top ends the range. Choose **From** for the first month. Bars use a common MSU scale. Rank by change in MSU or percent between the first and last months. Incomplete endpoints withhold changes. A zero starting peak still allows an MSU difference.

Partial EXCLUDE89 exclusions count as measured hours. The table flags affected months and the hour view marks affected CPCs. Changes compare eligible LPARs only, so an exclusion can lower the product peak even when usage stays constant. Fully excluded hours have no product reading.

Select a peak and use **Peak hours** to review every tie or **Site hour** to check another hour in that usage month. Each machine shows its own reading and distance from its observed peak. Matching site-clock labels do not establish simultaneous UTC observations. These peaks cannot be added to infer a bill. **Open Capacity** is available only for measured readings. Choose **Back to CPC comparison** to restore your selection.

### Illustrative costs

In **Portfolio demo**, select **Measure → Illustrative USD** for complete usage months. Studio multiplies each product’s peak by an example rate and sums the amounts for the whole CPC. These rates never apply to local reports. Enter your own pricing inputs under **Configuration → Optional cost inputs and analysis settings**. Review available pricing evidence under **Configuration → Costs and sources**.

Use the Studio menu to switch between **Analysis results**, **Configuration**, **Validation** and **Reports**. On a phone, open **More**. **Data sources → Clear local workspace** removes loaded files and results from the browser.

## Build a model from your captures

1. **Choose files.** In **Analyze SMF files**, click **Choose SMF files**. Check the framing and add any SID map under **Framing and site inputs**. Leave **Site model (JSON)** empty.
2. **Check readiness.** Choose **Analyze in browser**. In **Capture readiness**, compare record counts with decoded data. Open a row for guidance. Missing 70-1 intervals can block a model. With 70-1 alone you can still model capacity. Collect matching 89-1 records for registered products, 72-3 for WLM and 30-2 and 30-3 for job intervals.
3. **Review the model.** Verify the CPCs, LPARs, writers, local hours and interval. Leave products unchecked for capacity only, or select the owner and product IDs you need. Check that each selected product has a distinct name. Attest to completeness only if you verified the 89 extract.
4. **Run analysis.** Confirm the roster, local bounds and interval, then choose **Apply model and run**. Workbench reuses your files, framing and SID map in the browser. In **Analysis results**, check coverage and use **Edit model from capture** to revise your choices and confirm again.

For optional settings, choose **Use model in Configuration** after confirmation and click **Analyze in browser** when ready. For a copy to use later, choose **Download site model JSON** during review after confirmation. See [model checks and manual replay](../SITE-MODEL-PROPOSAL.md). For captures over 128 MiB, use [direct reading](#read-large-captures-directly) with an existing model.

## Check an extracted bundle

Before launch, run `python3 start.py --check` (Windows `py -3 start.py --check`) inside the extracted folder. This optional offline check exits without starting a server or opening a browser. It compares the launcher, README and packaged site files with the sizes and SHA-256 values in `manifest.json`. On failure, read the listed problems, extract a fresh copy into an empty folder and retry. Extra files are outside the check. Obtain the ZIP through a trusted channel. The manifest travels with the files and cannot authenticate their source.

## Check this workstation

Open **Data sources → Analyze SMF files → Check this workstation → Check engine**. A separate worker runs the packaged engine on synthetic70.rdw, evidence89.rdw, mvm-model.json and synthetic70-map.csv from the same site. It leaves selected files, the open report and downloads in place. The January 10, 2025 check expects DEMO-REGISTERED peaks of 155 MSU on CPC-A at 10:00 (DEMOA1 100 and DEMOA2 55) and 85 MSU on CPC-B at 08:00.

On failure, check the reported stage, sign-in status and browser support for workers and WebAssembly. Ask the installer to verify the demo and runtime with the [bundle check](#check-an-extracted-bundle). Choose **Check engine** again to retry. The check times out after two minutes. Passing this small example cannot predict capacity for site captures or validate site results.

## Inspect local evidence in Studio

**From a report ZIP.** Open **Load data**. Both options start unchecked. To include extra evidence, select either or both options before you click **Browse files** or drop a trusted ZIP.

- **Include WLM and Job/STC identifiers from ZIP** loads available workload and run evidence.
- **Include contract amounts and product charges from ZIP** reads billing data only if the source report enabled amounts.

**From a new analysis.** In **Analyze SMF files**, supply a site model and the matching inputs. Under **Optional cost inputs and analysis settings**, enable **Include WLM workloads** for hourly activity or **Include Job/STC peak windows** for runs. To see charges, supply **Contract configuration (JSON)** and **Billing budget and charges (CSV)**, optionally add **Product charge evidence (CSV)** and check **Include cost amounts in the analysis**. Choose **Analyze in browser**, then return to **Studio**. The modeled result supplies the available evidence directly.

Check **Data sources → Local evidence** for each section. Reopen the ZIP with the relevant option for omitted sections. Missing evidence requires a report built with the corresponding inputs. Studio withholds inconsistent sections. These checks cannot authenticate a report. The ZIP limit is 128 MiB and the expanded summary and requested evidence must fit within 128 MiB combined.

**Sharing.** The original ZIP retains sensitive data. Studio usage CSVs and [usage-only JSON](#download-a-usage-only-copy) omit optional evidence but can identify machines, partitions or products. Usage JSON and **Analysis results → Open saved report** always open with usage alone. Importing a ZIP into Studio cannot restore the original captures needed for Workbench previews.

### Inspect activity at a product peak

Choose the usage month, CPC, product, site hour and **Evidence LPAR**. Switch between **Capacity**, **Workloads** and **Jobs & STCs** to keep that selection.

- **Workloads** shows WLM GP seconds on that LPAR and the corresponding UTC hour. Check 70-1 and 72-3 coverage, system mapping and UTC bounds for missing values. Without an hourly roll-up, a `workloads.csv` inventory can show class counts across the entire capture. It has no partition or hour filter. Service and report classes can overlap.
- **Jobs & STCs** shows CPT and CPS seconds for runs on a contributing partition. Expand **Four-hour run detail** for the selected site hour and three preceding hours. Filter by JES ID prefix and check reader start to distinguish reused IDs. The first verified peak per product is prepared by default. For other hours, add **Additional Job/STC hours** before analysis. Matching a workload requires both analysis options, the run map and corroborating measurements.

Activity on a contributing LPAR cannot establish which jobs used the product or incurred a charge. A dash means unavailable. A measured zero is shown as zero.

From a checkout, [generate the workload fixture and report](../WORKLOAD-PEAK-JOBS.md#reproduce-the-hand-check). Open `report.zip` with the identifiers option. For a fresh run, use the [same files and options](#inspect-jobstc-runs-from-a-wlm-row). On January 10, 2025, select the CPC ending in `0001`, **DEMO &lt;REGISTERED&gt;**, 11:00 site time and **DEMOA1**. Expect **BATCH** at 800 GP seconds at 09:00 UTC and **CROSSJOB** at 60 CPT and 20 CPS seconds for the selected hour. At 14:00, BATCH on DEMOA2 shows a measured zero. Switch to **B-ONLY** at 13:00 to see unavailable service evidence.

For the inventory fallback, the [GP control example](../USAGE.md#build-a-report-from-smf) has 96 WLM rows across the capture.

### Check supplied billing

In **Cost analysis**, choose a **Billing month** independently of the usage month, CPC, product and LPAR. Variance is the contract charge minus budget. The unallocated residual is the control charge less known product items. Unknown amounts stay unresolved. These supplied actuals or projections do not assign rates to measured usage.

From the repository root, run the following command or use the same files in **Analyze SMF files** with cost amounts enabled.

```sh
python3 cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw \
  --model examples/mvm-model.json --map examples/synthetic70-map.csv \
  --contract samples/demo-contract.json --budget samples/demo-budget.csv \
  --contract-product-costs examples/demo-contract-product-costs.csv --show-prices --out bill.zip
```

Open `bill.zip` with the amounts option. January 2025 has an actual charge and budget of 75 DEMO each. DEMO-DB contributes 50 and DEMO-OS 25, leaving zero residual. In April, the supplied projection is 80 DEMO, the budget is 75 and the known items total 60. The residual is 20 DEMO.

### Explore contract trends

In **Cost analysis**, use the selector beside **Contract trends**. For the synthetic report above, check these results in DEMO currency.

- **Monthly charges** shows the charge and budget for each billing month. Each bar starts at zero. The dark tick marks that month’s budget. Choose April to open its projection and product reconciliation. A dash indicates an unknown charge.
- **Contract to date** starts at the first billing month in the report. Through March the actual charges total 225. Through April the total includes the supplied projection of 80, bringing charges to 305 against a budget of 300. The end month also controls the reconciliation below.
- **Period totals** includes both endpoints. January through December combines actuals of 225 and supplied projections of 720 for 945 against a budget of 900. If a charge is missing, Studio identifies the month and shows only the known split and budget. It withholds the total charge and variance.
- **Product changes** compares two billing months by product ID. It ranks the absolute change in reported amounts, with product IDs breaking ties. Each amount retains its actual or projected label. January to February shows DEMO-DB up 25 and DEMO-OS down 25. February to March shows a change of −5 for DEMO-OS, a credit against a zero baseline with no percentage. Other percentages use the signed starting amount and round half to even at two decimal places. An absent item or unknown amount at either endpoint leaves the product unranked.
- **Exceptions** links each unresolved month to its details. Check April’s unallocated 20, May’s unknown component despite a zero residual, June’s excess itemization of 1 and July’s missing itemization. Correct the source files and rerun the analysis to resolve discrepancies.

The last two views require valid product charge evidence. All views use supplied contract amounts independently of usage and remain outside usage exports. Run `node tests/studio-billing.cjs` with Playwright and Chromium to reproduce these checks at desktop and phone widths.

## Open a saved report

In **Analysis results**, choose **Open saved report** and select either the original ZIP from `cost_analyzer.py --out` or a [usage-only JSON](#download-a-usage-only-copy). Selecting a file clears the previous inputs and results, even if opening fails. Canceling the file picker keeps the current view. Choose **Clear files and results** beside the saved filename to start over.

For a ZIP opened this way, the browser reads the usage data embedded in the root `summary.html` without opening its pages or running its scripts. You can change the month, CPC, hour, product and LPAR in Analysis results without the SMF, site model or a new analysis. The saved Workbench view omits prices, billing inputs, previews and full ZIP downloads. **The original ZIP remains unchanged and may contain sensitive inputs and prices.** Opening it does not create a sanitized copy for sharing.

For a reproducible example, run these commands from a repository checkout.

```sh
python3 cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw \
  --model examples/evidence-model.json --map examples/synthetic70-map.csv --out january.zip
```

- Open `january.zip`. At 10:00 on January 10, 2025, choose DEMO-REGISTERED on CPC-A to see 155 MSU from DEMOA1 (100) and DEMOA2 (55).

Use a current, intact CLI ZIP with exactly one root `summary.html`. The ZIP and expanded summary each have a 128 MiB limit. For larger reports, generate a smaller period. The reader supports up to 1,023 ZIP entries, 1,200 months, 10,000 summary rows per month and 1,024 LPARs per CPC. It checks the summary CRC, usage windows, coverage counts, peak values and contributor consistency. These checks cannot authenticate the source. For raw captures or capture ZIPs, use **Analyze SMF files**.

## Compare product coverage before replacing a report

Expand **Compare product coverage before replacing a report** in Analysis results. Choose the earlier and later [usage-only JSON copies](#download-a-usage-only-copy), then **Compare usage copies**. This runs in a local worker without opening either report. Changing a file cancels the check and removes its results. **Clear comparison** releases both selections without touching your analysis.

Each usage month, CPC and product has counts of measured hours before and after. **Regained** and **Lost** identify hours measured in only the later or earlier copy respectively. **Changed** compares hourly product MSU measured in both. Zero is measured. Missing capacity, unresolved activity and full exclusions have no rankable reading. The detail table shows site-local times and values. The comparison cannot establish why coverage changed or detect a redistribution among LPARs with unchanged product totals.

Use copies totaling at most 32 MiB with identical usage windows, modeled hour grids, CPCs, partition rosters and product scopes. The comparison accepts up to 50,000 differences. Export single-product copies for larger reports. Verify that both files refer to the same model, clock and site. Aliases can coincide across unrelated reports. File names and timestamps can be sensitive. The comparison neither authenticates the files nor publishes a replacement.

## Investigate a peak in Studio

In **Studio → Capacity**, select the usage month, CPC and either the whole CPC or a product. **Peak hours** lists ties. **Next level** lists all hours at the next distinct lower value and shows the gap to the peak. **Largest rise** ranks positive changes between consecutive site hours within the month. Choosing a rise selects its ending hour and sets **What changed?** to **Previous hour**.

1. Switch to **BENCH demo**. Choose January 2025 and **BENCH REGISTERED**. The January 31 peaks at 22:00 and 23:00 are 12,920 MSU. The next level is 12,886 MSU at 20:00 and 21:00. Choose the rise ending at 22:00 to see the 34 MSU increase.
2. In **What changed?**, choose **Same hour last week**. January 24 at 22:00 measured 10,064 MSU, a rise of 2,856 MSU over the week. In **LPAR breakdown**, LP34 increased from 608 to 776 MSU. You can also compare with yesterday or, when available, the prior month’s first peak.
3. Open [the January example](#open-a-saved-report) as `january.zip` and choose **CPC-A**, **Whole CPC**, January 10 at 10:00. Expand **Products at** that hour. DEMO-DECLARED shows 100 MSU from DEMOA1. DEMO-REGISTERED shows 155 MSU from DEMOA1 and DEMOA2. The CPC counts DEMOA1 once and totals 155 MSU.
4. Filter by **DEMOA2** to see its 55 MSU contribution. The product button still shows the full 155 MSU. Choose it to inspect DEMO-REGISTERED at that hour. Select its rise ending at 09:00 to see a 15 MSU increase. **Same hour last week** has no comparison because the sample covers only four hours.

Check coverage before interpreting a partial peak. Gaps break the sequence of rises. Missing readings and full exclusions cannot rank as zero. A partial EXCLUDE89 decision compares eligible contributions only. A comparison or next level can be unavailable if Studio cannot verify source precision or partition addition order.

## Find every observed peak hour

In **Analysis results**, select a usage month and expand **Find a product across CPCs**. Type part of a product name to see each CPC’s observed peak and coverage. Select a CPC in the results to clear the LPAR filter and inspect that product’s first peak there. A row without a peak has no jump.

In **Analysis results**, choose a product in **Product breakdown**, or choose **Whole CPC** under **Drill-down scope** and use **Go to LPAR contributions** to skip the chart. With **All LPARs in this scope** selected, **Jump to observed peak** lists the site-local hours at the highest level recorded for that month and scope. Pick an hour to update the chart, product breakdown and partition values together. You can still inspect any modeled hour with **Site-local hour**.

A product can have different contributing partitions at the same peak value. The list uses the report’s exact selection of hours even when display rounding makes other values look equal. The list is hidden for an individual LPAR or when no hour ranks. Check **Rankable hours** before interpreting a peak from a partial month.

**Jump to second observed peak** lists every site-local hour at the next distinct lower value. In the January demo, CPC-A reaches 145 MSU at both 09:00 and 11:00 after a maximum of 155. DEMO-REGISTERED reaches 145 only at 11:00. A measured zero can rank, while a missing reading cannot. The browser checks the highest level against the hourly source decimals, including when reopening usage copies. If precision or the required CPC summation order cannot be verified, the second list stays unavailable.

### Trace one LPAR across products

Choose a partition name under **LPAR contributions**. The list shows its eligible contribution to each modeled product at the selected site hour. A measured zero remains included. Missing readings, unresolved activity, exclusions and non-membership have separate labels. Products can share partitions, so do not add the rows. Choose a product to clear the LPAR filter and inspect its contributors at the same hour.

### Verify an hour against RDW records

After analyzing unblocked RDW files with a site model in this tab, choose a CPC, site-local hour and single LPAR in **Analysis results**. Open **Original 70-1 records for this LPAR and hour** and choose **Find records**. This rereads the original files sequentially and checks the ordered records and any SID map against the report’s SHA-256 digests. File numbers follow input order. Each byte offset counts from zero at the beginning of that file and includes the four-byte RDW in the record.

The table shows RMF measurement starts in site time, durations in seconds and raw SMF70LAC. Product activity and exclusions do not affect this LPAR mean. Repeated starts with matching LAC and duration count once. Missing means, conflicting evidence, more than 4,096 matching records or a failed source check prevent a result. If any file’s first record also parses as a BDW block, the search stops even in automatic framing mode. Normalize blocked input first. If a file changed on disk, select it again and rerun the analysis. For saved reports, the packaged demo, ZIP input or blocked or spanned captures, analyze the original unblocked RDW files first.

### Download hourly CSV

In Analysis results, choose the usage month, CPC, optional product and optional LPAR. Open **Hourly values and evidence status** and choose **Download hourly CSV**. The local UTF-8 file includes one row per site-local hour in that usage window. An empty product means whole CPC and an empty LPAR means all partitions in scope. The status distinguishes measured zero, known inactivity, exclusions, missing evidence and hours outside the model. A blank MSU field means unavailable, including when the adapter cannot verify precision or CPC addition order.

Import the comma-delimited columns as text to preserve the decimal digits and identifiers. Names retain Unicode letters and numbers, underscores, internal dots, hyphens and spaces. Other characters, including potential formula prefixes and alternate delimiters, become literal `\uXXXX` escapes per UTF-16 code unit. A name over 1,024 code units blocks export to limit repeated data. The file contains site identifiers and measurements. Review it before sharing. It omits prices and does not establish billable peaks.

### Compare with the same hour the previous day

Open this panel in Analysis results after choosing a site-local hour. It follows the CPC, product and LPAR selections and keeps the selected hour in place. It uses the previous calendar date's identical clock label within the selected usage month, including day-2 windows. A missing or unavailable endpoint blocks comparison. There is no nearest-hour substitution or browser time zone conversion. Changes use the same eligible contributions and precision checks as the previous-hour panel.

### Compare with the previous hour

In Analysis results select **Whole CPC** on CPC-A and open **Compare with the previous hour** below the contribution bars. At 10:00 on January 10, 2025 the demo rises from 145 to 155 MSU. DEMOA1 rises by 15 and DEMOA2 falls by 5. Selecting DEMO-REGISTERED instead shows 85 to 155 because DEMOA2 joins that product at 10:00.

The panel follows the selected scope, including a single LPAR, in fresh and saved reports. It compares only adjacent site-local labels within the usage month. Missing readings, unsupported totals and unavailable hours prevent comparison. Changes use source precision. Product membership changes count only eligible contributions. Individual changes may differ from the net change by rounding in the report totals.

### Compare LPARs at tied product peaks

Select a product peak with **Jump to observed peak**. Below the chart, use **Compare with another peak** to choose a different tied hour in the same usage month. The table compares modeled LPAR names within the selected CPC after any EXCLUDE89 rules. **Left** and **Entered** describe eligibility at the two hours, without inferring a physical move. **Shared** includes active LPARs with zero usage. Change is the second contribution minus the selected contribution, shown only when both are measured. Values use four-decimal display precision from Analysis results.

Try [BENCH REGISTERED](../LARGE-CAPTURE.md#open-the-month-in-overview) on January 31 from 22:00 to 23:00. All 17 even-numbered contributors leave and 17 odd-numbered ones enter. The totals match at 12,920 MSU. Changing the selected hour or scope clears the comparison. The same steps work with a fresh analysis, a saved ZIP or its usage-only JSON.

## Save and revisit investigation points

In **Analysis results**, expand **Save and revisit investigation points** and choose **Save current selection**. Each point keeps just the usage month, CPC, scope, LPAR filter and site-local hour for this result in this tab. **Restore** returns to the contributions. **Delete** removes one point without changing the current view. Loading another result, clearing files or reloading removes all points. The list stays out of downloads and the URL.

In the [monthly contributor demo](../MONTHLY-PEAK-CONTRIBUTORS.md), choose CPC-A and DEMO-PRODUCT. Save January 2024 with ALPHA at February 1, 22:00 (70.5 MSU). Switch to February with BETA at February 2, 00:00 (80 MSU) and save again. Restore each to check how the day-2 boundary assigns the two hours to different usage months.

## Inspect daily coverage and observed peaks

In Analysis results, expand **Inspect daily coverage and observed peaks**. Each site day in the usage month shows rankable hours and the highest observed MSU for your selected CPC, product or LPAR. Choose any tied hour in its row to inspect the contributions with the same filters. A day with no readings has no peak. An unverified day lacks the precision or partition order needed for ranking. A partial day can still have a higher reading in the missing hours.

For day-2 periods, January ends with February 1. In the [monthly contributor demo](../MONTHLY-PEAK-CONTRIBUTORS.md), select January 2024, CPC-A and DEMO-PRODUCT. The last row offers both 22:00 and 23:00, each at 100 MSU. Choosing ALPHA changes that row to 70.5 at 22:00.

## Inspect unavailable hours

In **Analysis results**, choose the usage month, CPC, product or whole machine, and optional LPAR. Open **Inspect unavailable hours** below the contributions. Each row spans consecutive site-local hours with the same reason. Choose **Go to first hour** to inspect the start in **LPAR contributions**, then use **Site-local hour** to step through it. Hours outside the model have no selectable data.

The missing count combines missing capacity and unresolved product activity. Model exclusions and LPARs outside the product scope appear separately. Known inactivity and measured zero both interrupt a gap. The same inspection works with saved usage. For the [late-input example](../MODEL-LATE-INPUTS.md), analyze `without-boundary-day.rdw` with the contributors model, map and activity CSV. Adding `late-boundary-day.rdw` to that capture and running again clears 12 missing hours in each usage month.

## Find active LPARs withheld by EXCLUDE89

In **Analysis results**, choose a usage month, CPC and product. Open **Find active LPARs withheld by EXCLUDE89** and select a site-local hour to inspect its contributions. The list starts with the latest hour. Choosing an LPAR restricts the list to hours when that partition was withheld. Each row still shows all withheld readings and the raw and eligible totals for the product.

An hour appears once if the report names at least one withheld active LPAR, even at zero MSU. A full exclusion leaves no eligible value (—). A partial exclusion retains the eligible partitions. The summary counts full exclusions with no active members, missing capacity and unresolved activity separately when the model reports those decisions. Hours without a decision provide no evidence of an exclusion.

For example, open the [base tier demo](../BASE-TIER-PRICING.md) report and select February 2024, CPC-A and EXCLUDED. The 696 affected hours end on March 1 at 23:00 because the usage period starts on day 2. DEMOA1 recorded 11 MSU then and zero one hour earlier. These readings describe product eligibility only. They do not establish savings.

## Find consecutive hours above a threshold

In **Analysis results**, choose a month, CPC, product or whole CPC, and optionally an LPAR. Open **Find consecutive hours at or above a threshold** near the hourly table. Enter a minimum MSU value without commas. **Jump to hour** selects any matching site-local hour, including points omitted from the sampled chart. Changing the scope reruns the search. Clear the field to stop filtering. Opening another report resets it.

Both ends of each run are included. A missing local hour, unavailable reading or value below the minimum ends the run. Zero includes known inactive product totals. Comparisons use the report decimals before display rounding, summing partition readings for a whole CPC. The search skips and counts readings outside its precision bounds (96 characters, up to 64 fractional places in ordinary decimal form). The minimum is for investigation only and changes neither capacity settings nor exports.

For the January benchmark, select **BENCH REGISTERED** and enter `12886` for January 31 at 20:00 through 23:00. Enter `12920` for 22:00 through 23:00. Repeat after reopening the usage-only JSON.

### Rank days by matching hours

The threshold panel ranks complete days by the total number of matching site hours, including separate runs. Ties appear in date order. A run crossing midnight contributes hours to each date. Select a matching time in a day row to inspect LPAR contributions.

For BENCH REGISTERED at `12886`, January 31 has four matching hours and the other 30 days have zero. Coverage shows comparable hours out of expected hours. Partial days appear separately in date order with observed matches only. A dash means no hours could be checked.

## Compare reductions in Studio Optimization

In **Studio → Optimization**, choose the usage month, CPC and product or whole CPC. **Peak advisor** starts with a target of 95% of the verified peak rounded down to two significant digits and a maximum cut of 20%. Enter an absolute MSU target and a maximum whole percentage from 0 through 100. The advisor checks every hour, ranking feasible LPARs by smallest required cut with alphabetical ties. Expand **Compare LPARs and limiting hours** for alternatives and the lowest peak each blocked LPAR can reach within your limit. Missing, duplicate, unreconciled or excluded hours (including partial EXCLUDE89 exclusions) prevent a recommendation. Studio also withholds advice if a contribution needs more than 62 fractional digits, leaving too little precision for a whole-percent cut. A CPC with numeric aliases needs a verified roster order whenever a cut might require rounding.

In the January 2025 **Portfolio demo**, select **CPC-01** and **z/OS**. A target of 1,200 MSU needs a 19% cut to PROD01. At 18%, the peak would still be 1,200.3 MSU. Set the target to 1,191 and choose **Apply to model** to load PROD01 at 20% and review the affected products. Changing sources, CPCs, months or products resets the goal.

Under **Model a reduction**, choose a partition and percentage. Studio reduces that partition’s contribution at each verified hour, holds membership fixed for that hour and finds the new maximum. When decimal rounding can affect the result, Studio repeats the sum in partition order at the engine’s 28-digit precision. An unchanged hour can become the peak. A partial month covers observed hours only. This calculation does not simulate a physical cap or move work to other hours.

1. In **Portfolio demo**, choose January 2025, **CPC-01**, **z/OS**, **PROD01** and **20%**. At the January 23 peak at 14:00, PROD01 contributes 465 MSU. The reduction removes 93 MSU, taking the peak from 1,284 to 1,191 MSU.
2. **Compare partition reductions** ranks one partition at a time by peak decrease. **High hours** counts appearances among the three largest positive contributors at each daily peak, including tied hours and ties for third place. All measured hours tie on a zero-usage day, but no partition earns a positive contribution. Studio flags hours it cannot verify against partition totals and omits them from the comparison. Check the product table for other products sharing the selected partition. Their changes can overlap.
3. For a product with complete hourly coverage and no excluded active LPARs, enter a positive flat rate of `3.125` and choose **EUR**. The 93 MSU decrease multiplied by that rate gives 290.625 EUR, displayed as **290.63 EUR**. Studio rounds half up to cents after multiplication. At a rate of `0.105`, 9.765 EUR displays as **9.77 EUR**. The estimate excludes contract tiers and minimums. Even one partially excluded hour keeps the comparison usage-only. **Export usage JSON** saves the comparison with site and product names, period bounds, daily peak hours and alternatives. Coverage includes counts of partially excluded and unverified hours for the selected scope and affected products. It omits the rate, currency and estimate. The demo covers 744 hours and has 31 daily peak hours.

### Shift measured Job/STC runs from Studio

1. In **Analyze SMF files**, select `examples/job-group-capture.rdw`, site model `examples/job-group-model.json` and SID map `examples/job-group-sid-map.csv`. Enable **Include WLM workloads** and **Include Job/STC peak windows**, attach `examples/job-group-workload-map.csv` as the run map and choose **Analyze in browser**.
2. Return to **Studio → Optimization**, select **DEMO &lt;REGISTERED&gt;** and find **Shift measured Job/STC runs**. The job counts use known GP service in prepared windows ending at daily highs. They group names by LPAR and SID, include ties and cannot establish which jobs used the product.
3. Choose DEMOA1 at 11:00 site time on January 10, 2025 and click **Review shift in Analysis results**. Check that MVBATCH and MVSTC are selected and product membership is held fixed. Enter `+1` and choose **Preview group shift**. Shifting 40 million SU one UTC hour later changes the four-hour CPC GP peak from 190 to 181.5 MSU/h. The product scenario reaches 101.5 MSU/h.
4. Choose **Rank UTC shifts** and enter `-3, +1, +2, +3, +4, +5`. The shifts of +2, +3 and +4 tie at 180 MSU/h. Shifts of −3 and +5 move 6 and 34 million SU respectively outside the measured horizon and cannot rank.

Keep the original files available. The [Workbench planner](#preview-a-jobstc-group-shift) shifts all eligible intervals of selected runs within the planning horizon, including intervals outside the displayed window. The offset is a whole number of UTC hours. Original intervals wholly outside the horizon stay out of the calculation. Saved reports cannot replay a shift by themselves. **Save bound replay JSON** includes sensitive run identities and input hashes. The preview calculates GP service and leaves charges and scheduling feasibility unresolved.

### Test a recurring reduction window

In **Optimization → Peak advisor**, set the target and maximum cut, then expand **Test a recurring reduction window**. Choose an LPAR, a whole percentage up to that maximum, start days and site hours. The start is included and the end excluded. Equal times span 24 hours. A weekday window from 22:00 until 02:00 includes Saturday at 01:00 because it started on Friday. Only hours in the selected usage period count.

Studio reduces the LPAR’s eligible reported R4HA inside the window and checks the entire month. It counts hours strictly above the target before and after, both inside and outside. Expand **Inspect original breaches and new peak hours** to see exact totals and tied peaks. A missing, duplicate or unverified hour or an active LPAR exclusion prevents a monthly result. This sensitivity test leaves schedules and pricing unchanged.

In **Portfolio demo**, choose January 2025, **CPC-01** and **z/OS**. Set a target of **1200** MSU and a maximum cut of **50%**. Test **PROD01** at **50%** from **14:00** until **15:00** on **All days**. Both breaches clear across 31 selected hours. January 23 at 14:00 falls from 1284 to 1051.5 MSU, leaving the unchanged 13:00 hour at 1189 MSU as the peak. **Weekdays** selects 23 hours. Switching back to **All days** and testing **22:00** until **02:00** selects 124 hours and leaves both breaches outside the window. The peak stays at 1284 MSU.

### Check another product before applying a cut

In **Peak advisor**, open **Compare another product before applying**. Choose another product on the same CPC and usage month. Studio tests each feasible LPAR at its smallest whole-percent cut for the primary target. It lists the largest decrease in the second product first, breaking ties by smaller cuts and then LPAR name. **Inspect** shows the first site-local peak before and after, the partition’s contribution at those hours and how many peak hours coincide. Membership stays fixed at each hour. Both scopes need one verified reading for every hour with no active LPAR excluded.

1. In **Portfolio demo**, select January 2025, **CPC-01**, **z/OS**, a target of **1191** MSU and a maximum cut of **20%**. Choose **CICS TS** in the comparison. Reducing PROD01 by 20% takes the CICS TS peak from 682 to 588.8 MSU. It stays at January 15, 14:00, when PROD01 contributes 466 MSU before the cut and 372.8 MSU after it.
2. Enter **3.125** as the second rate and choose **EUR**. The illustrative decrease for CICS TS alone is 93.2 × 3.125 = **291.25 EUR**. Studio rounds half up to cents once after multiplication. The estimate excludes contract tiers and minimums. Product changes can overlap, so never add these estimates. Studio keeps the rate and estimate out of exports and storage.
3. Change the primary target to **1275**. Five LPARs qualify and DB2A at 5% gives the largest CICS TS decrease at their primary minimum cuts. Add a **Second peak limit** of **588.8** MSU. Only PROD01 qualifies, and the minimum cut increases from 2% to 20%. **Apply** in its row updates the reduction model. The primary advisor still shows the primary-only result. A second limit of **588.79** cannot be met within 20%. Clear the limit to compare the primary choices again.

### Test a reduction across usage months

In **Studio → Optimization**, choose an ending usage month, CPC and product or whole CPC. Open **Test a reduction across usage months**. Replay the advisor’s recommendation or select **Custom reduction** to choose one LPAR and a whole percentage within the maximum cut. When no recommendation is available, the custom controls appear directly. Choose 1, 2, 3, 6 or 12 consecutive months ending with the selected month.

In **Portfolio demo**, choose January 2025, **CPC-01** and **z/OS**. Enter a target of `1150` MSU and a maximum cut of `20`%. Test **PROD01** at **20%** over **3 months**. The modeled peaks are 1,122.4 MSU in November, 1,111.4 in December and 1,191 in January. Two months meet the target. January misses by 41 MSU on January 23 at 14:00 site time, when PROD01 contributed 465 MSU before the cut.

Studio holds membership fixed at each hour and applies the same proportional R4HA reduction throughout. The table compares each observed maximum with the modeled maximum. Recurring times count the first modeled maximum in each reliable month, including the earliest hour of a tie. Only complete months on the same usage clock with verified readings and the chosen LPAR in scope count toward the result. Missing periods, duplicate hours, unresolved totals and active EXCLUDE89 exclusions appear as withheld. This historical test cannot establish future performance or savings.

**Export review JSON** saves the assumptions, names, period results, withheld reasons, repeated times and largest miss. It omits job identifiers, rates and costs.

## Check a single LPAR against a target

In **Analysis results** choose the month, CPC, product or whole CPC and **All LPARs in this scope**. Open **Could reducing one LPAR meet an MSU target?** and enter a nonnegative whole number without commas. Changing scope reruns the check. The same controls work on the saved ZIP and usage-only JSON.

For every hour, keep the modeled membership fixed and add the other eligible LPARs’ source values. The check follows the report’s 28-significant-digit arithmetic in roster order, rounding ties to even after each addition. An ineligible candidate contributes nothing in that hour. A sum strictly above target rules out that candidate, even if its own contribution could fall to zero. The table shows the first such site-local hour and the remaining MSU. **Not ruled out** means only that this necessary condition holds. Missing hours, unresolved activity, fully excluded hours or inconsistent or unsupported readings leave surviving candidates **Unknown**. No workload change, license or savings follows from this check.

Numeric LPAR aliases such as `1` and `3` can lose their original order in the browser. For whole-CPC sums that require rounding, the analysis uses the explicit comparison roster when available and skips the affected hours otherwise. Usage-only JSON omits this roster. Exact sums and ordered product lists remain usable.

For [BENCH REGISTERED](../LARGE-CAPTURE.md#open-the-month-in-overview), enter `12886`. Each candidate is absent from one of the two tied peaks, leaving 12,920 MSU at 22:00 or 23:00 on January 31.

## Test LPAR reductions for a product

In **Analysis results** select a product and **All LPARs in this scope**. Open **Test LPAR reductions for a product** and enter a maximum hourly contribution in MSU for each LPAR you want to change. A blank leaves the measurement alone and zero removes only its contribution. Set an optional **Product target** to count hours strictly above it. Changing scope or opening another file clears the scenario.

To work backward from the target, choose **Find the highest common whole-MSU limit** and check the LPARs to change. This mode ignores manual limits. For a complete month it reports the largest feasible integer limit per selected LPAR and the peak at the next integer. If the observed peak already meets the target, no limit is needed. If even zero fails, the table shows the remaining peak at zero. Incomplete evidence blocks the search.

Choose **Limit contributions during selected hours only** to restrict either mode to a continuous interval in site time. Select the first and last hours, both inclusive. Choose the same hour twice for a single hour. The target and ranking still cover the entire usage month. An unchanged hour outside the interval can defeat the target, and missing evidence anywhere in the month prevents confirmation. Uncheck the option to apply limits across the month.

The table ranks all checked hours by adjusted MSU, highest first. For each eligible LPAR it takes the smaller of its measured contribution and its entered maximum, preserving hourly membership after EXCLUDE89 and the engine’s addition order and precision. Gaps, fully excluded hours and readings that cannot be reconciled prevent confirmation of the target. The chart and reports keep their original measurements. This sensitivity check does not simulate cap enforcement, redistribution or billing.

For [BENCH REGISTERED](../LARGE-CAPTURE.md#open-the-month-in-overview) set a target of `12886` and enter `710` for LP02. On January 31 the 22:00 total drops by 34, leaving the 23:00 peak at 12,920. Enter `710` for LP01 as well. The two hours now tie at 12,886 MSU.

### Compare manual limits across all usage months

With two or more usage months, check **Compare manual limits across all usage months**. Workbench matches the exact site names of the CPC, product and LPARs. Check that the names still refer to the equipment you intend. Only eligible contributions are limited in each month. A missing scope stays visible, and a month with incomplete readings shows observed results without confirming the target. Expand **Peak hours** for all original and adjusted ties. The hourly ranking below stays on the month selected in Analysis results. Choosing the common limit search or a time window clears the comparison.

Open the [two-month example ZIP](../MONTHLY-PEAK-CONTRIBUTORS.md#reproduce) and choose CPC-A and DEMO-PRODUCT. Enter `50` for ALPHA and `110` for the target. January drops from 100 to 90 MSU. February still reaches 120 on February 2 at midnight even though March 1 at 23:00 drops to 110. Regenerate with `--variant gap` to see why the observed 110 alone cannot confirm February’s target.

### Share manual reduction assumptions

1. In **Test LPAR reductions for a product**, enter manual limits for a complete usage month. **Download assumptions** saves only that month’s scope, LPAR limits, optional target and time interval, and a SHA-256 fingerprint of the [selected product JSON](#share-one-product-for-one-usage-month). Download that usage file separately under **Reports & export**. Both files identify site equipment. Keep them within your organization.
2. Open the selected product JSON in Analysis results. Select the same product and **All LPARs in this scope**. Choose **Load assumptions** and open `workbench-limits.json`. This replaces the current limits and clears any comparison. If the usage matches and every hour can be checked, Workbench recalculates the scenario. A failed check clears previous results.

The fingerprint checks the usage copy. It cannot identify who supplied the files or certify the limits. Use HTTPS or the local launcher for browser hashing. For the [tier example](../BASE-TIER-PRICING.md), choose February 2024, CPC-A and AT-TIER. A limit of 10 for DEMOA1 gives a peak of 10 instead of 11 MSU across 696 hours.

## Inspect WLM activity at a product peak

1. In a repository checkout run `python3 examples/make_workload_peak_jobs.py /tmp/wlm-example`. In **Analyze SMF files** select `workload-peak-jobs.rdw` from that directory. Under **Framing and site inputs** add `config.json` and `map.csv`.
2. Under **Optional cost inputs and analysis settings**, check **Include WLM workloads** and choose **Analyze in browser**. This adds the WLM roll-up to the full report. Leave prices and Job/STC windows off for this check.
3. In **Analysis results**, select **DEMO &lt;REGISTERED&gt;** and use **Jump to observed peak** under **LPAR contributions** to select January 10, 2025 at 11:00. Choose **View WLM activity**. DEMOA1 shows 800 BATCH GP seconds at 09:00 UTC. **Back to LPAR contributions** keeps the selection. The tied 14:00 peak uses DEMOA2 and has a measured BATCH zero. For **B-ONLY** at 13:00 a missing service interval changes the roster and prevents measurement.

The product determines which LPARs to inspect. Each reading describes one whole hour of activity on that LPAR. It does not establish that the workload used the product or caused its peak or charges. The LPAR filter can narrow the list. Each LPAR needs a unique match from site time to UTC, complete paired RMF 70-1 and 72-3 service intervals and a stable policy and service roster. Check the SID mapping and the model’s `planning_bounds_utc` (inclusive start and exclusive end, both whole UTC hours). Missing or ambiguous evidence stays unavailable. This Workbench jump requires a fresh analysis with WLM enabled. For saved ZIPs, use [Studio activity views](#inspect-activity-at-a-product-peak).

## Preview WLM workload removal

1. Generate the [three-writer example](../WLM-WORKLOAD-REMOVAL.md) with `python3 examples/make_lpar_removal.py /tmp/wlm-removal`. In **Analyze SMF files** choose `lpar-removal-capture.rdw`, `lpar-removal-model.json` and `lpar-removal-sid-map.csv` from that directory. Enable **Include WLM workloads** and choose **Analyze in browser**. No Job/STC inputs are needed.
2. In **Analysis results** choose **SHARED-SCOPE** on the CPC ending in **0001**, then 11:00 site local on 10 January 2025. Open **View WLM activity** and check **Show workload removal previews**. Choose **Preview removal** on the **BATCH** row for **DEMOA1**. The scenario begins at that row’s 09:00 UTC hour, inclusive. BATCH on DEMOA2 stays in place.
3. In **Four-hour UTC windows**, the CPC average for the window ending at 10:00 UTC falls from 95 to 75 million captured GP service units per hour. Generate the example with `--gap selected-after` and repeat. In the window ending at 11:00 UTC, the observed average is unavailable and the modeled average is 86.25.

The preview needs an explicit SID map and a measured row, including a measured zero. It rereads the original files locally and checks the capture, model and SID map against the original report. Download the bound replay input in the preview to use with `--wlm-workload-removal`. This private file contains the workload identity and input hashes. Changing the selected hour clears the preview. The original report ZIP stays unchanged. Saved reports cannot run this preview. The scenario measures GP service and makes no estimate of charges.

## Inspect Job/STC runs from a WLM row

1. Repeat the WLM example above with both **Include WLM workloads** and **Include Job/STC peak windows** checked. Both default to off. Add `workload-job-map.csv` under **Job/STC runs to WLM workload map**. The [CSV format and evidence rules](../WORKLOAD-PEAK-JOBS.md) require an exact run identity and site declaration. Use the matching SID map and SMF 30-2/3 intervals.
2. At the 11:00 peak, choose **BATCH** in **View WLM activity**. The four-hour window runs from 08:00 through the end of the 11:00 hour on DEMOA1. CROSSJOB has 60 CPT and 20 CPS seconds at 11:00. Choose **Back to WLM activity**, then **ONLINE**. BATCH001 has the same JES ID but a different reader start (11:00 instead of 08:00).
3. By default the engine prepares each product’s first verified period peak. To inspect the tied 14:00 peak, enter `2025-01-10T14:00:00` in **Additional Job/STC hours** and rerun the analysis. Select the 14:00 peak and open BATCH on DEMOA2.

Without a run map the LPAR’s captured counters stay unresolved. A known zero is displayed as 0. Count unresolved seconds only once per LPAR and hour. This Workbench drill-down requires the original analysis. Keep the full ZIP private because it can contain job identities and mapping evidence.

## Compare activity at two monthly product peaks

1. Start a fresh **Analyze SMF files** run covering two usage months. Under **Framing and site inputs** add the model, SID map and any required product activity CSV. For Job/STC, also enable **Include Job/STC peak windows** under optional settings. The monthly WLM comparison has its own opt-in button and does not require the separate hourly workload roll-up.
2. In **Analysis results**, select the reference usage month, CPC and product. Keep **All LPARs in this scope** and use **Jump to observed peak** for the reference hour. Under **Compare activity at two monthly product peaks**, choose the second month and its site-local peak. Only actual first-peak occurrences for that CPC and product appear.
3. Choose **Compare WLM activity** or **Compare Job/STC runs**. The browser reruns the selected comparison using the capture and site files from the displayed analysis. Pending form edits have no effect. Download the evidence in the comparison itself. **Back to selected peaks** keeps both choices. Changing the pair clears the previous result. The original ZIP stays unchanged. Saved reports cannot rerun the comparison.

Try the following separate synthetic examples. In each directory use `contributors-model.json`, `contributors-map.csv` and `contributors-activity.csv`. Select CPC-A and DEMO-PRODUCT in January 2024 and compare to February. The day-two usage periods put February 1 in January usage.

- [WLM](../MONTHLY-WLM-CONTRIBUTORS.md) · Run `python3 examples/make_monthly_wlm_contributors_demo.py /tmp/monthly-wlm` and load `monthly-wlm-capture.rdw`. February 1 at 22:00 and February 2 at 00:00 give 120 and 48 BATCH GP seconds from paired 70-1 and 72-3 records.
- [Job/STC](../MONTHLY-JOB-PEAK-COMPARISON.md) · Run `python3 examples/make_monthly_job_peak_demo.py /tmp/monthly-jobs` and load `contributors-capture.rdw`. The first pair overlaps. Choose February 1 and March 1 at 23:00 for ALPHA’s 164 and 78 combined CPT + CPS seconds. The compared BETA window lacks an hour and a CPS timer. Its known subtotals remain separate and its change is withheld. SPARE has measured zeros.

After **Compare Job/STC runs**, select one window, supply the [Suite definitions array](../examples/monthly-suite-definitions.json) and choose **Analyze Job/STC Suites**. The browser reuses that peak’s CPC, eligible LPARs and four-hour window. In the reference example, 92 of ALPHA’s 164 seconds belong to Daily batch. The remaining 72 belong to a separate restart. [Workflow and evidence limits](../JOB-STC-SUITES.md#use-a-monthly-window-in-overview)

Each window covers the selected hour and three preceding hours. Local overlap disables Job/STC comparison. The engine also checks UTC overlap and coverage before calculating changes. Captured activity alone cannot establish product CPU or costs. Keep downloads private because they may identify workloads and runs.

## Preview a Job/STC group scale

1. For this separate example, use `examples/job-group-capture.rdw`, `job-group-model.json`, `job-group-sid-map.csv` and `job-group-workload-map.csv` from the same directory. Enable WLM workloads and Job/STC peak windows in **Analyze SMF files**. No plan file or cost inputs are needed.
2. In **Analysis results**, choose **DEMO &lt;REGISTERED&gt;** at 11:00 local on 10 January 2025. Open **View WLM activity → BATCH** on DEMOA1. For a different endpoint, enter the site-local timestamp in **Additional Job/STC hours** before analyzing.
3. Expand **Plan a group of Job/STC runs**. Leave **Scale in place** selected. Select MVBATCH in BATCH and MVSTC in ONLINE, both with reader start 07:00 local. Enter `0.5` and choose **Preview group scale**. The four-hour captured GP peak for DEMOA1 changes from 110 to 105 MSU/h. Repeat with `1` to see 110 unchanged.

The four-hour view identifies mapped runs on one LPAR across workloads. The [scale model](../JOB-GROUP-PLAN.md#scale-a-group-in-place) checks those exact runs over the entire planning horizon. It includes captured work outside the displayed window. By default it leaves product membership unverified and does not estimate charges. The app rereads the original local files in this tab and checks the resulting input digests. Keep them available until the preview finishes. **Save bound replay JSON** downloads the plan with run identifiers and input hashes for use with `--job-group-plan`. Keep this file private. Changing the selection or factor clears the preview. The original ZIP stays unchanged. Saved reports cannot rerun the plan.

### Move a group from Analysis results

Keep MVBATCH and MVSTC selected as above. Choose **Move to another LPAR**, select DEMOA2 on the same CPC and choose **Preview group move**. Over the full planning horizon the two runs transfer 40 million SU from DEMOA1 to DEMOA2. The four-hour captured GP peaks change from 110 to 100 and from 80 to 90 MSU/h respectively. The CPC stays at 190 MSU/h. All peaks end at 10:00 UTC exclusive.

The target list comes from the analysis model and excludes the source CPC/LPAR pair. The [move engine](../JOB-GROUP-PLAN.md#move-a-group-between-lpars) checks matching workload evidence before applying the whole group at its original service amounts and UTC hours. This preview assumes no changes to licenses and estimates no charges. **Save bound replay JSON** requires a successful move and complete peak pairs for both LPARs and each affected CPC. Use the original files, including any separate activity CSV, for CLI replay. Editing the operation, target or selection clears the result.

### Preview a Job/STC group shift

Follow the [group selection steps](#preview-a-jobstc-group-scale) through selecting MVBATCH and MVSTC. Choose **Shift in time**, enter `+1` and select **Preview group shift**. The four-hour captured GP peak on DEMOA1 moves from 110 at 10:00 to 102.5 MSU/h at 11:00 UTC on 10 January 2025. **Save bound replay JSON** lets you repeat the [shift](../JOB-GROUP-PLAN.md#shift-a-group-in-time-on-the-same-lpar) with the original inputs.

Use whole hours, positive for later and negative for earlier. The same 40 million SU stay on the original LPAR at their original conversion rates. Try `-2` to keep the original peak. With `+5` or `-3`, 34 or 6 million SU respectively fall outside the measured horizon, blocking the entire shift and download. The preview does not assess scheduling feasibility.

### Include product peaks in a group preview

Check **Assume fixed product membership at each window end** before previewing a shift, move or scale. Each product keeps the original LPAR membership for each endpoint, which can differ across hours. In the +1 example, DEMO &lt;REGISTERED&gt; drops from 110 to 101.5 MSU/h at 10:00 UTC exclusive. Inactive products have no peak time. Missing membership or GP evidence leaves the peak unavailable. These are captured GP estimates only. The replay records `product_membership` as `fixed` when checked and `unverified` otherwise.

### Inspect a four-hour GP window

After a group preview, expand **Inspect a four-hour GP window**. Select an LPAR, CPC or (with fixed membership) product, then a UTC end. The selected endpoint is excluded. Peak labels identify ties. The first table shows hourly service by member LPAR, the second splits it by sysplex, policy and workload. Both show million SU. The four-hour average above them is in MSU/h.

For the +1 shift on DEMOA1 choose 10:00 UTC on January 10. The four hours start at 06:00 through 09:00. At 09:00 BATCH retains 136 of 160 after 24 leave. Another 6 arrive, making 142. ONLINE retains 70 of 80 and receives zero, so the LPAR falls from 240 to 212. A missing observation stays marked **Missing** even when no selected work moved. Changing the window only inspects the current result.

### Check a GP threshold

In **Inspect a four-hour GP window**, select a scope and enter a nonnegative decimal threshold in MSU/h. All four-hour averages in that scope are checked locally. Equality is within the threshold. The table identifies new, removed and continuing excesses, inactive products and unknown windows. Missing measurements cannot confirm compliance. The check leaves the replay unchanged.

For the +1 shift choose the CPC and enter 105. Even though the peak falls to 181.5, the window ending at 13:00 UTC rises from 105 to 106.5. Select that end below the table to inspect the hours.

### Compare group previews

Use **Keep for comparison** after each successful preview with complete source CPC and LPAR peaks. For the two runs above, keep the half-scale preview, the +1 hour shift and the move to DEMOA2. Compare the source CPC and DEMOA1 peaks with the selected service remaining across the full horizon, including service moved to a target. A lower source peak alone cannot establish savings or scheduling feasibility.

The list accepts the same run identities and product membership assumption only. **Restore** resets the selection and reruns that bound plan on the original files. The current preview can then be downloaded. Only summaries and bound inputs are kept for alternatives in this tab. **Clear comparison**, leaving the Job/STC detail or replacing the analysis removes the list.

### Rank UTC shifts

Choose **Rank UTC shifts** for the same two runs. Enter `-3, +4, 2, +5, +3, -2, +1` and click **Rank UTC shifts**. One read of the original capture serves all 2–24 distinct nonzero whole-hour offsets. Each shift starts from the same observed work. Positive offsets move work later on the original LPAR.

The lowest four-hour source CPC GP peak ranks first. Here +2, +3 and +4 share first place at 180 MSU/h with 40 million SU retained. +1 gives 181.5 and −2 gives 190. Moving 6 or 34 million SU outside the horizon blocks −3 and +5 respectively. A missing CPC window prevents ranking even when the work fits. The ranking does not establish that a schedule is feasible or predict charges.

Choose **Save +3** to download that shift alone as a bound Job/STC plan. The replay includes the selected product membership assumption. Run it with the same CLI inputs as a single shift. Editing the group or offsets clears the ranking.

## Download a usage-only copy

1. Load the demo, analyze captures with a site model, or open a saved report. Go to **Reports & export** and check the current Analysis results result.
2. Choose **Download usage-only JSON** to save `workbench-usage.json`. This separate action leaves the original ZIP, cost settings and current selections unchanged.
3. In **Analysis results → Open saved report**, select the JSON to inspect it. For example, export the demo while viewing CPC-B. Reopen the copy, choose CPC-A and DEMO-REGISTERED, and inspect January 10 at 10:00. The 155 MSU reading still includes 100 from DEMOA1 and 55 from DEMOA2.

**Review identifiers before sharing.** The full usage copy includes all Analysis results months, machines, LPARs and products, regardless of filters. Their names can identify an organization or contain sensitive text. Anyone with the file can read it. There is no anonymization or access control. Keep full ZIPs private even when prices are hidden.

The `workbench-usage-v1` JSON contains hourly usage, membership and EXCLUDE89 decisions, missing CPC/LPAR pairs, usage windows, coverage counts and first peak values with tied hours. It omits WLM and Job/STC evidence, rates, charges, billing and contract inputs, source filenames, SMF and report pages. Both reading and writing select only these usage fields. The 128 MiB JSON limit and the saved report checks apply in both directions. The reader checks for missing ties when peak and input values are plain decimals with up to 12 digits on each side of the decimal point. For higher precision or scientific notation it validates the supplied times against hourly readings within tolerance and preserves them without inferring additional ties. Use the original archive for a full audit.

### Share one product for one usage month

In **Analysis results** select the usage month, CPC and product. In **Reports & export** check those three identifiers above **Download selected product JSON**. This button saves `workbench-product-usage.json` in the same format. It stays disabled for **Whole CPC**. The original **Download usage-only JSON** button still saves everything in the current Analysis results result.

**All LPAR names and readings on the selected CPC remain visible**, including partitions outside the product and any LPAR filter. The recipient can inspect whole CPC usage. Only the selected product's measurements, membership and exclusion decisions accompany that CPC. Missing pairs reflect gaps in the chosen window. Review identifiers before sharing either copy.

For the [tier example](../examples/make_base_tier_pricing_demo.py), choose February 2024, CPC-A and AT-TIER. Reopen the selected file in **Analysis results → Open saved report**. The 696-hour usage window runs from February 2 through March 1. Whole CPC peaks at 21 MSU and AT-TIER at 11 MSU. With `--gap`, February 2 at midnight lacks DEMOA1 and both views show 695 rankable hours.

## Share one product with aliases

Choose a usage month, CPC and product in **Analysis results**. Under **Reports & export**, confirm the selection and choose **Download product JSON with aliases**. Open `workbench-product-aliases.json` using **Open saved report**. The file uses the [single-product scope](#share-one-product-for-one-usage-month) and replaces names throughout, including active members, gaps and exclusions. It carries no lookup key, filenames, rates or contracts. Aliases are local to the file. Do not use them to match equipment across files. Assumptions saved with the original names will not match this copy.

**The site may still be identifiable.** The recipient sees site-local dates and times, the whole CPC and all partition readings, structure and product activity, even with an LPAR filter. Review the data and follow your organization's sharing rules. The ordinary product and full usage downloads keep the original names.

## Add or remove capture files

In **Analyze SMF files**, choose or drop files to replace the capture list. Use **Add files** to append a later delivery. Check the numbered order and byte sizes, especially for files with identical names. Duplicates stay in the list. **Remove** affects only its own entry. Check that all files use the same framing and select it under **Framing and site inputs**. Choosing SDW for BDW input can silently omit records.

These edits keep a manually selected model, map, activity and options. Changing the captures, framing or SID map clears a model supplied by **Use model in Configuration**. They cancel any active analysis or count and clear scan results. Run **Analyze in browser** again to update the report. Until a new analysis succeeds, **Restore original inputs** returns to the files and settings of the last successful local analysis. Keep the source files available and unchanged in this tab.

## Read large captures directly

In **Analyze SMF files**, choose files with the same framing, then check **Read large captures directly**. Open **Framing and site inputs**, select **RDW · unblocked**, **BDW · blocked** or **SDW · spanned**, add a site model and supply the SID map if needed. Choose **Analyze in browser**. Check the machine and product peaks in Analysis results and download the ZIP from **Reports & export**. Keep the original files available and unchanged while processing or recalculating a scenario.

This option lets the packaged Python worker read the selected files locally in sequence, even over 128 MiB combined. Extract ZIPs before selecting them. Automatic framing, quick analysis without a model and ZIP extraction still use the default path with direct reading off. The 32 MiB combined limit for model and support files always applies.

With BDW or SDW, the reader assembles logical records as they arrive. A record may cross ordinary BDW blocks within a file. Every file must end on a complete record. For historical capacity, derived GP profiles or Job/STC peak windows, supply unblocked RDW, turn off direct reading for inputs within the default limit, or use the [CLI with space for a full RDW copy](../LARGE-CAPTURE.md).

Decoded tables, analysis state, file buffers and reports still use browser memory. Dense inputs can exhaust it. See [measurements and reproduction](../LARGE-CAPTURE.md#direct-browser-analysis). For unsupported browsers or when memory runs low, use the [CLI ZIP route](#open-a-saved-report) and check the saved-report limits before reopening.

## Follow or cancel a modeled analysis

After you choose **Analyze in browser** with a model, look beside **Cancel run** for the current input number, name and cumulative bytes read by the analysis engine. The count covers the first extraction pass, including buffered reads. ZIP inputs show expanded members. Direct reading counts the original bytes including block and segment headers. Blocked or spanned inputs prepared as RDW with direct reading off show normalized bytes. Later passes for optional reports leave the count unchanged. Reading the last byte can still leave substantial processing time.

The engine reports processing, writing the ZIP and opening the report separately. Wait for Analysis results to show the new analysis before downloading it. **Cancel run** stops the worker. After cancellation or a read error, the prior results and ZIP remain available. Correct the selection if needed and choose **Analyze in browser** again to restart from the beginning.

## Check daily coverage and verify a repair

From **Load data → Start with raw SMF files**, choose the daily files together and select **Check daily coverage**. This runs the streaming RDW count with measurement inspection, including above 128 MiB. The same check appears with the proposed site model after quick analysis for smaller inputs. Calculation uses site-local 70-1 timestamps across all selected files. Names and selection order have no role in assigning a day.

1. Set **Expected start** and **Expected end (exclusive)** to the intended whole-hour bounds. For January 2025 enter January 1 at 00:00 through February 1 at 00:00. A missing day should leave 720 of 744 hours per affected writer. Without a model the initial window spans observed hours, so it can miss absent days at either end. Choose **Day 2** for usage months starting on the second. These controls change only the audit. Confirm the analysis bounds separately.
2. Review the SID rows and gap windows. Use a complete SID map to include expected writers absent from the capture. Without a map only observed writers can be checked, and their native assignments must match any selected model exactly. Conflicting physical partition identities or a map that splits or combines physical CPCs prevent the check. The streaming check can take its initial bounds, usage period and nominal interval from the selected model. A SID must identify one stable writer. Correct mapping and unreadable records before comparing.
3. For each local start, matching LAC, duration, UTC and interval quality count once. A conflicting start, flagged sample, off-grid start or missing interval makes the hour unavailable. Gap reasons prioritize conflict, then quality, then missing intervals. Use **Repeated 70-1 starts** below the RDW check to locate differing LAC or duration by file number and offset. Remove the wrong file or supply corrected records before analysis.
4. **Download gaps JSON** or **Download gaps CSV** lists all affected SID windows, split at usage-month boundaries. The downloads contain SIDs, timestamps, usage month, hours and reason. JSON also records the checked bounds, cycle and interval. Treat SIDs as site data and import CSV as text. Source paths, job identifiers, readings and prices are omitted.
5. Choose **Keep baseline for repair**, then **Add files** and **Check daily coverage** again. The tab retains the original bounds, cycle and missing writer hours for comparison. Changed scope or writer identity prevents comparison. A mapped writer absent for the entire baseline has no observed identity. When its records arrive, recheck coverage separately because that new identity prevents a same-scope comparison. Check restored, lost and remaining hours before running analysis. Use **Forget baseline** to return to a fresh comparison, or clear the workspace.

This check covers RMF capacity only. Verify 89-1 evidence, product scope, model inputs and actual peak ties in the resulting report separately. A matching hour count cannot establish unchanged values. The audit supports up to 350,000 distinct observations, 4,096 writers and 350,000 expected writer hours.

## Generate JCL and diagnose a capture

Open **Data sources → Generate JCL** to prepare a job for an existing sequential dump. In **Analyze SMF files**, select one extracted capture and choose **Diagnose SMF file** before selecting a framing option. See the [SMF guide](../SMF-GETTING-STARTED.md) for transfer checks, download limits and CLI alternatives.

## Count whole RDW records

In **Analyze SMF files**, select one or more unblocked RDW captures and choose **Count RDW records**. The count works above the default 128 MiB analysis limit. It shows bytes read and supports **Cancel count**. Only a successful scan of every file publishes counts. A failure includes the file and zero-based byte offset of the affected record. Replace the capture or change framing to clear the count. For ZIPs, extract first. For BDW or SDW, use [framing.py](../framing.py) to produce whole records.

The local worker reads 1 MiB slices and carries at most one unfinished record within a file. It accepts at most 4,096 distinct type/subtype pairs. A first record that also looks like a complete conventional BDW block is rejected as ambiguous. Use known RDW input even with automatic framing selected. The scanner checks descriptor flags, lengths and minimum header size. It cannot verify the framing of arbitrary input or validate payloads. Repeated records count each time. One 89-1 record may have zero or many registrations. For modeled usage above the default limit, use [direct reading](#read-large-captures-directly) or the [CLI ZIP route](#open-a-saved-report).

## Counts by file

After **Count RDW records**, open **Counts by file**. File numbers follow selection order, even for repeated names. Each row counts one type and subtype in one file, including RDW bytes. If there are more than 4,096 such rows, the breakdown is withheld and the combined totals remain available. Count smaller batches to inspect individual files.

## Check 70-1 measurement times

In **Analyze SMF files**, select **Include 70-1 measurement times** before **Count RDW records**. This optional check uses the existing RMF decoder during the same read. The header inventory still counts records with unreadable payloads or invalid writer IDs. Those records are reported separately and excluded from the time ranges.

For each SID, compare the first and last RMF local start with the distinct start count. Spacing is the difference between consecutive distinct starts sorted across all selected files. Repeated starts count toward measurements only. A single start has no spacing. More than 12 different spacings are flagged. The duration bounds use the recorded millisecond values. Header write clocks can differ from measurement starts. Use one SID identity domain and check clock changes separately. These observations cannot establish continuity or model coverage. Above 350,000 distinct SID and start pairs, the check withholds all ranges and keeps the counts.

## Check expected 70-1 starts

Select the site model and SID map under **Framing and site inputs** before counting with measurement times enabled. Changing either input clears the inspection. Use a UTF-8 JSON model up to 1 MiB with increasing local hour boundaries (for example `2025-01-10T08:00:00`), an integer `interval_minutes` dividing 60, and one mapped SID per modeled CPC/LPAR. The same unquoted map rules as the writer check apply.

The table compares distinct decoded starts with up to 350,000 expected positions across all members. Each row lists up to 12 missing times. Only exact matches from the start through the last interval **before** the end count. Unmapped writers, off-grid times, unreadable records and repeats cannot fill gaps. An absent mapped writer has zero observed starts. The comparison checks timing only. Review duration, values, site clock changes and other model inputs separately.

## Compare repeated 70-1 starts

Enable measurement times and count RDW records. **Repeated 70-1 starts** compares each later observation with the first in file order for that writer SID and local start, including times outside any model. No model or map is required. A different LAC takes precedence over a duration difference. A match covers only these two fields. The check does not establish byte equality or select which record to use.

The table shows up to 40 examples per category with both original file numbers, names and zero-based offsets of the RDW descriptors. Totals include all comparisons. Above the distinct start limit, comparisons are withheld. Resolve conflicts against your source data before analysis. A repeated start cannot supply a missing time.

## Check 89-1 registration evidence

In **Analyze SMF files**, enable **Include 70-1 measurement times and 89-1 registration evidence** and choose **Count RDW records**. Without a model, the table shows only observed local usage hours per SID and system. An hour with one or more registration sections counts once. An explicit record with no registrations counts as empty. Neither establishes product activity, extract completeness, eligibility or billing.

To check missing hours, select a site model under **Framing and site inputs** and count again. The comparison uses the model’s `registration_systems` pairs, each assigned to a different modeled CPC/LPAR, independently of the 70-1 SID map. It checks each whole hour from the local start up to the exclusive end. It shows the first 12 missing hours per writer and counts excluded observations separately. Try `examples/evidence-model.json` and `examples/evidence89.rdw`. Removing the second record changes DM02 from two empty hours to one empty hour and one missing hour at 08:00.

Use a UTF-8 JSON model up to 1 MiB. Limits are 4,096 writers and 350,000 writer hours for each of observed and expected evidence. This preview requires one record per writer hour with a recording span covering the whole hour. A duplicate, partial hour, invalid identity or decoding error anywhere in the selection withholds the registration comparison. Header totals remain available. Check split records and local clock changes separately.

## Download selected RDW records

After **Count RDW records**, check **Keep** beside each type and subtype you want. A dash in the subtype column means the scanner found no subtype field. Review the byte total and omitted rows before choosing **Download selected RDW**. For example, keeping 70-1 and 89-1 from `examples/committee.rdw` produces 40 records in 24,288 bytes. The copy omits the 96 WLM and 64 Job/STC records needed for those analyses.

The browser rereads all selected files in order and preserves the original record bytes, including duplicates. The output buffer and download Blob require local memory. The copy is limited to 128 MiB even when the input is larger. For larger copies of supported types, see [the CLI filter](../LARGE-CAPTURE.md#filter-an-rdw-capture-before-transfer). Canceling, replacing the capture or a read failure discards the pending copy. Count again to retry.

Save `selected-records.rdw` separately and protect it like the source. The selection affects only this copy. To analyze the subset, choose the downloaded file as your new capture.

## Check writer IDs before analysis

After **Count RDW records**, review the 70-1 writer counts. Under **Framing and site inputs**, select or replace the SID map. The check uses the completed counts without reading the capture again. **Missing** means the header SID has no map entry. **Unused** means a map entry has no 70-1 record in the selected files. An 89-only capture provides no evidence about 70-1 writers. Use files from one SID identity domain and confirm the CPC and LPAR assignments with the site.

The scanner reads the four CP037 bytes at offset 14, strips surrounding spaces and groups blank or nonprintable IDs as unmapped. It allows 4,096 writer keys including this group. The preview accepts simple UTF-8 CSV with header `sid,cpc,lpar`, unique case-sensitive SIDs, no quotation marks, at most 4,096 data rows and 1 MiB. Each line counts toward the line limit, including blank lines. These preview limits do not change the analysis limits.

## Run an analysis

- **Product breakdown** is the first result on **Analysis results** (also at `/#products`). Choose a usage month, CPC and site-local hour to see all modeled products together. In the January 2025 demo, CPC-A shows **155 MSU** for DEMO-REGISTERED and **100 MSU** for DEMO-DECLARED at 10:00. Select DEMO-REGISTERED to see DEMOA1 at 100 and DEMOA2 at 55 in that same hour. Eligible values honor modeled EXCLUDE89 rules, while raw values show the product scope before those rules when known. Rows can share LPARs and are not additive or a split of CPC usage. An explicit zero and unavailable evidence are distinct. The demo covers four hours, not a complete month.
- **Analyze SMF files** takes RDW, BDW and spanned SDW, or a ZIP containing capture files. Include the framing bytes when transferring from z/OS. Select the framing explicitly when auto-detection is unsuitable. Without a site model, the quick analyzer shows registrations from SMF 89-1 as entry counts, not usage. Add the appropriate site model JSON and optionally a SID mapping CSV for modeled product usage, peaks and the original ZIP. The default capture limit is 128 MiB total before and after ZIP expansion, and model/auxiliary files have a separate 32 MiB combined limit. Device memory can impose a lower practical limit.
- **View product costs** opens monthly estimates for the selected usage month and CPC. **Supplied billing by product** is separate and uses a billing-month selector. It requires the product charge evidence CSV in addition to the contract and billing files, and only displays amounts when enabled. Missing amounts are not zero. In the synthetic January 2025 billing example, DEMO-DB (50 DEMO) and DEMO-OS (25 DEMO) are supplied actuals, independent of the usage demo’s product names and MSU.
- **Reports & export** previews original report pages, including MLC monthly summary and the original contract report when available. Choose **Download report ZIP** for the full archive or [save a usage-only copy](#download-a-usage-only-copy). The ZIP may include internal data or amounts in machine-readable files even if the screen masks prices. Treat saved archives accordingly. The original Workbench form is still available for specialized input parameters.

The graph shows the original engine’s raw hourly mean of recorded LAC (already a four-hour rolling measure), in site-local time. It is not native IBM SCRT, an adjusted licensing result or a billing calculation. Missing and unresolved data are gaps. The usage-month policy comes from the engine, including the day-2 policy when explicitly configured in a model. There are no price or eligibility assumptions added by this interface.

## Run on a corporate server

Use the same extracted package and Python command. Keep the process on a private listener and place it behind your organization’s approved HTTPS reverse proxy. Preserve the public host in the forward `Host` header. Do not expose the Python listener directly to the network. The browser must use the configured HTTPS origin for all access. The local HTTP listener does not terminate TLS.

Provide `WORKBENCH_ACCESS_CODE` as a unique random secret of 24–256 characters through your server’s secret or service configuration, not as a command-line argument or in a URL. Distribute it only to intended users. Then run:

```sh
python3 start.py --no-browser --origin https://workbench.company.example
```

The example assumes a reverse proxy on the same machine forwards to `127.0.0.1:8765`. If the reverse proxy runs elsewhere, set `--bind` to a private interface and restrict its traffic to that trusted proxy. The launcher uses a secure session cookie and a shared access code. It is intended for a small trusted audience and does not provide individual identity, MFA, an account directory or tenant separation. Put a managed access policy at the proxy or use a managed private host for per-person access. Restarting the application invalidates its sessions. Sign out to invalidate the current session.

## Build and deploy

Operators using the ZIP do not need these commands. From the checked-out repository:

```sh
python3 webapp/build.py --mode bundle --out Cost-Analyzer-Workbench.zip
python3 webapp/build.py --mode hosted --out dist
```

The hosted build uses no Python backend at request time. Serve it **only** on a host with verified private access enforced for **every** static path, including direct runtime, fixture and original Workbench asset URLs. The hosted sign-out link targets the ChatGPT Sites sign-out route. A static public deployment does not authenticate people. The distinction affects sign-in and sign-out only. The original full engine and inputs stay in the browser in both modes.

The build copies an allowlist of maintained resources into an empty destination. It reuses the tracked `SMF-Workbench.html`, `browser-workbench-worker.js` and `runtime-assets/workbench-python.zip`. If the underlying engine changed, rebuild those originals with `python3 browser/build.py` and `python3 browser/build_runtime.py` following the root Workbench documentation before building a distribution. The browser runtime is served entirely from the same origin, with no CDN dependency.

For development, `node tests/webapp-product-breakdown.cjs` tests the hosted build in Chromium. `node tests/private-webapp.cjs` checks the extracted ZIP through its local login, including the mobile Analysis results and download comparison with CLI output. The browser tests require Playwright and Chromium. Set `COST_ANALYZER_TEST_BROWSER` to use an installed Chromium binary if needed.

[Review a site model from a quick analysis](../SITE-MODEL-PROPOSAL.md) and run it directly. For manual replay in **Analyze SMF files**, select the downloaded JSON, original captures, same framing and any SID map used during review.

## Pending input changes

After changing captures, support files, framing or settings, check the warning above Analysis results and Reports & export. The last successful result still supplies all downloads, even if another run fails or you cancel. Choosing a new file with the same name can trigger this warning. **Restore original inputs** replaces pending edits with the file selections and options retained in this tab. This does not back up files on disk. Alternatively, review Analyze SMF files and run again. Choosing a saved report in Workbench clears the workspace first, including pending edits. Studio replaces the workspace only after a successful import.

## Check a report before opening

Expand **Check a report before opening (SHA-256)** in Analysis results. Select a ZIP or usage JSON and calculate locally. Copy the 64 hexadecimal characters to share separately, or paste an expected value from a trusted channel to compare. Even a trailing space in JSON changes the digest. A mismatch or malformed value blocks opening from this panel. Leaving the expected field blank only calculates the digest.

Calculation leaves the current results in place. Opening from the panel replaces the workspace and checks the bytes again before parsing. Ordinary **Open saved report** skips the optional comparison. Use HTTPS or the local launcher for Web Crypto. The 128 MiB report limit still applies. A digest cannot establish who supplied the report, validate its contents or protect its confidentiality.

### Check source files with SHA-256

In Analyze SMF files, choose the captures and open **Check source files with SHA-256**. Calculate locally, then paste a trusted 64-digit hexadecimal value next to each file. Compare by position if names repeat. Changing the file list clears the comparisons. Cancel stops the worker and discards partial results.

The packaged Python runtime hashes each original file in 1 MiB chunks, even over 128 MiB. A ZIP digest covers the entire archive. A split input has one digest per file. These are separate from the logical RDW digest in a report. A match checks byte equality against the supplied value only. It does not validate framing, certify origin, change analysis limits or prevent an analysis on mismatch.

### Prepare a SID map from a count

In Analyze SMF files, choose whole unblocked RDW captures and **Count RDW records**. Download the SID map template below the writer table. It lists each distinct 70-1 header SID once in sorted order. The CPC and LPAR columns start empty even when a map is already selected. Use a text editor or import the SID column as text to preserve leading zeros. Confirm site assignments for the entire capture period, fill both fields on every row and save as unquoted UTF-8 CSV. Select it under **Framing and site inputs** to check coverage. A blank template fails the map check.

The download is unavailable without 70-1 writers or if any SID is blank, invalid, contains a comma, semicolon, pipe or double quote, or starts with `=`, `+`, `-`, `@` or an apostrophe. This prevents partial maps, changed keys and spreadsheet formulas. A header match alone cannot establish that a writer uniquely identifies a partition.

## Review usage coverage in Studio

After analyzing a site model, choose **Studio → Overview → Review coverage**. The same panel opens for a local report ZIP or usage-only JSON. Optional activity and billing imports are unnecessary. This review uses reported CPC and product hours. Use **Analyze SMF files** for raw writer intervals.

The issue queue lists missing capacity first, then unresolved registration, hours outside the model and full exclusions. Scopes with the same cause and identical site-hour boundaries share one entry. A run can cross usage months. Both endpoints are included. Choose an affected scope, usage month and site hour to see the evidence and suggested next step. A missing CPC reading identifies an LPAR only where the report roster and that hour’s readings establish its absence. Unknown product activity alone cannot identify a missing writer.

Select a count in **Observed / expected hours** to review the whole month. Filter hours by status to find measured zeros, known inactivity or partial EXCLUDE89 decisions. All three count toward coverage. Full exclusions can withhold even a zero reading. Product scopes can overlap, so avoid summing their hours.

**Open Capacity** inspects the selected measured hour. For an unavailable hour, **Previous measured** and **Next measured** find the nearest reading for the same scope, including across usage months. An absent button means no such reading exists in the report. **Back to coverage queue** restores the selected issue or matrix cell and hour.

Run `node tests/studio-coverage.cjs` with Playwright and Chromium to exercise the hosted build. The late-input example shows one 24-hour interruption across six scopes. Restoring the missing records brings CPC-A from 732/744 and 684/696 to 744/744 and 696/696. The synthetic checks cover local processing and mobile layout. Independent comparison with a site report is still needed.
