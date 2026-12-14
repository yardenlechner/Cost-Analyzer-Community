# Recover saved usage months after a late SMF arrival

Use the local model catalog when an operator receives a missing span of capture for an already published model. The recovery process rebuilds the ordinary Workbench report and switches all affected saved-month pointers together. The reviewed span is half-open and uses the same site-local clock as the model. A span that crosses a usage-period edge selects the saved month on either side.

Prepare a plan using the complete set of files for the replacement build. Supply existing capture portions together with the new portion, and keep the same model and auxiliary inputs as the saved reports. The plan records the exact SHA-256 of each file, the current archive for each affected month, and any registered reduction attachment. Examine the plan before publication.

```sh
python -B model_catalog.py --db reports.sqlite late-inputs plan \
  --start 2024-02-01T12:00:00 --end 2024-02-02T12:00:00 site reviewed.json -- \
  --model contributors-model.json --map contributors-map.csv \
  --activity contributors-activity.csv without-boundary-day.rdw late-boundary-day.rdw
python -B model_catalog.py --db reports.sqlite late-inputs publish reviewed.json
```

Publication reads verified temporary copies. Each candidate passes the normal archive and reduction checks before any month pointer changes. The complete modeled report is checked for outside-span changes in capacity, UTC/dispatch and product-registration evidence. This protects the other month views carried inside a full-window report ZIP. A candidate must restore an actual missing interval, keep existing coverage, and retain previously applied reductions. The result reports restored and remaining missing interval counts separately for each affected month. Any remaining gaps stay visible in the ordinary report. Model dates and auxiliary settings belong in a separate build when they need to change.

Preserve the reviewed JSON if publication fails or the worker stops unexpectedly. Restore the exact reviewed input bytes and retry.

```sh
python -B model_catalog.py --db reports.sqlite late-inputs retry reviewed.json
```

A failed validation or interrupted publication leaves the prior catalog pointers and exports available. If an affected publication or attachment changed, prepare a fresh plan based on the new catalog state. Repeating an already successful plan returns its recorded outcome. Each recovered archive contains `catalog-late-input.json` with the reviewed plan fingerprint, prior publications and interval coverage. The catalog records each month in its existing build history and local notification inbox. Older completion receipts and failed timer retries are superseded for months recovered after they began. Future scheduled runs and manual builds use the ordinary catalog routes.

## Reproduce the two-month boundary

Generate the fixture with `python -B examples/make_late_input_demo.py DIRECTORY`. It supplies the whole capture for an independent build, a baseline missing the day around the February 2 usage boundary, and the late day as a separate file. Build both `2024-01` and `2024-02` for model `site` with only `without-boundary-day.rdw`. Follow the plan and publication example above from the fixture directory using the path to the catalog program.

The late file supplies 96 missing half-hour partition intervals to each usage month. After publication, CPC-A January has 744 covered hours and a 100 MSU peak tied at February 1 22:00 and 23:00. February has 696 covered hours and a 120 MSU peak tied at February 2 00:00 and March 1 23:00. An independent build from the original unsplit capture gives the same hourly and monthly capacity evidence.

[Original catalog completion workflow](MODEL-INPUT-COMPLETION.md) · [Catalog reduction attachments](CATALOG-REDUCTION-INPUTS.md)
