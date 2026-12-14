# Model a product peak exclusion

A model can withhold an LPAR's hourly R4HA contribution from selected product peak calculations without changing its recorded capacity or product activity. Use an optional `exclude89` array in the same model you already pass to the CLI or upload in the Workbench's full-analysis form.

```json
{
  "exclude89": [
    {
      "cpc": "CPC-A",
      "lpars": ["DEMOA1"],
      "products": ["DEMO-REGISTERED"],
      "start": "2025-01-10T10:00:00",
      "resume": "2025-01-10T11:00:00",
      "active": true
    }
  ]
}
```

- `cpc` is a configured CPC key, not a guessed serial suffix. `lpars` contains LPAR names on that CPC, not SMF IDs or system names. `products` contains configured model product names, not raw registration IDs unless the model happens to use those names. Identifiers match case-insensitively when unambiguous. An unknown selector rejects the model, including in a disabled rule.
- Omit either selector or use the string `"*ALL"` to select all of that CPC's LPARs or all modeled products. A list is explicit and cannot also contain a wildcard. `active` defaults to `true`. Disabled rules stay in the configuration audit but do not match. Active overlaps take the union of matching LPARs without double subtraction.
- `start` and `resume` are increasing whole hours in the model's unambiguous site clock. The start is included and the resume hour is not. A rule need not lie entirely inside the capture. It only affects matching hours within the report.

Run the checked-in example from the repository root, extract `exclude89-report.zip`, and open `summary.html`. The same example is available from **Product peak exclusion** in `Start.html`.

```sh
python3 cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw \
  --model examples/exclude89-model.json --map examples/synthetic70-map.csv \
  --out exclude89-report.zip
```

The CPC-A peak for DEMO-REGISTERED moves from **155 MSU at 10:00** to **145 MSU at 11:00**. Both raw contributions remain recorded at 10:00, 100 on DEMOA1 and 55 on DEMOA2. The product grid shows 55 eligible MSU, the raw total of 155, and DEMOA1 withheld. The All LPARs CPC series, other products and CPCs are unaffected by that rule. In **Data quality → Modeled EXCLUDE89**, the audit lists matching rule numbers, active LPARs withheld and missing evidence. The archive preserves the same details in `capacity.json` and the independent activity and observation exports.

A partial exclusion retains other active LPARs. If the rule covers all active contributions, or the entire roster at a known inactive hour, the hour has no candidate. This is distinct from a covered zero (known inactive without an exclusion, or measured zero on retained LPARs). The Workbench conservatively requires its usual complete CPC and resolved product activity before interpreting an exclusion. An unknown activity state or missing measurement stays unknown even if a rule targets that LPAR. An excluded hour is recorded separately from missing evidence, and an entirely excluded period does not assert either a maximum or a zero charge.

The ordinary Period peaks, Monthly Summary, contributor charts, hourly grid and its CSV exports use the same scoped product candidates. Product Job/STC drill-down selects only retained contributors at the endpoint. An aggregate group's same-hour total omits a fully excluded CPC share, but a missing share still makes the aggregate unknown. If all shares are excluded, the group hour is not ranked. Imported hourly reductions use the same exclusion scope if their own evidence resolves. A separately supplied activity file must still agree with the baseline evidence, including for a fully excluded hour. The raw CPC and LPAR series, Hourly MSU vs R4HA, and historical cap **evidence comparisons** retain their original scope. Captured-GP planning shows the original workload, a scoped cost baseline, and replay that retains unfiltered endpoint activity. [Planning calculation and example](SCENARIO.md#exclude89-for-the-modeled-planning-baseline)

BMC 26.4 describes CPC, LPAR and product scoping, an active flag, and a 10:00–12:00 example that retains activity for other calculations. The JSON above is a Workbench model. The separate text import below accepts the documented Model Builder form, not native IBM SCRT controls. The arithmetic and missing-data policy are tested locally against synthetic evidence. Numeric reconciliation on the same inputs with BMC or IBM SCRT, and independent verification of how they handle overlap and unresolved cases, are still open. [BMC command definition](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/UIE-and-SCRT-commands/EXCLUDE89-command/Adding-EXCLUDE89-commands-to-a-Model-Builder-Task/) · [BMC examples](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/UIE-and-SCRT-commands/EXCLUDE89-command/EXCLUDE89-command-examples/)

## Import BMC Model Builder commands

The Workbench can also read the documented BMC 26.4 **EXCLUDE89** Model Builder text form. Save the commands as UTF-8 and use `--exclude89-commands`. In the browser's full-analysis form, upload the same command file or paste its contents, then run with the same SMF and site model. Choose one of file or paste. A command can occupy one line or continue on consecutive lines with complete parameters, as in BMC's published examples. A blank line closes the current block. Start each command with `EXCLUDE89`. Parameter order and ASCII case do not matter. The displayed numbers are still Workbench calculations.

```text
EXCLUDE89 CPC=F123 IMAGE_ID=LPARA
                  PRODUCT_ID=5655-018
                  START=2025/01/10/10
                  RESUME=2025/01/10/11
                  ACTIVE=Y
```

