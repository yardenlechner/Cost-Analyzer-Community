# Model a change to Defined Capacity

```sh
python attribution.py examples/attribution.rdw /tmp/profiles.csv
python cap_plan.py /tmp/profiles.csv examples/defined-capacity.json /tmp/cap-result
python -m unittest -v test_cap_plan
```

The output directory must be new. Its `after.csv` contains every selected CPC profile and all supplied history; `evaluation.json` shows hourly arrivals, executions, queues, group/LPAR rolling usage and limits exceeded by historical consumption. The sample reduces the modeled peak from 80 to 65 MSU. Up to 60 million service units wait for a later interval and all queued work finishes within the observed horizon.

For an hourly plan beginning at `effective_hour`, the preceding three complete observed hours supply history. For each selected LPAR the allowed execution in the current hour is the greater of zero and four times the DC minus the previous three hours' **modeled execution**. A group limit uses the same calculation across its members. Already-executed work may cause the rolling value to exceed a newly lowered limit even with zero execution in the first modeled hour. This appears in the detail. An optional physical hourly ceiling bounds drain rate. Without it, only the four-hour limit and pending demand constrain dispatch.

The evaluator serves the highest priority workload first and retains remaining demand in that workload's queue for subsequent hours. The user explicitly assigns one importance to each workload on each LPAR. Supported priorities are `system`, integers 1 through 5, and `discretionary`, highest to lowest. Workload names with mixed service-class importance should be split before use. At equal priority the evaluator serves keys in lexical (LPAR, workload) order. Within one priority key, backlog and new work are pooled. These are modeling choices. System work is first in the scheduling order but remains subject to the modeled budget.

The JSON contract includes a CPC, effective hour with an explicit UTC offset, workloads and their importance, and one or both constraint types:

- `defined_capacity` maps LPAR names to positive MSU/hour limits.
- `group_capacity` maps unique group names to objects such as `{"members":["A","B"],"cap":"100"}`. An LPAR can belong to at most one group. This is an extension of the hourly counterfactual, independent of real PR/SM group enforcement.
- `max_hourly_dispatch` optionally sets an upper bound on individual LPAR execution in an hour.
- `max_backlog` optionally limits the outstanding CPC queue in million service units. A breach rejects the plan. A nonempty queue at the horizon is returned by workload and suppresses the comparable peak-reduction figure. The application never pads missing hours with assumed zero demand.

Only peaks of windows ending in the evaluation horizon enter the reported before/after comparison; the original pre-plan hours are preserved as history. The two additional all-complete-input-window peak metrics include unaffected earlier windows so an unchanged earlier peak cannot masquerade as a saving. The calculation does not predict job response time, WLM quantum decisions, billing, or uncaptured GP demand in profiles derived from RMF service classes. It models amounts of work in hourly buckets.

[BMC, Changing the Defined Capacity](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm263/Using/Developing-cost-reduction-plans/Overview-of-LPAR-and-Workload-plans/Working-with-a-plan-at-the-LPAR-level/Changing-the-Defined-Capacity/)
