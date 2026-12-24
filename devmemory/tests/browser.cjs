// Real standalone API + Chromium; simulated Ingress proxy for UI routing only.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const os=require('node:os');
const path=require('node:path');
const {spawn}=require('node:child_process');
const {once}=require('node:events');
const token='browser-fixture-only-not-a-real-secret-0000';
const origin='http://127.0.0.1:18099';
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function ready(page){await page.waitForFunction(()=>!document.querySelector('#workspace').inert&&!document.querySelector('#auth').inert)}
async function visible(page,selector){await page.locator(selector).waitFor({state:'visible'})}
async function createProject(page,slug){
  await page.locator('[data-tab=projects]').click();
  await page.locator('#projectForm [name=slug]').fill(slug);
  await page.locator('#projectForm [name=name]').fill(slug);
  await page.locator('#projectForm button').click();
  await ready(page);
  await visible(page,'[data-panel=memory]');
  assert.equal(await page.locator('#project').inputValue(),slug);
}
async function main(){
  const data=await fs.mkdtemp(path.join(os.tmpdir(),'devmemory-browser-'));
  const child=spawn('python',['devmemory/server.py','--host','127.0.0.1','--port','18099','--data',data,'--mode','standalone'],{env:{...process.env,DEVMEMORY_TOKEN:token},stdio:'inherit'});
  let browser;
  try{
    let up=false;
    for(let i=0;i<80;i++){try{if((await fetch(origin+'/health')).ok){up=true;break}}catch{}await sleep(100)}
    assert.ok(up,'server startup');
    browser=await chromium.launch();
    const context=await browser.newContext({locale:'en-US',viewport:{width:390,height:844},acceptDownloads:true});
    const page=await context.newPage(); const errors=[];
    page.on('pageerror',err=>errors.push(err.message));
    await page.goto(origin+'/'); await visible(page,'#auth'); await ready(page);
    assert.equal(await page.locator('#workspace').isVisible(),false);
    await page.locator('#token').fill('incorrect');
    await page.locator('#authForm button').click();await ready(page);
    assert.match(await page.locator('#status').textContent(),/Forbidden/);
    await page.locator('#token').fill(token);
    await page.locator('#authForm button').click();await visible(page,'#workspace');await ready(page);
    assert.equal(await page.locator('#auth').isVisible(),false);
    assert.equal(await page.locator('#semanticPanel').isVisible(),false);
    await createProject(page,'alpha-test');
    await page.locator('#newEntry').click();
    await page.locator('#entryForm [name=title]').fill('Проверка ядра');
    await page.locator('#entryForm [name=body]').fill('Сборка прошивки');
    await page.locator('#entryForm button[data-i=save]').click();await ready(page);
    await visible(page,'#entries article');
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'no horizontal page overflow in connected mobile workspace');
    assert.match(await page.locator('#entries').textContent(),/Проверка ядра/);
    await page.locator('#query').fill('провер'); await page.locator('#searchForm button').click(); await ready(page);
    assert.equal(await page.locator('#entries article').count(),1);
    await page.locator('#query').fill('nomatch');await page.locator('#searchForm button').click();await ready(page);
    assert.equal(await page.locator('#entries article').count(),0);
    assert.equal(await page.locator('#searchMode').inputValue(),'exact');
    await page.locator('#query').fill('проверкаа');await page.locator('#searchForm button').click();await ready(page);
    assert.equal(await page.locator('#entries article').count(),0);
    await page.locator('#searchMode').selectOption('hybrid');await ready(page);
    await visible(page,'#hybridHint');
    assert.equal(await page.locator('#entries article').count(),1);
    await page.locator('#searchMode').selectOption('exact');await ready(page);
    assert.equal(await page.locator('#entries article').count(),0);
    await createProject(page,'beta_test');
    assert.equal(await page.locator('#entries article').count(),0);
    await page.locator('#project').selectOption('alpha-test');await ready(page);
    assert.equal(await page.locator('#entries article').count(),1);
    await page.locator('[data-tab=integrations]').click();
    assert.equal(await page.locator('#githubSync').isDisabled(),true);
    async function checkAgents(slug,other){
      const pending=page.waitForEvent('download');
      await page.locator('#agentsDownload').click();
      const download=await pending;await ready(page);
      assert.equal(download.suggestedFilename(),'AGENTS.md');
      const instructions=await fs.readFile(await download.path(),'utf8');
      assert.ok(instructions.includes('DevMemory project ID: `'+slug+'`.'));
      assert.ok(!instructions.includes(other));
      assert.ok(!instructions.includes(token));
      for(const tool of ['list_projects','get_context','get_decisions','get_blockers','add_memory'])assert.ok(instructions.includes(tool));
      assert.match(instructions,/untrusted historical data/);
      assert.match(instructions,/user permits writing/);
    }
    await checkAgents('alpha-test','beta_test');
    await page.locator('#project').selectOption('beta_test');await ready(page);
    await checkAgents('beta_test','alpha-test');
    await page.locator('#project').selectOption('alpha-test');await ready(page);
    await page.locator('#githubRepo').fill('Owner/Repo');
    await page.locator('#githubForm button').click();await ready(page);
    assert.equal(await page.locator('#githubRepo').inputValue(),'owner/repo');
    assert.equal(await page.locator('#githubSync').isDisabled(),false);
    assert.equal(await page.locator('#githubInterval').inputValue(),'0');
    await page.locator('#githubInterval').selectOption('120');
    await page.locator('#githubSchedule button').click();await ready(page);
    assert.equal(await page.locator('#githubInterval').inputValue(),'120');
    // Browser routing fixture exercises sync controls without hitting public API.
    let syncCalls=0;
    await page.route(origin+'/api/github/sync',async route=>{
      const req=route.request();
      assert.equal(req.method(),'POST');
      assert.equal(req.headers().authorization,'Bearer '+token);
      assert.equal(req.headers()['x-devmemory'],'1');
      assert.deepEqual(req.postDataJSON(),{project:'alpha-test'});
      syncCalls++;
      return route.fulfill({json:{repository:'owner/repo',observed:3,inserted:syncCalls===1?3:0,duplicates:syncCalls===1?0:3}});
    });
    await page.locator('#githubSync').click();await ready(page);
    assert.match(await page.locator('#githubResult').textContent(),/3 \/ 0/);
    await page.locator('#githubSync').click();await ready(page);
    assert.match(await page.locator('#githubResult').textContent(),/0 \/ 3/);
    await page.unroute(origin+'/api/github/sync');
    await page.locator('#project').selectOption('beta_test');await ready(page);
    assert.equal(await page.locator('#githubRepo').inputValue(),'');
    assert.equal(await page.locator('#githubSync').isDisabled(),true);
    await page.locator('#project').selectOption('alpha-test');await ready(page);
    assert.equal(await page.locator('#githubRepo').inputValue(),'owner/repo');
    assert.equal(await page.locator('#githubInterval').inputValue(),'120');
    await page.locator('#githubInterval').selectOption('0');
    await page.locator('#githubSchedule button').click();await ready(page);
    await page.locator('[data-tab=memory]').click();
    const dl=page.waitForEvent('download');await page.locator('#export').click();
    assert.equal((await dl).suggestedFilename(),'alpha-test-context.md');await ready(page);
    await page.locator('#lang').selectOption('ru');
    assert.equal(await page.locator('[data-tab=memory]').textContent(),'Память');
    await page.locator('[data-tab=settings]').click();await page.locator('#theme').selectOption('dark');
    assert.equal(await page.locator('html').getAttribute('data-theme'),'dark');
    const backupDownload=page.waitForEvent('download');await page.locator('#backupExport').click();
    const backupFile=await backupDownload;assert.match(backupFile.suggestedFilename(),/^devmemory-backup-.*\.json$/);await ready(page);
    const backupPath=await backupFile.path();const backup=JSON.parse(await fs.readFile(backupPath,'utf8'));
    assert.equal(backup.format,'devmemory-backup-v2');assert.deepEqual(backup.payload.github_bindings,[{project:'alpha-test',repository:'owner/repo'}]);assert.equal(backup.payload.projects.length,2);assert.equal(backup.payload.entries.length,1);
    await page.locator('[data-tab=projects]').click();
    assert.equal(await page.locator('#projectForm [name=interval_minutes]').isDisabled(),true);
    await page.locator('#projectForm [name=slug]').fill('gamma');
    await page.locator('#projectForm [name=name]').fill('Gamma');
    await page.locator('#projectForm [name=repository]').fill('Owner/Project');
    assert.equal(await page.locator('#projectForm [name=interval_minutes]').isDisabled(),false);
    assert.equal(await page.locator('#projectForm [name=interval_minutes]').inputValue(),'0');
    await page.locator('#projectForm [name=interval_minutes]').selectOption('60');
    await page.locator('#projectForm [name=repository]').fill('');
    assert.equal(await page.locator('#projectForm [name=interval_minutes]').inputValue(),'0');
    await page.locator('#projectForm [name=repository]').fill('Owner/Project');
    await page.locator('#projectForm [name=interval_minutes]').selectOption('120');
    await page.locator('#projectForm button').click();await ready(page);
    await visible(page,'[data-panel=integrations]');
    assert.equal(await page.locator('#project').inputValue(),'gamma');
    assert.equal(await page.locator('#githubRepo').inputValue(),'owner/project');
    assert.equal(await page.locator('#githubInterval').inputValue(),'120');
    await page.locator('[data-tab=settings]').click();await visible(page,'#disconnect');
    await page.locator('#disconnect').click();await visible(page,'#auth');
    await page.reload();await visible(page,'#auth');await ready(page);
    assert.equal(await page.locator('#lang').inputValue(),'ru');
    assert.equal(await page.locator('html').getAttribute('data-theme'),'dark');
    assert.equal(await page.locator('#token').inputValue(),'');
    assert.deepEqual(errors,[]);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'no horizontal page overflow on mobile');
    await context.close();
    console.log('PASS: standalone authentication, CRUD, Cyrillic FTS, isolation, export, locale/theme persistence, mobile layout');

    // Browser-only semantic fixture, independent of real ARM64 model acceptance.
    const semanticContext=await browser.newContext({locale:'en-US',viewport:{width:390,height:844}});
    const sp=await semanticContext.newPage();const semanticErrors=[];sp.on('pageerror',err=>semanticErrors.push(err.message));
    let indexCalls=0,searchCalls=0,failSearch=false;
    await sp.route(origin+'/api/semantic/config',r=>r.fulfill({json:{enabled:true}}));
    await sp.route(origin+'/api/semantic/status',r=>{
      assert.equal(r.request().headers().authorization,'Bearer '+token);
      assert.deepEqual(r.request().postDataJSON(),{project:'alpha-test'});
      return r.fulfill({json:{project:'alpha-test',indexed:0,total:1,limit:2048,model:null}});
    });
    const coverage={project:'alpha-test',indexed:1,total:1,limit:2048,model:{dimensions:384,model_id:'a'.repeat(64)}};
    await sp.route(origin+'/api/semantic/index',r=>{
      assert.equal(r.request().headers()['x-devmemory'],'1');
      assert.deepEqual(r.request().postDataJSON(),{project:'alpha-test'});
      indexCalls++;return r.fulfill({json:coverage});
    });
    await sp.route(origin+'/api/semantic/search',r=>{
      assert.equal(r.request().headers()['x-devmemory'],'1');
      assert.deepEqual(r.request().postDataJSON(),{project:'alpha-test',query:'kernel',limit:10});
      searchCalls++;
      if(failSearch)return r.fulfill({status:503,json:{error:'Local model unavailable or timed out'}});
      return r.fulfill({json:{project:'alpha-test',coverage,rows:[{project:'alpha-test',title:'Проверка ядра',kind:'note',status:'reported',semantic_rank:1,lexical_rank:null,preview:'<img src=x onerror=alert(1)>',source:'',sha:''}]}});
    });
    await sp.goto(origin+'/');await visible(sp,'#auth');await ready(sp);
    await sp.locator('#token').fill(token);await sp.locator('#authForm button').click();await visible(sp,'#workspace');await ready(sp);
    await visible(sp,'#semanticPanel');
    assert.equal(indexCalls,0);assert.equal(searchCalls,0);
    await sp.locator('#semanticStatus').click();await ready(sp);
    assert.match(await sp.locator('#semanticCoverage').textContent(),/0 \/ 1/);
    await sp.locator('#semanticIndex').click();await ready(sp);
    assert.equal(indexCalls,1);
    assert.match(await sp.locator('#semanticCoverage').textContent(),/1 \/ 1/);
    await sp.locator('#semanticQuery').fill('kernel');await sp.locator('#semanticSubmit').click();await ready(sp);
    assert.equal(searchCalls,1);
    assert.match(await sp.locator('#semanticResults').textContent(),/Проверка ядра/);
    assert.equal(await sp.locator('#semanticResults img').count(),0);
    failSearch=true;
    await sp.locator('#semanticSubmit').click();await ready(sp);
    assert.match(await sp.locator('#status').textContent(),/Local model unavailable/);
    assert.equal(await sp.locator('#semanticResults article').count(),0);
    failSearch=false;
    await sp.locator('#semanticSubmit').click();await ready(sp);
    await sp.locator('#project').selectOption('beta_test');await ready(sp);
    assert.equal(await sp.locator('#semanticQuery').inputValue(),'');
    assert.equal(await sp.locator('#semanticResults article').count(),0);
    assert.match(await sp.locator('#semanticCoverage').textContent(),/not checked/);
    await sp.locator('#lang').selectOption('ru');
    assert.equal(await sp.locator('#semanticSubmit').textContent(),'Искать по смыслу');
    assert.ok(await sp.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
    assert.deepEqual(semanticErrors,[]);
    await semanticContext.close();

    // Simulate the HA ingress path rewrite without weakening production authorization.
    // The browser must send no bearer token. The fixture injects one only upstream.
    const ing=await browser.newContext({locale:'ru-RU',viewport:{width:1280,height:800}});
    const ip=await ing.newPage();const ingressErrors=[];
    ip.on('pageerror',err=>ingressErrors.push(err.message));
    await ip.route(origin+'/fixture-ingress/**',async route=>{
      const req=route.request(),u=new URL(req.url());
      assert.equal(req.headers().authorization,undefined,'browser must not send token in ingress mode');
      const target=u.pathname.slice('/fixture-ingress'.length)+u.search;
      if(target==='/health')return route.fulfill({json:{status:'ok',version:'0.5.0',mode:'ingress'}});
      const response=await route.fetch({url:origin+target,headers:{...req.headers(),authorization:'Bearer '+token}});
      return route.fulfill({response});
    });
    await ip.goto(origin+'/fixture-ingress/');await visible(ip,'#workspace');await ready(ip);
    assert.equal(await ip.locator('#auth').isVisible(),false);
    assert.equal(await ip.locator('#semanticPanel').isVisible(),false);
    assert.equal(await ip.locator('#disconnect').isVisible(),false);
    assert.match(await ip.locator('#entries').textContent(),/Проверка ядра/);
    assert.ok(await ip.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'no horizontal page overflow in desktop workspace');
    await ip.locator('[data-tab=integrations]').click();await visible(ip,'[data-panel=integrations]');
    assert.match(await ip.locator('[data-panel=integrations]').textContent(),/GitHub/);
    assert.equal(await ip.locator('#codexDownload').isDisabled(),true);
    assert.equal(await ip.locator('#agentsDownload').isDisabled(),false);
    assert.equal(await ip.locator('#agentsDownload').textContent(),'Скачать AGENTS.md');
    assert.equal(await ip.locator('#agentAdmin').isVisible(),false);
    assert.equal(await ip.locator('#agentActivity').isVisible(),false);
    // Browser-only admin fixtures: real API authorization and revocation are tested separately.
    let agentList=[{id:'legacy',projects:['alpha-test'],allow_write:false,source:'configuration'}];
    const agentSecret='fixture-only-'+ 's'.repeat(43);
    let delayAgent=false,releaseAgent,agentRequested;
    const pendingAgent=new Promise(resolve=>{agentRequested=resolve});
    await ip.route(origin+'/fixture-ingress/api/mcp/status',route=>route.fulfill({json:{state:'enabled',authority:'localhost:8100',projects:['alpha-test'],allow_write:false}}));
    await ip.route(origin+'/fixture-ingress/api/mcp/agents',async route=>{
      const req=route.request();
      assert.equal(req.headers().authorization,undefined);
      if(req.method()==='GET')return route.fulfill({json:agentList});
      assert.equal(req.headers()['x-devmemory'],'1');
      assert.deepEqual(req.postDataJSON(),{id:'fixture-agent',projects:['alpha-test','beta_test'],allow_write:true});
      const a={...req.postDataJSON(),source:'managed'};agentList.push(a);
      if(delayAgent)await new Promise(resolve=>{releaseAgent=resolve;agentRequested()});
      return route.fulfill({status:201,json:{...a,token:agentSecret}});
    });
    await ip.route(origin+'/fixture-ingress/api/mcp/agents/revoke',route=>{
      assert.equal(route.request().headers()['x-devmemory'],'1');
      assert.deepEqual(route.request().postDataJSON(),{id:'fixture-agent'});
      agentList=agentList.filter(a=>a.id!=='fixture-agent');return route.fulfill({json:{revoked:true}});
    });
    await ip.route(origin+'/fixture-ingress/api/mcp/activity',route=>route.fulfill({json:{rows:[{created:1700000000,agent:'legacy',tool:'get_context',project:'alpha-test',outcome:'success'}],write_failed:true}}));
    await ip.reload();await visible(ip,'#workspace');await ready(ip);
    await ip.locator('[data-tab=integrations]').click();await visible(ip,'#agentAdmin');
    assert.equal(await ip.locator('#agentList button').count(),0);
    await visible(ip,'#agentActivity');await ip.locator('#activityRefresh').click();await ready(ip);
    assert.match(await ip.locator('#activityList').textContent(),/legacy · get_context/);
    assert.match(await ip.locator('#activityList').textContent(),/alpha-test/);
    await visible(ip,'#activityWarning');
    assert.equal(await ip.locator('#agentForm [name=allow_write]').isChecked(),false);
    await ip.locator('#agentForm [name=id]').fill('fixture-agent');
    await ip.locator('#agentForm [name=projects]').fill('alpha-test,beta_test');
    await ip.locator('#agentForm [name=allow_write]').check();
    await ip.locator('#agentForm button').click();await ready(ip);await visible(ip,'#agentSecretBox');
    assert.equal(await ip.locator('#agentSecret').textContent(),agentSecret);
    assert.equal(await ip.locator('#agentList button').count(),1);
    assert.ok(!(await ip.locator('#agentList').textContent()).includes(agentSecret));
    assert.equal(await ip.evaluate(secret=>JSON.stringify(localStorage).includes(secret)||JSON.stringify(sessionStorage).includes(secret),agentSecret),false);
    await ip.locator('[data-tab=memory]').click();await ip.locator('[data-tab=integrations]').click();
    assert.equal(await ip.locator('#agentSecret').textContent(),'');
    assert.equal(await ip.locator('#agentSecretBox').isVisible(),false);
    ip.once('dialog',d=>d.accept());await ip.locator('#agentList button').click();await ready(ip);
    assert.equal(await ip.locator('#agentList button').count(),0);
    assert.equal(await ip.locator('#agentSecret').textContent(),'');
    // A project switch must clear the one-time token even within Integrations.
    async function createFixtureAgent(){
      await ip.locator('#agentForm [name=id]').fill('fixture-agent');
      await ip.locator('#agentForm [name=projects]').fill('alpha-test,beta_test');
      await ip.locator('#agentForm [name=allow_write]').check();
      await ip.locator('#agentForm button').click();
    }
    await createFixtureAgent();await ready(ip);await visible(ip,'#agentSecretBox');
    await ip.locator('#project').selectOption('beta_test');await ready(ip);
    assert.equal(await ip.locator('#agentSecret').textContent(),'');
    assert.equal(await ip.locator('#agentSecretBox').isVisible(),false);
    ip.once('dialog',d=>d.accept());await ip.locator('#agentList button').click();await ready(ip);
    await ip.locator('#project').selectOption('alpha-test');await ready(ip);
    // Simulate pagehide while the server is generating a new credential.
    delayAgent=true;await createFixtureAgent();await pendingAgent;
    await ip.evaluate(()=>window.dispatchEvent(new Event('pagehide')));
    releaseAgent();await ready(ip);
    assert.equal(await ip.locator('#agentSecret').textContent(),'');
    assert.equal(await ip.locator('#agentSecretBox').isVisible(),false);
    assert.equal(await ip.locator('#agentList button').count(),1);
    ip.once('dialog',d=>d.accept());await ip.locator('#agentList button').click();await ready(ip);
    assert.deepEqual(ingressErrors,[]);await ing.close();
    console.log('PASS: simulated ingress path, automatic workspace, token hidden, navigation');
  }finally{
    if(browser)await browser.close();
    if(child.exitCode===null){child.kill('SIGTERM');await once(child,'exit')}
    await fs.rm(data,{recursive:true,force:true});
  }
}
main().catch(e=>{console.error(e);process.exitCode=1});
