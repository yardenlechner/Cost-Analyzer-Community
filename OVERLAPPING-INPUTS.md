# Merge overlapping SMF inputs

Use `--merge-overlapping-inputs` in the normal local CLI when unblocked RDW exports cover overlapping periods. The capacity, coverage, historical, and Job/STC analyses then use the same staged capture. Leave the flag off to use the ordinary input sequence.

```sh
python cost_analyzer.py day-1.rdw day-2.rdw \
  --merge-overlapping-inputs --monthly-evidence-readiness \
  --model model.json --map writers.csv --out report.zip
```

For blocked or segmented exports, use `framing.py` to produce whole unblocked RDWs before merging. The reported source byte offsets refer to the unblocked files passed to the merge.

- The merge keeps one copy of each byte-identical, whole RDW record, including its four-byte descriptor. It keeps byte-different records for all other types, including distinct registrations and Job/STC runs with recycled names and JES IDs.
- Two byte-different 70-1 records for the same modeled CPC, LPAR and local interval start conflict. An explicit SID map can make two recorded SIDs share that slot. The error names both inputs, SIDs, 1-based record positions and 0-based byte offsets. The CLI leaves any existing output ZIP in place.
- The staging index and canonical output use local disk. The temporary disk use includes both the SQLite index and the staged capture. The CLI streams one record at a time into the index. The existing analysis runs after staging and has its own memory requirements.
- `input-overlap-audit.json` shows physical, unique and repeated counts by type/subtype, plus each source's name, argument position, byte count and SHA-256. First-seen counts follow argument order. The staged capture sorts by whole-record SHA-256, so reordering the input paths leaves the logical digest and the analysis results unchanged. Exact byte replays of native P5, N5, N7 or E5 require the original ordered input. Scope-bound native M5/H4/H6 coverage can be combined with the merge.
- The input bytes and SHA-256 fingerprints establish reproducibility for the supplied files. The audit cannot establish that a logical duplicate with changed bytes represents the same real event. For 70-1 ambiguity, resolve the source conflict before merging. For other byte-different evidence, the normal downstream validation still applies.
