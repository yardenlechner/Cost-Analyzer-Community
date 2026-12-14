# Set the format of the monthly report

Open **MLC Monthly Summary** in `summary.html` from a normal report ZIP, the hosted Workbench's full-analysis preview, or `Start.html`. Choose **Reporting format**. **Default (legacy)** keeps the original presentation. **English (United States)** (`en-US`) and **Français (France)** (`fr-FR`) change how the monthly view displays numbers, monetary amounts, dates and clock times. Labels in the page interface remain English. BMC 26.4 has an enterprise-wide reporting locale. This choice instead belongs to one local report view. [BMC reporting locale](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Customization-of-Cost-Management/Changing-the-reporting-locale/)

The selector keeps the usage month and CPC selection, and keeps the chart selection if it is still available. The selected reporting format is part of the monthly view's URL fragment, so a portable `summary.html` link can restore the scope and format on reload. Month identifiers such as `2024-02` remain unchanged. Returning to Default removes the locale parameter without changing those identifiers or CPCs.

- Monthly peaks, usage period bounds, imported-reduction comparisons, the distribution chart, and any included MVM or PricingPlex panels use the selected display format. The print view labels the format and keeps filters out of the PDF. Separate linked reports are unchanged.
- Site-local hours retain the original clock components, including the inclusive start and exclusive end of the calendar or BMC/SCRT period. The browser's time zone does not reinterpret them. When PricingPlex evidence supplies a verified equivalent UTC hour, it is labeled UTC separately. The locale choice does not resolve an ambiguous site clock or change what hours count toward a period.
- Displayed amounts retain their source digits and configured currency code, including site-defined codes such as `DEMO`. This includes applied base and tiered usage amounts when the selected cost table supplies them. The selector does not convert currency, change prices, or round decimal strings for display. The display does not enable prices when the report was built without them or fill charges withheld for lack of evidence.
- The summary CSV uses the same canonical decimal strings, times, identifiers, column labels, and selection as the default view. Selecting a format does not change those CSV bytes for the same scope. The separate [hourly chart CSV](MONTHLY-CHART-EXPORT.md) keeps exact canonical columns alongside distinct display columns that follow the chosen locale. Neither changes the underlying archives or imported data.

## Reproduce an exact priced example

```sh
python3 examples/make_monthly_locale_demo.py /tmp/locale-demo
python3 cost_analyzer.py /tmp/locale-demo/monthly-locale.rdw /tmp/locale-demo/monthly-locale89.rdw \
  --model /tmp/locale-demo/monthly-locale-model.json --map examples/synthetic70-map.csv \
  --show-prices --out /tmp/monthly-locale-report.zip
```

Select February 2024 and `CPC-A`. BMC/SCRT usage begins February 2 at midnight and ends March 2 at midnight, exclusive. The `FIXED` product peaks at 100.75 MSU on March 1 at 23:00 on the site clock. The exact modeled charge is `9007199254740993.125 DEMO`. In `en-US` the visible amount is `DEMO 9,007,199,254,740,993.125`, and the peak time is `03/01/2024 11:00:00 PM site local`. In `fr-FR` the amount is `9 007 199 254 740 993,125 DEMO`, and the peak time is `01/03/2024 23:00:00 site local`. The CSV preserves `9007199254740993.125` and `2024-03-01 23:00:00`. This tests formatting of a supplied scenario tariff, not vendor billing or locale parity with a BMC installation. [CLI/Chromium acceptance](test_monthly_locale.py) · [Actual browser downloads and PDF](tests/monthly-locale-browser.cjs)
