# Import Model Builder LPAR container declarations

BMC enters a `CONTAINER` command in the SCRT Commands field of a Model Builder task and rebuilds the relevant usage month. This Workbench accepts that command to audit a site's declared whole-LPAR members. It does not observe container use from a declaration, infer tenant Report Class activity, establish eligibility or calculate a reduction or price. Any separately supplied reduction stays under its ordinary evidence and coverage rules. This is not native SCRT or BMC command execution. [BMC 26.4 specifying LPAR containers](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Managing-Container-Pricing/Specifying-LPAR-containers-in-Cost-Management/)

```text
CONTAINER CPC=2827-2AB37,IMAGE_ID=(LPAR1,LPAR2),ID=Demo-Solution-A
CONTAINER CPC=2817-5CD17,IMAGE_ID=LPARB,ID=Demo-Solution-B
```

The CPC uses the four-digit CPU type and last five serial characters, not a serial suffix alone. An image can be a scalar or a parenthesized list with at least one name. Fields are comma-separated and may continue on contiguous physical lines, including a list split across lines. Blanks between commands and an optional UTF-8 BOM are accepted. Keywords and native machine and image names normalize to uppercase. The solution ID is an opaque letters/digits/hyphen token and retains its exact case. It is not looked up as a product, checked against an IBM agreement, or normalized to a different ID.

## Bind the site identities

A model may specify a dedicated map:

```json
"container_command_map": {
  "cpcs": {
    "2827-2AB37": "CPC-A"
  },
  "lpars": {
    "CPC-A": {"LPAR1": "DEMOA1", "LPAR2": "DEMOA2"}
  }
}
```

Without a dedicated map, compatible explicit `no89_command_map` and `exclude89_command_map` entries can supply these bindings. The example model reuses both. If a dedicated map and active command maps supply matching identities, they must agree. A type-qualified longer serial may supply the last-five binding. A longer serial and the typed short spelling may corroborate the same modeled CPC. Two distinct longer serials with the same type and last five, or any conflicting target, are rejected. The same suffix on two different CPU types is not a collision.

Bind each native IMAGE_ID explicitly under its mapped CPC, even if the native and modeled names happen to be the same. A known model label, SID or image on another CPC is not a substitute. These are the operator's configured bindings, not machine identity checked against the uploaded SMF. A modeled CPC/LPAR can be declared only once in a task input, even for the same solution. The same solution ID can span disjoint members or CPCs without being treated as proof of license scope.

## Run or replay

```sh
python cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw \
  --model examples/container-command-model.json --map examples/synthetic70-map.csv \
  --container-commands examples/container-mixed-commands.txt --out container-report.zip
```

In the hosted Workbench, upload the same Model Builder task text under **Full analysis**. Open **LPAR container declarations** from Capacity. The audit shows the normalized typed CPC, mapped serial, native image, model CPC/LPAR, solution ID and original source line range. It works with prices hidden. The portable demo shows the same declaration members alongside the existing NO89 fixture.

A task input must include at least one `CONTAINER`. It can also contain the supported `UPDATE CONTAINER`, `NO89` and `EXCLUDE89` directives. NO89 and EXCLUDE89 keep their ordinary behavior and physical source lines. You can instead supply them in their own inputs. Don't supply any directive in both places. Manual product activity is incompatible with NO89 regardless of which file contains it. Wildcards, comments, `IGNORE CONTAINER` and other task directives are not implemented. Invalid input leaves the previous archive intact. The local Model Catalog builder accepts the same arguments and retains its last valid publication when a task fails.

`container-input.txt` is the exact task text for replay, including BOM, line breaks and any accompanying directives. `container-commands.txt` is the normalized replay of whole-LPAR declarations and explicit solution names, without legacy commands. Supply the same NO89 and EXCLUDE89 inputs separately to reproduce their effects. Only the raw original reproduces the original line audit. The audit and `input-digests.json` record SHA-256 fingerprints for the two files. Reuse the same model, capture and other inputs for full report reproduction. Use `container-declarations.csv` and `container-declarations.json` to inspect the same scopes outside the Workbench.

The synthetic mixed example declares LPAR1 and LPAR2 on CPC-A and LPARB on CPC-B, mapped to DEMOA1, DEMOA2 and DEMOB1. With the accompanying NO89 and EXCLUDE89 applied, raw CPC-A peak remains 155 MSU and its separately priced, measured product peak remains 145 MSU with or without the container declarations. A test supplies an independent 7-MSU Container reduction and verifies it is unchanged. This is declaration and replay evidence, not native price parity. [CLI acceptance](test_container_commands.py) · [Hosted upload and download acceptance](tests/container-declarations-hosted.cjs)

## Set or change a solution display name

Add this line to the same task text as the solution's whole-LPAR declaration. It can go before or after the membership. [BMC Model Builder CONTAINER commands](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/UIE-and-SCRT-commands/Adding-Container-commands-to-Model-Builder-Tasks/)

```text
UPDATE CONTAINER,ID=Demo-Solution-A,SET_NAME="Online, Central"
UPDATE CONTAINER,ID=Demo-Solution-B,SET_NAME="Online, Central"
```

The Workbench accepts one update per exact, case-sensitive ID in each build. The quoted name must be nonempty printable ASCII on one physical line, with no padding or embedded double quotes. Internal spaces, case and commas are preserved. The cited BMC page does not specify a maximum name length. If an already mapped collocated member shares the same exact solution ID, it displays the same validated name. This import doesn't emulate BMC's automatic abbreviated name when `SET_NAME` is absent, doesn't accept an update for a solution known only through a collocated mapping, and doesn't make updates persistent across different inputs.

To reproduce the portable example, use `--container-commands examples/container-names-commands.txt --no89-commands examples/no89-commands.txt` in place of the mixed input in the command above. Both IDs display **Online, Central**, but keep separate memberships of two and one partition. To rename only solution B, replace its `SET_NAME` in the downloaded normalized file or original task text and run the same inputs again. Do not append another update for the same ID. The declarations audit shows the name, exact ID and update source lines. If enabled, Monthly Container detail at the peak and Monthly Container activity maxima show the same label beside the ID. These names are display metadata in exports and reports, and don't affect membership, observed R4HA, supplied reductions or pricing.
