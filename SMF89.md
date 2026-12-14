# Product registration evidence from SMF 89-1

Run locally with Python 3 and an unblocked binary stream with the four-byte RDW on every record.

```sh
python smf89.py input.rdw registrations.csv
python -m unittest -v test_smf89
```

Each usage entry produces a row with SMFID, system name, local usage bucket, recording interval, product owner, name, version, qualifier and registered product identifier. The two timestamp pairs are distinct. Several records may describe the same usage bucket. TCB and SRB seconds come from IBM long hexadecimal floating-point hundredths of seconds. The raw usage flags are preserved in hex. A product can register with zero reported CPU. A valid record with no usage sections produces one no_registration row, preserving interval evidence.

This CSV is a forensic registration inventory. It does not establish license entitlements, price products, exclude unauthorized or ineligible registrations, implement intersection or tenant accounting, or produce hourly binary activity by itself. The archive builder can derive auditable hourly scenario activity from these rows using explicit site rules described in [LICENSING.md](LICENSING.md). Subtype 2 state data and NO89 are independent inputs to a complete implementation. Keep extracts distinct across sources when SIDs or system names repeat. The file preserves individual records without deduplication. Output is written atomically and bad input leaves any prior output in place. Times are local wall clocks without UTC offsets. Public binary capture validation remains outstanding.

## Mapping sources

- [IBM type 89 header](https://www.ibm.com/docs/en/zos/3.2.0?topic=mapping-header-self-defining-section)
- [IBM record-relative triplets](https://www.ibm.com/docs/en/zos/3.2.0?topic=rm-self-defining-section)
- [IBM record product section, recording interval](https://www.ibm.com/docs/en/zos/3.1.0?topic=rm-record-product-section)
- [IBM system ID section, usage bucket](https://www.ibm.com/docs/en/zos/2.5.0?topic=rm-system-id-section)
- [IBM subtype 1 product usage entry](https://www.ibm.com/docs/en/zos/2.5.0?topic=data-subtype-1-usage-section)
