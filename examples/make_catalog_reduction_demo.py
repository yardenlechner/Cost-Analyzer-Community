"""Build two Workbench reduction CSVs around a synthetic day-2 month boundary."""
import argparse
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.make_usage_period_demo import END, START, write_inputs

BOUNDARY = datetime(2024,2,2)


def write_reductions(path, start, end, amount):
    with path.open('w', encoding='utf-8-sig', newline='') as file:
        out = csv.writer(file)
        out.writerow(('cpc','lpar','hour','component','reduction_msu'))
        while start < end:
            for cpc,lpar,units in (('CPC-A','DEMOA1',amount),('CPC-A','DEMOA2',0),('CPC-B','DEMOB1',0)):
                out.writerow((cpc,lpar,start.isoformat(),'SITE',units))
            start += timedelta(hours=1)
    return path


def write(root):
    capture, config = write_inputs(root)
    model = json.loads(config.read_text())
    model['reduction_policy'] = {'components':['SITE'], 'cpc_components':['SITE'],
                                 'product_components':{key:['SITE'] for key in model['products']}}
    config.write_text(json.dumps(model,indent=2)+'\n')
    jan = write_reductions(root/'january.csv', START, BOUNDARY, 10)
    feb = write_reductions(root/'february.csv', BOUNDARY, END, 20)
    return capture, config, jan, feb


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    write(parser.parse_args().directory)
