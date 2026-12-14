# From raw WLM accounting to a shift scenario

The attribution command reads IBM RMF 70-1 and 72-3 directly, joins records by writer, start and actual duration, and emits the five-column hourly workload CSV accepted by the scenario engine. An interval can arrive in any order or in separate files.

```sh
python attribution.py examples/attribution.rdw /tmp/profiles.csv
python scenario.py /tmp/profiles.csv --cpc 3931-02-0000000000000001 --lpar DEMOA1 --workload BATCH --shift-hours 3
python -m unittest -v test_attribution
```

The bundled synthetic fixture has eight hours, a +02:00 RMF clock, 32 matched quarter hours, two service classes and an overlapping report class. Each quarter includes specialty activity that must be removed using a nonunity normalization factor. The two real workload profiles produce a four-hour peak of 80 MSU. Shifting BATCH three hours later gives a modeled peak of 57.5 MSU. These numbers describe captured GP work in the fixture. They carry no monetary interpretation. The fixture generator lives in the test module; no customer records are included.

## Calculation

For every service class period, subtract specialty-engine units multiplied by the recorded zIIP/zAAP normalization factor divided by 256 from measured TCB units. Convert TCB and SRB using their individual WLM coefficients and logical CPU adjustment factor. Add RCT, I/O interrupt and hiperspace service time after converting the raw microsecond HFP counters to seconds. Service attributed to eligible work executing on a GP stays on the GP. The implementation follows IBM's APPLSEC field definitions.

Convert these captured general-purpose seconds to interval **millions of software service units** by multiplying by `16 * SMF70CPA_scaling_factor / SMF70CPA_actual` from the contemporaneous writer's 70-1 CPU control section. Sum interval quantities directly for each complete 60-minute UTC hour. The emitted hourly value is consumption in that hour, numerically its mean MSU/hour. The code uses exact rational arithmetic internally and rounds exported results to nine decimal places. It reads the signed SMFxxLGO offset to obtain UTC from the local recording clock.

Matched writer keys include sysplex, system, SID, writer partition number, UTC start and duration. CPC and LPAR identity are resolved from 70-1 or the optional SID inventory. A duplicate or ambiguous writer bucket fails explicitly. Each service class period belongs to a single WLM workload in this view. Ordinary report classes never enter the scenario CSV. Tenant report classes are outside this GP capture comparison. The [product-window tenant view](TENANT-REPORT-CLASSES.md) provides independent observations without changing the captured service or ordinary report-class rows.

## Supported scope

- With supported shared CP dispatch data, the quality report compares captured general-processor seconds against contemporaneous writer effective dispatch. Its signed difference is available per hour. Attribution to a specific workload or billable product is unknown. Missing dispatch evidence leaves the captured profiles usable. An RMF LAC sample is a rolling measurement and cannot serve as the hourly dispatch denominator. A class missing throughout the capture still requires an independent inventory to detect.
- The converter requires IBM RMF unblocked RDW, unsplit logical records, modern physical-adjustment fields, matching writer interval boundaries and complete UTC hours. The synthetic tests cover the documented byte fields; real-site calibration against RMF Workload Activity/APPLSEC and a site-authorized export is outstanding.
- All selected intervals across a given LPAR must have the same service class/period roster and policy assignments. A missing or unavailable class, an RMF skipped-sample flag, changing policy, record duplication or ambiguous writer causes the run to fail. An explicit zero is accepted. Unsupported split or hour-straddling intervals must be normalized separately. Submitting only the covered subset requires declaring that subset when interpreting the result.
- Embedded API `build_profiles(paths, destination, mapping=None, *, start=None, end=None, roster=None)` accepts a path or a list of paths, inclusive start/exclusive end as offset-aware whole UTC-hour datetimes, and an iterable of CPC/LPAR tuples. Requested members must cover the entire requested window. Physical identities from the 70 are preferred when SIDs repeat. An optional mapping may be supplied for an unambiguous SID namespace. Separate SID domains can be resolved by physical identity or separate extraction. Multiple inputs must already use mutually consistent sampling conventions.
- One pass decodes the input. Interval state remains in memory until matching completes. Production month-scale throughput and peak memory use require a benchmark on representative records.

