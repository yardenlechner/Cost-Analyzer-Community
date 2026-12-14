"""Normalize blocked VB/VBS or an unblocked SDW stream into whole RDW records."""
from io import BytesIO
from pathlib import Path
import argparse
import os
import tempfile


def blocks(stream):
    while header:=stream.read(4):
        if len(header)!=4 or header[0]&128 or header[2:]!=bytes(2):
            raise ValueError("unsupported or malformed BDW; extended BDWs are outside this reader")
        size=int.from_bytes(header[:2],"big")
        if size<8:
            raise ValueError("short block")
        block=stream.read(size-4)
        if len(block)!=size-4:
            raise ValueError("truncated block")
        yield BytesIO(block)


def records(stream, *, blocked=True):
    pending=None
    for block in (blocks(stream) if blocked else (stream,)):
        while header:=block.read(4):
            if len(header)!=4 or header[2]>3 or header[3]:
                raise ValueError("invalid segment descriptor")
            size=int.from_bytes(header[:2],"big")
            if size<5:
                raise ValueError("invalid segment size")
            data=block.read(size-4)
            if len(data)!=size-4:
                raise ValueError("segment crosses block boundary")
            flag=header[2]
            if flag in (0,1) and pending is not None:
                raise ValueError("record starts before previous record ends")
            if flag==0:
                yield header+data
            elif flag==1:
                pending=bytearray(data)
            else:
                if pending is None:
                    raise ValueError("continuation without initial segment")
                if len(pending)+len(data)+4>65535:
                    raise ValueError("logical record exceeds supported RDW")
                pending.extend(data)
                if flag==2:
                    yield (len(pending)+4).to_bytes(2,"big")+bytes(2)+pending
                    pending=None
    if pending is not None:
        raise ValueError("incomplete final spanned record")


def normalize(source,destination, *, blocked=True):
    if source.resolve()==destination.resolve():
        raise ValueError("input and output must differ")
    with tempfile.TemporaryDirectory(dir=destination.parent) as d:
        target=Path(d)/"unblocked.rdw"
        count=0
        with source.open("rb") as inp,target.open("wb") as out:
            for record in records(inp, blocked=blocked):
                out.write(record)
                count+=1
        if not count:
            raise ValueError("empty input")
        os.replace(target,destination)
    return count

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--input-format", choices=("bdw", "sdw"), default="bdw",
                        help="bdw for physical blocks, sdw for streamed VBS segments")
    args=parser.parse_args()
    print(normalize(args.input,args.output, blocked=args.input_format == "bdw"))
