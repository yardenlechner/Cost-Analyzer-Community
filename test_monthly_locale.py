"""Browser regression from the normal monthly CLI and exact model values."""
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

from examples.make_monthly_locale_demo import PRICE, write_inputs
from test_base_tier_pricing import AT_TIER, build as build_composite
from test_product_export_browser import run_browser_page
from test_usage_period import built

ROOT = Path(__file__).resolve().parent
BROWSER = os.getenv('COST_ANALYZER_TEST_BROWSER')
HELPERS = r"""
const ship=value=>fetch('/result',{method:'POST',body:JSON.stringify(value)});
const id=x=>document.getElementById(x);
const rows=(x)=>Array.from(document.querySelectorAll('#'+x+' tbody tr'),r=>Array.from(r.cells,c=>c.textContent));
const hashes=[];
const change=(action)=>new Promise((resolve,reject)=>{
 const timeout=setTimeout(()=>reject(new Error('No change from '+location.hash)),4000);
 addEventListener('hashchange',()=>{clearTimeout(timeout);hashes.push(location.hash);resolve()},{once:true});
 action();
});
const select=(name,value)=>{id(name).value=value;id(name).onchange()};
let download;
const blobs=new Map(), create=URL.createObjectURL.bind(URL);
URL.createObjectURL=blob=>{const url=create(blob);blobs.set(url,blob);return url};
HTMLAnchorElement.prototype.click=function(){download=blobs.get(this.href).text()};
const csvOf=async(name='monthCsv')=>{id(name).click();return await download};
const snapshot=()=>({period:id('monthPeriod').textContent, rows:rows('monthReport'), scope:id('monthScope').textContent,
 chart:id('monthChartTitle').textContent, locale:id('monthLocale').value, keys:hashes, formatNote:id('monthFormatNote').textContent});
"""


def probe(code):
    return '<script>'+HELPERS+'\n(async()=>{'+code+'\n})().catch(e=>ship({error:String(e)}));</script>'


def run_cli(directory, *, prices):
    paths, model = write_inputs(directory)
    out = directory/'locale.zip'
    cli = [sys.executable, str(ROOT/'cost_analyzer.py'), *map(str, paths), '--model', str(model), '--map',
           str(ROOT/'examples'/'synthetic70-map.csv'), '--out', str(out)]
    subprocess.run(cli+(['--show-prices'] if prices else []), check=True, capture_output=True)
    return out


