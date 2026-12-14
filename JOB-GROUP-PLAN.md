# Plan with measured work for a group of Jobs and STCs

## Move a group between LPARs

Run a normal Workbench analysis with the checked-in synthetic binary, site model, SID inventory, [explicit workload assignments](WORKLOAD-PEAK-JOBS.md), and a plan selecting one Job and one STC. Open **Job/STC group move** from `summary.html` in the report archive. The hosted full-analysis form accepts the same files. The **Job/STC group move** example in `Start.html` opens the prebuilt preview.

```sh
python3 cost_analyzer.py examples/job-group-capture.rdw \
  --model examples/job-group-model.json --map examples/job-group-sid-map.csv \
  --workload-job-map examples/job-group-workload-map.csv \
  --job-group-plan examples/job-group-move.json --out job-group-report.zip
```

The input is `workbench-job-group-plan-v1` JSON. `move.jobs` contains exact `cpc`, `lpar`, `sid`, `job`, `jes_id`, and `reader_start_local` run identities, all on one source LPAR. A restarted run with the same job name and JES identifier must have its own reader start and selection. `move.target` names a different modeled CPC/LPAR pair. Each moved workload must have an explicit assignment with evidence and be measured on the target under the same sysplex, policy and workload labels in the affected hours. This is a modeling assumption about workload compatibility, not proof that two installations implement identical policies. `move.product_membership` accepts `fixed` to compare captured-GP product scenarios on original, verified membership, or `unverified` to withhold scenario product peaks. Charges are never evaluated.

