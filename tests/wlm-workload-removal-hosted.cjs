/* Real browser analysis with missing evidence, and the full offline removal demo. */
const assert=require('node:assert/strict');
const {execFileSync,spawn}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {chromium}=require('playwright');

const project=resolve(__dirname,'..');
const slug='wlm-workload-removal';
const member=(zip,name)=>execFileSync('unzip',['-p',zip,name]);
const summary=(root,gap)=>{
  const file=suffix=>join(root,'lpar-removal-'+suffix);
  const plan=join(project,'examples',slug+'-plan.json'), zip=join(root,'cli.zip');
  execFileSync('python3',['examples/make_lpar_removal.py',root,...(gap ? ['--gap','selected-after'] : [])],{cwd:project});
  execFileSync('python3',['cost_analyzer.py',file('capture.rdw'),'--model',file('model.json'),'--map',file('sid-map.csv'),
    '--wlm-workload-removal',plan,'--out',zip],{cwd:project});
  return {model:file('model.json'),mapping:file('sid-map.csv'),wlm_workload_removal:plan,capture:file('capture.rdw'),zip};
};

(async()=>{
  const tmp=mkdtempSync(join(tmpdir(),'ca-wlm-workload-removal-'));
  let server,browser;
  try{
    const complete=summary(join(tmp,'complete'),false), gap=summary(join(tmp,'gap'),true);
    server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],
      {cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}});
    const port=await new Promise((res,rej)=>{
      const timer=setTimeout(()=>rej(new Error('HTTP server did not start')),8000);
      server.stdout.on('data',data=>{
        const match=/port ([0-9]+)/.exec(String(data));
        if(match){clearTimeout(timer);res(match[1]);}
      });
      server.on('error',rej);
    });
    browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_TEST_BROWSER,headless:true,args:['--no-proxy-server']});
    const page=await browser.newPage({acceptDownloads:true});
    const save=async element=>(await Promise.all([page.waitForEvent('download'),element.click()]))[0];
    async function verify(frame,withGap,zip) {
      await frame.getByRole('heading',{name:'WLM workload removal plan',exact:true}).waitFor();
      const row=(table,index)=>frame.locator(`#wlm-removal-${table} tbody tr`).nth(index).locator('td').allTextContents();
      assert.deepEqual(await row('totals',0),withGap?['4','5','80','—']:['5','5','80','80']);
      assert.deepEqual((await row('hours',3)).slice(2),['measured','80','80','40','120','40','140','60']);
      assert.deepEqual((await row('hours',4)).slice(2,5),withGap?['unmeasured period','—','—']:['measured','0','0']);
      assert.deepEqual((await row('windows',0)).slice(2),['3','1','4','4','4','4','80','60','95','75']);
      assert.deepEqual((await row('windows',1)).slice(6),withGap?['3','4','—','52.5','—','86.25']:['4','4','72.5','52.5','106.25','86.25']);
      await frame.getByText('LPAR and WLM service-period evidence',{exact:true}).click();
      assert.equal(await frame.locator('#wlm-removal-workloads tbody tr').nth(18).isVisible(),true);
      for(const name of [slug+'.csv',slug+'.json',slug+'-input.json']){
        const file=await save(frame.locator(`a[download="${name}"]`));
        assert.equal(file.suggestedFilename(),name);
        assert.deepEqual(readFileSync(await file.path()),member(zip,name));
      }
    }
    await page.goto(`http://127.0.0.1:${port}/SMF-Workbench.html`);
    await page.locator('#files').setInputFiles(gap.capture);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    for(const name of ['model','mapping','wlm_workload_removal'])
      await page.locator(`#full-form input[name="${name}"]`).setInputFiles(gap[name]);
    await page.locator('#run-full').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
    const full=page.frameLocator('#full-links iframe');
    await full.getByRole('link',{name:'WLM workload removal plan ↗',exact:true}).click();
    await page.locator(`#full-links iframe[data-loaded="${slug}.html"]`).waitFor();
    await verify(full,true,gap.zip);
    const zip=await save(page.locator('#full-links a[download="report.zip"]'));
    assert.deepEqual(member(await zip.path(),slug+'.json'),member(gap.zip,slug+'.json'));
    const standalone='https://portable.example.invalid/Start.html';
    await page.route('**/*',route=>route.request().url()===standalone
      ? route.fulfill({body:readFileSync(join(project,'Start.html')),contentType:'text/html'}) : route.abort());
    await page.goto(standalone+'#'+slug,{waitUntil:'domcontentloaded',timeout:90000});
    await verify(page.frameLocator('#'+slug),false,complete.zip);
    console.log('Hosted service-period gap, standalone measured zero, and CLI-identical downloads verified.');
  }finally{
    await browser?.close();
    server?.kill();
    rmSync(tmp,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
