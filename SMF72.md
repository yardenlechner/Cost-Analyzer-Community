# RMF workload-class interval extraction

Run `python smf72.py input.rdw class-periods.csv` from this directory. The input is a binary stream of logical records with their four-byte RDWs. Other SMF types and subtypes are skipped. This command writes a UTF-8 CSV and returns an error on malformed supported records or when no class periods are found. It replaces the destination only after successful parsing. Feed one capture once; ingestion here preserves all records and performs no deduplication.

| CSV field | Meaning |
|---|---|
| sysplex, system, sid | RMF sysplex and system names, and SMF system ID. Correlate to the LPAR and CPC using a local time-valid inventory. |
| interval_start_local, duration_ms | Measurement interval start in the local system clock and its actual duration in milliseconds. Includes intervals crossing midnight. Repeated local times at DST changes require separate reconciliation. |
| policy, workload, class_type, class_name | Active policy metadata, WLM workload name and service/report/tenant-report class identification. A report-class view overlaps the service-class view. Never add the two as if mutually exclusive. Workload names on report classes may be empty. Use policy labels for attribution only where policy_available is true. |
| period, importance | Period number and raw `R723CIMP`. The raw field is blank when the record's policy data is unavailable. A zero alone does not confirm a goal type. The separate [GP Importance view](ATTRIBUTION.md#recorded-wlm-importance) checks `R723CRGF` before grouping the raw value. |
| activity_available, policy_available | Flags from the WLM control section. Activity marked unavailable yields empty counter columns. |
| tcb_su, srb_su | R723CCPU and R723CSRB interval service units, as IBM hexadecimal floating point on disk. Both include normalized specialty service. |
| ziip_su, zaap_su | R723CSUP and R723CIFA specialty service units where supplied. These fields are unnormalized. An absent field is blank; a recorded zero is zero. |

For tenant reports, the native actuals flag `R723CRCA` is required before exposing an actual counter. If the flag is clear or a tenant HFP field is unusable, the affected counters stay blank in this forensic CSV. These optional tenant values do not abort independent service and ordinary report extraction. Malformed record framing or section directories are still errors. See the [separate product-window tenant evidence](TENANT-REPORT-CLASSES.md).

The output is a measurement extract. Conversion to an hourly general-purpose MSU workload would require GP processor-time accounting with normalization and coefficients and a matching software service-unit rate. Do not pass this CSV as the analyzer's hourly MSU attribution input. The converter does not infer commercial cost or business ownership from WLM names.

The supported layout is the standard z/OS RMF 72-3 header, CP037 names, one product section with identity fields, one WLM control section, and one or more complete period sections. Segmented RDWs and RMF broken logical records must be reassembled before extraction. A class record with no period section is rejected. The parser has been exercised against independently constructed synthetic byte vectors; production RMF captures still require independent reference comparisons.

## Field references

- [IBM SMF Explorer field mapping for 72-3](https://ibm.github.io/IBM-SMF-Explorer/mappings/smf72/SMF72S3/)
- [IBM RMF product section](https://www.ibm.com/docs/en/zos/3.2.0?topic=rm-rmf-product-section-1)
- [IBM workload manager control section](https://www.ibm.com/docs/en/zos/3.1.0?topic=s3wa-workload-manager-control-section)
- [IBM z/OS 2.5 service/report class period data section](https://www.ibm.com/docs/en/zos/2.5.0?topic=activity-servicereport-class-period-data-section)
- [IBM z/OS 2.5 workload activity calculations](https://www.ibm.com/docs/en/zos/2.5.0?topic=conditions-workload-activity-smf-record-type-72-3)
- [Published 72-3 record map with header triplets](https://www.pacsys.com/smf/smf72_v1r11_subtype3.htm)
