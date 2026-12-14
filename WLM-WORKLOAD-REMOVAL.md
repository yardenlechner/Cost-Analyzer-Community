# Remove one WLM workload from a modeled LPAR

Use **WLM workload removal plan** to compare captured and modeled general-purpose service after removing one recorded WLM workload from one LPAR. The LPAR itself, other workloads, all other LPARs and every hour before the cutoff stay in place. This is a separate counterfactual over the unchanged capture. It does not combine with an LPAR removal or any other plan supplied to the same build.

BMC 26.4's procedure lets an operator delete one or more selected workloads from an LPAR. It removes their activity from the plan and separately offers Mobile/zCAP and licensed-product changes. Workbench models only one workload's measured GP service. The hourly cutoff is a Workbench extension, not a field reported by the BMC procedure. Workbench does not edit licensed products, reductions, product activity, or charges, and does not claim BMC evaluation or billing parity. [Deleting workloads from the LPAR](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Developing-cost-reduction-plans/Overview-of-LPAR-and-Workload-plans/Working-with-a-plan-at-the-LPAR-level/Deleting-workloads-from-the-LPAR/)

## Preview from a WLM row

[Overview](webapp/README.md#preview-wlm-workload-removal) can build the plan from a measured row in a fresh analysis. Select **View WLM activity → Show workload removal previews → Preview removal**. The selected row supplies the CPC, LPAR, sysplex, policy, workload and actual UTC start. A product filters the rows shown for selection. The removal report evaluates the full CPC and planning horizon. The preview includes the same CSV, evaluation and bound replay downloads as the separate report below. Run `node tests/overview-wlm-removal.cjs` with Playwright and Chromium to check both examples and the original ZIP.

## Run the report

The [sample JSON](examples/wlm-workload-removal-plan.json) identifies the exact configured CPC and LPAR from an explicit SID map and the recorded sysplex, policy and workload. It requires a whole, offset-aware hour inside the model's UTC planning horizon. The cutoff is inclusive. An exact matching workload must have at least one fully measured hour somewhere in that horizon. An explicit measured zero qualifies. The plan applies only to that identity and never matches by a workload name alone.

```sh
python3 examples/make_lpar_removal.py /tmp/wlm-removal
python3 cost_analyzer.py /tmp/wlm-removal/lpar-removal-capture.rdw \
  --model /tmp/wlm-removal/lpar-removal-model.json \
  --map /tmp/wlm-removal/lpar-removal-sid-map.csv \
  --wlm-workload-removal examples/wlm-workload-removal-plan.json \
  --out /tmp/wlm-removal/report.zip
```

Open **WLM workload removal plan** from the Capacity report. In the hosted Workbench Full analysis form, upload the same capture, model, SID map and **WLM workload removal plan for a partition (JSON)**. The prepared offline example is at [Start.html#wlm-workload-removal](Start.html#wlm-workload-removal).

The hourly and window CSV distinguishes blank unavailable values from numeric zero. The evaluation JSON includes original writer, paired interval counts and observed service class/period names for each workload. The replay input binds the canonical model, logical SMF records, SID map and request. Supply it in the same input field to rebuild the plan. Omitting the plan returns to a baseline-only report. The recorded product and capacity evidence is not rewritten.

## Check the result

The reused three-writer fixture selects **PLEX / POLICY / BATCH** on **DEMOA1** starting at **09:00 UTC**. BATCH on DEMOA1 measured 80 million SU at 08:00 and 80 at 09:00. Only the second 80 is removed. At 09:00, ONLINE on DEMOA1 stays at 40, same-name BATCH on DEMOA2 stays at 40/3, and BATCH on DEMOX on the other CPC stays at 80. Observed and modeled values use the original writer's matched 70-1 rates and the paired 72-3 service periods. Report classes are not added to service classes. The GP calculation removes normalized zIIP/zAAP execution and does not support zCBP execution. The units are **million captured GP service units**, not licensed MSU. [Calculation and supported basis](ATTRIBUTION.md#calculation)

The first rolling window contains 06:00–09:00, ends at 10:00 UTC exclusive, and includes three pre-cutoff hours. Observed CPC amounts are 50, 50, 140 and 140, averaging **95 million SU/hour**. Replacing only the last 140 with 60 yields **75**. The selected LPAR goes from **80 to 60** over this window. All five rolling windows are complete in the standard fixture. The observed CPC maxima are 117.5 baseline and 97.5 modeled, both ending at 12:00 UTC exclusive.

At 10:00 the standard fixture measures BATCH at zero. Generate the fixture with `--gap selected-after` to make one BATCH service period at 10:00 unavailable. Removed work and the baseline CPC amount then stay blank, while the retained modeled CPC amount is 95. The window ending at 11:00 has only three supported baseline CPC hours and four modeled hours, so its baseline average is blank and its modeled average is 86.25. The known removed subtotal remains 80 without asserting a complete removed total. A pre-cutoff BATCH gap withholds both averages in the first window. A missing retained workload or a whole selected-LPAR hour cannot be repaired by removing BATCH. Workbench uses the observed service-period roster for the writer and policy to detect periods that vanish, which cannot identify a class absent from the entire capture. These values verify the stated counterfactual and its coverage on synthetic data. [CLI acceptance](test_wlm_workload_removal.py) · [Hosted and offline acceptance](tests/wlm-workload-removal-hosted.cjs)
