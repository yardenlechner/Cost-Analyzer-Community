"""Coincident MVM family evidence through the ordinary CLI and Monthly Summary."""
from copy import deepcopy
import csv
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_pricingplex_mvm_demo import A, B, CHANGE, FAMILY, FIRST, PLEX, SECOND, write_inputs
from pricingplex import configured
from test_mvm_monthly import document
from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"
FILES = [EXAMPLES/name for name in ("pricingplex-mvm-70.rdw", "pricingplex-mvm-89.rdw", "pricingplex-mvm-model.json")]


def report(directory, *, edit=None, model_path=None, **gaps):
    if edit or gaps:
        capture, model = write_inputs(directory, **gaps)
        if edit:
            settings = json.loads(model.read_text())
            edit(settings)
            model.write_text(json.dumps(settings))
    else:
        *capture, model = FILES
        model = model_path or model
    output = directory/'output.zip'
    subprocess.run([sys.executable, str(ROOT/'cost_analyzer.py'), *(str(path) for path in capture),
                    '--model', str(model), '--map', str(EXAMPLES/'synthetic70-map.csv'),
                    '--show-prices', '--out', str(output)], check=True, capture_output=True)
    return ZipFile(output)


def payload(archive):
    return json.loads(archive.read('pricing-plex-monthly.json'))


def family(month):
    return next(row for row in month['rows'] if row.get('family') == FAMILY)