@unittest.skipUnless(BROWSER,'requires browser acceptance')
class MonthlyLocaleTests(unittest.TestCase):
    def test_composite_price_components_format_without_changing_csv(self):
        with TemporaryDirectory() as temp, build_composite(Path(temp)) as archive:
            page=archive.read('summary.html').decode()
        result=run_browser_page(page+probe(r"""
 await change(()=>{location.hash='monthly?usage=2024-02&cpc=CPC-A'});
 const legacy=await csvOf();
 await change(()=>select('monthLocale','fr-FR'));
 const french=await csvOf(), cells=rows('monthReport');
 const header=Array.from(document.querySelectorAll('#monthReport th'),x=>x.textContent);
 ship({header,cells,legacy,french,note:!id('monthCompositeNote').hidden});
"""),BROWSER)
        self.assertIn('header',result,result)
        self.assertTrue(result['note'])
        self.assertEqual(result['legacy'], result['french'])
        row=next(dict(zip(result['header'], cells)) for cells in result['cells'] if cells[:2]==['CPC-A',AT_TIER])
        self.assertEqual([row[key] for key in ('Applied base charge (DEMO)','Tiered usage charge (DEMO)','Scenario charge (DEMO)')],
                         ['110\u00a0DEMO','29,25\u00a0DEMO','139,25\u00a0DEMO'])

    def test_priced_bmc_values_hash_scope_chart_and_canonical_csv(self):
        with TemporaryDirectory() as temp, ZipFile(run_cli(Path(temp), prices=True)) as z:
            page = z.read('summary.html').decode()
        result = run_browser_page(page+probe(r"""
 const nav=view=>document.querySelector('[data-view="'+view+'"]').click();
 await change(()=>nav('monthly'));await change(()=>select('usageMonth','2024-02'));
 const allRows=snapshot().rows;
 await change(()=>document.querySelector('#monthCpcs input[value="CPC-B"]').click());
 const before=snapshot(), raw=await csvOf();
 await change(()=>select('monthLocale','fr-FR'));
 const french=snapshot(), frCsv=await csvOf();
 await change(()=>nav('overview'));await change(()=>nav('monthly'));
 const restored=snapshot();
 let print;
 window.print=()=>{print=[document.body.classList.contains('printMonthly'),id('monthPeriod').textContent,rows('monthReport')[1][7]]};
 id('monthPdf').click();dispatchEvent(new Event('afterprint'));
 await change(()=>select('monthLocale','en-US'));
 const english=snapshot(), enCsv=await csvOf();
 const toggle=()=>document.querySelector('#monthCpcs input[value="CPC-A"]').click();
 await change(toggle);
 const empty=[id('monthCsv').disabled,id('monthPdf').disabled,id('monthLocale').value,location.hash];
 await change(toggle);
 await change(()=>select('monthLocale',''));
 const returned=snapshot();
 await change(()=>{location.hash='#monthly?usage=2024-02&cpc=CPC-A&locale=not-supported'});
 const fallback=snapshot();
 ship({allRows,before,raw,french,frCsv,restored,english,enCsv,returned,fallback,empty,print,printRemoved:!document.body.classList.contains('printMonthly'),hashes});
"""), BROWSER)
        self.assertIn('english', result, result)
        self.assertEqual(result['hashes'][0], '#monthly')
        self.assertIn('#monthly?usage=2024-02&cpc=CPC-A&locale=fr-FR', result['hashes'])
        self.assertIn('#monthly?usage=2024-02&cpc=CPC-A&locale=en-US', result['hashes'])
        self.assertEqual(result['hashes'][-2], '#monthly?usage=2024-02&cpc=CPC-A')
        self.assertEqual(result['empty'], [True,True,'en-US','#monthly?usage=2024-02&empty=1&locale=en-US'])
        self.assertEqual(result['before']['rows'], result['returned']['rows'])
        self.assertEqual(result['before']['rows'], result['fallback']['rows'])
        self.assertEqual(result['french']['rows'], result['restored']['rows'])
        self.assertIn('Billing month 2024-06 · CPCs: CPC-A', result['french']['scope'])
        self.assertIn('02/02/2024 00:00:00 site local inclusive to 02/03/2024 00:00:00 site local exclusive', result['french']['period'])
        self.assertIn('02/02/2024 12:00:00 AM site local inclusive to 03/02/2024 12:00:00 AM site local exclusive', result['english']['period'])
        self.assertEqual(result['french']['rows'][1][2:6], ['100,75 [1]', '01/03/2024 23:00:00 site local', '45,5 [1]', '01/03/2024 22:00:00 site local'])
        self.assertEqual(result['english']['rows'][1][2:6], ['100.75 [1]', '03/01/2024 11:00:00 PM site local', '45.5 [1]', '03/01/2024 10:00:00 PM site local'])
        self.assertEqual(result['french']['rows'][1][7:10], ['9\u202f007\u202f199\u202f254\u202f740\u202f993,125\u00a0DEMO',
            '89\u202f401\u202f481\u202f436\u202f635,16749379652605\u00a0DEMO', '0\u00a0DEMO'])
        self.assertEqual(result['english']['rows'][1][7], 'DEMO\u00a09,007,199,254,740,993.125')
        self.assertEqual(result['allRows'][-1][7], '18014398509481986.250')
        self.assertIn('01/03/2024 23:00:00 site local · 100,75 MSU', result['french']['chart'])
        self.assertEqual(result['print'], [True,result['french']['period'],result['french']['rows'][1][7]])
        self.assertTrue(result['printRemoved'])
        self.assertEqual(result['raw'], result['frCsv'])
        self.assertEqual(result['raw'], result['enCsv'])
        rows = list(csv.DictReader(StringIO(result['raw'].lstrip('\ufeff'))))
        row = next(item for item in rows if item['CPC']=='CPC-A' and item['Scope']=='FIXED')
        self.assertEqual((row['Scenario charge (DEMO)'], row['Peak MSU'], row['Peak hour(s)']), (PRICE, '100.75 [1]', '2024-03-01 23:00:00'))
        self.assertEqual(row['Period start (inclusive)'], '2024-02-02T00:00:00')
        self.assertEqual(row['Period end (exclusive)'], '2024-03-02T00:00:00')

    def test_calendar_cutoff_public_price_visibility_and_bmc_mvm(self):
        with TemporaryDirectory() as temp:
            directory=Path(temp)
            with built(directory, mode='calendar', prices=False) as archive:
                calendar=archive.read('summary.html').decode()
            with built(directory, mode='bmc', prices=False) as archive:
                bmc=archive.read('summary.html').decode()
        view=probe(r"""
 await change(()=>document.querySelector('[data-view="monthly"]').click());
 await change(()=>select('monthLocale','fr-FR'));
 const selected=snapshot(), text=await csvOf(), mvm=rows('mvmReport');
 const mvmCsv=id('mvmCsv').disabled?null:await csvOf('mvmCsv');
 ship({selected,text,mvm,mvmCsv,report:id('report').textContent});
""")
        cal = run_browser_page(calendar+view, BROWSER)
        feb = run_browser_page(bmc+view, BROWSER)
        for result in (cal,feb):
            self.assertIn('selected',result,result)
            self.assertNotIn('Scenario charge',result['text'])
            self.assertNotIn('"currency"',result['report'])
            self.assertNotIn('"cost_table"',result['report'])
        self.assertIn('01/02/2024 00:00:00 site local inclusive to 01/03/2024 00:00:00 site local exclusive',cal['selected']['period'])
        self.assertIn('02/01/2024 00:00:00 site local inclusive to 02/02/2024 00:00:00 site local exclusive',feb['selected']['period'])
        self.assertIn('01/02/2024 20:00:00 site local',feb['mvm'][0][5])
        self.assertIn('2024-02-01 20:00:00',feb['mvmCsv'])
