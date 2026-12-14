# Attach one Workbench reduction CSV to a catalog month

BMC documents that an uploaded MWP/zCAP reduction file is associated with the next Model Builder Task, and its staging folder is not a repository. Workbench uses a different scope. It stores the exact bytes of an operator-supplied Workbench reduction CSV in SQLite and binds them to a named model and usage month. Later builds and scheduled retries can consume those same bytes. It neither reads native IBM/BMC MWP/zCAP files nor checks workload eligibility or entitlement. [BMC 26.4 reduction file uploads](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Defining-Model-Builder-Tasks/Adding-Workload-Reduction-CSV-files-to-Model-Builder-Tasks/)

## Register and build

```sh
python3 examples/make_catalog_reduction_demo.py /tmp/reduction-model
python3 model_catalog.py --db /tmp/reduction-model/catalog.sqlite reduction attach demo 2024-01 \
  /tmp/reduction-model/january.csv --usage-period bmc
python3 model_catalog.py --db /tmp/reduction-model/catalog.sqlite reduction attach demo 2024-02 \
  /tmp/reduction-model/february.csv --usage-period bmc
python3 model_catalog.py --db /tmp/reduction-model/catalog.sqlite reduction list --model demo
python3 model_catalog.py --db /tmp/reduction-model/catalog.sqlite build demo 2024-01 \
  /tmp/reduction-model/usage-period70.rdw /tmp/reduction-model/usage-period89.rdw \
  --model /tmp/reduction-model/usage-period-model.json --map examples/synthetic70-map.csv
python3 model_catalog.py --db /tmp/reduction-model/catalog.sqlite export demo 2024-01 /tmp/reduction-january.zip
```

Use the same build command with usage month `2024-02` for the second attachment. The sample's February 1 hours belong to January under BMC/SCRT usage-month rules. February 2 at 00:00 begins February. Under calendar rules, both dates belong to February. The sample's CPC-A gross and adjusted observed peaks are 250 and 240 MSU for January, and 200 and 180 MSU for February. A raw capture window spanning both usage months does not cause one month's attachment to be used in the other. Adjusted coverage depends on the supplied components and observed LPAR hours. An uncovered hour is not adjusted to zero.

`reduction attach` requires the catalog model name, a `YYYY-MM` usage label, and an explicit `--usage-period calendar|bmc`. Every nonempty CSV must use the Workbench columns `cpc,lpar,hour,component,reduction_msu`. All hours must be whole, unambiguous site-local hours in the declared usage month. The ordinary reduction calculator still validates model roster, component policy and the amounts against captured LAC. A second identical attach is idempotent. It does not substitute a new filename or working copy. Different bytes or period policy are not a replacement. Use a new model name for a revised attachment.

## Pin a scheduled build

Attach the file **before** registering the schedule for that model and usage month. `schedule add` pins the attachment in the same transaction as registering the immutable recipe. `schedule list` shows the pinned input. Normal recurrences and explicit retries use the stored bytes, even if the local CSV is changed or deleted. A schedule registered without the attachment cannot use it later or overwrite the model/month with a new unbound archive after the attachment appears. Pause that job and register a new job to capture the attachment. If a build already running without an attachment races registration, the catalog checks again under its publication lock and refuses an unbound publication. A report already published before an attachment is still the last good result until a subsequent successful build.

Do not pass `--reductions` in the manual build or schedule arguments when a managed attachment applies. The catalog stages its own exact copy. It verifies that the actual built model uses the same usage period, that the ordinary builder recorded the expected SHA-256, and that it produced adjustment evidence. A mismatch or other failed build preserves the previous export. Manual and scheduled runs that have no attachment keep the existing direct `--reductions` workflow. Standalone report ingestion is unchanged.

The archived `catalog-reduction-input.json` records the model, usage month and period bounds, exact file SHA-256, row count, source filename, and schedule job when applicable. The existing `input-digests.json` still identifies the very bytes the ordinary builder read as `credits_sha256`. The catalog's `list` prints the scoped attachment proof alongside the normal digests. The source files do not need to remain on disk, but keep the SQLite catalog and its site access controls. [Direct reduction format and gross/adjusted reporting](REDUCTIONS.md) · [CLI and retry acceptance](test_catalog_reductions.py)
