"""Compare RMF partition MSU ACT with writer SMF70LAC on exact intervals."""
import argparse
import csv
from datetime import datetime
from decimal import Decimal
import re
import sys

import smf70


COLUMNS = ['sid', 'cpc', 'lpar', 'timestamp', 'duration_seconds', 'msu_act']


def read_act(stream):
    reader = csv.DictReader(stream, strict=True)
    if reader.fieldnames != COLUMNS:
        raise ValueError('expected RMF header ' + ','.join(COLUMNS))
    result = {}
    for row in reader:
        where = f'RMF line {reader.line_num}'
        if None in row or None in row.values():
            raise ValueError(f'{where}: expected six fields')
        sid, cpc, lpar, stamp, duration, act = (row[k].strip() for k in COLUMNS)
        if not all((sid, cpc, lpar)) or lpar == 'PHYSICAL':
            raise ValueError(f'{where}: expected system, CPC and partition identities')
        if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}', stamp):
            raise ValueError(f'{where}: expected YYYY-MM-DDTHH:MM:SS')
        try:
            start = datetime.fromisoformat(stamp)
        except ValueError as exc:
            raise ValueError(f'{where}: invalid interval start') from exc
        if not re.fullmatch(r'[0-9]+(?:\.[0-9]{1,3})?', duration) or Decimal(duration) <= 0:
            raise ValueError(f'{where}: expected positive seconds with millisecond precision')
        if act and (len(act) > 18 or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', act)):
            raise ValueError(f'{where}: expected nonnegative MSU ACT (up to 18 characters) or an empty field')
        key = sid, cpc, lpar, start, Decimal(duration)
        if key in result:
            raise ValueError(f'{where}: duplicate RMF interval')
        result[key] = Decimal(act) if act else None
    if not result:
        raise ValueError('no RMF partition rows')
    return result


def read_lac(paths, mapping):
    result = {}
    for path in paths:
        with smf70.open_capture(path) as stream:
            for sample in smf70.iter_samples(stream, mapping):
                seconds = Decimal(str(sample.duration.total_seconds()))
                key = sample.sid, sample.cpc, sample.lpar, sample.start, seconds
                if key in result:
                    raise ValueError(f'{path}: duplicate SMF interval {key}')
                result[key] = sample.r4ha
    if not result:
        raise ValueError('no supported IBM RMF 70-1 records found')
    return result


def compare(rmf, lac, output):
    writer = csv.writer(output, lineterminator='\n')
    writer.writerow(COLUMNS + ['smf70lac_r4ha', 'act_minus_lac', 'coverage'])
    complete = True
    for key in sorted(rmf.keys() | lac.keys()):
        sid, cpc, lpar, start, seconds = key
        act, average = rmf.get(key), lac.get(key)
        missing = []
        if key not in rmf:
            missing.append('missing_rmf')
        elif act is None:
            missing.append('missing_act')
        if average is None:
            missing.append('missing_smf')
        if missing:
            complete = False
        writer.writerow([sid, cpc, lpar, start.isoformat(), seconds, act, average,
                         None if missing else act - average, '+'.join(missing) or 'paired'])
    return complete


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('rmf', help='normalized RMF ACT CSV (see RMF-MSU.md)')
    cli.add_argument('inputs', nargs='+', help='binary RDW captures with RMF 70-1')
    cli.add_argument('--map', help='authoritative sid,cpc,lpar CSV for the SMF inputs')
    args = cli.parse_args(argv)
    try:
        mapping = smf70.read_mapping(args.map) if args.map else None
        with open(args.rmf, encoding='utf-8-sig', newline='') as stream:
            rmf = read_act(stream)
        lac = read_lac(args.inputs, mapping)
        return 0 if compare(rmf, lac, sys.stdout) else 1
    except (OSError, ValueError, csv.Error) as exc:
        cli.exit(2, f'{cli.prog}: {exc}\n')


if __name__ == '__main__':
    sys.exit(main())
