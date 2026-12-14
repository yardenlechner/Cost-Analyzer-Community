# Annual TFP Production plan

Open **TFP Production plan** from the Capacity & workloads report to compare baseline and modeled consumption for one declared Production solution over 12 consecutive site-local usage months. Use the report ZIP from the normal CLI or upload the capture, model JSON and SID map in the hosted Workbench's full report workflow. The comparison uses the same consumption series and annual terms for both sides. It does not change the billing-month contract ledger, the TFP monthly report or the original series. Start.html also includes a synthetic example.

## What to supply

Add `tfp_production_plan` to a model that already declares solutions under [`tfp_usage`](TFP-MONTHLY.md). Run `examples/make_tfp_plan_demo.py` below for a complete model. The example's plan settings include:

```json
{
  "solution_id": "PRD",
  "unit": "MSU",
  "usage_period": "bmc",
  "first_usage_month": "2024-10",
  "scale_forecast_percent": {"2025-01": "150", "2025-02": "125.5"},
  "annual_terms": {
    "solution_id": "PRD",
    "usage_period": "bmc",
    "first_usage_month": "2024-10",
    "end_usage_month_exclusive": "2025-10",
    "unit": "MSU",
    "entitlement_msu": "125",
    "pricing": {"currency": "USD", "overage_per_msu": "2.40"}
  }
}
```

Add a `months` array to that plan with exactly 12 ordered rows, one for each successive usage-month label. These are usage months, not billing months. The explicit basis must match the model. Calendar months run first to first. BMC usage months run second to second. In the example the actual period starts October 2, 2024 and ends just before October 2, 2025.

| Month row form | Interpretation |
|---|---|
| `{"usage_month":"2024-10","state":"observed","consumed_msu":"0"}` | Operator attests the quantity is a full observed month for the selected solution. Zero is known. Workbench does not verify operator-supplied observations against the capture. |
| `{"usage_month":"2025-01","state":"observed","source":"tfp-monthly"}` | Use the in-run Workbench monthly GP consumption estimate for this solution. If the complete month is unavailable or the solution has no assigned LPARs that month, the plan shows missing and does not use a known subtotal. |
| `{"usage_month":"2025-02","state":"forecast","consumed_msu":"10"}` | An operator supplies the baseline forecast for this month. Workbench does not extrapolate or fill gaps. |
| `{"usage_month":"2025-03","state":"missing"}` | No supported quantity. Leave the numeric cells empty. |

Quantities, scale percentages, and prices are nonnegative decimal strings without signs, digit separators, or exponents. Values are calculated exactly. When a capture introduces a repeating decimal, the report and exports use an exact fraction such as `1/7`. The optional forecast-scale mapping only accepts forecast months. An absent key or 100 means no change, 150 increases the month by half, and 0 models no consumption in that month. Observed and missing months cannot be changed. Annual consumption and change require all 12 known months on both sides. When any month is missing, known-month subtotals are shown separately and annual figures stay unavailable.

The optional annual terms must identify the same solution, MSU unit, usage basis and exact 12-month period. A partial or different period does not qualify. Set `entitlement_msu` to the site's explicitly supplied annual quantity. Do not substitute a DevTest threshold or the legacy billing-month projection for that quantity. When entitlement is applicable and the series is complete, the report shows each side's annual consumption minus entitlement. With explicit pricing in the matching terms and **Include prices** / `--show-prices` enabled, the model applies this rule on each side:

```text
illustrative annual overage = max(0, annual consumption − annual entitlement) × overage per MSU
```

The overage change is modeled minus baseline. No monthly charges, base fees, tiers, rollover, rounding policy or other contract provisions are inferred. DevTest R4HA is a rolling rate in MSU/h, not an additive MSU quantity. Neither DevTest nor unassigned LPARs contribute to this plan. This is a scenario comparison for a supplied series, not BMC's statistical projection, an IBM licensed meter, job/STC attribution, or vendor billing. Real forecast and billing parity require matching site inputs and vendor outputs. [BMC 26.4 TFP Planning](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Developing-cost-reduction-plans/TFP-Planning-tool-overview/)

### Annual balance

