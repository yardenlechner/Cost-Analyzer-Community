# Model a whole LPAR move between CPCs

Open **LPAR migration plan** from the normal Capacity & workloads report. Unlike the interactive workload planner, this operation changes the topology for one entire identified LPAR. The plan compares the original placement with a hypothetical move to another configured CPC at an exact UTC hour. It evaluates captured workload demand that can fit an explicit destination ceiling, keeps known demand that doesn't fit visible, and withholds unsupported placements. It does not change the historical analysis.

BMC's **Moving an LPAR** operation likewise selects a source LPAR, selects a destination CPC, and evaluates the modeled change. BMC's pressure, costing, and physical capacity assumptions are not specified by that procedure. The Workbench's result uses the declared assumptions below and has no cost output, including when ordinary report pricing is enabled. [BMC 26.4 Moving an LPAR](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Developing-cost-reduction-plans/Overview-of-LPAR-and-Workload-plans/Working-with-a-plan-at-the-CPC-level/Moving-an-LPAR/)

## Inputs and assumptions

Use a model with both CPCs in `cpcs` and whole-hour offset-aware `planning_bounds_utc`. Supply the normal explicit SID map, paired SMF 70-1 and 72-3 service-class capture, and the plan JSON. Product activity for existing LPARs comes from the model's normal resolved licensing evidence or supplied activity CSV. The hosted Workbench accepts the same plan in its full report form.

```json
{
  "schema": "workbench-lpar-migration-v1",
  "move": {
    "source": {"cpc": "3931-02-0000000000000001", "lpar": "DEMOA1"},
    "destination_cpc": "3931-02-0000000000000002",
    "effective_hour_utc": "2025-01-10T09:00:00Z"
  },
  "placement": {"destination_hourly_ceiling_million_su": "180"},
  "licensing": {"destination_products": ["TARGET-LICENSED"]}
}
```

- The source must exist in the model and SID map. The destination CPC must be different and must not already have an LPAR with the same name. Before the effective hour, the original topology applies. At and after that hour, the LPAR leaves the source and appears on the destination under the same name, even when the modeled service cannot all fit. Other model configuration and resident activity stay fixed. This plan does not combine with separate cap, Job/STC, or workload changes.
- The whole-LPAR demand in this exercise is the total classic GP service observable in the matched, disjoint WLM service-class periods. It uses each original writer interval's service rate to express demand in million service units. No Job/STC subset is selected. The plan does not reconstruct uncaptured execution, specialty capacity, overhead, service goals, dispatch, or target speed. Missing or unmeasured 70-1/72-3 evidence withholds a complete amount; known workload subtotals remain marked as such. A recorded zero is distinct from an unknown amount. The WLM evidence has the same limits as the [cross-LPAR report](WORKLOAD-ROLLUP.md).
- The operator supplies a synthetic ceiling in million SU per hour as a nonnegative decimal string. Existing destination residents retain their modeled captured demand and get first claim. Available headroom is the positive part of ceiling minus complete resident demand. If both demands are complete, spatial placement admits at most that headroom and marks any rest **unplaced**. Residents already over the ceiling are reported without reducing their existing service. If either demand is incomplete, admission is withheld and known source work is **unresolved**, rather than recorded as zero or as known cap shortfall. There is no queue, spill, rerouting, priority scheduling, hardware conversion, or inheritance of physical capacity, rolling DC or group caps. The separate [Defined Capacity planner](CAP_PLAN.md) covers different assumptions.
- The complete list of configured products to assign to the moved LPAR at the destination must be explicit. An empty list is allowed and means the moved LPAR contributes to no modeled product there. Existing residents keep their captured raw product activity; the evaluation does not apply EXCLUDE89, MVM, CMP or simulated registration rules to the move. For product windows, members are selected at the endpoint on the same verified site clock. Unknown clock or activity evidence withholds that product candidate. No past service is moved to the destination merely because the LPAR is eligible at a later endpoint. CPC windows retain service at the CPC where it occurred in each individual hour, including pre-move source work in windows spanning the cutover. Endpoint usage-month labels are omitted when the site clock does not agree with the capture; CPC comparisons still use their UTC series.
- Peaks are observed four-hour averages of modeled GP in million SU per hour, not raw LAC peaks or vendor charges. Counts identify incomplete comparisons, and all tied observed peak ends are listed. A product known inactive across its observed windows has zero and no peak timestamp. A measured zero while active can rank. The report compares only the affected CPCs; missing data and demand excluded by the ceiling prevent interpreting a lower served peak as savings.

The archive includes `lpar-migration.json` with the hourly evidence, affected rosters, observed peaks and endpoint contributors. The page downloads `lpar-migration.csv` and `lpar-migration-input.json`. The latter is a reusable plan bound to the model, normalized SMF stream, SID map, supplied activity (if any), and scenario. A modified bound replay is rejected rather than silently replayed against different inputs.

## Reproduce the hand check

```sh
python examples/make_lpar_migration.py /tmp/lpar-migration
python cost_analyzer.py /tmp/lpar-migration/lpar-migration-capture.rdw \
  --model /tmp/lpar-migration/lpar-migration-model.json \
  --map /tmp/lpar-migration/lpar-migration-sid-map.csv \
  --lpar-migration /tmp/lpar-migration/lpar-migration-plan.json \
  --out /tmp/lpar-migration/report.zip
python -m unittest test_lpar_migration
```

The example derives two writers on two CPCs from the checked-in `gp-control.rdw`. At **09:00 UTC**, DEMOA1 has **80 BATCH + 40 ONLINE = 120 million SU**. The destination already has **120**, leaving **60** beneath the ceiling of **180**. The planner admits **60**, marks **60** unplaced, and shows **240 original = 180 modeled + 60 unplaced**. The next four moved hours each place 10, so the known total is **160 = 100 admitted + 60 unplaced**. All known balance residuals are zero.

The four-hour window ending at **10:00 UTC exclusive** uses three original hours and the first moved hour. The source CPC goes from **(40 + 40 + 120 + 120)/4 = 80** to **(40 + 40 + 120 + 0)/4 = 50**. The destination goes from **80** to **(40 + 40 + 120 + 180)/4 = 95**. SOURCE-LICENSED loses its only endpoint contributor. TARGET-LICENSED adds DEMOA1 beside DEMOA2. The earlier source work is not included in target product MSU. Recreate the fixture with `--gap source` to withhold a WLM workload while preserving the known subtotal, or `--gap destination` to withhold the resident demand for an hour. Neither gap is turned into a confirmed capacity shortfall.

Open **LPAR migration plan** in `Start.html` for the portable example. The real hosted upload and report download check uses Playwright.

```sh
COST_ANALYZER_LPAR_MIGRATION_CHROMIUM=/usr/bin/chromium node tests/lpar-migration-hosted.cjs
```
