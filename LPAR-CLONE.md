# Clone captured LPAR workload in a plan

The clone is a new hypothetical LPAR. It adds captured work with its original service-unit conversion and UTC timing without moving or resizing the source. This is separate from the [whole-LPAR migration](LPAR-MIGRATION.md) and does not alter either the input model or the observed capacity report. The same request works from the CLI and in the hosted Full Report. The portable Start demo opens the evaluated example without a server.

## Create and use a request

Start with [the checked-in JSON](examples/lpar-clone-plan.json). Set the source CPC and LPAR to an exact model identity present in the explicit SID map. The target CPC must also be configured and may be the source CPC. Set a new identifier of 1–8 uppercase letters, digits, or `@`, `#`, `$`. Workbench requires a globally fresh name, not just an unused name on the target. Case-only aliases and names in the SID map are rejected. Set an offset-aware, whole-hour cutoff inside the configured UTC planning horizon. The clone starts at that hour, inclusive.

List every configured product the hypothetical clone should belong to in `licensing.target_products`. An empty list means explicitly no products. Existing LPARs retain their captured product activity. To match your understanding of the source's membership, list the wanted products yourself. No product or group is implicitly transferred and the hypothetical membership is not license evidence.

Reproduce the example from the checked-in paired records and request:

```sh
python3 examples/make_lpar_migration.py /tmp/clone-example
python3 cost_analyzer.py /tmp/clone-example/lpar-migration-capture.rdw \
  --model /tmp/clone-example/lpar-migration-model.json \
  --map /tmp/clone-example/lpar-migration-sid-map.csv \
  --lpar-clone examples/lpar-clone-plan.json --out /tmp/clone-example/report.zip
```

Open **LPAR clone plan** from the archive's capacity report, or upload the same inputs in the hosted Full Report with the **LPAR clone plan (JSON)** input. The file is optional. It can appear alongside a migration, cap or another what-if report in the same archive. They are independent views of captured evidence, not a sequence of edits. Supply the same product activity inputs you would normally supply for the observed report.

## Read the result and replay

The plan shows old and modeled rosters, the source workload evidence, complete and partial copied amounts, resident coverage, and comparable CPC and product four-hour windows. The example leaves `DEMOA1` on the first CPC at an observed peak of **80 million SU/hour**. It adds **160 million SU** to `DEMOCLON` on the second over five captured hours, including **120** starting at 09:00 UTC. At that hour the second CPC goes from **120 to 240 million SU**. The earlier three terms are unaffected, so the target's crossing four-hour average goes from **80 to 110 million SU/hour**, not 160. The chosen product `TARGET-LICENSED` gets the new member and the source product does not appear on the new LPAR.

Before the cutoff the new LPAR is absent. Its contribution to those earlier hours in a crossing window is zero. A measured zero in the source is copied as zero. An unavailable source hour is not zero and does not contribute a complete amount. Known partial workloads remain visible. Incomplete target resident coverage withholds target totals, even when the additional work is known. Run the fixture generator with `--gap source` or `--gap destination` in a separate directory to see each case. When both are on the same CPC, each resident is counted once before adding the new LPAR. Product windows use endpoint membership and validated site-clock alignment for existing LPARs, based on raw activity before EXCLUDE89. Product scopes can overlap and their totals are not additive. Observed maxima from partial windows are not claimed to be horizon-wide maxima.

The report offers exact hourly CSV and structured JSON downloads, plus `lpar-clone-input.json`. Supply the downloaded input to the same CLI option or hosted upload slot to reproduce the evaluation. It binds the normalized request to the model, logical SMF, explicit SID map, and manual product activity when present. The normalized model and captured SMF determine derived activity. An incompatible bound replay fails instead of silently changing the scenario. The JSON retains unknown amounts as null and the CSV leaves their fields blank.

## Scope compared with BMC

BMC 26.4 [Cloning an LPAR](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Developing-cost-reduction-plans/Overview-of-LPAR-and-Workload-plans/Working-with-a-plan-at-the-CPC-level/Cloning-an-LPAR/) describes cloning an LPAR within a plan, with activity, workloads and MLC product license information copied by default, optional group retention, and uniqueness on the chosen target CPC. Workbench supports the measured GP profile and named hypothetical roster change. It uses its own stricter identifier rule and explicit product choices. It does not copy physical configuration, licensed entitlements, configuration groups, actual caps, or non-GP activity. It does not test fit, re-rate demand for the target processor, infer dispatch or spill, or derive monetary conclusions. Actual capacity and charges cannot be concluded from this simulation.
