"""Split the two-usage-month contributor fixture at an omitted site-local day."""
from argparse import ArgumentParser
from datetime import timedelta
from pathlib import Path
import sys

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.make_monthly_peak_contributors_demo import FEBRUARY, write_inputs
import smf70

OMITTED_START = FEBRUARY - timedelta(hours=12)
OMITTED_END = FEBRUARY + timedelta(hours=12)


def write(directory):
    capture, model, mapping, activity = write_inputs(directory)
    partial = directory / 'without-boundary-day.rdw'
    late = directory / 'late-boundary-day.rdw'
    with capture.open('rb') as source, partial.open('wb') as baseline, late.open('wb') as arrival:
        for record in smf70.iter_records(source):
            start = smf70.parse_record(record).start
            (arrival if OMITTED_START <= start < OMITTED_END else baseline).write(record)
    return capture, partial, late, model, mapping, activity


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    for path in write(parser.parse_args().directory):
        print(path)
