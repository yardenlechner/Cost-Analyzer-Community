# Historical individual capacity audit

```sh
python historical_caps.py examples/synthetic70.rdw --out /tmp/historical-caps.json
python -m unittest -v test_historical_caps
```

The report records every observed LPAR and UTC hour between the first and last matching intervals. Use the Python API `build(paths, mapping=None, start=None, end=None, roster=None)` to supply a complete expected roster of `(cpc,lpar)` tuples and timezone-aware start/end hours; this also emits rows for missing LPARs and entirely absent hours. An optional mapping is a per-identity-domain SID to CPC/LPAR dictionary. Inputs are unblocked, unsegmented RDWs. The CLI accepts `--map` and both `--start` and `--end`. It atomically publishes the JSON after successful decoding.

Each writer's 70-1 record contributes its SMF70LAC and SMF70WLA from CPU control and SMF70MSU from **its own** PR/SM partition entry matched to SMF70PTN. The group membership flag controls whether group name and limit fields are interpreted. Partition activation, processor topology and the defined-capacity change flags are checked. SMF70PFG reporting an undefined limit alongside a nonzero SMF70MSU is treated as a conflict. For a complete, contiguous UTC hour with a stable observed individual limit, the report displays the smaller of mean LAC and that configured limit. When SMF70MSU is zero throughout the hour, the comparator is the mean of SMF70WLA. A missing or changed DC produces an unresolved result. A missing WLA blocks the no-DC fallback. Means use equally weighted samples; sums and counts preserve exact arithmetic and displayed means are rounded to six decimals.

Every individual candidate is **conditional**. IBM's hour-level comparison is described in its SCRT user guide; separate rules examine hard capping, physical capacity limits and group capping. Where logical CPU data are present the audit suppresses comparisons if it observes hard capping, a transition of capping status, dedicated weight, an absolute hardware limit or a hardware group limit on any engine of the writer partition. This deliberately broad guard may suppress cases where a flag concerns only a specialty processor. If logical-processor data are unavailable, the report explicitly labels processor eligibility unknown, and presents only the arithmetic comparison. Group limits are reported, individually reviewed and never divided among members. The audit does not identify eligible products, pair type 89, model group decisions, handle every IBM reporting-time convention, or update billed MSU or costs elsewhere in the package.

Clock conversion uses signed SMF70LGO from each writer. Local interval start is converted to UTC. Incomplete, overlapping, skipped or cross-hour coverage receives an explicit status. Identical duplicate observations are ignored even if unrelated payload fields differ; contradictory observations for the same LPAR/timestamp abort. Evidence includes LAC, WLA, DC, partition flags, processor guards, group metadata and UTC interval boundaries. The default observed roster cannot detect a completely absent system. Production validation against a matched IBM report remains outstanding.

## Reference

