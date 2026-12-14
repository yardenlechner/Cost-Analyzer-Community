"""Normal CLI and report evidence for a site-declared SVC link and exact removal."""
from copy import deepcopy
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_usage_period_demo import DECLARED, MAP, REGISTERED, write_inputs
from single_version_charging import csv_bytes, evaluate, json_bytes
from test_mvm_monthly import document
from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent
PRIOR = ROOT/'examples'/'svc-prior-terms.json'
LINK = ROOT/'examples'/'svc-link.json'
CLEAR = ROOT/'examples'/'svc-clear.json'


class SingleVersionChargingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.inputs, self.model = write_inputs(self.directory, mvm_audit=True)

    def run_cli(self, name, *, terms=None, edit=None, prices=False, model=None, adjustment=None, fail=False):
        output = self.directory / (name + '.zip')
        flags = []
        for key, path in (('--svc-terms', terms), ('--svc-edit', edit), ('--adjust-cost-coefficients', adjustment)):
            if path is not None:
                flags.extend([key, str(path)])
        result = subprocess.run([sys.executable, str(ROOT/'cost_analyzer.py'), *(str(p) for p in self.inputs),
                                 '--map', str(MAP), '--model', str(model or self.model), '--out', str(output),
                                 *flags, *(['--show-prices'] if prices else [])], capture_output=True)
        if fail:
            self.assertEqual(result.returncode, 2, result.stderr)
            return result.stderr.decode()
        self.assertEqual(result.returncode, 0, result.stderr)
        return output

    def file(self, name, item):
        path = self.directory / name
        path.write_text(item if isinstance(item, str) else json.dumps(item), encoding='utf-8')
        return path

    def test_normal_link_and_clear_exact_term_preserve_disjoint_term_and_mvm(self):
        bare_path = self.run_cli('bare', prices=True)
        linked_path = self.run_cli('linked', terms=PRIOR, edit=LINK, prices=True)
        hidden_path = self.run_cli('hidden', terms=PRIOR, edit=LINK)
        with ZipFile(bare_path) as bare, ZipFile(linked_path) as linked, ZipFile(hidden_path) as hidden:
            self.assertFalse(any(name.startswith('svc-') for name in bare.namelist()))
            for key in ('capacity.json','mvm-monthly.json','mvm-monthly.csv','product-audit.csv','intervals.csv'):
                self.assertEqual(linked.read(key), bare.read(key),key)
            self.assertEqual(document(linked)[1]['monthly'], document(bare)[1]['monthly'])
            self.assertIn(b'href="svc-audit.html"',linked.read('summary.html'))
            self.assertIn(b'standalone and not adjusted for SVC',linked.read('summary.html'))
            for key in ('svc-audit.json','svc-audit.csv','svc-audit.html','svc-terms.json','svc-edit-input.json'):
                self.assertEqual(linked.read(key),hidden.read(key),key)
            audit = json.loads(linked.read('svc-audit.json'))
            self.assertIsNone(audit['charge'])
            before, jan, feb, march, april = audit['rows']
            self.assertEqual([r['usage_month'] for r in audit['rows']],
                             ['2023-12','2024-01','2024-02','2024-03','2024-04'])
            self.assertEqual([r['edit_phase'] for r in audit['rows']], ['before','during','after','after','after'])
            self.assertEqual((before['phase'], feb['phase'], april['phase']), ('before','between','after'))
            self.assertEqual((jan['state_before'],jan['state_after'],jan['transition']),('not_linked','linked','linked'))
            self.assertEqual((jan['period_end_exclusive'],feb['period_start']),('2024-02-02T00:00:00',)*2)
            self.assertEqual((jan['product_equivalence'],jan['modeled_family_evidence']),
                             ('not_verified','same_declared_mvm_family'))
            self.assertEqual(jan['concurrent_modeled_mvm_cpcs'],['CPC-A'])
            self.assertEqual(feb['concurrent_modeled_mvm_cpcs'],[])
            self.assertEqual((march['state_before'],march['state_after'],march['in_model']),('linked','linked',False))
            self.assertTrue(all(r['svc_eligibility']=='not_verified' and r['older_version_waiver'] is None for r in audit['rows']))
            fields = list(csv.DictReader(io.StringIO(linked.read('svc-audit.csv').decode('utf-8-sig'))))
            self.assertEqual((fields[1]['usage_month'], fields[1]['state_after']), ('2024-01','linked'))
            self.assertEqual(json.loads(fields[1]['term_after']), jan['term_after'])
            self.assertEqual(fields[1]['older_version_waiver'],'')
            saved, replay = [self.directory / key for key in ('svc-terms.json','svc-edit-input.json')]
            saved.write_bytes(linked.read(saved.name))
            replay.write_bytes(linked.read(replay.name))
            with ZipFile(self.run_cli('replayed', terms=PRIOR, edit=replay)) as again:
                for member in ('svc-audit.json','svc-audit.csv','svc-terms.json','svc-edit-input.json'):
                    self.assertEqual(again.read(member),linked.read(member),member)
            with ZipFile(self.run_cli('saved', terms=saved)) as again:
                self.assertNotIn('svc-edit-input.json',again.namelist())
                self.assertEqual(again.read('svc-terms.json'),linked.read('svc-terms.json'))
                row = json.loads(again.read('svc-audit.json'))['rows'][1]
                self.assertEqual((row['state_after'],row['transition'],row['edit_phase']),('linked','unchanged',None))
        with ZipFile(self.run_cli('cleared', terms=saved, edit=CLEAR)) as cleared:
            after = json.loads(cleared.read('svc-audit.json'))
            self.assertEqual(after['terms_after'], json.loads(PRIOR.read_bytes())['terms'])
            row = after['rows'][1]
            self.assertEqual((row['state_before'],row['state_after'],row['transition']),('linked','not_linked','cleared'))
            self.assertEqual(after['rows'][3]['state_after'],'linked')
            clear_replay = self.directory/'clear-replay.json'
            clear_replay.write_bytes(cleared.read('svc-edit-input.json'))
            with ZipFile(self.run_cli('clear-again', terms=saved, edit=clear_replay)) as again:
                self.assertEqual(again.read('svc-audit.json'),cleared.read('svc-audit.json'))
        self.assertEqual(len(json.loads(saved.read_bytes())['terms']), 2)
        self.assertEqual(len(json.loads(PRIOR.read_bytes())['terms']), 1)

    def test_invalid_scope_overlap_and_drift_cannot_replace_report(self):
        output = self.run_cli('existing', terms=PRIOR, edit=LINK)
        good = output.read_bytes()
        request = json.loads(LINK.read_bytes())
        state = json.loads(PRIOR.read_bytes())
        model = json.loads(self.model.read_bytes())
        model['products']['NEXT'] = {}
        third = self.file('third.json',model)
        sample = request['term']
        wrong = [
            ({'older_product':REGISTERED}, 'distinct newer'),
            ({'newer_product':'demo-registered'}, 'exact configured'),
            ({'end_usage_month_exclusive':'2024-01'}, 'increasing'),
            ({'start_usage_month':'2024-1'}, 'YYYY-MM usage month'),
            ({'start_usage_month':'2024-03','end_usage_month_exclusive':'2024-04'}, 'duplicate SVC term'),
            ({'older_product':'NEXT','start_usage_month':'2024-03','end_usage_month_exclusive':'2024-04'}, 'conflicting overlapping'),
            ({'newer_product':DECLARED,'older_product':REGISTERED,'start_usage_month':'2024-03',
              'end_usage_month_exclusive':'2024-04'}, 'conflicting overlapping'),
        ]
        for term_patch, expected in wrong:
            with self.subTest(term_patch=term_patch, expected=expected):
                edit = self.file('wrong.json',dict(request, term=dict(sample, **term_patch)))
                self.assertIn(expected,self.run_cli('existing',terms=PRIOR,edit=edit,model=third,fail=True))
                self.assertEqual(output.read_bytes(),good)
        wrong = self.file('wrong.json',dict(request, usage_period='calendar'))
        self.assertIn('model usage_period', self.run_cli('existing',terms=PRIOR,edit=wrong,fail=True))
        duplicate = self.file('duplicate.json', LINK.read_text().replace('"action": "link"', '"action": "clear", "action": "link"'))
        self.assertIn('duplicate JSON key',self.run_cli('existing',terms=PRIOR,edit=duplicate,fail=True))
        same_model = self.file('duplicate-model.json',self.model.read_text().replace('"usage_period": "bmc"',
                                    '"usage_period": "calendar", "usage_period": "bmc"'))
        self.assertIn('Single Version Charging model: duplicate JSON key',
                      self.run_cli('existing',terms=PRIOR,edit=LINK,model=same_model,fail=True))
        self.assertIn('must match one existing term exactly',self.run_cli('existing',terms=PRIOR,edit=CLEAR,fail=True))
        with ZipFile(output) as archive:
            raw_replay = json.loads(archive.read('svc-edit-input.json'))
        replay = self.file('replay.json',raw_replay)
        self.assertIn('bound SVC edit',self.run_cli('existing',terms=PRIOR,edit=replay,model=third,fail=True))
        self.assertIn('bound SVC edit',self.run_cli('existing',edit=replay,fail=True))
        changed = self.file('changed-replay.json',dict(raw_replay, action='clear'))
        self.assertIn('bound SVC edit',self.run_cli('existing',terms=PRIOR,edit=changed,fail=True))
        bad_state = self.file('bad-state.json',dict(state,terms=[*state['terms'], *state['terms']]))
        self.assertIn('duplicate SVC term',self.run_cli('existing',terms=bad_state,fail=True))
        self.assertEqual(output.read_bytes(),good)
        target = self.directory/'unpublished.zip'
        self.assertIn('exactly',self.run_cli('unpublished',edit=CLEAR,fail=True))
        self.assertFalse(target.exists())

    def test_calendar_family_unknown_and_adjacent_terms(self):
        config = json.loads(self.model.read_bytes())
        del config['mvm']
        config['usage_period'] = 'calendar'
        config['products']['NEXT'] = {'activity': {'type': 'no89', 'members': 'NONE'}}
        model = self.file('calendar.json',config)
        term = json.loads(LINK.read_bytes())['term']
        earlier = dict(term,start_usage_month='2024-01',end_usage_month_exclusive='2024-02')
        state = self.file('calendar-state.json',dict(schema='workbench-svc-terms-v1',usage_period='calendar',terms=[earlier]))
        following = dict(earlier,newer_product='NEXT',older_product=REGISTERED,start_usage_month='2024-02',end_usage_month_exclusive='2024-03')
        edit = self.file('calendar-edit.json',dict(schema='workbench-svc-edit-v1',usage_period='calendar',action='link',term=following))
        with ZipFile(self.run_cli('calendar',terms=state,edit=edit,model=model)) as result:
            audit = json.loads(result.read('svc-audit.json'))
            chosen = next(r for r in audit['rows'] if r['newer_product']=='NEXT' and r['usage_month']=='2024-02')
            self.assertEqual(chosen['period_start'],'2024-02-01T00:00:00')
            self.assertEqual(chosen['modeled_family_evidence'],'not_corroborated')
            self.assertEqual(chosen['svc_eligibility'],'not_verified')
            self.assertTrue(chosen['in_model'])
        maxed = deepcopy(config)
        maxed['products']['ANOTHER'] = {'activity': {'type': 'no89', 'members': 'NONE'}}
        maxed['mvm'] = dict(families={'A':[REGISTERED,DECLARED],'B':['NEXT','ANOTHER']},
                             cpc_months={'CPC-A':['2024-02']})
        model = self.file('different-families.json',maxed)
        self.assertIn('different declared MVM families',
                      self.run_cli('cross-family',terms=state,edit=edit,model=model,fail=True))

    def test_spreadsheet_labels_and_terms_only(self):
        policy = dict(usage_period='calendar', start='2025-02-01T00:00:00', end='2025-02-01T04:00:00',
                      products={'=new':{},'<old>':{}})
        term = dict(newer_product='=new',older_product='<old>',start_usage_month='2025-02',end_usage_month_exclusive='2025-03')
        state = dict(schema='workbench-svc-terms-v1',usage_period='calendar',terms=[term])
        saved, replay, audit = evaluate(policy, json_bytes(state))
        self.assertEqual(saved,state)
        self.assertIsNone(replay)
        self.assertIn(b"\"'=new\"",csv_bytes(audit))
        self.assertTrue(all(r['transition']=='unchanged' for r in audit['rows']))

    def test_bound_edit_requires_same_effective_model_when_combined_with_price_editor(self):
        adjustment = self.file('coefficients.json',dict(schema='workbench-cost-coefficients-v1', table='Renewal',
            percentage='10', targets=[dict(product=REGISTERED, coefficient='rate', up_to=None)]))
        with ZipFile(self.run_cli('combined', terms=PRIOR, edit=LINK, adjustment=adjustment, prices=True)) as archive:
            self.assertIn('cost-coefficients.json',archive.namelist())
            replay = self.file('combined-replay.json',json.loads(archive.read('svc-edit-input.json')))
            audit = archive.read('svc-audit.json')
        self.assertIn('bound SVC edit',self.run_cli('missing-adjustment',terms=PRIOR,edit=replay,fail=True))
        with ZipFile(self.run_cli('same-adjustment',terms=PRIOR,edit=replay,adjustment=adjustment)) as archive:
            self.assertEqual(archive.read('svc-audit.json'),audit)
            self.assertNotIn('cost-coefficients.json',archive.namelist())

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
    def test_capacity_report_opens_audited_bmc_boundary(self):
        with ZipFile(self.run_cli('page',terms=PRIOR,edit=LINK)) as report:
            summary = report.read('summary.html').decode()
            page = report.read('svc-audit.html').decode()
        follow = """<script>document.querySelector('a[href="svc-audit.html"]').click()</script>"""
        probe = """<script>
const month=document.querySelector('#svc-month'), row=()=>[...document.querySelector('#svc-rows tbody tr:not([hidden])').cells].map(c=>c.textContent);
const link=row();month.value='2024-02';month.dispatchEvent(new Event('change'));const after=row();
const exports=[...document.querySelectorAll('a[download]')].map(a=>a.download);
fetch('/result',{method:'POST',body:JSON.stringify({link,after,exports})});
</script>"""
        got = run_browser_page(summary+follow, os.environ['COST_ANALYZER_TEST_BROWSER'], {'/svc-audit.html':page+probe})
        self.assertEqual(got['link'][3:10],[REGISTERED,DECLARED,'During','During','Not linked','Linked','Linked'])
        self.assertEqual(got['after'][6:10],['After','Not linked','Not linked','Unchanged'])
        self.assertIn('2024-02-02',got['after'][1])
        self.assertEqual(got['exports'], ['svc-terms.json','svc-audit.csv','svc-audit.json','svc-edit-input.json'])