The JSON model must provide explicit bindings in `exclude89_command_map`. This example uses fabricated bindings for the synthetic capture. They do not claim that the IBM product number is present in the synthetic 89-1 registration.

```json
{
  "exclude89_command_map": {
    "cpcs": {"01F123": "CPC-A", "01FE77": "CPC-B"},
    "lpars": {"CPC-A": {"LPARA": "DEMOA1", "LPARB": "DEMOA2"}},
    "products": {"5655-018": "DEMO-REGISTERED", "5697-WSZ": "DEMO-DECLARED"}
  }
}
```

- **CPC** uses a mapped full serial or a four-hex-digit suffix unique across the supplied full serials. Map full serials as ASCII alphanumeric strings with optional hyphens, ending in four hexadecimal digits. The importer does not derive serials from SMF or interpret a model CPC key as a serial.
- **IMAGE_ID** takes a comma-delimited LPAR list or `*ALL`, not SMF IDs. Bind native LPAR names to aliases under their model CPC. A directly named LPAR needs no mapping if its model name already matches the native name and is not explicitly renamed.
- **PRODUCT_ID** takes a comma-delimited list of explicitly mapped IBM numbers in `NNNN-XXX` form, or `*ALL`. The importer does not derive IBM numbers from the modeled product names or the registration stream. Distinct mapped IBM numbers can point to one modeled product.
- **START** and **RESUME** take `yyyy/mm/dd/hh` in the site clock. START is inclusive and RESUME exclusive. Unspecified LPAR or product selectors default to `*ALL`. **ACTIVE** defaults to `Y`. `N` keeps the rule for audit without applying it.

A run uses either a nonempty `exclude89` JSON array or the imported text, not both. Bad syntax, duplicate fields, unresolved bindings and ambiguous suffixes fail before a new report is published. Command errors identify the source line. The archive includes the uploaded bytes (or the pasted text as UTF-8 with browser-normalized line endings), the normalized JSON rules and their physical line ranges in `exclude89-import.json`, and input fingerprints in `input-digests.json`. **Data quality → Modeled EXCLUDE89** displays the source line ranges. A separate reductions replay can use the same command file and original site model with its own `--exclude89-commands` option.

```sh
python3 cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw \
  --model examples/exclude89-command-model.json --map examples/synthetic70-map.csv \
  --exclude89-commands examples/exclude89-commands.txt --out exclude89-command-report.zip
```

The imported example has the same capacity observations, activity and scoped decisions as the JSON example above. The Monthly Summary again moves DEMO-REGISTERED's observed CPC-A peak from 155 at 10:00 to 145 at 11:00. This is Model Builder text import, not native IBM SCRT `EXCLUDE`, a general JCL reader, or native numerical reconciliation. [BMC Model Builder syntax](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/UIE-and-SCRT-commands/EXCLUDE89-command/Adding-EXCLUDE89-commands-to-a-Model-Builder-Task/) · [Published examples](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/UIE-and-SCRT-commands/EXCLUDE89-command/EXCLUDE89-command-examples/)

## Audit an activity decision

Open **Product peak exclusion** in Start.html, or build the report directly.

```sh
python3 cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw \
  --map examples/synthetic70-map.csv --model examples/exclude89-model.json \
  --out activity.zip
```

In the extracted **summary.html**, choose CPC-A in **Capacity overview**, then select the site hour in **Hourly observations**. Under **Product activity and peak eligibility**, choose DEMO-REGISTERED. The table and selected-hour CSV cover all modeled LPARs on this CPC, independently of the chart's LPAR filter and the 250-row SMF preview.

* At 10:00 on January 10 both LPARs have a matching registration. DEMOA1 (100 MSU) matches EXCLUDE89 rule 1. Only DEMOA2 (55 MSU) contributes to the eligible candidate. At 11:00 the rule has ended and 80 + 65 gives the new peak of 145. Without the rule the peak was 155 at 10:00.
* At 08:00 DEMOA2 has full mapped recording with no matching registration. At 10:00 CPC-B likewise has a known inactive product and an eligible total of zero. Missing recording instead leaves activity unknown unless an accepted registration establishes presence. A match with only unreviewed flags stays unknown.
* Switch to DEMO-DECLARED. NO89 names DEMOA1, but resolving either membership or nonmembership requires mapped full-hour recording and an operator-confirmed complete extract. Withhold a recording and the declaration remains visible alongside unknown activity. Withhold a capacity sample instead and known activity survives. Either gap blocks the CPC/product candidate even for LPARs with complete evidence.
* A rule match alone does not establish that a contribution was withheld. **Data quality** lists the rules, effective hours and source lines for imported exclusions. **NO89 command scope** in Start.html demonstrates a declaration imported from command text.

The view covers automatic 89-1 and NO89 models. Manual activity CSVs retain their existing report. Check the recorded audit reason against **product-audit.csv** and the displayed SID/system and usage hour against **registrations.csv**. When several registrations qualify, the view references the first decisive row, with accepted flags taking precedence. Check raw LPAR samples in **intervals.csv** and candidate totals in **capacity.json**. Blank amounts can reflect missing evidence, inactivity or exclusion as indicated by the status. The view describes modeled peak scope, without interpreting 89-2 or establishing entitlement.
