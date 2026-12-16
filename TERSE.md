# Reading TERSE files offline

Transfer the compressed sequential data set in binary mode. Keep its FB 1024 records intact. History Auto and the Python reader accept plain sequential data or a transport RDW on each complete FB 1024 record. Avoid character conversion, newline insertion and record trimming. Run `python smf_intake.py capture.trs --inspect` and verify the completed summary. The decoder requires only the Python standard library.

## Supported data

- Sequential PACK (version 2) and SPACK (version 5) with a 12-byte header and a declared record length of 1 through 65,535. The recognized DCB flag bytes are 0C, 14 and 1C, with block sizes 1–32,760. Header matches remain provisional through end-of-stream.
- For RDW-wrapped input, each descriptor must be `04 04 00 00` (1,028 bytes including the descriptor), followed by exactly 1,024 compressed bytes. The reader removes those descriptors before decompression. A short block, missing descriptor or segment flag invalidates the wrapper. These outer descriptors describe compressed records and supply no SMF record boundaries.
- Variable records, including VBS encoded as logical records. Each record mark ends a record. The payload must fit the declared length. A final nonempty record may end at the TERSE end code. The reader prepends a four-byte RDW with the total length, up to 65,535 bytes. The original physical blocks and segment boundaries cannot be recovered from logical record marks.
- Fixed records pass through as decompressed bytes. SMF intake must still recognize the framing.
- The reader requires a 12-bit zero end code. For plain input it accepts a compact stream ending there or the remainder of the final 1,024-byte block, which can contain nonzero padding. It rejects extra blocks, undefined SPACK references, oversized phrases above 65,535 symbols and incomplete fixed records.

Native binary SPACK (signature 01 89 69 A5), PDS and PDSE archives, encrypted data and arbitrary text exports are outside this reader's scope. For unsupported formats use AMATERSE UNPACK on z/OS and transfer the sequential SMF output with RDWs. TERSE has no end-to-end integrity check here. Compare record counts and hashes with a trusted source when available.

## External recovery on z/OS

Keep the compressed source. For a sequential SMF source, add this step after your site's JOB statement, choose a **new** destination and size the allocation for the expanded data. Substitute local data set names and storage policy. Let AMATERSE restore the output record attributes.

```jcl
//RESTORE EXEC PGM=AMATERSE,PARM=UNPACK
//SYSPRINT DD SYSOUT=*
//SYSUT1   DD DSN=YOURHLQ.SMF.PACKED,DISP=SHR
//SYSUT2   DD DSN=YOURHLQ.SMF.RESTORED,
//            DISP=(NEW,CATLG,DELETE),UNIT=SYSDA,
//            SPACE=(CYL,(100,100),RLSE)
```

Check completion, SYSPRINT and the restored RECFM and LRECL. On failure, keep partial output out of History. Download the restored data with Zowe `--record` or binary FTP after confirming `SITE RDW` succeeded on the RETR control connection. Inspect with Auto, then compare the ordered normalized RDW digest, counts and time range to the original before importing. See IBM's [AMATERSE DD names](https://www.ibm.com/support/pages/trsmain-available-free-download-ibm).

## Python API

```python
from terse_smf import open_terse

with open("capture.trs", "rb") as packed, open_terse(packed) as decoded:
    while chunk := decoded.read(65536):
        consume(chunk)
```

The buffered reader is forward-only. The caller owns the source, enforces total output limits and must consume through EOF before committing results. Discard partial output on any failure, including `TerseError`. Header detection with `compression(prefix)` returns `PACK`, `SPACK` or `None`. Pass at least 12 bytes for plain input or 16 bytes including the first transport RDW. Header recognition alone cannot verify the file.

## Verification

Run `python -m unittest test_terse_smf`. Synthetic cases include dictionary reuse, truncated input, short reads and a 65,535-byte logical VBS record. For 16 additional cases set `TERSE_TESTDATA` to a local checkout of [TerseDecompress test data](https://github.com/openmainframeproject/tersedecompress-testdata) and repeat the command. The test compares decoded bytes against Git blob IDs for eight reference ZOSBINARY files in both compression modes. These public fixtures exercise FB and VB. No private records are needed.

The reference run passed eight PACK and eight SPACK cases. For example, the upstream VB.FIELDS.C PACK blob `1c7c5c5843e9ff0a27644a08a652ef96a366dede` and SPACK blob `748283cea61e715db06c1198b94ef6b28bc850fd` both decode to ZOSBINARY blob `c10d57cd04d0029fb2bc3cc12789c9824120bcd4`. These independent byte comparisons cover the decoder, not an SMF host round trip.

Long records and the alternate 14 header are exercised synthetically. Native binary SPACK requires external recovery.

## Attribution and changes

Copyright Contributors to the TerseDecompress Project. The Python reader adapts the header, 12-bit reader and dictionary algorithms from the Java implementation of [Open Mainframe Project TerseDecompress](https://github.com/openmainframeproject/tersedecompress), distributed under the [Apache License 2.0](LICENSE-TERSE.txt). The adaptation uses Python ordered dictionaries, a streaming binary interface, explicit end and padding checks, and support for long variable records. It omits text conversion and archive processing.

IBM documents [AMATERSE formats](https://www.ibm.com/docs/en/zos/3.1.0?topic=aids-amaterse-pack-unpack-data-set) and the [1,024-byte output requirement](https://www.ibm.com/docs/en/zos/3.1.0?topic=messages-ama508e).
