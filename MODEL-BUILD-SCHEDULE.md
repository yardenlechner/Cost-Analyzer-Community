# Schedule local model catalog builds

Save a recipe in an existing or new SQLite catalog, then have a local timer call `schedule run-due`. This uses the ordinary `cost_analyzer.py` builder, stores the same full report ZIP, and leaves the most recent successful archive available if a new build fails. Subscribe to a model with `notify subscribe` to read matching completion events in the same catalog. The scheduler does not install a daemon or send messages externally. [Local model build notifications](MODEL-BUILD-NOTIFICATIONS.md)

BMC documents two trigger patterns for its Model Builder Task. It can run after the Automator finishes populating data, or at a configured time after the expected end of that upstream work. Workbench offers a local timed command and a separate [checksum-bound input-completion command](MODEL-INPUT-COMPLETION.md) that a site can call after its own import finishes. It does not install the BMC Model Builder Proxy, run Automator, check that a site's SMF feed is complete, or reproduce native scheduling/logging. [BMC 26.4 Scheduling Model Builder Tasks](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Scheduling-Model-Builder-Tasks/)

## Register and run a recipe

```sh
python3 model_catalog.py --db demo.sqlite schedule add examples/scheduled-model-build.json
python3 model_catalog.py --db demo.sqlite schedule list
python3 model_catalog.py --db demo.sqlite schedule run-due --at 2025-02-02T01:00:00Z
python3 model_catalog.py --db demo.sqlite schedule run-due --at 2025-02-03T01:00:00Z
python3 model_catalog.py --db demo.sqlite schedule history daily-demo
python3 model_catalog.py --db demo.sqlite export demo 2025-01 recovered.zip
```

Those two evaluations build January 2025 from the checked-in synthetic 70-1 and 89-1 inputs. Evaluating the same instant again creates no second attempt. The recipe stores `job`, catalog `model`, `month`, `first_due`, `every_minutes`, and `builder_args`. The `builder_args` are the explicit ordinary builder argument vector, passed directly without invoking a shell. Include the SMF paths and `--model` as in a manual build, but omit `--out` because publication is managed by the catalog. At registration the catalog saves the recipe's absolute containing directory, so relative input and option paths work even when a timer runs from another directory. The original recipe file does not have to remain on disk. The stored configuration points to files, not to frozen copies. Use immutable input paths to reproduce exact bytes, or replace staged inputs at the same paths if the next regular or retried build should use updated data. The archive identifies the inputs it actually processed with its existing digests.

The first due instant must have an explicit UTC offset and align to a whole UTC minute. Recurrence is an elapsed number of minutes in UTC, not a wall-clock rule that shifts with daylight saving. The usage month in the recipe is fixed and independent of the scheduling date and the model's calendar/BMC usage policy. To change the recipe or month, pause the old job and add a new job name. Only one enabled job may target a model name and month. `schedule pause JOB` stops future claims without canceling work already claimed. `schedule resume JOB` retains the original recurrence and cursor.

For unattended use omit `--at`, which otherwise overrides the UTC evaluation instant for testing. Use absolute paths in the timer and check the command output locally. For example, an operator could configure an existing cron service to poll every five minutes:

```cron
*/5 * * * * /usr/bin/python3 /srv/workbench/model_catalog.py --db /srv/reports/models.sqlite schedule run-due >> /srv/reports/model-ticks.log 2>&1
```

Choose a first occurrence/cadence after the input is ready. At each tick, a job with past due work attempts its **latest** due occurrence only and journals how many older unattempted slots were coalesced. This avoids rebuilding a backlog for the same publication key. Failed attempts consume their slots. They are not retried implicitly on every poll. A tick that performs no build prints no rows and exits zero. An overlapping invocation that cannot claim the local worker prints `{"status":"busy"}` and exits zero, leaving work to the running worker or the next poll.

To use one immutable reduction CSV for the scheduled model and month, [attach it in the catalog](CATALOG-REDUCTION-INPUTS.md) before `schedule add`. A new recipe pins that input for recurrences and retries. An older unpinned recipe cannot publish over the same model/month once an attachment is present. Pause the old job and register a replacement recipe.

## Inspect and retry failures

`model_catalog.py --db demo.sqlite schedule history [JOB]` reads the durable attempt journal. Each row records the scheduled instant, attempt number, evaluation time, actual start/finish, skipped earlier slots, catalog history ID and either the resulting archive digest or failure detail. Use the normal `history`, `list`, and `export` subcommands to inspect build history and the current publication. Read-only history exits successfully even when it lists earlier failures. A `run-due` or `retry` invocation that actually encounters a failed build exits nonzero after writing its result row. A completed occurrence is not rebuilt by a replayed retry. A failed older occurrence cannot supersede an already published newer scheduled occurrence for the same catalog key.

Repair the inputs and retry an exact failed occurrence by its scheduled timestamp, not its start or finish time. For a deterministic replay use `--at` at or after that scheduled instant. `--at` controls which work is due, not the recorded wall-clock start or finish.

```sh
python3 model_catalog.py --db demo.sqlite schedule retry daily-demo 2025-02-04T01:00:00Z
```

The local worker guard is a SQLite file beside the catalog. Keep the `CATALOG.schedule-lock.sqlite` file in place and use the same catalog path. The guard is held by the process, not by the existence or age of the file. A process crash releases it automatically. The next `run-due` or `retry` records an abandoned attempt as `interrupted`. Retrying it is explicit. A successful attempt, its catalog run record and the ZIP publication commit together, so a worker lost after commit does not republish that occurrence. The previous successful report remains readable while a new archive is building. Use a local filesystem with normal SQLite locking, not a distributed worker pool or aliases via hard links. Historical attempts preserve prior digests and results, not additional copies of all older ZIPs.

The acceptance tests run the real builder and verify the scheduled catalog and exports. They use the bundled recipe, remove a staged SMF input to force failure, compare the prior ZIP byte-for-byte, repair and retry. Separate processes test duplicate claims, process interruption, and rollback when the commit that would mark an attempt successful is made to fail. [Reproducible acceptance](test_scheduled_catalog.py)
