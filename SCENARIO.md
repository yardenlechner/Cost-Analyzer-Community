# Model a workload time shift

Run the standard-library CLI from the package directory.

```bash
python scenario.py examples/workloads.csv --cpc C1 --lpar P1 --workload BATCH --shift-hours 6
```

The synthetic example contains 12 hours on CPC C1 across two LPARs. Moving BATCH from 02:00 and 03:00 UTC to 08:00 and 09:00 preserves its total of 160 million service units. The maximum modeled four-hour average falls from 126 to 86, a reduction of 40 MSU for this input period. The report lists every tied peak window and every before/after window. A negative reduction means the shifted profile made the peak worse.

## Data contract

Supply CSV columns `cpc,lpar,hour,workload,msu`. Each hour labels the start of an interval. Use ISO 8601 offsets, for example `2025-01-05T02:00:00Z`; normalized hours must align to UTC hour boundaries. Each row represents GP consumption, in millions of service units during that hour. Provide a common contiguous hourly grid for all represented LPAR/workload pairs on the selected CPC, with explicit zeros for inactivity. Use disjoint workload categories and include residual activity as a separate category when available. The program cannot infer a missing LPAR, a wholly omitted workload, or double-accounting across categories. Format supports up to 20 significant decimal digits with up to 12 decimal places. Other CPCs are outside the selected scenario.

Positive shifts delay the entire source profile by the specified number of hours; negative shifts advance it. Any nonzero activity that would leave the supplied horizon triggers an error. Data at the remaining hours of the same selected LPAR, and every other profile, stays in place. For every four complete hours the program totals consumption of all included workloads over common time periods and divides by four. The window end in the output is exclusive. Supply leading/trailing hours if the analysis is sensitive to windows crossing the data boundary; the reported peak always covers all complete windows in the provided horizon.

## Interpretation

This arithmetic exercise assumes the workload retains its consumption profile after rescheduling. It does not model caps, queueing, elapsed-time changes, product activation, Mobile/zCAP reductions or contract pricing. Measured SMF70LAC values and billable SCRT results are separate quantities. This CLI requires an hourly consumption CSV, including any conversion from source records into nonoverlapping GP workload consumption. The demo is synthetic and carries no claim of BMC-equivalent behavior.

To move an entire partition instead of a workload profile, use the separate [LPAR migration plan](LPAR-MIGRATION.md). It requires explicit destination placement and product membership.

## Product peaks in the Workbench planner

Run the full Workbench with `--derive-profiles` and open **Model product peaks in Workload planning** under **Period peaks**. The planner shows modeled before and after GP peaks for the CPC and for each configured product, with each first peak's exclusive UTC window end. Each product uses the four hours of workload activity on the LPARs active at the window endpoint. LPAR membership is fixed when a workload is shifted, moved, or scaled. Unknown membership at any eligible endpoint or unverified alignment to the local model withholds the affected product peak and charge. A product never active in an eligible window shows zero and no peak time.

In the bundled synthetic committee model, select **BATCH**, shift by +3 hours, and Apply. The CPC follows the untariffed DEMO-DECLARED from 80 MSU at 10:00 UTC to 57.5 at 13:00. DEMO-REGISTERED goes from 80 to 40 MSU with its first peak still ending at 10:00. Undo restores the baseline. With `--show-prices`, a separate estimate shows DEMO-REGISTERED changing from 80 to 40 DEMO. Tariffs and currency are omitted without that switch and the modeled MSU results stay available.

## Verification

```bash
python -m unittest discover -s tests -p test_scenario.py
```

The [dated base plus tier scenario](BASE-TIER-PRICING.md) switches this planner to usage-month selection. It applies the same user-supplied progressive tariff to eligible captured GP windows using exact decimal replay. This estimate does not require or represent a full usage month.

## EXCLUDE89 for the modeled planning baseline

