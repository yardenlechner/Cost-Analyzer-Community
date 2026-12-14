# From SMF fields to a peak

This dictionary follows the Community readers and report columns. It describes the layouts accepted by this revision. Check your z/OS release documentation and the site validation report before relying on a different layout. [Reproduce the examples](REFERENCE-RESULTS/README.md) to check a port.

## Record boundaries, identity and time

- SMF means System Management Facilities. A CPC is a physical central processor complex. An LPAR is a logical partition on it. A SID identifies a writer in the site's chosen input domain. Use a reviewed [SID map](examples/synthetic70-map.csv) when binding writers to hardware. Keep distinct sites and mappings separate.
- Offsets below use Python slices in bytes, starting at zero and excluding the end. In an unblocked logical record, the RDW (record descriptor word) is included. `[0:2]` is total big-endian length, `[2:4]` is zero, `[5]` is type, `[14:18]` is SID and `[22:24]` is subtype for these records. Preserve binary input. [Framing](framing.py) handles supported block and segment formats before decoding.
- Each named section has its own origin. Resolve the offset, size and count from the record's triplets and validate bounds, repetitions and overlap. Never use a section offset directly against the whole record. Names use EBCDIC decoding. HFP64 means IBM hexadecimal floating point, which has different bits from IEEE double.
- Model `start` is inclusive and `end` exclusive. `interval_minutes` defines the fixed sampling grid. Use site-local timestamps for capacity and product coverage. Keep UTC offsets on planning hours. For matched RMF records, subtract the signed product `[60:68]` offset in 4096 ticks per microsecond to get UTC. A repeated wall-clock hour needs explicit evidence. Do not apply the workstation timezone.
- A blank measurement, unresolved state or missing hour must stay distinguishable from a measured zero. Decimal strings in JSON preserve precision. Parse numeric values before ranking. CSV readers should accept a UTF-8 BOM where present.

## RMF 70 subtype 1 → intervals.csv

One row per decoded writer sample. [Decoder](smf70.py) · [Sample rows](REFERENCE-RESULTS/capacity/intervals.csv) · [Capacity engine](analyze.py)

| Output or check | Source | Meaning |
| --- | --- | --- |
| `cpc,lpar` | Supplied `sid,cpc,lpar` map, otherwise machine identity and unique PR/SM entry matching product byte 50 | Writer identity. A supplied map must cover the writer. |
| `timestamp` | RMF product section 0, packed clock `[10:14]` and date `[14:18]` | Local interval start. Day of year uses the encoded year. |
| `duration_seconds` | Product `[18:22]` | Packed minutes, seconds and milliseconds converted to seconds. The capacity grid accepts deviations strictly below one second. |
| `r4ha` | CPU control section 1, SMF70LAC `[36:40]` with `[5] & 0x10` set | Reported rolling four-hour average in MSU. The reader rejects unsupported legacy semantics. |
| `available_msu` | CPU control `[32:36]` | Separate decoder value. The interval CSV exports the reported LAC. |

**Hourly algorithm.** Use the roster in `cpcs`. For each LPAR and hour require `60 / interval_minutes` evenly placed samples. Identical samples for the same key count once in the calculation. Conflicting values fail. For complete coverage compute the arithmetic mean of the reported LAC values. Sum LPAR means **at the same hour** for CPC MSU. Missing members prevent a complete CPC observation. Record all tied maximum hours and the next lower distinct value if one exists. Keep the missing and unknown lists alongside the peaks.

Example at 10:00 on CPC-A, `(97+99+101+103)/4 + (52+54+56+58)/4 = 155` MSU. No second four-hour smoothing is applied to the reported values.

## SMF 89 subtype 1 → registrations.csv → activity.csv

[Decoder](smf89.py) · [Activity rules](licensing.py) · [Evidence rows](REFERENCE-RESULTS/capacity/registrations.csv) · [Decision reasons](REFERENCE-RESULTS/capacity/product-audit.csv)

| Column | Section and interpretation |
| --- | --- |
| `sid,system` | Header SID and system `[0:8]`. Bind evidence using the model's system mapping. |
| `usage_start_local,usage_end_local` | System `[8:16]` and `[16:24]`. Product usage window. |
| `recording_start_local,recording_end_local` | Product `[20:28]` and `[28:36]`. Recording coverage used to judge absence. |
| `evidence` | `registered` for an entry. An explicit zero-entry record emits `no_registration` with blank product fields. Missing input supplies no evidence. |
| `owner,name,version,qualifier,product_id` | Usage entry `[0:16]`, `[16:32]`, `[32:40]`, `[40:48]`, `[48:56]`. Match configured owner and identifier. |
| `tcb_seconds,srb_seconds,usage_flags_hex` | Entry `[56:64]` and `[64:72]` are HFP CPU seconds. `[72:73]` is the flag byte in hex. Check the configured accepted flags. |

`product-audit.csv` records `cpc,lpar,hour,product,active,reason`. A matching registration with an accepted flag can establish 1. An unreviewed flag, missing mapping or incomplete coverage can leave a blank. A covered, confirmed complete extract with no match can establish 0. A configured NO89 declaration takes precedence when its coverage conditions hold. `activity.csv` supplies resolved decisions. A manual activity file must provide the required presence decisions explicitly.

