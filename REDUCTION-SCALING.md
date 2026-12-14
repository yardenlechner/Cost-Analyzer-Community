# Reduction scaling plan

Open **Reduction scaling plan** from the Capacity report after supplying a dated plan. In Workbench's full analysis upload the usual reductions CSV and **Percentage change in reductions** (JSON). In the CLI use `--reductions` with `--reduction-scaling-plan`. `Start.html#scaling-plan-reduction-scaling` shows the same example. The plan is an independent scenario alongside the unchanged **Hourly reductions** and **MLC Monthly Summary** baseline.

BMC documents increasing or decreasing either Mobile or zCAP reduction activity on one LPAR while leaving that LPAR's workload unchanged. Here the input is an existing [Workbench reductions CSV](REDUCTIONS.md) with its documented local component labels and explicit CPC/product eligibility. The report does not calculate the original qualifying activity, change site eligibility, infer a license benefit, or compute charges. [BMC 26.4 Scaling LPAR R4HA Reduction Activity](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Developing-cost-reduction-plans/Overview-of-LPAR-and-Workload-plans/Working-with-a-plan-at-the-CPC-level/Scaling-LPAR-R4HA-Reduction-Activity-by-a-percentage/)

## Plan and evidence

```json
{
  "cpc": "CPC-A",
  "lpar": "DEMOA1",
  "component": "Mobile",
  "start": "2025-01-10T10:00:00",
  "end_exclusive": "2025-01-10T11:00:00",
  "percent": "-80"
}
```

Choose a known model CPC and LPAR and the exact policy spelling for Mobile or zCAP. Bounds must explicitly include the whole site-local hour and lie within the model. The end hour is excluded. The percentage is a signed plain decimal string or integer. For example, `-80` applies a factor of 0.2, `+25` applies 1.25, and `0` is an identity. Values below `-100` are invalid. The scope must contain at least one supplied amount, including an explicit zero. A missing row stays missing even when the factor is zero. Existing Calendar or BMC usage windows govern the separately ranked peaks.

Only the selected amount is multiplied, exactly. Other LPARs, components, hours, raw usage and product activity are unchanged. The modeled combined known amounts cannot exceed the known gross LAC for any LPAR-hour, even when some of those components are not eligible for the displayed product. The check rejects an infeasible scenario without clipping and without replacing a prior archive. If gross capacity is missing, a transformed component is hypothetical input only, not an adjusted result. When a required component is missing, the affected adjusted hour stays unavailable. Inactive or fully excluded contributors do not need that component.

The plan uses the supplied site-local convention, not an independent UTC meter. Affirmative recorded writer clock disagreements or overlapping UTC labels inside the selected CPC's operation window refuse the plan. Different CPCs may use different site offsets. Recorded conflicts outside the chosen target are labelled and never treated as complete monthly evidence. Raw, baseline adjusted and modeled adjusted series show unresolved hours as gaps. Observed peak changes are available for the same sampled scope, including partial months, and are not presented as complete usage-month maxima.

The report ZIP contains `reduction-scaling.json`, an exact evidence CSV with separate peak, hourly and selected-component rows, and a canonical effective component CSV. It also contains `reduction-scaling-plan.json`, a bound replay of the original intent. Re-upload it with the original effective model, logical SMF capture, SID mapping (if supplied), source reductions and resolved product activity to repeat the same result. The effective component CSV is for inspecting or reusing the modeled inputs; it is not the original evidence and must not replace it when replaying the bound plan.

## Reproduce

```sh
python cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw \
  --model examples/reductions-model.json --map examples/synthetic70-map.csv \
  --reductions examples/reductions.csv \
  --reduction-scaling-plan examples/demo-reduction-scaling-plan.json --out /tmp/reduction-scaling.zip
```

The example scales 35 MSU of Mobile on DEMOA1 at 10:00 down to 7. CPC-A's raw peak stays at 155 MSU. Its observed adjusted peak moves from 140 at two tied hours (09:00 and 11:00) to 143 at 10:00. The Mobile-eligible product moves from 145 at 11:00 to 148 at 10:00. The ineligible product and CPC-B stay unchanged. Use `examples/demo-reduction-scaling-zcap.json` to grow DEMOA2's zCAP by 100%. CPC-A's adjusted peak moves to 135 while the Mobile-only product's adjusted peak stays at 145. These are partial-month observations.