Above the annual comparison, the plan subtracts the uninterrupted observations at the start of the year from the full annual entitlement. A negative balance means observed consumption already exceeds entitlement. With no initial observations the starting balance is the full entitlement. A missing month leaves this balance intact and withholds totals for the remainder. For a complete plan, later observations appear separately from forecast quantities. The through-month selector below changes only the allocation comparison. The JSON `remaining` object records this same split.

### First crossing

Read the first usage month when cumulative consumption strictly exceeds the full annual entitlement on each side. At 125 MSU the example baseline stays within entitlement. The modeled forecast crosses in September 2025, rising from 118.55 to 128.55 MSU. A crossing in an observed month also flags any earlier forecast included in its total. The first missing month stops the comparison, preserving an earlier crossing. The JSON `first_crossing` object records each outcome. Monthly totals cannot establish a day of crossing or a monthly charge.

### Distribute the annual entitlement

For an applicable annual entitlement, **Monthly entitlement allocation** shows the share and allocated MSU for each dated usage month. The default is 8%, 8%, and 9% for each consecutive three-month block, starting with the first usage month of the plan, not necessarily January. For 1,200 MSU starting in October 2024, October through December receive 96, 96, and 108 MSU, and the same sequence starts again in January 2025. The BMC December usage window ends just before January 2. [BMC 26.4 TFP configuration and distribution periods](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Managing-TFP-configurations/Using-the-Manage-TFP-Configurations-tool/)

To override the default, add `monthly_entitlement_percent` inside `annual_terms`. Supply a list of 12 nonnegative decimal strings in the same order as the plan's months. The values must sum to exactly 100. For example, `["10.125", "0", "89.875", "0", "0", "0", "0", "0", "0", "0", "0", "0"]` allocates 12.65625 MSU to October, zero to November, and 112.34375 MSU to December from the supplied 125 MSU. Each allocation is `entitlement_msu × share ÷ 100`, without rounding.

These allocations are not consumption, monthly charges, or monthly overage. They remain visible when consumption for a month is missing. They are unavailable without an applicable annual entitlement, and they do not affect the illustrative annual overage, the TFP monthly solution usage report, or the billing-month ledger.

The archives contain `tfp-production-plan.html`, `tfp-production-plan.csv` with 12 months, and `tfp-production-plan.json` with the same months and the annual comparison. The HTML includes the monthly CSV download. Monthly rows add `entitlement_percent` and `allocated_entitlement_msu`, with empty cells in CSV and `null` in JSON when no entitlement applies. The JSON annual section also identifies the distribution source as `default`, `supplied`, or `null`. The existing price setting affects the entire report. Without it, the plan contains quantities but no price inputs or monetary outputs. Leave out `tfp_production_plan` to omit the plan entirely.

### Compare observed usage through a selected month

In **Cumulative Production entitlement comparison**, select **Through usage month** to compare the same prefix of the plan on both sides. The prefix begins at the first usage month and includes the selected month through its site-local, exclusive end. For the example BMC plan, December 2024 includes January 1, 2025 and ends just before January 2. The selection does not change the underlying Production series or annual scenario. It defaults to the latest observed usage month (or the first month when none are observed). To save another default in an ordinary CLI or hosted run, set `as_of_usage_month` to one of the plan's 12 usage-month labels. Changing the selector in an already generated report does not edit the model.

- **Observed Production usage** sums one quantity in MSU per month only when every month in the selected prefix is observed. Operator-supplied observations and complete capture estimates retain their monthly sources. Neither a forecast, even one scaled to zero, nor a partial capture becomes an observation. A forecast or missing month anywhere in the prefix withholds the observed total and difference, including when a later month is observed.
- **Allocated entitlement** sums only the corresponding dated monthly allocations under the applicable annual rule. It can remain known when usage is unavailable. No entitlement, or annual terms with the wrong scope or window, leaves the allocation unavailable. A supplied zero entitlement, zero monthly share and zero observed usage remain numeric zeros.
- **Observed minus allocated entitlement** is calculated only when both totals are known. A negative quantity is below the allocation. This is an MSU comparison for the selected Production solution, with no DevTest MSU/h, annual forecast mixing or proposed charge.

The default example shows **31 MSU observed and 31.25 MSU allocated (−0.25 MSU)** through December 2024. Through January 2025, allocation is **41.25 MSU**, but the plan supplies a forecast for January, so both the observed total and difference are blank. The existing annual baseline and modeled forecast remain visible as their own calculation.

