"""Opt-in RDW union through the normal CLI, with synthetic inputs."""
from datetime import date
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_monthly_job_peak_demo import write_inputs
from smf70 import iter_records, parse_record, read_mapping

ROOT = Path(__file__).resolve().parent
AUDIT = 'input-overlap-audit.json'


class OverlapInputsTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.output = self.root/'report.zip'

    def run_build(self, inputs, *options, model, merge=True):
        args = ['--merge-overlapping-inputs'] if merge else []
        return subprocess.run([sys.executable,str(ROOT/'cost_analyzer.py'),*map(str,inputs),
                               '--model',str(model),'--out',str(self.output),*args,*map(str,options)],
                              capture_output=True,text=True)

    def write_capture(self, name, records):
        path = self.root/name
        with path.open('wb') as stream:
            stream.writelines(records)
        return path

    def test_day_split_keeps_suites_same_name_runs_distinct(self):
        binary, model, mapping, activity = write_inputs(self.root)
        identity = read_mapping(mapping)
        early, late, jobs = [], [], []
        with binary.open('rb') as stream:
            for record in iter_records(stream):
                sample = parse_record(record,identity) if record[5] == 70 else None
                if sample is None:
                    jobs.append(record)
                elif sample.start.date() < date(2024,2,2):
                    early.append(record)
                else:
                    late.append(record)
        first = self.write_capture('through-feb-1.rdw',early+jobs)
        second = self.write_capture('after-feb-1.rdw',late+jobs)
        selection = ROOT/'examples/job-stc-suites-selection.json'
        completed = self.run_build([second,first],'--map',mapping,'--activity',activity,'--peak-jobs',
                                   '--job-stc-suites',selection,model=model)
        self.assertEqual(completed.returncode,0,completed.stderr)
        with ZipFile(self.output) as archive:
            report = json.loads(archive.read('job-stc-suites.json'))
            alpha = report['lpar_totals']['ALPHA']
            self.assertEqual(tuple(alpha[key]['cpt_plus_cps_seconds'] for key in ('captured','assigned','residual')),
                             ('164','92','72'))
            self.assertEqual(report['residual_run_hours'][0]['reader_start_local'],'2024-02-01T23:00:00')
            self.assertEqual(report['quality']['exact_duplicate_rows'],0)

