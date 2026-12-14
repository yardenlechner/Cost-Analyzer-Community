# Modeled MVM family and version MSU

Open the normal report's **MLC Monthly Summary** and choose a usage month and CPCs. The **Modeled MVM family and version MSU** panel shows the configured families and their version products for the selected, opted-in CPC/month combinations. The effective-configuration panel shows the selected local bounds, each selected CPC's opt-in status, and the declared versions of every family, even when the selection is not opted in. The browser CSV exports the visible scope. The archive's `mvm-monthly.csv` contains the same records across all modeled, opted-in scopes. Each record includes the usage bounds, independent billing label (when provided), and exact configured version roster as a JSON array. `mvm-monthly.json` preserves the original hour status and partition contributions and lists configuration even for windows outside the capture.

This is **MSU evidence only**. The report does not estimate an MVM family charge, infer contract entitlement, replace SVC, or implement CMP. The existing standalone product and coincident CPC utilization series remain available for evidence. Ordinary scenario prices in the Monthly Summary are withheld for participating versions on opted-in CPC/month combinations, along with totals that depend on those figures. The Capacity Overview and archive also withhold standalone period charges and their price deltas when their CPC/group and report period overlap a configured MVM scope for that product. The captured-GP planning comparison likewise withholds the version price for affected CPC/usage months, including when choosing an alternative tariff table. This does not provide an MVM family charge.

