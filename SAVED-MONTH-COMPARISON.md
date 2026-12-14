# Compare saved catalog usage months

Generate one offline HTML report from published snapshots of one catalog model. Choose the reference month, compared month, and CPC or product in the report. The view shows usage bounds, explicit billing labels, raw first and second distinct peak values, every tied occurrence, coverage, and the saved archive SHA-256. The change is compared minus reference in MSU.

```sh
python -B model_catalog.py --db reports.sqlite compare site comparison.html
```

The default offers every saved usage month for that model. Repeat `--month YYYY-MM` to limit the selection before sharing the result locally. The file contains the selected summaries, their scope checks and provenance, and eligible LPAR measurements at **every first-peak hour** for all included scopes. A flat series can tie across the entire month. Review those measurements before sharing. Input paths, registrations, jobs, physical serial numbers and scenario prices remain in the catalog reports. The exported file is owner-readable and contains no network dependencies.

## Inspect a first peak

Follow **Compare LPARs by hour** in the first peak row. The two menus start at the earliest observed maxima and can be changed independently. Selecting another scope or month resets both hours. Each value is mean RMF 70-1 LAC in MSU for the selected hour. The CPC view includes all modeled LPARs. The product view distinguishes eligible measurements (including zero), known inactivity and active LPARs withheld by EXCLUDE89. Missing evidence stays unavailable.

The table uses the same monthly checks as the summary. It also requires the two selected hours to share a nonempty eligible roster and the same withheld LPARs. A changed roster identifies who joined or left and suppresses **all** individual changes. Even if both months have the same set of rosters across tied peaks, a particular pair can differ. The measurements must sum exactly to each saved peak before changes appear. The export rejects contradictory saved hourly measurements or known activity. These raw observations cannot establish why a workload or bill changed. For ranks and CSV within one archive see [Monthly contributors](MONTHLY-PEAK-CONTRIBUTORS.md).

## When the report calculates a change

- Both published records must contain their requested usage month, and the saved first and second peak levels and coverage must agree with the capacity grid. Each archive SHA-256 and its cataloged input and attachment evidence are checked. A corrupt archive, incompatible saved schema, or publication change during generation leaves any existing comparison intact. Regenerate the file after a successful build or [late-input publication](MODEL-LATE-INPUTS.md).
- The usage-period policy must match. Calendar months start on day one and BMC months start on day two. Billing labels are display-only. Each selected scope needs complete coverage. Fully and partially excluded hours are counted separately. The sets of active LPARs withheld by full and partial exclusions must match across months. Repetition counts can differ with month length. The modeled CPC roster, eligible product cohorts and eligible LPAR rosters at compared peak occurrences must agree. The product comparison follows the saved EXCLUDE89 policy and standalone MVM version scope. The second distinct change requires a second level on both sides and matching rosters at its ties.
- Native CPC and LPAR relationships must corroborate the same selected aliases. Saved multi-month reports can supply this evidence directly. For a model built one month at a time, use `--monthly-evidence-readiness` when building each catalog report. Both archives must corroborate the native machine, partition name and partition number. Legacy readiness archives that lack the partition number can still show saved peaks. Rebuild those months with current Workbench and monthly evidence readiness to enable a supported delta.
- Every expected LPAR-hour must have a corroborated fixed site UTC offset. Both months must use that same offset. A change across an unknown reporting timezone, an observed offset change or an ambiguous daylight-saving hour requires a common, unambiguous clock basis before the report can calculate a change.

## Reproduce the BMC day-two comparison

```sh
python -B examples/make_monthly_peak_contributors_demo.py /tmp/saved-months
python -B model_catalog.py --db /tmp/saved-months/catalog.sqlite build site 2024-01 \
  /tmp/saved-months/contributors-capture.rdw --model /tmp/saved-months/contributors-model.json \
  --map /tmp/saved-months/contributors-map.csv --activity /tmp/saved-months/contributors-activity.csv
python -B model_catalog.py --db /tmp/saved-months/catalog.sqlite build site 2024-02 \
  /tmp/saved-months/contributors-capture.rdw --model /tmp/saved-months/contributors-model.json \
  --map /tmp/saved-months/contributors-map.csv --activity /tmp/saved-months/contributors-activity.csv
python -B model_catalog.py --db /tmp/saved-months/catalog.sqlite compare site /tmp/saved-months/compare.html
```

Open `compare.html` and select `CPC-A · DEMO-PRODUCT`. January has 744 rankable hours from January 2 through February 2 exclusive and peaks at 100 MSU on February 1 at both 22:00 and 23:00. February has 696 rankable hours through March 2 exclusive and peaks at 120 MSU on February 2 at 00:00 and March 1 at 23:00. The comparison shows **+20 MSU**, with April and May billing labels. `CPC-B · All LPARs` gives **+9 MSU**. `DEMO-CHANGED-SCOPE` has a changed eligible LPAR roster and displays both observations with the change withheld.

Follow **Compare LPARs by hour** for DEMO-PRODUCT. ALPHA moves from 70.5 to 40 (−30.5 MSU), BETA from 29.5 to 80 (+50.5), and SPARE stays at measured zero. Choose the second occurrence on both sides to see ALPHA at 60 both times and BETA rising from 40 to 60. In DEMO-CHANGED-SCOPE, SPARE joins at zero after being inactive. Reverse the months to see it leave.

The same comparison becomes available after both missing periods are recovered with the late-input fixture. The test uses the ordinary catalog CLI and checks the new saved digests and recovered coverage. Additional fixtures cover partial sampling, mixed or changed UTC offsets, native machine conflicts, different usage policies and stale catalog evidence. These results verify local snapshot arithmetic and provenance on synthetic inputs. [CLI acceptance](test_saved_month_comparison.py) · [Offline Chromium acceptance](tests/saved-month-comparison.cjs)

## Download a peak selection

Choose a product and follow **Compare LPARs by hour**. Set both hours, then choose **Download WLM selection** or **Download Job/STC selection**. Both require compatible first peaks and LPAR evidence. Job/STC also requires at least four hours between endpoints because each trailing window includes the selected hour and the preceding three. WLM can inspect overlapping windows.

The JSON contains only the schema, CPC, product, two usage months and their exact site-local hours in the direction shown. It contains no job identities, prices or archive hashes. Keep the saved comparison for provenance. The selection cannot verify that you reused the same inputs.

For a local replay, use the [WLM fixture](MONTHLY-WLM-CONTRIBUTORS.md#reproduce-the-hand-oracle) or the [Job/STC fixture](MONTHLY-JOB-PEAK-COMPARISON.md#reproduce-the-hand-check) in separate directories. Build and compare both months as above using the corresponding capture (`monthly-wlm-capture.rdw` for WLM) and matching model, map and activity. In the fixture's `cost_analyzer.py` command, replace the example JSON path with your download. Keep `--peak-jobs` for Job/STC. The engine checks the selected peaks again and evaluates the original SMF records.

For CPC-A / DEMO-PRODUCT, download WLM with the earliest hours, then select both 23:00 ties and repeat. January BATCH changes from 120 to 84 GP seconds while the raw peak remains 100 MSU. For Job/STC the earliest pair overlaps. With both 23:00 ties ALPHA reports 164 and 78 combined timer seconds.