The report JSON adds `cumulative` with the initial `default_through_usage_month` and all 12 dated `rows`. The separate `tfp-production-cumulative.csv` includes each checkpoint, selected-prefix coverage diagnostics, entitlement status and exact values. Its HTML download contains those same 12 rows regardless of the current selector. The prior monthly CSV schema, annual figures and billing and monthly usage reports are unchanged.

## Reproduce the hand check

```sh
python examples/make_tfp_plan_demo.py /tmp/tfp-plan-fixture
python cost_analyzer.py /tmp/tfp-plan-fixture/tfp-usage.rdw \
  --model /tmp/tfp-plan-fixture/tfp-plan.json --map /tmp/tfp-plan-fixture/tfp-usage.csv \
  --show-prices --out /tmp/tfp-plan-fixture/report.zip
python -m unittest test_tfp_production_plan
```

The October–December observed inputs are **0 + 10.125 + 20.875 = 31 MSU**. The nine 10-MSU forecast months give **121 MSU** baseline. January scales to **15** and February to **12.55**, so modeled consumption is **128.55 MSU**, up **7.55**. Entitlement **125 MSU** puts the baseline **4 MSU below** and the plan **3.55 MSU above**. At **2.40 USD/MSU**, the illustrative overage goes from **0** to **8.52 USD**. An absent or 100% scale gives **121 MSU** on both sides and zero change. If the terms end in September 2025 instead of October, they do not cover the plan year and no charge appears.

To reproduce the 96/96/108 allocation with the same fixture, change `annual_terms.entitlement_msu` in the generated plan to `"1200"` and rerun the CLI. Leave `monthly_entitlement_percent` out to use the default. This changes the entitlement, not the observed or forecast usage. The CLI acceptance also verifies the exact custom example above and rejects shares whose sum differs from 100 even by less than ordinary floating-point precision.

The plan's example quantities are invented and separate from the [existing T01 binary fixture](TFP-MONTHLY.md). To test incomplete capture, rerun the generator with `--partial`. This requests the January capture estimate instead of supplying its forecast. January's 48 known Production MSU are not a complete month. The known subtotals are **111 MSU** and **113.55 MSU** but neither annual total nor any overage is available. The fixture's 38 MSU/h DevTest peak and 8 unassigned MSU do not affect either Production plan. The unit suite also checks an explicit missing row, price opt-out, exact fractions, and unchanged T01 and billing ledger outputs.

## Forecast resets

Open **Restore one forecast month to baseline** below the monthly plan.
Each row starts from the same modeled year and replaces one forecast with its original MSU.
January alone brings 128.55 to 123.55 MSU and the illustrative overage from USD 8.52 to zero.
February alone gives 126 MSU and USD 2.40. These alternatives overlap and cannot be added.
An incomplete year leaves `forecast_resets` empty in JSON. Without matched entitlement
only consumption is known. Charges require visible, applicable pricing.

## Forecast limits

Open **Find a forecast limit within annual entitlement** and select a forecast month.
Subtract the other eleven modeled months from annual entitlement to find the maximum
consumption for that month. January allows 125 − 113.55 = 11.45 MSU and February
allows 125 − 116 = 9 MSU. Each choice is independent. At 113.55 MSU entitlement,
only zero fits in January. At 110 MSU even zero fails (`feasible: false`, `maximum_msu: null`).
Missing usage or unmatched entitlement leaves `forecast_limits` empty. Selecting a month
does not modify the plan or the monthly entitlement distribution.

## Local forecast experiment

Open **Try different forecast percentages** below the monthly plan. Each field starts
at the modeled percentage, or 100 if no change was supplied. Enter a nonnegative decimal
of up to 128 characters. Each percentage scales that month's baseline, so edits combine
across months without compounding. Only forecast months have fields.

Set January 2025 to 115 and February to 125.5. The experimental year totals 125.05 MSU,
0.05 above entitlement, for an illustrative USD 0.12. Changing January to 114.5 gives
exactly 125 MSU and zero overage. **Reset to modeled percentages** restores 128.55 MSU
and USD 8.52. Changes stay in this page and leave the original report and downloads
intact. No SMF replay is needed.

Missing usage blocks the experiment. Unmatched entitlement allows a usage total only.
The report includes the exact annual unit rate (`annual.overage_per_msu`) only when
the annual overage is available with prices shown.