class PricingPlexMvmTests(unittest.TestCase):
    def test_exact_coincident_peak_and_unaffected_product_and_mvm_reports(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            files, settings = write_inputs(root/'generated')
            self.assertEqual([p.read_bytes() for p in (*files, settings)], [p.read_bytes() for p in FILES])
            with report(root) as archive:
                output = payload(archive)
                capacity = archive.read('capacity.json')
                mvm = archive.read('mvm-monthly.json')
                mvm_csv = archive.read('mvm-monthly.csv')
                _, preview = document(archive)
            with report(root, edit=lambda m: m['pricing_plexes'].pop(0)) as archive:
                legacy = payload(archive)
                self.assertEqual(capacity, archive.read('capacity.json'))
                self.assertEqual(mvm, archive.read('mvm-monthly.json'))
                self.assertEqual(mvm_csv, archive.read('mvm-monthly.csv'))
                _, prior = document(archive)
            for key in ('monthly','mvm','peaks','groups'):
                self.assertEqual(preview[key], prior[key])
            self.assertEqual(preview['pricing_plex'], output)
        jan, feb = output['months']
        self.assertEqual((jan['usage'], jan['period_end_exclusive'], feb['usage'], feb['period_start']),
                         ('2025-01', CHANGE.isoformat(), '2025-02', CHANGE.isoformat()))
        self.assertEqual((jan['expected_hours'], feb['expected_hours']), (744, 672))
        self.assertEqual([m['rows'][1] for m in output['months']], [m['rows'][0] for m in legacy['months']])
        self.assertNotIn('family_basis', legacy)
        self.assertNotIn('currency', json.dumps(output))
        self.assertIn('not native CMP', output['family_native_pricing'])
        left, right = family(jan), family(feb)
        self.assertEqual(left['versions'], [FIRST,SECOND])
        self.assertEqual(left['month_members'], [A,B])
        self.assertEqual(right['month_members'], [A])
        self.assertEqual((left['scheduled_hours'], left['rankable_hours'], left['outside_model_hours']), (744,4,740))
        self.assertEqual([h['contributors'][A]['msu'] for h in left['hours']], ['70','85','155','145'])
        self.assertEqual([h['contributors'][B]['msu'] for h in left['hours']], ['130','115','100','0'])
        self.assertEqual([h['msu'] for h in left['hours']], ['200','200','255','145'])
        self.assertEqual(left['levels'], [['255',['2025-02-01T22:00:00']],['200',['2025-02-01T20:00:00','2025-02-01T21:00:00']]])
        self.assertEqual(left['hours'][2]['contributors'][A]['lpars'], {'DEMOA1':'100','DEMOA2':'55'})
        self.assertEqual((left['hours'][2]['clock']['status'], left['hours'][2]['clock']['hour_utc']),
                         ('verified_utc','2025-02-01T20:00:00+00:00'))
        self.assertEqual(left['hours'][3]['contributors'][B], {'status':'inactive','msu':'0','lpars':{}})
        self.assertEqual(right['levels'][0], ['155',['2025-02-02T02:00:00']])
        self.assertTrue(all(h['contributors'][B] == {'status':'nonmember','msu':None} for h in right['hours']))
        self.assertTrue(all(h['msu'] == h['contributors'][A]['msu'] for h in right['hours']))
        self.assertIsNone(output['declared_schedules'][0]['membership'][1]['end'])

    def test_missing_included_member_does_not_become_zero(self):
        with TemporaryDirectory() as tmp:
            with report(Path(tmp), missing_capacity=[('DM03',2,1),('DM02',1,3),('DM03',6,0)],
                        missing_activity=[('DM01',0)]) as archive:
                jan, feb = [family(month) for month in payload(archive)['months']]
        self.assertEqual([h['msu'] for h in jan['hours']], [None,None,None,'145'])
        self.assertEqual([h['contributors'][A]['status'] for h in jan['hours']],
                         ['unknown_activity','missing_capacity','active','active'])
        self.assertEqual(jan['hours'][2]['contributors'][B], {'status':'missing_capacity','msu':None,'lpars':None})
        self.assertEqual(jan['hours'][2]['contributors'][A]['msu'], '155')
        self.assertEqual(jan['hours'][3]['contributors'][B]['msu'], '0')
        self.assertEqual((jan['unresolved_hours'],jan['levels']), (3,[['145',['2025-02-01T23:00:00']]]))
        self.assertEqual(feb['levels'][0], ['155',['2025-02-02T02:00:00']])
        self.assertEqual(feb['hours'][2]['contributors'][B]['status'], 'nonmember')

    def test_calendar_changes_usage_group_and_not_applicable_is_not_inactive(self):
        def edit(model):
            model['usage_period']='calendar'
            model['mvm']['cpc_months'][B]=['2025-01']
            model['pricing_plexes'][0]['membership'][0]['end']='2025-02-01T23:00:00'
        with TemporaryDirectory() as tmp, report(Path(tmp), edit=edit) as archive:
            [month] = payload(archive)['months']
        scope = family(month)
        self.assertEqual((month['usage'],month['period_start'],month['period_end_exclusive']),
                         ('2025-02','2025-02-01T00:00:00','2025-03-01T00:00:00'))
        self.assertEqual([h['status'] for h in scope['hours']], ['unresolved']*3+['no_membership']+['rankable']*4)
        self.assertEqual(scope['hours'][2]['contributors'][B], {'status':'not_applicable','msu':None,'lpars':None})
        self.assertEqual(scope['hours'][3]['contributors'][B]['status'],'nonmember')
        self.assertEqual(scope['no_membership_hours'],1)
        self.assertEqual(scope['levels'][0],['155',['2025-02-02T02:00:00']])

    def test_per_version_exclusion_then_family_union_and_all_excluded(self):
        def edit(model):
            model['exclude89'] = [
                dict(cpc=A,products=[FIRST],lpars=['DEMOA1'],start='2025-02-01T22:00:00',resume='2025-02-01T23:00:00'),
                dict(cpc=A,products=[FIRST,SECOND],start='2025-02-01T20:00:00',resume='2025-02-01T21:00:00'),
                dict(cpc=B,products=[FIRST,SECOND],start='2025-02-01T20:00:00',resume='2025-02-01T21:00:00'),
                dict(cpc=A,products=[FIRST,SECOND],start='2025-02-01T23:00:00',resume='2025-02-02T00:00:00'),
            ]
        with TemporaryDirectory() as tmp, report(Path(tmp), edit=edit) as archive:
            scope = family(payload(archive)['months'][0])
        self.assertEqual(scope['hours'][0]['status'], 'excluded')
        self.assertIsNone(scope['hours'][0]['msu'])
        self.assertEqual(scope['hours'][2]['msu'], '255')
        self.assertEqual(scope['hours'][2]['contributors'][A]['lpars'], {'DEMOA1':'100','DEMOA2':'55'})
        self.assertEqual(scope['hours'][3]['status'],'rankable')
        self.assertEqual(scope['hours'][3]['msu'],'0')

    def test_scope_names_are_disjoint_from_membership_identity_and_validated(self):
        model = json.loads(FILES[-1].read_text())
        first, product = model['pricing_plexes']
        for edits, pattern in (({'family':'unknown'},'unknown configured family'),
                               ({'product':FIRST},'one of product or family'),
                               ({'family':[]},'unknown configured family')):
            with self.subTest(edits=edits), self.assertRaisesRegex(ValueError,pattern):
                configured(dict(model,pricing_plexes=[dict(first,**edits)]))
        with self.assertRaisesRegex(ValueError,'competing membership'):
            configured(dict(model,pricing_plexes=[first,dict(first,name='Another family plex')]))
        with self.assertRaisesRegex(ValueError,'duplicate name and family'):
            configured(dict(model,pricing_plexes=[first,deepcopy(first)]))
        same_label = dict(first,family=FIRST)
        settings = dict(model,mvm=dict(model['mvm'],families={FIRST:[FIRST,SECOND]}),pricing_plexes=[same_label,product])
        self.assertEqual([(p.kind,p.label) for p in configured(settings)], [('family',FIRST),('product',FIRST)])

    def test_recorded_clock_conflict_withholds_coincident_but_not_individual_candidates(self):
        with TemporaryDirectory() as tmp, report(Path(tmp), clock_offsets={'DM03':10800}) as archive:
            jan, feb = payload(archive)['months']
        scope = family(jan)
        self.assertEqual(scope['levels'],[])
        self.assertEqual(scope['unresolved_hours'],4)
        self.assertTrue(all(hour['msu'] is None for hour in scope['hours']))
        self.assertEqual(scope['hours'][2]['clock'],
                         {'status':'conflicting_writer_clock','hour_utc':None,'writer_utc_candidates':{
                              A:{'DEMOA1':['2025-02-01T20:00:00+00:00'],'DEMOA2':['2025-02-01T20:00:00+00:00']},
                              B:{'DEMOB1':['2025-02-01T19:00:00+00:00']}}})
        # Even where B reports inactive zero, UTC contradiction prevents treating it as coincident.
        self.assertEqual(scope['hours'][3]['contributors'][B]['msu'],'0')
        self.assertEqual(scope['hours'][3]['status'],'unresolved')
        self.assertEqual(family(feb)['levels'][0],['155',['2025-02-02T02:00:00']])
        self.assertEqual(jan["rows"][1]["levels"],[])

    def test_mixed_writer_offsets_conflict_and_missing_clocks_stay_an_assumption(self):
        with TemporaryDirectory() as tmp, report(Path(tmp), clock_offsets={('DM02',2,3):3600}) as archive:
            jan = family(payload(archive)['months'][0])
        self.assertEqual(jan['hours'][2]['clock']['status'],'conflicting_writer_clock')
        self.assertIsNone(jan['hours'][2]['msu'])
        with TemporaryDirectory() as tmp, report(Path(tmp), missing_clocks=['DM03']) as archive:
            jan, feb = [family(month) for month in payload(archive)['months']]
        self.assertEqual(jan['hours'][2]['msu'],'255')
        self.assertEqual(jan['hours'][2]['clock']['status'],'site_clock_assumption')
        self.assertIsNone(jan['hours'][2]['clock']['hour_utc'])
        self.assertEqual(feb['hours'][2]['clock']['status'],'verified_utc')

    @unittest.skipUnless(os.environ.get('COST_ANALYZER_TEST_BROWSER'),'requires browser acceptance')
    def test_chromium_month_cpc_and_family_product_scope(self):
        with TemporaryDirectory() as tmp, report(Path(tmp)) as archive:
            page,_ = document(archive)
        probe = '''<script>
const send=payload=>navigator.sendBeacon('/result',JSON.stringify(payload));
(async()=>{
 const id=x=>document.getElementById(x);
 function scope(expected,action){
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(new Error('Unexpected scope '+location.hash)),4000);
    function changed(event){if(new URL(event.newURL).hash===expected){clearTimeout(timer);removeEventListener('hashchange',changed);resolve()}}
    addEventListener('hashchange',changed);action();
  });
 }
 const grid=x=>Array.from(id(x).querySelectorAll('tbody tr'),tr=>Array.from(tr.cells,td=>td.textContent));
 const blobs=new Map(),url=URL.createObjectURL.bind(URL);
 URL.createObjectURL=blob=>{const address=url(blob);blobs.set(address,blob);return address};
 let csv;
 HTMLAnchorElement.prototype.click=function(){csv=blobs.get(this.href).text()};
 await scope('#monthly',()=>document.querySelector('[data-view="monthly"]').click());
 const select=id('plexScope');
 id('plexCsv').click();
 const jan={csv:await csv,peaks:grid('plexPeaks'),hours:grid('plexHours'),period:id('plexPeriod').textContent};
 select.selectedIndex=1;select.onchange();
 id('plexCsv').click();
 const product={csv:await csv,peaks:grid('plexPeaks')};
 select.selectedIndex=0;select.onchange();
 await scope('#monthly?usage=2025-01&cpc=CPC-A',()=>id('monthCpcs').querySelector('input[value="CPC-B"]').click());
 const partial={hidden:id('plexBody').hidden,disabled:id('plexCsv').disabled,note:id('plexScopeNote').textContent};
 await scope('#monthly?usage=2025-02&cpc=CPC-A',()=>{id('usageMonth').value='2025-02';id('usageMonth').onchange()});
 id('plexCsv').click();
 const feb={csv:await csv,peaks:grid('plexPeaks'),hours:grid('plexHours'),period:id('plexPeriod').textContent};
 send({jan,feb,product,partial});
})().catch(e=>send({error:String(e)}));
</script>'''
        got = run_browser_page(page+probe,os.environ['COST_ANALYZER_TEST_BROWSER'])
        self.assertIn('jan',got,got)
        self.assertTrue(got['partial']['hidden'] and got['partial']['disabled'])
        self.assertIn(B,got['partial']['note'])
        self.assertEqual(got['jan']['peaks'][0],['First peak','255','1','2025-02-01 22:00:00'])
        self.assertEqual(got['product']['peaks'][0][:3],['First peak','200','2'])
        self.assertEqual(got['feb']['peaks'][0],['First peak','155','1','2025-02-02 02:00:00'])
        self.assertIn('DEMOA1 100, DEMOA2 55',got['jan']['hours'][2][-2])
        self.assertEqual(got['feb']['hours'][2][-1], 'Not a member')
        for key,month,wanted in (('jan','2025-01','255'),('feb','2025-02','155')):
            rows = list(csv.DictReader(StringIO(got[key]['csv'].lstrip('\ufeff'))))
            self.assertEqual({r['Usage month'] for r in rows},{month})
            self.assertTrue(all(r['Family']==FAMILY and r['PricingPlex']==PLEX for r in rows))
            self.assertEqual([r['Aggregate MSU'] for r in rows if r['Peak tier']=='First peak' and r['Aggregate MSU']], [wanted])
            self.assertEqual({r['Period end (exclusive)'] for r in rows}, {CHANGE.isoformat() if key=='jan' else '2025-03-02T00:00:00'})
            lpars = [json.loads(r['Eligible LPAR contributions MSU']) for r in rows if r['Peak tier']=='First peak' and r['CPC']==A]
            self.assertEqual(lpars,[{'DEMOA1':'100','DEMOA2':'55'}])
            if key=='jan':
                self.assertEqual([r['CPC contribution MSU'] for r in rows if r['CPC evidence']=='Rankable (inactive)'],['0'])
                self.assertEqual({r['Equivalent UTC hour start'] for r in rows if r['Peak tier']=='First peak'},
                                 {'2025-02-01T20:00:00+00:00'})
        ordinary = list(csv.DictReader(StringIO(got['product']['csv'].lstrip('\ufeff'))))
        self.assertEqual({r['Product'] for r in ordinary},{FIRST})
        self.assertNotIn('Family',ordinary[0])