For a complete machine hour and known product states, sum the means of active eligible partitions. Apply [EXCLUDE89](EXCLUDE89.md) decisions before ranking. An excluded observation differs from a known inactive zero. Preserve unknown hours. For [multi-version measurement](MVM.md), take the union of eligible LPARs for the family in that hour. Count each LPAR once even when versions overlap.

## RMF 72 subtype 3 → workloads.csv and GP control

[Decoder](smf72.py) · [Reconciliation](attribution.py) · [Workload rows](REFERENCE-RESULTS/operations/workloads.csv) · [Dispatch checks](REFERENCE-RESULTS/operations/gp-control.json)

| Columns | Section and unit |
| --- | --- |
| `sysplex,system,sid,interval_start_local,duration_ms` | Product `[88:96]` and `[96:104]`, header SID, packed start and duration in milliseconds. |
| `policy,workload,class_name` | Control `[4:12]`, `[80:88]` and `[120:128]`. Keep the policy with the class name. |
| `class_type,activity_available,policy_available` | Control bytes 0 and 1 distinguish service, report and tenant report classes and missing evidence. Count service classes once. Keep the other views separate. |
| `period,importance` | Period section 4 byte 8 and `[18:20]`. Importance requires policy data. Each class can produce multiple rows. |
| `tcb_su,srb_su,ziip_su,zaap_su` | HFP64 service units starting at period offsets 32, 56, 544 and 560. Missing fields stay blank. Tenant actuals also require the capture bit. |

Match 70 and 72 using sysplex, system, SID, partition number, UTC start and duration. A name and rounded hour alone are insufficient. In the formulas, `C(n)` is an unsigned four-byte control field and `P(n)` an eight-byte period HFP value at offset n. GP is general-purpose CPU. SU means service units.

```text
specialty_SU = (ziip_su × C(244) + zaap_su × C(240)) / 256
misc_seconds = (P(152) + P(160) + P(168)) / 1,000,000
GP_seconds   = ((tcb_su - specialty_SU) / C(52) + srb_su / C(64)) × C(172) / 1600 + misc_seconds
physical_rate = 16 × C(228) / C(224)                  [million SU per CPU second]
captured_million_SU = GP_seconds × physical_rate
capture_percent = 100 × captured_GP_seconds / dispatch_GP_seconds
gap_seconds = dispatch_GP_seconds - captured_GP_seconds
```

Use rates only when the fields, flags and divisors permit the conversion. Missing required coefficients or negative calculated GP time invalidate the calculation. Aggregate matched contributions by UTC hour for `hourly-workloads.csv`. For one hour, 40 million SU corresponds to 40 MSU of average demand. The first example hour gives 400 / 500 = 80% capture. The total-dispatch indicator uses 508 seconds. Preserve the gap as a reconciliation finding.

## SMF 30 subtypes 2 and 3 → jobs.csv

[Decoder](smf30.py) · [Job windows](peak_jobs.py) · [Example records](REFERENCE-RESULTS/operations/jobs.csv)

| Columns | Source and meaning |
| --- | --- |
| `sid,subtype,job,step,jes_id,step_number` | Header plus identification `[0:8]`, `[16:24]`, `[32:40]`, `[40:42]`. Subtypes 2 and 3 provide interval and last-interval accounting. |
| `reader_start_local` | Identification time `[64:68]` and date `[68:72]` where usable. Helps distinguish repeated executions. |
| `interval_start_local,interval_start_tod_hex,interval_end_tod_hex` | Processor time `[36:40]` and date `[40:44]`. Preserve the identification time-of-day values `[148:156]` and `[156:164]` as hex. |
| `step_cpu_seconds,step_srb_seconds,timer_flags_hex` | Processor `[4:8]` and `[8:12]` in hundredths of a second divided by 100. Flags `[2:4]` with `0x8000` enable invalidity bits `0x4000` for CPU and `0x2000` for SRB. Invalid values stay missing. |

For peak hour H, inspect [H−3 hours, H+1 hour). Use the mapped writer and applicable [service rates](job_rates.py) for converted contributions. Keep conversion issues and run identities. A job executing on a partition eligible for a product is evidence of concurrent work. That alone cannot establish which product incurred its CPU.

## Periods, projections and money

| Measure | Rule and limit |
| --- | --- |
| [Usage period](usage_period.py) | `calendar` runs first day to next first day. `bmc` runs second day to next second day. Both are site local with an exclusive end. Retain usage dates and billing labels separately. |
| Coverage | Compare rankable hours with expected hours and examine outside-model, inactive, excluded, missing and unknown counts. Four observed hours in January 2025 cover only part of 744. |
| [Scenario](cap_plan.py) | Use execution profiles and supplied history for modeled rolling averages. Queue is deferred work in million SU. Report end backlog as well as the peak reduction in MSU. |
| [Incremental tariff](analyze.py) | For each band multiply `max(0, min(peak, upper) − lower)` by its rate and sum. The final open band has no upper limit. Apply separately configured base charges, credits or contract rules only in their own calculation paths. |
| [Contract variance](contract.py) | Selected charge minus budget in the same currency and billing month. Keep actual and projected status, missing months and cumulative coverage visible. An unavailable price stays unknown. |

See [the catalog](REPORT-CATALOG.md) for the flags and artifacts that carry these measures. Public examples use fictional currency and do not establish invoice accuracy.
