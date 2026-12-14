# SMF upload and dashboard

Open `SMF-Workbench.html`, or choose **SMF file upload** in `Start.html`. The initial dashboard uses the existing bundled synthetic `gp-control.rdw`, explicitly marked as synthetic. Choose your own SMF file to replace it. The file contents, parsed data and exports stay local to the browser. No data are persisted by the dashboard. Refreshing or clearing resets the session.

## Quick analysis

- Binary transfers must retain RDW, SDW or BDW headers. The reader supports ordinary unblocked RDW, streamed spanned SDW, and blocked VB/VBS with physical BDW. It does not support extended BDWs or application-level split RMF sections. ZIP uploads accept stored or deflated archives with recognized SMF member names. Where same-stem physical and logical copies coexist in the same directory within a ZIP, the physical copy is preferred only if the full normalized logical record stream is byte-for-byte identical. Upload each logical dataset only once.
- Supported payloads are RMF 70-1 (LAC, WLA, the recording partition, and recorded capacity settings), RMF 72-3 (class periods and service units), SMF 89-1 (product registration), and SMF 30-2/3 (interval accounting). Records of other types are counted but not interpreted. The decoded CSV field approaches come from the existing Python source. If writer identity is not present, numeric samples remain visible without asserting a CPC/LPAR assignment. Supply a `sid,cpc,lpar` mapping CSV for an authoritative assignment. The quick mapping UI accepts simple unquoted CSV fields.
- The capacity chart plots recorded samples in local time and does not bridge timing gaps of one second or more. The 70-1 check uses recorded UTC time, exact start/length, no skipped/overlapping readings, and relevant recorded partition flags. Candidate hours are arithmetic comparisons, not peaks for licensing or actual hardware enforcement. Unresolved coverage never becomes a valid peak or a zero bill. The quick dashboard does not require fitting the data to an artificial time grid.
- Workload ranking sums measured TCB and SRB service units only across available service-class observations. Report-class rows are kept in the evidence table but excluded from the aggregate. Job ranking is observed SMF 30-2/3 CPU seconds only. Exact repeated intervals and overlapping intervals of the same step are not added twice for the basic ranking. These are preliminary summaries, not model-dependent CPC/product peak attribution.
- The current limits are 128 MiB of uploaded data and 128 MiB after ZIP expansion. Browser limitations may be lower on memory-constrained devices. All framing errors reject that upload; record-specific decoder errors are shown as partial results.

## Original Workbench analysis