For an interactive selection, [move a group from Overview](webapp/README.md#move-a-group-from-overview) after analyzing the same capture and mappings without a plan. This preview and its bound replay use unverified product membership and compare only the two LPARs and affected CPCs.

### Replay and evidence

Use **Download bound replay input** or `job-group-plan-input.json` in the archive and pass it back to `--job-group-plan` with the original inputs. The replay recomputes from SMF; it does not consume the result. The bound file checks the normalized move, effective site model, logical RDW stream, SID inventory, workload assignment file, and any separate product activity input. To deliberately change a selection or destination, start from an unbound plan like `examples/job-group-move.json`. The report archive includes `job-group-plan.json` with the job pieces, exact TOD ticks, UTC workload/LPAR hours, and every rolling window, plus `job-group-plan.csv` with the full workload-bucket comparison. The CSV shows missing quantities as blank and retains measured zero.

A move applies all selected runs simultaneously or none. SMF 30-2/3 CPT and CPS are apportioned by exact elapsed TOD ticks at the source RMF interval edges within the half-open UTC horizon, then converted at each original source writer rate. This assumes uniform processor accounting within each SMF 30 interval, not exact point-in-time dispatch. A matching, stable writer and a verified local/TOD relationship are required. If the SMF 30 subsystem names a system or sysplex, it must corroborate the source writer. Absent native names leave the explicit site SID binding as the identity evidence. We do not repeat exact duplicates or clip selected work to fit the RMF workload total. An aggregate debit above its source workload/interval, missing assignment, unavailable timer, conflicting duplicate or overlap, or missing source/target bucket blocks the group move. The target receives the same measured service quantity in the same hour. It is not re-rated for target hardware. Other workloads, other runs and the residual of each moved workload stay in place. The residual includes unselected and unattributed captured GP. It does not identify unrecorded jobs or establish complete job capture. The scope excludes zCBP execution, which the underlying reader does not detect.

The four-hour averages use captured RMF service-class GP, not SMF70LAC. Service periods observed on the same writer and policy cannot silently disappear as zero. A class omitted for the entire capture requires an independent inventory to detect. An unmeasured expected period, missing writer interval or unresolved product endpoint leaves the corresponding exact peak unavailable. Product windows sum the preceding four hours on LPARs active at the last included hour, with all tied maximum ends retained. Where all eligible endpoints are confirmed inactive, the product has zero and no peak timestamp. The plan does not change membership, model dependencies, move licenses, or predict MLC or TFP charges. BMC documents additional group operations and requires operator choices for product licenses when moving work. A separate deletion operation, ordered combinations and license edits are not supported. [BMC 26.4 Job/STC operations](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Developing-cost-reduction-plans/Overview-of-Job-and-STC-plans/Performing-Job-STC-Operations-in-a-plan/)

### Hand check

The capture covers UTC 06:00 through 14:00 exclusive on 10 January 2025. `MVBATCH` runs from 08:55 to 09:10 UTC with 180 CPT seconds, so the first 60 convert to 6 million SU at 0.1 and the remaining 120 to 24 at 0.2. `MVSTC` contributes `(45 CPT + 5 CPS) × 0.2 = 10` million SU. The two runs together debit 6 at 08:00 and 34 at 09:00 from DEMOA1 and add the same quantities to DEMOA2, whose original workload already contains work. A repeated input interval, a restart with the same name and JES ID, and the two completely out-of-horizon rows do not add any work to the move. Rebuild these inputs with `python3 examples/make_job_group_plan.py examples`.

| Peak, four-hour captured GP MSU/h | Baseline | Scenario |
|---|---:|---:|
| Source DEMOA1 and its registered product | 110 | 100 |
| Target DEMOA2 and B-ONLY | 80 | 90 |
| CPC and DEMO-DECLARED across both LPARs | 190 | 190 |

All six comparisons above peak at 10:00 UTC exclusive. This is synthetic conservation and window arithmetic, not a reproduction of a BMC or SCRT evaluation. A same-capture BMC result with site-specific job attribution, licensing, and rating is still needed. [Normal-path acceptance](test_job_group_plan.py)

## Scale a group in place

BMC documents scaling selected Job/STC activity on an LPAR by a percentage. The Workbench uses a multiplier on **captured** GP work. A factor of `0.5` corresponds to 50%, `1` is unchanged, and `0` sets only the selected measured component to zero. Factors above `1` increase that component. The replay does not change run timing, placement, workload assignment, licensing, or processor rates. It does not test whether increased work would fit available capacity. [BMC 26.4 Job/STC operations](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Developing-cost-reduction-plans/Overview-of-Job-and-STC-plans/Performing-Job-STC-Operations-in-a-plan/)

```sh
python3 cost_analyzer.py examples/job-group-capture.rdw \
  --model examples/job-group-model.json --map examples/job-group-sid-map.csv \
  --workload-job-map examples/job-group-workload-map.csv \
  --job-group-plan examples/job-group-scale.json --out job-group-scale-report.zip
```

Open **Job/STC group scale** from `summary.html`, use the hosted full-analysis form with the same inputs, or open the named example in `Start.html`. In the same `workbench-job-group-plan-v1` schema, provide `scale` instead of `move`, with the exact same `jobs` identities, `product_membership`, and a `factor` in place of `target`. The factor accepts a nonnegative decimal number or decimal string, with up to 31 integer and 30 fractional digits after removing trailing fractional zeros. It is stored as a canonical exact decimal in the bound replay. Only one operation and one source LPAR are permitted per plan. To change an operation, selection or factor, use an unbound plan.

Each source workload bucket keeps its captured baseline and splits it into the selected measured component and the unchanged residual. The scenario adds the selected component multiplied by the factor back to that residual. Unselected runs, unattributed service, other workloads and other LPARs do not move or scale. The operation still requires genuine job and source workload evidence at factors `0` and `1`. A selected run missing evidence, or selected measured work larger than its original captured interval, blocks the entire operation. Missing unrelated evidence withholds affected totals or peaks, even when the operation itself can be evaluated. Product results use the same fixed-membership rule as move. The bucket CSV and exact JSON keep unavailable values distinct from measured zero. The archive and the report’s downloads use the filenames listed above.

To choose mapped runs without preparing JSON, [preview a group scale in Overview](webapp/README.md#preview-a-jobstc-group-scale). This optional path uses the same engine with unverified product membership. The bound download is available after a successful preview with both source LPAR peaks.

### Scale hand check

The same selected Job and STC account for 6 million SU in the 08:00 UTC bucket and 34 in the 09:00 bucket. At `0.5`, those become 3 and 17. In DEMOA1 BATCH at 09:00, 160 − 24 leaves 136 unchanged and the scenario adds 12 for 148. In ONLINE at 09:00, 80 − 10 leaves 70 unchanged and the scenario adds 5 for 75. The DEMOA1 BATCH restart with the same JES ID but a different reader start is not selected.

| Four-hour captured GP peak (MSU/h) | Baseline | Factor `0` | Factor `1` | Factor `0.5` |
|---|---:|---:|---:|---:|
| DEMOA1 and its registered product | 110 | 100 | 110 | 105 |
| DEMOA2 and B-ONLY | 80 | 80 | 80 | 80 |
| CPC and DEMO-DECLARED | 190 | 180 | 190 | 185 |

All these peaks end at 10:00 UTC exclusive. The three factors produce 0, 40 and 20 million SU of selected scenario work respectively. Reopening the bound plan with the same inputs reproduces the results. This verifies synthetic captured-service arithmetic, not BMC job accounting, scaling of unobserved work, actual product usage, or charges. A same-input BMC result with site job and product evidence is still needed. [CLI acceptance](test_job_group_scale.py) · [Hosted and offline Chromium acceptance](tests/job-group-scale-hosted.cjs)

## Shift a group in time on the same LPAR

BMC specifies an hour shift for selected Job/STC activity on its original LPAR and previews the resulting CPC and MLC peaks. Workbench implements one signed, nonzero integer `shift.hours` offset on a UTC clock. A positive value runs later, a negative value runs earlier. For the ordinary CLI, use the same capture, models and mappings as above with a shift plan instead.

```sh
python3 cost_analyzer.py examples/job-group-capture.rdw \
  --model examples/job-group-model.json --map examples/job-group-sid-map.csv \
  --workload-job-map examples/job-group-workload-map.csv \
  --job-group-plan examples/job-group-shift.json --out job-group-shift-report.zip
```

Open **Job/STC group shift** in Capacity or upload the same files in the hosted full-analysis form. Portable `Start.html` has one compact shift view with Back to the shared captured Capacity example. `workbench-job-group-plan-v1` takes exactly one `shift` with `hours`, `jobs` (same full identities including reader start), and `product_membership` (`fixed` or `unverified`). Change the offset in an unbound plan. The bound replay download verifies the normalized action and original inputs, then recomputes against the capture. The workload CSV covers the complete modeled scope. The separate **Download selected shift placement CSV** covers just the selected pieces, with exact original and translated TOD ticks, origin and receiving evidence, known amount and applied amount. Unknown quantities are not zero.

The shift debits the selected measured parts on their original UTC hours and simultaneously credits those parts, unchanged, at their translated UTC hours on the same LPAR and assigned workload. It keeps their original writer conversion, even where the receiving hour's service rate differs. The remaining captured service, including other runs and unattributed work, is neither moved nor replaced. Distinct selected debits and credits can share a bucket. An observed zero at reception is valid, but an unmeasured receiving hour/period, contradictory clock or affirmative writer/machine/partition change is not. No queueing, compression, scheduling feasibility or product-specific job allocation is inferred. Whole-LPAR, CPC and fixed-membership product four-hour windows are recalculated from the hourly scenario, with separate baselines. Product peaks are withheld unless membership is asserted fixed and verified at each endpoint.

Only in-horizon, observed accounting pieces can be placed. Original intervals wholly outside the model are counted separately but are not evaluated or pulled into the model. A selected interval straddling the original horizon, a translated piece outside the half-open horizon, or incomplete selected source/receiving evidence blocks the entire group. The report then shows known proposed service by disposition and leaves applied amounts and scenario peaks unavailable. Work may be observed only in part, so these quantities never prove complete job capture.

The [Overview shift preview](webapp/README.md#preview-a-jobstc-group-shift) can also build a bound plan from mapped runs in a fresh analysis. It keeps product membership unverified and compares the source LPAR peaks over the full horizon. Save is available only after a successful shift with both peaks.

### Shift hand check

In the checked-in example, +1 UTC hour moves all **40 million SU** within DEMOA1. At 09:00 UTC BATCH has simultaneous debit and credit: 160 − 24 + 6 = **142**, preserving the resident/unselected 136. At 10:00, BATCH receives 24 on an observed zero and ONLINE adds 10 to its resident 10. The source peak changes from **110 at 10:00** to **102.5 at 11:00**, with UTC ends exclusive. The CPC peak is **181.5 at 10:00** vs 190. The fixed `DEMO <REGISTERED>` product remains at the 10:00 endpoint, changing from 110 to 101.5 because its endpoint membership differs from that of the source LPAR. DEMOA2 remains 80. Repeating the example with −2 redistributes 6 and 34 to 06:00 and 07:00, keeping the original maximum. With −3, 6 million SU would fall before the modeled start. With +5, 34 would hit the exclusive end. Both actions are blocked, with the unplaced amount and actual baseline retained. This is synthetic captured-GP arithmetic, not a same-input BMC or SCRT result, product licensing decision, or cost. [CLI acceptance](test_job_group_shift.py) · [BMC 26.4 Job/STC operations](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Developing-cost-reduction-plans/Overview-of-Job-and-STC-plans/Performing-Job-STC-Operations-in-a-plan/)
