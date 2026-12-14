# Read local model build completion notifications

Opt in to a named inbox in the same SQLite catalog used by `model_catalog.py build` and `schedule run-due`. A completion lists how the build ran, the model and usage month, its status, and the published SHA-256 or the error. BMC offers task subscriptions with this kind of information in email. Workbench saves matching events locally for CLI readers. It does not send email, contact a network service, or start a daemon. [BMC 26.4 task subscriptions](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Scheduling-Model-Builder-Tasks/Monitoring-Model-Builder-Tasks/)

## Subscribe and inspect

```sh
python3 model_catalog.py --db demo.sqlite notify subscribe ops demo --month 2025-01
python3 model_catalog.py --db demo.sqlite schedule add examples/scheduled-model-build.json
python3 model_catalog.py --db demo.sqlite schedule run-due --at 2025-02-02T01:00:00Z
python3 model_catalog.py --db demo.sqlite notify events ops
```

`notify subscribe NAME MODEL` requires an exact catalog model name. Optional filters are cumulative.

- `--month YYYY-MM` matches a usage month, independent of the build date.
- `--status ok|failed|interrupted` matches one exact outcome. Omit it to get all outcomes.
- `--source manual|scheduled` matches the invocation type. An explicit scheduled retry still has source `scheduled` and a higher `attempt` number.
- `--job JOB` limits delivery to one named scheduled job in this model. `--job` and `--status interrupted` imply scheduled source.

Delivery uses the subscription state at the completion commit. It does not backfill pre-existing runs. `notify subscriptions` lists active and disabled subscriptions. `notify unsubscribe NAME` stops future deliveries and preserves the rows already received. To re-enable the subscription, repeat the same subscribe command and filters. Use a new name to change filters. Subscription names are local labels, not accounts. Access to the SQLite file controls who can read results, which may include input paths in errors.

## Read, resume and recover

`notify events NAME` prints one JSON object per line, in catalog `run_id` order. Reads do not consume events. A reader can save its last processed `run_id` and use `--after RUN_ID` on the next read. `--limit COUNT` returns at most that many matching rows. Run IDs can have gaps because other attempts or subscriptions need not match. A successful read of an empty inbox prints nothing. The `finished_utc` field is actual UTC completion time from the catalog, not the synthetic `--at` tick or the scheduled instant. The `job`, `due`, and `attempt` fields are set only for scheduled attempts. A [checksum-bound input receipt](MODEL-INPUT-COMPLETION.md) also uses the scheduled source. Its `due` is the time the receipt was recorded, and `run_id` joins it to the receipt in `completion history`. The successful digest identifies the archive at that completion. It does not guarantee older ZIP bytes remain exportable after a later publication.

```sh
python3 model_catalog.py --db demo.sqlite notify events ops --after 1 --limit 50
python3 model_catalog.py --db demo.sqlite notify unsubscribe ops
```

Each matching subscription gets one durable row per terminal catalog run. A failed build records an error and leaves the previous published report unchanged. A successful retry is a separate actual attempt, even when it builds the same source data. Busy ticks, repeated ticks, coalesced slots, and rejected or already-successful retry requests do not create events. Invalid commands that never start a build do not create completion rows.

The archive update, terminal journal entry and local delivery commit together. If the catalog cannot write the delivery, it does not publish an unannounced success. When a scheduled worker vanishes before commit, the next scheduler invocation that acquires the worker lock records and delivers its `interrupted` outcome once. Before that recovery, merely reading the inbox does not change its state. A direct `build` has no durable in-progress claim. If its catalog process is killed before it can commit a terminal outcome, there is no completion event to recover. The catalog does not run an automated inbox reader or forward events. Durable tracking of direct-build processes is outside this slice.

[Schedule and retry commands](MODEL-BUILD-SCHEDULE.md) · [CLI, rollback and worker interruption tests](test_build_notifications.py) · [BMC completion email configuration](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Using/Configuring-settings-for-the-Model-Build-task-completion-process/)

## Check catalog health

```sh
python3 model_catalog.py --db models.sqlite health site 2024-01 2024-03
```

Provide an existing catalog, exact model name and inclusive first and last usage months. This read-only command needs no subscription. It prints one JSON line per month in order, including months without a run. For an unknown model all months are missing.

- `publication` is `available` if the archive matches its published SHA-256 `digest`, `damaged` if the referenced archive is absent or fails verification, and `missing` if no report is published. This reads each selected archive and makes no judgment about hourly coverage.
- `latest_run` gives the highest catalog run ID for that model and month, with finish time, status and detail from `history`. A failed rebuild can leave a previous digest available. A null run means no recorded completion.

Gaps and failed runs appear in the output with exit status zero. Invalid ranges and unreadable catalogs return a nonzero status.