Contract variance uses the optional contract JSON and billing-month budget CSV. Enable prices before building a contract report. Open **Contract and consumption** to switch between billing-month and to-date views, inspect a chart month and download the same CSV as the ZIP. A contract with budget change events also offers a replay configuration bound to the supplied billing CSV. [Budget format and evidence](../CONTRACT-VARIANCE.md) Open **Products: Cost to Date** if you supplied optional product charges. Select a through-month and charge scope, compare known and complete amounts, and download the full scoped CSV. The product filter does not narrow the contract control or export. [Product costs and worked example](../CONTRACT-PRODUCT-COSTS.md#products-cost-to-date)

Attach the **Contract period comparison (JSON)** and comparison-period billing CSV beside the usual reference contract inputs, with prices enabled. **Contract period comparison** groups each term's billing months in ordinal order with both actual dates. Exact downloads retain separate currencies and source states. [Input and example](../CONTRACT-PERIOD-COMPARISON.md)

For a supplied published P5 example, choose the optional historical reference JSON and enable historical capacity. Open **Historical caps** to compare reference contributors at their reported hour. That JSON field is separate from the native import. [Contributor comparison](../HISTORICAL-PEAK-REFERENCE.md)

To import the supported native IBM SCRT 28.2.3 CP037 file, select the two native fields (report and explicit CPC/product/site-clock scope JSON) and enable historical capacity. Follow **Compare contributors from supplied native P5** from the main report. This compares the reported hour only. [Accepted layout](../HISTORICAL-PEAK-REFERENCE.md#import-an-original-native-p5-report)

To compare one monthly CPC/product scope with independently normalized hourly evidence, attach the optional monthly reference JSON to the full model form. Open **Monthly reference reconciliation** from **MLC Monthly Summary**. Normalized JSON is not a native BMC/SCRT download. [Contributor comparison](../MONTHLY-REFERENCE.md)

In **MLC Monthly Summary**, choose a **Reporting format** for the visible monthly report and print view. The date, number and currency display changes without changing the site-clock period, the currency code, price visibility, or canonical CSV. [Monthly reporting format and example](../MONTHLY-LOCALE.md)

In **Full analysis**, attach a cost coefficient adjustment JSON to change selected values in one named scenario table. Enable **Include prices** to review the before/after amounts and download the adjusted model or bound replay. [Selection format and worked example](../COST-COEFFICIENT-ADJUSTMENT.md)

The same optional upload accepts a product pricing copy request. Open **Copy product pricing** from Capacity for the target rule before and after copying. The ordinary monthly summary prices the target's own usage. Use the downloaded model alone or the original model with the bound copy to rebuild. [Product copy and evidence](../COPY-PRODUCT-PRICING.md)

To clear selected coefficients in one named table, use the same optional pricing JSON upload. **Clear scenario pricing metrics** reviews the cleared fields, the remaining tariff source and the replay downloads with prices enabled. [Clear format and fixture](../CLEAR-PRICING-METRICS.md)

To audit Single Version Charging, upload saved declarations, a link or clear edit, or both. Open **Single Version Charging declarations** from Capacity. The audit shows the effective month and before/after states and offers saved state and bound edit downloads without enabling prices. It does not determine a waiver or charge. [Configuration and fixture](../SINGLE-VERSION-CHARGING.md)

When served at HTTPS or localhost with the packaged Pyodide runtime and examples, **Full analysis with a model** runs the original `cost_analyzer.build` in a local worker. The application downloads its own runtime and synthetic example files from the same origin only. It does not send incoming SMF or auxiliary model files there. Open the generated report pages in the run or download the original `report.zip`. The report pages retain the existing English Workbench presentation. **Hourly MSU vs R4HA** is part of the modeled report and is distinct from the quick upload dashboard. [Hourly comparison and evidence](../HOURLY-MSU.md)

The full analysis can expose **Tenant Report Class observations** in product windows when enabled with **Peak Jobs**, **GP profiles**, and a SID map. Additional prepared local endpoint hours can be entered in the form. The observations remain separate from measured service and prices. [Workflow and fixture](../TENANT-REPORT-CLASSES.md)

Upload an explicit two-month WLM selection with the same model and SID map to open **Monthly WLM workload contributors** from Capacity. The report audits two selected raw peak windows and exports captured GP seconds or known subtotals. To examine a different tying occurrence, download the revised selection and run it against the same capture. [Selection and evidence requirements](../MONTHLY-WLM-CONTRIBUTORS.md)

With a dated fixed cost in the model's DevTest solution, enable **Include prices in the report**, build the report, and open **TFP monthly solution usage** from Capacity. The month selector changes the displayed site-supplied fee and term without changing usage or entitlement. A masked build omits fee data from the page and downloads. [Setup and example](../TFP-MONTHLY.md#show-a-dated-devtest-fixed-cost)

Use the full mode only with an appropriate model and supporting data. Select the relevant toggles and files for historical capacity, peak-window jobs, GP profile derivation, planning, product activity, reductions, or contract/budget. A model can optionally scope the ordinary product peak reports with [modeled EXCLUDE89](../EXCLUDE89.md). The full-analysis form also lets you upload or paste separate Model Builder [NO89](../NO89.md) and EXCLUDE89 command inputs when the model supplies the site bindings. NO89 declares membership without bypassing the existing 89-1 evidence policy. Include price information only if intended. A capture outside the original engine's fixed-grid requirements can still be viewed with the quick recorded-time dashboard. See the main Workbench README and the specialized guides for model requirements and documented limitations.

Upload **CONTAINER** task text to open **LPAR container declarations** from Capacity. The upload can contain supported NO89 and EXCLUDE89 commands, provided a directive isn't supplied in both places. The audit preserves exact original and normalized downloads, without attributing observed work or inferring financial reductions. [Site mapping and example](../CONTAINER-DECLARATIONS.md)

With GP profile derivation enabled, open **GP capture by LPAR and workload** in the generated capacity overview and choose a UTC hour. WLM workload, service class, and importance group the same captured work. Importance distinguishes raw zero, unknown goal metadata, and measured zero GP work and has its own per-hour CSV. Ordinary report-class observations have their own view and are not added to the captured total. This differs from the quick upload's raw service-unit ranking. [Workload breakdown and evidence](../ATTRIBUTION.md#workload-breakdowns-in-a-selected-lpar-hour)

Choose the separate cross-LPAR WLM option to compare one recorded workload across the model's expected CPC roster. Open **Cross-LPAR workloads** in the capacity overview. Missing evidence remains visible even when only some LPAR contributions can be summed. The packaged offline demo includes the same selector. [Roll-up data and evidence](../WORKLOAD-ROLLUP.md)

Upload a Job/STC group plan JSON with the explicit SID and workload-to-run mappings. Open **Job/STC group move** or **Job/STC group scale** from the generated capacity overview. The report shows the captured component affected by the operation and offers a bound plan and workload CSV for download. Open a bound plan from the same file field to recompute it. Both operations have offline examples in `Start.html`. [Inputs and measured scope](../JOB-GROUP-PLAN.md)

To compare recorded Job/STC CPU across two product peak windows, upload the monthly Job/STC selection JSON alongside the model and SID map and check peak jobs. Open **Monthly Job/STC peak window comparison** from **MLC Monthly Summary**. The selected ties can be revised and replayed in the full analysis. [Inputs, example and limits](../MONTHLY-JOB-PEAK-COMPARISON.md)

Upload a Job/STC Suites selection JSON with the model and explicit SID map, check peak jobs, then open **Job/STC Suites** from the normal Capacity report. Inspect observed counters, exact run evidence and the recorded SMF 30 residual by partition. [Inputs and portable example](../JOB-STC-SUITES.md)

For a hypothetical LPAR copy, attach the separate **LPAR clone plan (JSON)** and an explicit SID map. Open **LPAR clone plan** from the capacity report. The report preserves the source, discloses incomplete coverage, and exposes exact CSV, structured evidence and bound input downloads. The packaged Start example is viewable without the full engine. [Plan and reproducible fixture](../LPAR-CLONE.md)

Attach **LPAR removal plan (JSON)** with an explicit SID map to simulate excluding one LPAR prospectively. The capacity report links to the separate removal result with the unchanged measured baseline, four-hour crossing evidence, and bound replay. The Start example is standalone. [Inputs and checked fixture](../LPAR-REMOVAL.md)

Upload the separate **WLM workload removal plan (JSON)** and an explicit SID map to remove only one named WLM workload at a chosen UTC hour. Open **WLM workload removal plan** from Capacity for hourly and rolling-window coverage, service periods and a bound replay. The offline example needs no runtime. [Inputs and evidence](../WLM-WORKLOAD-REMOVAL.md)

When opening the raw standalone HTML through `file:`, quick analysis and exports work, but the optional engine requires serving the packaged files. Use the local browser launcher described in [the Workbench guide](../webapp/README.md).

Run `python browser/build.py` to build `SMF-Workbench.html` and copy its worker to the project root. Run `python browser/build_runtime.py` after changing the Python engine to rebuild its source ZIP. Run `python refresh_demo.py` to embed the uploader and updated reports in the offline demo.

The optional full-analysis Container activity CSV adds a separate monthly MAX report and scoped export without changing ordinary capacity or supplied reductions. See [input, audit, and replay](../MONTHLY-CONTAINER-ACTIVITY-MAX.md).

