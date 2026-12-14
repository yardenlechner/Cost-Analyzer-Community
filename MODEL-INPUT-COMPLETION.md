# Build from a local input-completion receipt

A local collector can call `completion submit` after it has finished writing the expected files for a registered catalog schedule. BMC recommends running its Model Builder task after the Automator script completes population, and separately documents a timed alternative. Workbench implements only the local handoff. It does not run BMC Automator or the Model Builder Proxy, fetch SMF, or attest that the collector obtained a complete billing month. Existing timer and manual catalog commands keep their behavior. [BMC 26.4 Scheduling Model Builder Tasks](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Scheduling-Model-Builder-Tasks/)

## Register and submit

From the repository root, save the ordinary supplied recipe. The recipe's directory is the base for relative paths in its builder arguments and the receipt, wherever the receipt file itself is stored.

```sh
python3 model_catalog.py --db demo.sqlite schedule add examples/scheduled-model-build.json
python3 model_catalog.py --db demo.sqlite notify subscribe daily-builds demo --job daily-demo
python3 model_catalog.py --db demo.sqlite completion submit examples/input-completion-receipt.json
python3 model_catalog.py --db demo.sqlite completion history daily-demo
python3 model_catalog.py --db demo.sqlite export demo 2025-01 report.zip
```

Supply one SHA-256 per distinct registered file, including each SMF stream and the model, map and any optional file arguments in the recipe. Use absolute paths or the registered spellings relative to the saved recipe directory. The catalog does not collapse a parent segment across an intermediate symlink, which could identify a different file. A path list that omits or adds files or names a different model or month is rejected before admission. A job's separately saved immutable catalog reduction attachment remains governed by its existing pinned SHA-256. The completion receipt does not advance the job's timer cursor.

An upstream collector can create its own receipt after closing the files, using the same field names and a fresh ID. The following example checksums the supplied captures using another ID. In a real integration, use the collector’s own output.

```sh
python3 - <<'PY'
from hashlib import sha256
from pathlib import Path
import json

root = Path("examples")
files = ("synthetic70.rdw", "evidence89.rdw", "evidence-model.json", "synthetic70-map.csv")
receipt = {
    "schema": "workbench-input-completion-v1",
    "job": "daily-demo",
    "model": "demo",
    "usage_month": "2025-01",
    "completion_id": "collector-batch-2",
    "inputs": [{"path": name, "sha256": sha256((root / name).read_bytes()).hexdigest()} for name in files],
}
Path("collection-receipt.json").write_text(json.dumps(receipt, indent=2))
PY
```

The catalog saves the normalized receipt and its fingerprint. Every attempt streams the files to a private temporary directory and verifies the SHA-256 of those copied bytes. Only the copies are passed to the builder. A source change during copying can cause a mismatch, while a later source change cannot change the verified build inputs. Publication and terminal attempt status use the normal catalog transaction.

## Repeated delivery, failure and retry

A completion ID is scoped to the schedule job. Repeating the same normalized receipt does not start another attempt after its first terminal result. Reusing the ID with different digests is rejected, even if that first attempt failed. If the shared local schedule worker is occupied, `submit` returns `busy` with the receipt saved. Resubmit the same manifest once the worker is free to start a still-pending receipt. The result is not proof that a report was published until the attempt is `ok`.

A failed or interrupted attempt leaves the previous good ZIP in place. Restore the missing or changed files to the declared digests, or fix the transient build problem, then explicitly retry:

```sh
python3 model_catalog.py --db demo.sqlite completion retry daily-demo collector-batch-1
python3 model_catalog.py --db demo.sqlite notify events daily-builds
```

Retry reuses the immutable receipt. A new digest requires a new completion ID. IDs are opaque and ordered by first admission, not by their spelling or any external clock. Once a newer completion successfully publishes for the same model and month, an older pending receipt or failed receipt cannot replace it. Timer and manual publications continue to use their own existing rules.

The existing local scheduled inbox has one entry per terminal attempt for each matching subscriber. For a completion receipt, `due` is the local receipt's recorded UTC arrival, not a timer slot. The catalog run ID links the inbox entry to the exact receipt and attempt in `completion history`. Repeated submissions do not add runs or notifications. Existing catalogs gain the receipt and attempt tables when the completion command first runs, without rewriting schedules, inboxes or archives.

The checked-in example builds CPC-A at 155 MSU at its observed peak. Acceptance covers concurrent duplicate delivery, wrong digests, exact file sets, crash recovery, restored-input retry, stale pending and failed receipts, and source changes after staging. It does not reproduce native BMC scheduling or prove collection completeness. [Acceptance](test_completed_catalog.py)
