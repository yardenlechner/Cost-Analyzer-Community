"""Canonical model fingerprints and optional local SCRT report pairings."""
from hashlib import sha256
import json
from pathlib import Path

MANIFEST = Path(__file__).with_name("scrt-case-reference.json")


def model_digest(model):
    canonical = json.dumps(model, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return sha256(canonical.encode("ascii")).hexdigest()


def known_cases():
    reference = json.loads(MANIFEST.read_bytes())
    if reference["schema"] != "cost-analyzer.fixed-ibm-p5.v1":
        raise ValueError("unsupported IBM comparison reference")
    return reference["cases"]


