"""Extract writer CP MSU ACT from single-system RMF Partition Data JES PRINT text."""
import argparse
import csv
from datetime import datetime
import re
import sys

from rmf_msu import COLUMNS


def field(pattern, lines, label):
    hits = [(i, match) for i, line in enumerate(lines)
            if (match := re.search(pattern, line, re.ASCII))]
    if len(hits) != 1:
        raise ValueError(f'expected one {label}, found {len(hits)}')
    return hits[0]


def partition(lines):
    page, _ = field(r'^PAGE [1-9]\d*$', lines, 'page number')
    system, header = field(
        r'\bSYSTEM ID ([A-Z0-9@$#]{1,4}) DATE (\d{2}/\d{2}/\d{4}) '
        r'INTERVAL (\d{2})\.([0-5]\d)\.(\d{3})$', lines, 'system/date/interval header')
    sid, day, minutes, seconds, millis = header.groups()
    clock, time = field(r'\bTIME (\d{2}\.\d{2}\.\d{2}) CYCLE ', lines, 'local time')
    start = datetime.strptime(day + ' ' + time[1], '%m/%d/%Y %H.%M.%S')
    whole = int(minutes) * 60 + int(seconds)
    if not whole and not int(millis):
        raise ValueError('zero duration')
    writer, name = field(r'^MVS PARTITION NAME ([A-Z0-9@$#]{1,8}) PHYS PROC NUM ',
                         lines, 'writer partition')
    banner, _ = field(r'PARTITION DATA -+ .*LOGICAL PARTITION PROCESSOR DATA',
                      lines, 'partition table')
    msu, _ = field(r'-+MSU-+ -+CAPPING-+', lines, 'MSU and capping groups')
    columns, _ = field(r'^NAME S BT WGT DEF ACT DEF WLM% NUM TYPE EFFECTIVE TOTAL\b',
                       lines, 'DEF/ACT columns')
    if not page < system < clock < writer < banner < msu < columns:
        raise ValueError('unexpected order of partition report fields')
    lpar = name[1]
    if lpar == 'PHYSICAL':
        raise ValueError('PHYSICAL is reserved and cannot identify a writer partition')
    rows = [line for line in lines[columns + 1:] if line.split(' ')[0] == lpar]
    if len(rows) != 1:
        raise ValueError(f'expected one writer row for {lpar}, found {len(rows)}')
    # Require both DEF and ACT and all capping columns before CP. A blank
    # cell must never shift the next field into the ACT position.
    row = re.fullmatch(
        r'\S+ A [YN] \d+ \d+ (\d{1,18}) [YN] [YN] [YN] \d+(?:\.\d+)? [1-9]\d* CP '
        r'\d+\.\d{2}\.\d{2}\.\d{3} \d+\.\d{2}\.\d{2}\.\d{3}(?: .*)?',
        rows[0], re.ASCII)
    if not row:
        raise ValueError(f'unsupported or incomplete CP row for {lpar}')
    return sid, lpar, start.isoformat(), f'{whole}.{millis}', row[1]


def extract(stream, cpc):
    if not re.fullmatch(r'[A-Za-z0-9@$#][A-Za-z0-9@$#._-]*', cpc):
        raise ValueError('expected a single CPC identifier')
    rows = []
    starts = set()
    page = None

    def finish():
        if page is None:
            return
        try:
            sid, lpar, stamp, duration, act = partition(page)
            if rows and (sid, lpar) != (rows[0][0], rows[0][2]):
                raise ValueError('mixed writer identities')
            if stamp in starts:
                raise ValueError('duplicate interval start')
            starts.add(stamp)
            rows.append((sid, cpc, lpar, stamp, duration, act))
        except ValueError as exc:
            raise ValueError(f'partition report at line {first}: {exc}') from exc

    for index, raw in enumerate(stream, 1):
        # JES PRINT retains the ASA control character in column one.
        line = ' '.join(raw[1:].split())
        if raw.startswith('1'):
            finish()
            page = None
        if 'PARTITIONDATAREPORT' in ''.join(raw.split()):
            if not raw.startswith('1') or not re.fullmatch(
                    r'PARTITIONDATAREPORT(?:PAGE[1-9]\d*)?', line.replace(' ', '')):
                raise ValueError(f'line {index}: unsupported partition heading')
            page, first = [], index
            if 'PAGE' in line:
                page.append(line[line.index('PAGE'):])
        elif page is not None:
            if raw.strip() and raw[0] not in ' 0-+':
                raise ValueError(f'line {index}: expected ASA carriage control')
            page.append(line)
        elif 'MVS PARTITION NAME' in line:
            raise ValueError(f'line {index}: missing partition heading')
    finish()
    if not rows:
        raise ValueError('no RMF Partition Data Report pages')
    return rows


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('report', help='UTF-8 JES PRINT text with ASA controls')
    cli.add_argument('--cpc', required=True, help='authoritative CPC identifier for this file')
    args = cli.parse_args(argv)
    try:
        with open(args.report, encoding='utf-8-sig', newline=None) as stream:
            rows = extract(stream, args.cpc)
        writer = csv.writer(sys.stdout, lineterminator='\n')
        writer.writerow(COLUMNS)
        writer.writerows(rows)
    except (OSError, ValueError, csv.Error) as exc:
        cli.exit(2, f'{cli.prog}: {exc}\n')


if __name__ == '__main__':
    main()
