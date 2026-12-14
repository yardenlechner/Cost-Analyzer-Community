"""Generate a fully covered day-2 leap-February with exact custom-currency charges."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from make_demo import QUARTER_HOUR, SYSTEMS, rdw_record
from examples.make_evidence import record

EXAMPLES = Path(__file__).resolve().parent
START = datetime(2024, 2, 1, 23)
END = datetime(2024, 3, 2, 1)
PEAK = datetime(2024, 3, 1, 23)
PRICE = '9007199254740993.125'
PRODUCT = 'FIXED'


def write_inputs(destination):
    destination.mkdir(parents=True, exist_ok=True)
    capture = destination/'monthly-locale.rdw'
    activity = destination/'monthly-locale89.rdw'
    model = destination/'monthly-locale-model.json'
    with capture.open('wb') as out, activity.open('wb') as evidence:
        hour = START
        while hour < END:
            for number, system in enumerate(SYSTEMS):
                if number == 0:
                    levels = [101, 101, 100, 101] if hour == PEAK else [45, 46, 45, 46] if hour == PEAK-timedelta(hours=1) else [10]*4
                else:
                    levels = [1+number]*4
                for quarter, msu in enumerate(levels):
                    out.write(rdw_record(system, hour+quarter*QUARTER_HOUR, msu))
                evidence.write(record(system[2], hour, active=False))
            hour += timedelta(hours=1)
    data = json.loads((EXAMPLES/'evidence-model.json').read_text())
    data.update(start=START.isoformat(), end=END.isoformat(), usage_period='bmc',
                currency='DEMO', billing_months={'2024-02':'2024-06'},
                products={PRODUCT:{'flat_if_active':PRICE, 'activity':{'type':'no89', 'members':[
                    {'cpc':'CPC-A', 'lpar':'DEMOA1'}, {'cpc':'CPC-B', 'lpar':'DEMOB1'}]}}}, aggregate_groups=[])
    model.write_text(json.dumps(data, indent=2)+'\n')
    return (capture, activity), model


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('destination', type=Path)
    write_inputs(cli.parse_args().destination)
