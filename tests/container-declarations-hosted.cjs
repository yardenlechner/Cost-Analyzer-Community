/* Real hosted upload, native declaration audit round trips and portable downloads. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {spawn,execFileSync}=require('node:child_process');
const {mkdtempSync,readFileSync,writeFileSync,rmSync}=require('node:fs');
const {tmpdir}=require('node:os');
const {join,resolve}=require('node:path');

const project=resolve(__dirname,'..');
const example=name=>join(project,'examples',name);
const assets=['container-input.txt','container-commands.txt','container-declarations.csv','container-declarations.json'];
const member=(out,name)=>execFileSync('unzip',['-p',out,name]);

(async()=>{
  const temp=mkdtempSync(join(tmpdir(),'ca-container-hosted-'));
  const local=name=>join(temp,name), env={...process.env,PYTHONDONTWRITEBYTECODE:'1'};
  const python=args=>execFileSync('python3',args,{cwd:project,env});
  const raw=[example('synthetic70.rdw'),example('evidence89.rdw')], model=example('container-command-model.json'),
    map=example('synthetic70-map.csv'), legacy=example('no89-commands.txt'), exclusion=example('container-exclude89-commands.txt');
  const original=local('mixed.txt'), named=example('container-names-commands.txt');
  let server,browser;
  try {
    const updates=readFileSync(named,'utf8').split('\n').filter(line=>line.startsWith('UPDATE ')).join('\n');
    writeFileSync(original,Buffer.concat([Buffer.from([0xef,0xbb,0xbf]),
      Buffer.from((readFileSync(example('container-mixed-commands.txt'),'utf8')+updates+'\n').replaceAll('\n','\r\n'))]));
    const base=['cost_analyzer.py',...raw,'--model',model,'--map',map];
    const mixed=local('mixed.zip'), portable=local('portable.zip'), normalized=local('normalized.zip'), edited=local('edited.zip');
    const editedText=Buffer.from(readFileSync(named,'utf8').replace('Demo-Solution-B,SET_NAME="Online, Central"',
      'Demo-Solution-B,SET_NAME="Batch & Reports"'));
    writeFileSync(local('edited.txt'),editedText);
    python([...base,'--container-commands',original,'--show-prices','--out',mixed]);
    python([...base,'--container-commands',named,'--no89-commands',legacy,'--out',portable]);
    python([...base,'--container-commands',named,'--no89-commands',legacy,
      '--exclude89-commands',exclusion,'--out',normalized]);
    python([...base,'--container-commands',local('edited.txt'),'--no89-commands',legacy,
      '--exclude89-commands',exclusion,'--out',edited]);
    server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:project,env:{...env,PYTHONUNBUFFERED:'1'}});
    const port=await new Promise((accept,reject)=>{
      const timeout=setTimeout(()=>reject(Error('HTTP server did not start')),8000);
      server.stdout.on('data',data=>{
        const match=String(data).match(/port (\d+)/);
        if(match){clearTimeout(timeout);accept(match[1]);}
      });
      server.on('error',reject);
    });
    browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_CONTAINER_CHROMIUM,headless:true,args:['--no-proxy-server']});
    const context=await browser.newContext({acceptDownloads:true});
    const page=await context.newPage();
    const summary='#full-links iframe[data-loaded="summary.html"]';
    const frame=page.frameLocator('#full-links iframe');
    const input=name=>page.locator(`#full-form input[name="${name}"]`);
    async function download(page,target,filename) {
      const ready=page.waitForEvent('download',{timeout:10000});
      await target.click();
      const item=await ready;
      assert.equal(item.suggestedFilename(),filename);
      return item.path();
    }
    async function verify(page,frame,zip,numbers,secondName='Online, Central') {
      await frame.getByRole('heading',{name:'LPAR container declarations',exact:true}).waitFor();
      const table=frame.getByRole('table',{name:'Declared whole-LPAR members'});
      const rows=await table.locator('tbody tr').all();
      assert.equal(rows.length,3);
      assert.deepEqual((await rows[1].locator('td').allTextContents()).slice(2,7),
        ['LPAR2','CPC-A','DEMOA2',String(numbers[0]),String(numbers[1])]);
      assert.deepEqual((await rows[2].locator('td').allTextContents()).slice(2,6),
        ['LPARB','CPC-B','DEMOB1',String(numbers[2])]);
      const names=frame.getByRole('table',{name:'Explicit solution names'}).locator('tbody tr');
      assert.deepEqual(await names.locator('th').allTextContents(),['Demo-Solution-A','Demo-Solution-B']);
      assert.deepEqual(await names.locator('td:nth-child(2)').allTextContents(),['Online, Central',secondName]);
      const downloaded={};
      for(const name of assets){
        const file=await download(page,frame.locator(`a[download="${name}"]`),name);
        downloaded[name]=readFileSync(file);
        assert.deepEqual(downloaded[name],member(zip,name));
      }
      return downloaded;
    }
    async function run() {
      const link='#full-links a[download="report.zip"]';
      const previous=await page.locator(link).evaluateAll(nodes=>nodes[0]?.getAttribute('href')??null);
      await page.locator('#run-full').click();
      await page.waitForFunction(([selector,before])=>{
        const url=document.querySelector(selector)?.getAttribute('href');
        return url&&url!==before;
      },[link,previous],{timeout:45000});
      await page.locator(summary).waitFor();
      await frame.getByRole('link',{name:/LPAR container declarations/}).click();
      await page.locator('#full-links iframe[data-loaded="container-declarations.html"]').waitFor();
    }
    const upload=(field,name,buffer)=>input(field).setInputFiles({name,mimeType:'text/plain',buffer});
    await page.goto('http://127.0.0.1:'+port+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(raw);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    for(const [name,path] of Object.entries({model,mapping:map,container_commands:original}))await input(name).setInputFiles(path);
    await input('show_prices').check();
    await run();
    const downloads=await verify(page,frame,mixed,[2,4,9]);
    const archive=await download(page,page.locator('#full-links a[download="report.zip"]'),'report.zip');
    for(const name of [...assets,'capacity.json','no89-import.json','exclude89-import.json']){
      assert.deepEqual(member(archive,name),member(mixed,name));
    }
    await upload('container_commands','container-input.txt',downloads['container-input.txt']);
    await input('show_prices').uncheck();
    await run();
    await verify(page,frame,mixed,[2,4,9]);
    await input('no89_commands').setInputFiles(legacy);
    await page.locator('#run-full').click();
    await page.waitForFunction(()=>document.getElementById('full-status').textContent.includes('both the CONTAINER task text'));
    assert.equal(await page.locator('#full-links a[download="report.zip"]').count(),0);
    await upload('container_commands','container-commands.txt',downloads['container-commands.txt']);
    await input('exclude89_commands').setInputFiles(exclusion);
    await run();
    await verify(page,frame,normalized,[1,1,2]);
    await upload('container_commands','edited.txt',editedText);
    await run();
    const renamed=await verify(page,frame,edited,[1,1,2],'Batch & Reports');
    await upload('container_commands','container-commands.txt',renamed['container-commands.txt']);
    await run();
    await verify(page,frame,edited,[1,1,2],'Batch & Reports');

    await context.setOffline(true);
    const offline=await context.newPage();
    await offline.setContent(readFileSync(join(project,'Start.html'),'utf8'),{waitUntil:'domcontentloaded'});
    await offline.locator('nav a[href="#container-declarations"]').click();
    const demo=offline.frameLocator('#container-declarations');
    await verify(offline,demo,portable,[1,1,2]);
    await demo.getByRole('link',{name:'Capacity report'}).click();
    await offline.locator('#no89-summary').waitFor({state:'visible'});
    console.log('Hosted mixed import and both download replays, duplicate rejection, price masking and portable navigation passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(temp,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