The BMC 26.4 Model Builder documentation says EXCLUDE89 affects the MLC Planning **baseline cost calculation only**. Plans still use the original LPAR activity. The Workbench models that distinction on its captured-GP profiles. It does not substitute recorded SMF70LAC or an IBM charge for a modeled value. [EXCLUDE89 rule definition](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/UIE-and-SCRT-commands/EXCLUDE89-command/Adding-EXCLUDE89-commands-to-a-Model-Builder-Task/) · [MLC Planning source scope](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Developing-cost-reduction-plans/MLC-Planning-tool-overview/)

In **Modeled product peaks by usage month**, compare three quantities:

- **Reference** uses the original captured GP profiles and original product membership.
- **Cost baseline** uses those same profiles but excludes matching LPAR contributions at the selected product's verified endpoint. The plan does not remove or change the underlying hours. A partial rule keeps other eligible LPARs. Overlaps union the selected LPARs.
- **Scenario** replays shifts, moves and scales with the original endpoint membership. With no steps it matches Reference even when Cost baseline is lower. Undo and reset return to that no-op scenario, not to the scoped cost baseline.

The last included hour's **site-local start** determines the rule and usage label. The endpoint table displays that label beside the **exclusive UTC end** of the four-hour window. If a rule matches that site hour, the targeted LPAR's whole window contribution is withheld for that baseline candidate. Earlier work remains available for any other eligible window. Windows spanning a usage boundary can use the preceding captured hours. Ordinary CPC comparisons still cover the full GP horizon. An unverified local/UTC alignment, unknown membership or missing GP withholds the affected estimate. A fully excluded window set has no peak or price. Known inactive endpoints can yield zero without a peak timestamp. Measured zero on active endpoints can rank and tie.

Where a rule actually affects or may affect the captured endpoint scope, or MVM applies, the product comparison uses the model's calendar or [BMC usage-month period](USAGE-PERIOD.md). An out-of-horizon, disabled or nonmatching rule preserves the previous planner and its saved-plan identity. When prices are enabled, all three columns use the effective usage-month tariff table unless the user selects an explicit override. MVM version prices are withheld for applicable CPC/usage months. The price differences are **baseline minus reference** for the rule and **scenario minus reference** for the workload edit. A no-op has zero workload change. In a scoped report the exported JSON preserves the selected usage month and evaluation table, as well as ordered steps and model identity. Without price display enabled, the data does not contain tariffs, tariff tables or currency.

### Reproduce the planning comparison

Open **EXCLUDE89 planning baseline** in `Start.html` then follow the **Workload planning** link. Or build and open the same report locally:

```sh
python3 cost_analyzer.py examples/gp-control.rdw \
  --model examples/planning-exclude89-model.json \
  --map examples/committee-job-map.csv --derive-profiles --show-prices \
  --out planning-exclude89.zip
```

The evidence is synthetic. A rule withholds DEMOA1 from the declared product's cost baseline for included site-hour starts 11:00, 12:00 and 13:00. The first excluded site endpoint 11:00 is a window ending at 10:00 UTC exclusive. The 14:00 site hour resumes eligibility, yielding a baseline peak of 37.5 at 13:00 UTC. The raw no-op reference is 80 at 10:00 UTC. Shifting **BATCH** by +3 hours changes the scenario to 57.5 at 13:00 UTC. With a tariff of 2 DEMO/MSU through 30 and 3 DEMO/MSU above 30, the displayed values are:

| Comparison | Modeled GP peak | Modeled charge |
|---|---:|---:|
| Original reference and no-op scenario | 80 | 210 DEMO |
| EXCLUDE89 cost baseline | 37.5 | 82.5 DEMO |
| Scenario after BATCH +3 h | 57.5 | 142.5 DEMO |

The rule changes the comparison by −127.5 DEMO, and the shift changes it separately by −67.5 DEMO from the reference. The other price row uses its own scope. These are partial-capture estimates, not the native BMC complete-month baseline, entitlement calculation, invoice or prediction. A same-input BMC/SCRT result and site pricing data remain necessary for reconciliation. [Acceptance tests](test_planning_exclude89.py)
