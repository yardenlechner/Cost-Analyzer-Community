# Monthly Container activity MAX R4HA

BMC's MLC Monthly Summary distinguishes **Container MAX R4HA**, the highest Container activity on an LPAR, from **Container R4HA at Peak**, the isolated Container reduction at the gross peak occurrence. This Workbench view takes an explicit site activity series and shows those two values side by side, without letting either stand in for the other. No reduction, total consumption, eligibility, entitlement, or charge is derived from activity. [BMC 26.4 Container pricing in MLC Monthly Summary](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Managing-Container-Pricing/Working-with-Container-Pricing-in-MLC-Monthly-Summary-Reports/)

## Provide and replay an activity series

In hosted Workbench, load a normal capture and model. Supply the declared scope via the [CONTAINER task](CONTAINER-DECLARATIONS.md) and/or configured [collocated membership](MONTHLY-CONTAINER-PEAKS.md). Upload the **Container hourly activity R4HA** CSV and, separately, any ordinary reductions. From Capacity, open **Monthly Container activity MAX R4HA**. The report works without the separate Container monthly reduction detail switch, and regardless of price display. In portable `Start.html` the compact synthetic audit and its matching Capacity view share one example.

The exact CSV header is:

```csv
cpc,lpar,solution_id,hour_local,hour_utc,unit,activity_r4ha_msu
CPC-A,SHARED,Whole-A,2024-01-02T08:00:00,2024-01-02T06:00:00Z,R4HA MSU,123.00000000000000000007
```

Each amount is already rolling and is supplied as a nonnegative plain decimal, including explicit zero. Submit exact model CPC/LPAR and case-sensitive solution IDs. Do not submit SMF70 LAC, SMF72 time, raw intervals to average, or reduction amounts as activity. The whole site-local hour needs a matching native RMF 70 writer hour from the model. Include its explicit UTC equivalent (a fractional-hour local offset is permitted when recorded). A conflicting UTC stamp, missing writer alignment, or contradictory native clock withholds that row. A declaration or source reading alone does not establish this correlation.

A complete month needs all expected site-local hourly observations, including at the model edges. With BMC boundaries, January starts Jan 2 at 00:00 and ends Feb 2 at 00:00 exclusive. A separate optional billing month never selects the window. Where coverage is partial, the verified observed MAX and all its actual local/UTC ties are separate from the withheld complete MAX. The archived JSON also retains declared native or collocated bindings and recorded machine/partition and image candidates. It records missing readings, out-of-model hours, rejected evidence, and original source lines. A coherent recorded offset change is still insufficient for a complete MAX on this fixed local clock grid. This workflow uses static declarations within a build. A wrong-solution observation is not folded into another solution or treated as a timed redeclaration. A positive physical machine, partition, or native image change, or reuse of a native machine/partition under different aliases in the same usage month, withholds the combined observed MAX. Missing native identity detail alone cannot establish a contradiction, but hour alignment is always required. Identical image or LPAR names on distinct CPCs are not merged.

All declared LPARs gives the independent activity view. Choosing a CPC or product gross peak and a specific tie filters to the eligible declared LPARs at that occurrence and shows separate reduction evidence. The MAX is still the LPAR's value for its usage month, not a product allocation or a reduction at that time. Peak selection keeps the ordinary monthly summary's raw scope and coverage. A missing or inapplicable reduction does not become zero, and observing it is not required to admit site activity. Other reductions and raw/priced outputs are unchanged.

Download the scoped CSV, whole report CSV and audited JSON, or the original upload `container-activity-input.csv`. Source bytes are bound to `container_activity_input_sha256` and the audit. Re-run with the same model, native capture, registration/declarations, reduction input and downloaded original activity file to reproduce the result; scoped CSV is a report and cannot serve as input. The archive tags activity MAX, gross peak, no-peak and reduction-at-peak records separately.

## Reproduce the whole-month example

```bash
python examples/make_monthly_container_activity_demo.py /tmp/container-max
cd /tmp/container-max
python /path/to/Cost-Analyzer-Workbench/cost_analyzer.py container-capture.rdw \
  --out report.zip --model container-model.json --map container-map.csv \
  --activity container-product.csv --container-commands container-declarations.txt \
  --reductions container-reductions.csv --container-activity-r4ha container-activity-r4ha.csv
```

The CPC-A whole-LPAR `SHARED` has a complete January maximum of `123.00000000000000000007` at 08:00 and 09:00 local on Jan 2. Its separate DEMO-PRODUCT gross tie series is 160 MSU. At the 15:00 and 16:00 occurrences, isolated Container reductions are 1.25 and 3.5 MSU. CPC-B has a collocated solution on its own `SHARED` and all 744 January values are measured zero. February is partial, and the pre-period 9999 observation is not ranked. Use generator variants `missing`, `membership`, `handoff` and `alias` to see missing coverage, a conflicting solution, a physical identity change or reuse of a physical LPAR under different modeled aliases.
