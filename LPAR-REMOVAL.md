# Simulate removal of one LPAR

The **LPAR removal plan** excludes one explicitly identified partition from its configured CPC starting at a whole UTC hour. It leaves the model, source data, and observed baseline intact. Other LPARs on the CPC retain the same captured WLM GP workloads and per-writer service-unit conversion. Unaffected CPCs remain in the ordinary report and are not simulated. The action stops contributing the selected modeled work after the cutoff. It does not move, resize, or replay that work elsewhere, or prove that shutting down the LPAR is feasible.

Use the checked-in [removal plan](examples/lpar-removal-plan.json). Set `removal.source.cpc` and `removal.source.lpar` to one exact configured partition identified in the explicit SID map. Set `effective_hour_utc` to an offset-aware whole hour inside the model's UTC planning horizon. The cutoff is inclusive. A removed last LPAR leaves a structurally empty modeled roster. This is separate from [migration](LPAR-MIGRATION.md), [cloning](LPAR-CLONE.md), and capacity plans. When supplied together, the reports each use the captured baseline and do not apply in sequence.

## Run the example

```sh
python3 examples/make_lpar_removal.py /tmp/removal-example
python3 cost_analyzer.py /tmp/removal-example/lpar-removal-capture.rdw \
  --model /tmp/removal-example/lpar-removal-model.json \
  --map /tmp/removal-example/lpar-removal-sid-map.csv \
  --lpar-removal examples/lpar-removal-plan.json --out /tmp/removal-example/report.zip
```

Open **LPAR removal plan** from the capacity report. In hosted Full Report, upload the same capture, model, map and **LPAR removal plan (JSON)**. The standalone example is at `Start.html#lpar-removal-lpar-removal` and does not need the hosted worker.

The checked-in paired RMF fixture is adapted to two LPARs on the affected CPC and a third on another CPC. The source has 120 million SU at the 09:00 UTC cutoff and another 10 in each of the next four hours, so the known removed work is **160 million SU**. The retained CPC writer uses its own recorded rate and has 20 at the cutoff and 85 in each of its last four hours. The first crossing window keeps the three earlier combined hours, **50, 50, and 140**. Its fourth term changes from **140 to 20**, so its average drops from **95 to 65**. The highest observed four-hour average for the affected CPC and shared product declines from **117.5 to 85 million SU/hour**, and its exclusive end moves from **12:00 to 14:00 UTC**. The selected-only product's crossing window still has **50 million SU/hour** of supported earlier activity even though the modeled endpoint has no members. The retained-only product is unchanged.

## Coverage and product scope

A dash indicates unavailable evidence, not zero. The measured work to be removed can have only a known subtotal. Its incompleteness does not erase a separately supported amount for the retained roster. A gap in retained evidence withholds a CPC total after removal. Missing history is not replaced with zero. Run the fixture with `--gap selected-before`, `--gap selected-after`, or `--gap resident-after` to see the different cases. Fully post-cutoff windows for an empty roster have zero modeled service and no active peak timestamp.

Product comparisons use raw captured or declared activity, before EXCLUDE89, with corroborated writer clocks. For baseline members and modeled residents, use original activity at the window endpoint. A removed LPAR is never a modeled member at or after the cutoff. In crossing windows only, its last pre-removal hour's corroborated eligibility selects whether its historical in-window service contributes. An unavailable eligibility or required measurement withholds the result. The report separates endpoint members from earlier contributors. Observed maxima from incomplete evidence are not claimed as full-horizon peaks.

Download the exact hourly CSV, structured evidence (including scoped windows), or the bound request to use with the same CLI option or upload slot. Replay binds the normalized rule to the effective model, logical SMF, explicit map, and optional manual activity bytes. A changed binding fails without overwriting a previous report. The baseline is never a previous plan result, so repeat evaluation does not subtract twice.

BMC 26.4 removes activity and product licenses from the plan for one or more selected LPARs and allows undo through Plan Changes. This Workbench slice excludes one selected LPAR's captured GP work and modeled membership prospectively at an explicit time. Omit the optional request to go back to the observed baseline. It does not manipulate licensed records, physical configuration, groups, caps, entitlement, charges, or any real system. [Deleting an LPAR in BMC 26.4](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Developing-cost-reduction-plans/Overview-of-LPAR-and-Workload-plans/Working-with-a-plan-at-the-CPC-level/Deleting-an-LPAR/)