## Definitions used

- [IBM RMF 72-3 workload activity and APPLSEC](https://www.ibm.com/docs/en/zos/3.2.0?topic=conditions-workload-activity-smf-record-type-72-3)
- [IBM WLM control fields](https://www.ibm.com/docs/en/zos/3.1.0?topic=s3wa-workload-manager-control-section)
- [IBM service period counters, raw microsecond units](https://www.ibm.com/docs/en/zos/3.1.0?topic=activity-servicereport-class-period-data-section)
- [IBM 70-1 hardware rate fields](https://www.ibm.com/docs/en/zos/3.1.0?topic=s1cpia-cpu-control-section)
- [IBM documented software service conversion, page 9](https://www.ibm.com/support/pages/system/files/inline-files/TailoredFit_and_SCLC_NewApp.pdf#page=9)
- [IBM RMF GMT offset conversion](https://www.ibm.com/docs/en/zp-and-ca/3.1.0?topic=tables-mvspm-system-h)

## Interpreting the two dispatch measures

The GP control sums SMF70PDT (total dispatch) and SMF70EDT (effective dispatch excluding partition-management time) across the selected writer's supported shared CPs. Only service-class periods enter the SMF 72-3 numerator. Capture % uses total dispatch seconds. The effective-dispatch share and signed effective-minus-captured residual are separate diagnostics. A paper by the IBM Washington Systems Center illustrates why the denominator matters; an independent test reconstructs its printed timer values. The arithmetic uses the displayed service-time rows, whose sum differs by 0.010 seconds from a subtotal in the paper's prose.

The comparison requires full matching hours and stable writer identity. Unknown processor type, unusable PR/SM data, unsupported SMT or dedicated configurations, ambiguous processor directories and unconfirmed zero effective dispatch can withhold the comparison. Where dispatch alone is unusable, the WLM numerator remains available. A missing modern service factor or an indicated change of factor within a record prevents generation of a stable-rate workload profile. JSON keeps per-interval rate conversions in the hourly million-SU sums. Values are rounded on output.

[IBM WSC capture ratio reference](https://www.ibm.com/support/pages/system/files/inline-files/zOS_-_Calculating_the_Capture_Ratio_v1.pdf) · [Public processor report with separate dispatch columns](https://www.pacsys.com/smf/smf70_v2r4.htm)

## Workload breakdowns in a selected LPAR hour

Run `python cost_analyzer.py examples/gp-control.rdw --model examples/committee-model.json --derive-profiles --out gp.zip`, then follow **GP capture by LPAR and workload** from `summary.html`. The same screen is in `Start.html` and in the browser's full analysis with GP profiles enabled. Choose a UTC hour to see the writer-local clock when it aligns with the whole UTC hour. The ZIP also contains `gp-control.json` with `hours[].breakdowns`. `hourly-workloads.csv` retains the service-only planning basis.

- **WLM workload name and service class.** Both group the same captured service-class periods in the selected CPC, LPAR and UTC hour. The policy and workload/class labels are from the RMF 72-3 WLM control section (`R723MNSP`, `R723MWNM`, `R723MCNM`). GP seconds and million SU conserve the captured total before display rounding. Their shares use either captured GP seconds or total dispatch seconds on the same shared CPs. An unavailable denominator yields a blank share. Service-derived totals keep the existing profile validation. The per-period `R723CADF` gate below is specific to ordinary report classes.
- **WLM Importance.** A third grouping of the same captured service-class periods, by recorded policy and period importance. It does not add work to the captured total. [Field rules, CSV and example](#recorded-wlm-importance)
- **Report class.** This is an overlapping observation, not an accounting partition. IBM's APPLSEC conditions allow both service and report periods, so the same conversion is used on ordinary report periods with a valid matching writer interval, active policy identity, activity flag and measured resource consumption (`R723CADF`). Unobserved intervals may be inactive or absent. An explicitly measured zero is retained. A duplicate record for the same report class and interval withholds both copies. Report classes can span several service classes. The last-contributing service class is not a mapping of all contributions, so there is no join back to a service class or WLM workload, no report total to add to any captured view, and no report share of the dispatch gap.
- **Coverage.** No dispatch value is derived from any workload view. The signed difference is measured dispatch minus captured service-class time, in the same units. Negative means capture exceeds the comparator, not negative workload. When dispatch is unresolved, the residual is unknown. Incomplete class evidence cannot establish coverage of the whole LPAR. The conversion removes zIIP and zAAP service. For captures with zCBP execution, treat the conversion and affected capture comparisons as unknown. The reader does not detect or normalize zCBP execution, so it may emit figures outside the supported basis. Suites and subsystem address spaces are not reconstructed.

[BMC Cost Management workloads, 26.4](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Getting-started/Overview-of-BMC-AMI-Cost-Management/Cost-Management-workloads/) · [IBM report class rules](https://www.ibm.com/docs/en/zos/3.2.0?topic=management-defining-report-classes) · [IBM period availability and source fields](https://www.ibm.com/docs/en/zos/3.1.0?topic=activity-servicereport-class-period-data-section)

### Recorded WLM Importance

Expand **WLM Importance** for a UTC hour under **GP capture by LPAR and workload**. The panel downloads that hour’s rows. The report ZIP contains `gp-importance.csv` for all hours and the same evidence in `gp-control.json` under `hours[].breakdowns.importance`. Only admitted service-class periods enter this section. A period observation counts once per matched interval, using that interval’s observed metadata and software rate. Ordinary report classes and tenant report classes never enter this total. Existing service-derived profiles and dispatch checks are unchanged.

IBM documents `R723CIMP` values 1–5 for ranked goals, with 1 highest, and a raw 0 for a discretionary or system-specified goal. The `R723CRGF` type flags must supply one compatible documented goal. Raw 0 groups both supported unranked goal types without identifying them separately. Missing or ambiguous goal flags, out-of-range raw values, or a raw value that conflicts with its goal type go to **Unknown**, not raw 0. Unconfirmed raw values and reasons remain visible, and the CSV leaves the normalized `importance` blank for Unknown. This group is the captured service work whose importance could not be confirmed. It is included in captured totals and does not allocate the dispatch-minus-capture residual. Missing class policy or invalid raw accounting still follows the existing profile validator and is not admitted as work. [IBM period field definitions](https://www.ibm.com/docs/en/zos/2.5.0?topic=activity-servicereport-class-period-data-section)

To reproduce the offline **WLM Importance** example with the ordinary CLI, generate its synthetic binary from the W01 inputs.

```sh
python3 examples/make_wlm_importance.py /tmp/wlm-importance.rdw
python3 cost_analyzer.py /tmp/wlm-importance.rdw --model examples/committee-model.json \
  --map examples/committee-job-map.csv --derive-profiles --out /tmp/wlm-importance.zip
```

DEMOA1 at 06:00 UTC (08:00 writer-local) has 120 captured GP seconds and 18 million SU. The quarter-hour rates alternate between 0.1 and 0.2 million SU per second. The bucket values below sum to the service-class total. An overlapping 100-second report class stays separate. Total dispatch is 508 seconds, leaving a 388-second unallocated difference.

| Recorded importance | GP seconds | Million SU |
|---|---:|---:|
| Raw 0 | 60 | 9 |
| 1 | 9 | 1.2 |
| 4 | 31 | 4.8 |
| 5 (measured zero) | 0 | 0 |
| Unknown | 20 | 3 |

BMC documents an Importance grouping by WLM service-class period. This report compares only captured work in one LPAR-hour. It does not establish full LPAR coverage, reconstruct a WLM policy or a BMC allocation, or allocate product usage or cost. [BMC workload definitions](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Getting-started/Overview-of-BMC-AMI-Cost-Management/Cost-Management-workloads/)