For an explicitly scheduled PricingPlex, the [MVM family scope](PRICING-PLEX.md#add-a-coincident-mvm-family-scope) reuses these hourly CPC family values to compare the coincident peak across members. It does not add independent CPC maxima or assign a family charge.

## Model opt-in

Add an `mvm` object to the regular JSON model. Without it there is no MVM panel, archive JSON, or change to existing prices.

```json
{
  "mvm": {
    "families": {
      "DEMO FAMILY": ["DEMO-REGISTERED", "DEMO-DECLARED"]
    },
    "cpc_months": {
      "CPC-A": ["2025-01"]
    }
  }
}
```

Family members are exact keys already configured under `products`. Each family needs at least two distinct version products, and a version product may belong to only one family. Use direct 89-1 rules, explicit NO89 declarations or the existing manual activity input to define each version. A direct 89-1 registration identified by the same owner, product ID and accepted flag cannot activate two modeled versions of a family. The model still must establish that the version keys describe the products intended for reporting.

Applicability lists use the same site-local usage labels as Monthly Summary. Calendar is the default. With `"usage_period":"bmc"`, each usage month starts on the second and includes the first day of the following month. By default each family has the same members for every opted-in CPC and usage month. Use `version_months` to specify changes explicitly. Billing labels and product activity never determine the roster. A CPC not opted in for the selected period does not produce a numerical row, not even zero. A declared month outside the modeled capture is visible in the configuration metadata but does not create an observed result. [Usage-period configuration and example](USAGE-PERIOD.md)

## Change versions by usage month

Open **MVM version history** in `Start.html`, choose **MLC Monthly Summary** and switch between January and February. The [example model](examples/mvm-version-history-model.json) uses this configuration.

```json
{
  "usage_period": "bmc",
  "mvm": {
    "families": {"Demo Versions": ["DEMO-REGISTERED", "DEMO-V2", "DEMO-DECLARED"]},
    "cpc_months": {"CPC-A": ["2025-01", "2025-02"], "CPC-B": ["2025-01", "2025-02"]},
    "version_months": {
      "Demo Versions": {
        "2025-01": ["DEMO-REGISTERED", "DEMO-V2"],
        "2025-02": ["DEMO-REGISTERED", "DEMO-DECLARED"]
      }
    }
  }
}
```

For each family in `version_months`, supply a complete list of participating versions for every month in the union of `cpc_months`. The same list applies to all opted-in CPCs that month. A single remaining version is allowed. Missing or extra months, unknown families, empty lists, duplicate keys and repeated or undeclared versions are rejected. Omit families whose membership stays fixed. Each dated family retains its full declaration in `configuration.families` in the archive JSON. The month’s `families` field and the CSV's **Configured family versions (JSON)** show the members used for that month. An out-of-scope product still has ordinary product evidence and can use its own scenario tariff when otherwise eligible.

```sh
python3 cost_analyzer.py examples/pricingplex-mvm-70.rdw examples/pricingplex-mvm-89.rdw \
  --model examples/mvm-version-history-model.json --map examples/synthetic70-map.csv --out history.zip
python3 -m unittest test_mvm_version_history
COST_ANALYZER_MVM_CHROMIUM=/usr/bin/chromium node tests/pricingplex-mvm-hosted.cjs
```

At 22:00 on February 1, BMC January still includes DEMO-V2. DEMOA1 contributes 100 once even though both versions use it. DEMOA2 adds 55, giving CPC-A 155 MSU. CPC-B simultaneously contributes 100 for a PricingPlex peak of **255 MSU**. The separate CPC maxima sum to 285.

At midnight on February 2, DEMO-DECLARED replaces DEMO-V2 and CPC-B leaves the plex independently. CPC-B still has MVM rows. At 02:00 DEMOA2 runs only DEMO-V2, so CPC-A contributes 100. Its new peak is **145 at 03:00**. The [fixed-roster example](PRICING-PLEX.md#reproduce-the-family-peak) retains 155 at 02:00. With calendar months all eight hours use February’s roster, while the CPC schedule still changes at midnight. The calendar plex high is 200 at both 20:00 and 21:00 on February 1.

## Hourly and monthly arithmetic

- Each version uses the existing version product's active, eligible LPARs and their ordinary fixed-grid hourly mean `SMF70LAC`. Modeled EXCLUDE89 applies to each version before taking the family union. An LPAR excluded for one version can still contribute through another eligible version.
- A family uses the union of eligible LPARs **for the same hour on the same CPC**. The same LPAR contributes once even if multiple versions run on it. Family and version rows overlap and are not additive. Peaks are ranked independently from their own hourly series, retaining every occurrence of the first and second distinct values.
- A known inactive hour is a rankable zero. A version marked fully excluded by EXCLUDE89 is not ranked. When no version remains active and at least one is fully excluded, the family hour is also excluded rather than zero. Existing complete-CPC-hour and product activity requirements remain in force. A missing capacity hour or unresolved activity for any participating version withholds the family result. The table distinguishes those from out-of-model hours and identifies how many hours of the full usage period could be ranked. A peak on incomplete evidence is an observed value, not a certified whole-month maximum.

The report structure follows the BMC distinction between family and version CPC peaks. The IBM SCRT guide provides an independent definition of concurrent measurement across the LPARs on which any version of a family is running. Neither source provides a licensed report from the synthetic model here. [BMC MVM overview](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Managing-Multiple-Version-Measurement-pricing/Overview-of-Cost-Management-support-for-MVM/) · [BMC MVM setup and usage-month cadence](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Managing-Multiple-Version-Measurement-pricing/Setting-up-Cost-Management-to-support-MVM/) · [IBM SCRT 30.1 guide, Multiple Version Measurement](https://www.ibm.com/docs/en/SSLTBW_3.1.0/pdf/scrt-30-1-0.pdf)

## Reproduce the evidence

```sh
python3 cost_analyzer.py examples/synthetic70.rdw examples/evidence89.rdw --model examples/mvm-model.json --map examples/synthetic70-map.csv --out mvm.zip
python3 -m unittest -v test_mvm_monthly
```

At 10:00 local on CPC-A, the synthetic DEMO-REGISTERED version uses DEMOA1 at 100 and DEMOA2 at 55 MSU. DEMO-DECLARED also uses DEMOA1 at 100. The family value is **155**, not the additive **255**. A separate fixture puts both versions on different LPARs at the same hour and checks family first and second ties independently from both version peaks. The tests also cover identical MVM output for a BMC EXCLUDE89 command import and its equivalent inline model rule. The command reduces DEMO-REGISTERED to 55 at 10:00, while the eligible DEMO-DECLARED version keeps DEMOA1 in the 155-MSU family union. Additional cases check missing capacity, unresolved activity, inactive zero, a calendar month boundary, unaffected tariffs, and a Chromium report/CSV scope change when `COST_ANALYZER_TEST_BROWSER` is configured. These fixtures are synthetic. A same-input full-period IBM and BMC family/version report, complete licensing evidence and contract data are still needed to verify numerical and commercial parity.

## Audit the BMC boundary

Open **MVM usage-period scope** in `Start.html`, then open **MLC Monthly Summary**, or build the dual-CPC fixture. It combines the standard `mvm-model.json` family roster with the existing usage-period boundary binary generator.

```sh
python3 examples/make_usage_period_demo.py /tmp/mvm-usage-period --mvm-audit
python3 cost_analyzer.py /tmp/mvm-usage-period/usage-period70.rdw /tmp/mvm-usage-period/usage-period89.rdw \
  --model /tmp/mvm-usage-period/usage-period-model.json --map examples/synthetic70-map.csv \
  --out /tmp/mvm-usage-period/report.zip
python3 -m unittest -v test_mvm_usage_scope
```

| CPC / selection | Expected coverage | Observed family levels | Version and configuration checks |
|---|---:|---|---|
| CPC-A · BMC 2024-01 | 744 hours | 250 at Feb 1 20:00 and 155 at 23:00 | At 23:00, version values 155 and 100 share DEMOA1. The family stays 155. One capacity hour is missing and one activity hour is unresolved. |
| CPC-A · BMC 2024-02 | 696 hours | 145 at Feb 2 00:00 and 100 at 01:00 | At 00:00, version values 145 and 80 again share DEMOA1. The fully excluded registered version at 01:00 is not a zero. |
| CPC-B · BMC 2024-01 | 744 hours in the selected window | No MVM row | Not opted in. The bounds and declared version roster are still visible, with the CSV button disabled for an empty MVM selection. |
| CPC-B · BMC 2024-02 | 696 hours | 90 at Feb 2 00:00 and observed 0 at 01:00 | Opted in. The declared version has two tied inactive zero hours. |
| CPC-A · calendar 2024-02 | 696 hours | 250 and 155, both Feb 1 | Both dates fall in the same February period. The registered version ranks 155 on Feb 1 before 145 on Feb 2. Omitting `usage_period` gives the same calendar rows. |

BMC usage month January starts January 2 at 00:00 and ends before February 2 at 00:00. Its explicitly configured billing label 2024-04 is independent. February starts at that boundary and ends before March 2 at 00:00 without a supplied billing label. This fixture tests the existing basis, peak arithmetic, and the new scope and export audit. It is not a comparison against BMC charges or a same-input native report.

To verify the native CSV download from both the hosted upload preview and the portable demo, run the optional Chromium check with Playwright available to Node. Point it at a system Chromium executable if a Playwright-managed browser is not installed.

```sh
COST_ANALYZER_MVM_CHROMIUM=/usr/bin/chromium node tests/mvm-hosted.cjs
```