- [IBM hourly comparison in SCRT, page 35](https://www.ibm.com/docs/en/SSLTBW_3.1.0/pdf/scrt-30-1-0.pdf#page=35)
- [IBM CPU control fields](https://www.ibm.com/docs/en/zos/3.1.0?topic=s1cpia-cpu-control-section)
- [IBM partition fields](https://www.ibm.com/docs/en/zos/2.5.0?topic=s1cpia-prsm-partition-data-section)
- [IBM conditions under which DC applies](https://www.ibm.com/docs/en/zos/3.1.0?topic=capacity-implications-defined)
- [IBM sequencing individual and group capacity](https://www.ibm.com/docs/en/zos/3.2.0?topic=capacity-how-scrt-uses-group)

## Capacity group history

The historical CLI now writes capacity-groups.html and capacity-groups.json in the report ZIP. Each group-hour lists the reporting members and the distinct positive limits found. Its agreed limit is withheld for incomplete coverage, contradictory limits or inconsistent membership. Missing expected writers can also leave the group-hour unresolved. Groups absent from every sample cannot be identified. The page includes writer coverage for these cases.

The CPU-control SMF70GJT field at +66 (8 bytes) is stored as raw STCK where available. Differences between two nonzero stamps for one writer within an hour are evidence of a change. An unchanged stamp may describe a change during the first observed interval. The report does not convert a single stamp to a UTC transition time. A zero or absent stamp contributes no timestamp evidence. The agreed limit describes the supplied writer observations, not an assertion of continuous SCRT eligibility.

## Highest and second-highest values for each LPAR (0.10)

The period section ranks the raw hourly LAC means and the individual hourly candidates independently. It lists the two highest distinct levels, the number of hours attaining each, and the earliest UTC hour at each level. Following either time opens its hourly evidence. The JSON field `period_peaks` includes all tied hours. Comparisons use exact fractions before formatting MSUs. A flat series has a highest value and no second distinct value. The bounds and roster sources distinguish a declared period from the range observed in the extracts.

A complete raw series can coexist with a partial candidate series, for example when a writer reports a DC change or lacks a usable no-DC WLA value. Missing coverage suppresses ranking for the affected series and LPAR. The hourly table keeps partial observations visible. Unknown processor eligibility still limits even a fully covered individual comparison. Group caps, physical limits and billing adjustments are outside this period summary.

IBM's SCRT 30.1.0 Figure 31 (Detail LPAR Data, N5) lists LPAR2 at 41 MSU for four hours, first at 11:00 on 4 October 2024, and 40 MSU for seven hours, first at 10:00. The independent regression reconstructs those six published fields using synthetic binary intervals. Its 13-hour sequence, individual DC of 41 and UTC offset were chosen for the regression. The original records and full monthly history are unavailable.

To reproduce the separate peak-shift demo from the project directory:

```sh
python examples/make_historical_peak_demo.py /tmp/historical-example
python cost_analyzer.py /tmp/historical-example/historical-peak-shift.rdw --model /tmp/historical-example/historical-peak-shift-model.json --historical-caps --out /tmp/historical-example/report.zip
```

[IBM Detail LPAR Data example and field definitions](https://www.ibm.com/docs/en/SSLTBW_3.1.0/pdf/scrt-30-1-0.pdf#page=142) · [BMC LPAR historical data grid](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Generating-cost-analysis-reports/Working-with-the-Monthly-Reporting-tools/Drill-down-levels-for-Monthly-Summary-Reports/Comparing-average-hourly-MSUs-to-the-R4HA/)

## Writer coverage and unreported time (0.11)

The historical report includes SMF 70-1 time coverage for each configured CPC/LPAR. It merges the time spans covered by that writer, clips them to the stated UTC period, and reports each continuous uncovered range once, even across midnight. Exact repeated records contribute once. Overlapping spans cover time once. RMF skipped-sample flags and overlapping records remain separate quality findings. A zero LAC reading still covers its measured interval. No records for a configured LPAR leaves its whole bounded period uncovered. Inferred bounds or an inferred roster cannot identify a missing writer or time outside the observed range.

Open **Partially observed hours** for uncovered time and observed SIDs. Either the hour or a gap start opens the hourly audit. Complete and fully absent hours are omitted from the partial-hour table. A gap counts elapsed time without writer records. The data alone do not establish whether the LPAR was running then. The SID list reports identities actually seen in that hour. A shared or changing identity requires additional evidence to assign a gap to a particular system.

`coverage_gaps` in historical-caps.json contains the window, covered and uncovered durations in integer microseconds, continuous gap ranges, observed SIDs and hours affected by overlaps or skipped samples. The hourly records carry `temporal_missing_microseconds`, `temporal_coverage` and `observed_sids`. The normal ZIP analysis retains its configured fixed-interval input contract. For variable-length records use the standalone historical reader. It also renders the HTML view directly:

```sh
python examples/make_coverage_gap_demo.py /tmp/smf-coverage
python cost_analyzer.py /tmp/smf-coverage/writer-gaps.rdw --model /tmp/smf-coverage/writer-gaps-model.json --historical-caps --out /tmp/smf-coverage/report.zip
python historical_caps.py /tmp/smf-coverage/writer-gaps.rdw --start 2025-01-10T23:00:00Z --end 2025-01-11T02:00:00Z --format html --out /tmp/smf-coverage/writers.html
```

The standalone command infers its roster from the records. The ZIP command uses the model's explicit roster, including the wholly absent partition.

## Coincident historical CPC peaks (0.13)

For each UTC hour, sum the complete per-LPAR raw means across the CPC roster. A second series sums the conditional individual-cap comparisons for those same LPARs and that same hour. The software ranks each series independently. A missing required LPAR value makes that series unresolved for the hour and withholds its period ranking. When the roster is inferred, the result covers only observed partitions. The historical page links the ranked CPC hour to its constituent LPAR evidence. The JSON stores the results under `cpc_period_peaks`.

The bundled three-hour reconstruction of IBM SCRT 30.1.0 Figure 96 uses two synthetic writers. The twelve LPAR summary cells and six CPC summary cells form the published comparison. IBM prints each highest and second-highest value with its occurrence count and date/time. The interval locations, offset, invented cap and raw values are fixture inputs. The example treats the published clock labels as UTC for comparison. Group limits, mobile reductions, hardware eligibility and product charges require separate evidence.

[IBM SCRT 30.1.0, Figure 96, printed page 222](https://www.ibm.com/docs/en/SSLTBW_3.1.0/pdf/scrt-30-1-0.pdf#page=244)

Reproduce the N5 comparison from the source directory:

```sh
python examples/make_cpc_peak_demo.py /tmp/n5-example
python cost_analyzer.py /tmp/n5-example/synthetic-n5-cpc.rdw --model /tmp/n5-example/synthetic-n5-cpc-model.json --historical-caps --out /tmp/n5-example/report.zip
python -m unittest test_scrt_cpc_oracle test_cpc_coincident_acceptance
```

## Product peaks and contributors before group limits (0.14)

Build a report with `--historical-caps`, a product model with hourly presence, and explicit UTC bounds. For each CPC, the product's hourly raw total uses the raw LAC means of its active LPARs. Its individual-cap total uses those same partitions' eligible individual comparisons. Rank the hours independently for each product and each measure. Read the contributing partitions at the first verified individual-cap peak in the historical screen or under `product_period_peaks` in historical-caps.json.

Membership uses the validated site-local activity hour. The join requires a complete roster of local raw capacity observations and a stable, supported alignment to UTC. An unknown presence state cannot establish zero. An incomplete period suppresses its affected period maximum. An inactive partition's unresolved individual-cap value does not enter the product sum. This comparison precedes group caps, mobile and other reductions, pricing and invoice calculations.

The example reconstructs two rows in SCRT Figure 33. Db2 uses synthetic SMF 89-1 registrations. COBOL uses an explicitly configured NO89 membership in this fixture. The public rows determine the peak dates, clock labels, values and LPAR contributions. A synthetic 15:00 raw peak of 100 MSU and an invented individual cap of 15 illustrate why raw and capped peaks can occur at different hours. The fixture treats the printed clock labels as UTC.

```sh
python examples/make_product_cap_demo.py /tmp/p5-example
python cost_analyzer.py /tmp/p5-example/synthetic-p5.rdw --model /tmp/p5-example/synthetic-p5-model.json --historical-caps --out /tmp/p5-example/report.zip
```

[IBM SCRT 30.1, Figure 33](https://www.ibm.com/docs/en/SSLTBW_3.1.0/pdf/scrt-30-1-0.pdf#page=145)

## Group limits in the historical product calculation (0.15)

For each hour on a CPC, start from each active partition’s individual-cap candidate. Sum the participating members separately for each group. If the product's subtotal exceeds the observed group limit, assign that limit to the group's contributor column and zero to its individual members. Otherwise the members keep their amounts. Ungrouped active partitions contribute separately. Repeat the calculation across the configured hours, rank exact values and show the contributor allocation at the first verified maximum. Equal maxima can have different allocations.

The historical comparison assumes traditional group eligibility when the writers report consistent membership and a positive group limit across the observed intervals. An unchanged join/leave stamp alone cannot prove eligibility during the first interval. Conflicting observations or unknown activity can leave the period ranking unresolved. The pre-group series has independent coverage. Inputs cannot verify all hardware, system-release or contractual eligibility rules. These values describe a conditional capacity calculation.

In the historical HTML report the product matrix links to hourly evidence. In historical-caps.json each product has a `group_candidate` ranking and `first_group_peak_contributors` with LPAR and group amounts. Hourly rows carry `group_details`, `group_contributors` and `group_issues`.

```sh
python examples/make_group_product_demo.py /tmp/group-products
python cost_analyzer.py /tmp/group-products/synthetic-group-p5.rdw --model /tmp/group-products/synthetic-group-p5-model.json --historical-caps --out /tmp/group-products/report.zip
```

## Exploring capped hours and equal maxima (0.16)

Open **Group-capped product peaks** in Start.html. Expand **Compare 2 tied peak hours for Db2** below the first-peak matrix row. Each UTC timestamp opens that product's evidence for the selected hour. Follow an LPAR link to inspect the matching writer measurement. At 08:00, the reconstructed group is responsible for 70 MSU. At the additional synthetic 09:00 peak, LPAR2 and LPAR3 contribute 26 and 44 MSU.

In each product's historical section, **Hours reduced by a candidate limit** counts a UTC hour once per affected LPAR or group. Individual and group counters can both include the same hour. Selecting the observed or unresolved count reveals the associated hours. A known inactive hour contributes zero. An unresolved hour withholds the full-period count for the affected column. The JSON field is `product_period_peaks[].cap_reduction_hours`. The published IBM comparison and its limits are in PARITY.md.

## Independent reference at its reported hour

The history can show a separate P5 contributor comparison at an independently reported hour instead of the selected modeled winner. A normalized supplied Figure 277 example exercises binding group arithmetic, with unresolved evidence and source limits displayed separately. [Operator workflow and provenance](HISTORICAL-PEAK-REFERENCE.md)
