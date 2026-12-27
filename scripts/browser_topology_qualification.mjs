import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(process.env.PREVIEW_DASHBOARD_ROOT || '/tmp/hardwarestatus33-preview-fixtures');
const artifacts = path.resolve(process.env.PREVIEW_QA_ARTIFACT_DIR || '/tmp/hardwarestatus33-browser');
await fs.mkdir(artifacts,{recursive:true});
const read = async name => JSON.parse(await fs.readFile(path.join(root,'scenarios',name+'.json'),'utf8'));
const scenarios = Object.fromEntries(await Promise.all(['normal','stress','multiwan','degraded','virtual-only'].map(async n=>[n,await read(n)])));
let current = scenarios.normal;
const types = {'.html':'text/html; charset=utf-8','.css':'text/css; charset=utf-8','.js':'text/javascript; charset=utf-8','.svg':'image/svg+xml','.json':'application/json'};
const server = http.createServer(async (req,res)=>{
  const pathname = decodeURIComponent(new URL(req.url,'http://127.0.0.1').pathname);
  if(pathname === '/json/stats.json'){ res.writeHead(200,{'content-type':'application/json','cache-control':'no-store'}); return res.end(JSON.stringify(current)); }
  const file = path.resolve(root,pathname.replace(/^\/+/, ''));
  if(!file.startsWith(root+path.sep)){res.writeHead(403); return res.end();}
  try { const data=await fs.readFile(file); res.writeHead(200,{'content-type':types[path.extname(file)]||'application/octet-stream','cache-control':'no-store'}); res.end(data); }
  catch(_e){res.writeHead(404);res.end();}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const origin='http://127.0.0.1:'+server.address().port;
const browser=await chromium.launch({headless:true});
const context=await browser.newContext({viewport:{width:1440,height:900}});
const page=await context.newPage();
const errors=[], external=[], measurements=[];
page.on('pageerror',e=>errors.push(e.message));
page.on('request',r=>{if(!r.url().startsWith(origin+'/')) external.push(r.url());});

async function open(scenario='normal'){
  current=scenarios[scenario];
  await page.goto(origin+'/web/index.html#devices',{waitUntil:'domcontentloaded'});
  await page.locator('#topologyView:not([hidden]) .topology-card').first().waitFor();
  await page.waitForTimeout(100);
}
async function geometry(width,height,scenario='normal',screenshot=''){
  await page.setViewportSize({width,height});
  await open(scenario);
  const before=Date.now();
  const result=await page.evaluate(()=>{
    const canvas=document.querySelector('.topology-canvas'), origin=canvas.getBoundingClientRect();
    const cards=[...canvas.querySelectorAll('.topology-card')].map(e=>{
      const r=e.getBoundingClientRect();return {id:e.dataset.node,x:r.x,y:r.y,right:r.right,bottom:r.bottom,overflow:e.scrollWidth>e.clientWidth+2};
    });
    const overlaps=[];
    for(let i=0;i<cards.length;i++) for(let j=i+1;j<cards.length;j++){
      const a=cards[i],b=cards[j];
      if(Math.min(a.right,b.right)-Math.max(a.x,b.x)>2 && Math.min(a.bottom,b.bottom)-Math.max(a.y,b.y)>2) overlaps.push([a.id,b.id]);
    }
    const crossed=[];
    for(const path of canvas.querySelectorAll('.topology-lines path')){
      const length=path.getTotalLength();
      for(let d=3;d<length-3;d+=4){
        const p=path.getPointAtLength(d), x=p.x+origin.x,y=p.y+origin.y;
        const card=cards.find(c=>x>c.x+2&&x<c.right-2&&y>c.y+2&&y<c.bottom-2);
        if(card){crossed.push(card.id);break;}
      }
    }
    return {width:innerWidth,scrollWidth:document.documentElement.scrollWidth,cards:cards.length,
      overlaps,overflow:cards.filter(c=>c.overflow).map(c=>c.id),crossed,
      lines:canvas.querySelectorAll('.topology-lines path').length};
  });
  measurements.push({...result,scenario,renderCheckMs:Date.now()-before});
  assert.ok(result.scrollWidth<=width+1,JSON.stringify(result));
  assert.deepEqual(result.overlaps,[],JSON.stringify(result));
  assert.deepEqual(result.overflow,[],JSON.stringify(result));
  assert.deepEqual(result.crossed,[],JSON.stringify(result));
  if(width>=1100) assert.ok(result.lines>0,JSON.stringify(result));
  if(screenshot) await page.screenshot({path:path.join(artifacts,screenshot)});
}
try {
  for(const [w,h,name] of [[1280,720,'1280'],[1440,900,'1440'],[1920,1080,'1920'],
    [2560,1440,'2560'],[3440,1440,'3440'],[5120,2160,'5120']]){
    await geometry(w,h,'normal','dashboard-topology-'+name+'.png');
  }
  for(const w of [768,820,1024,360,390,430]){
    await geometry(w,850,'normal',w===820?'dashboard-topology-tablet.png':w===390?'dashboard-topology-mobile.png':'');
  }
  await geometry(1440,900,'stress');
  await geometry(1440,900,'multiwan','dashboard-topology-multiwan.png');
  await geometry(1440,900,'degraded','dashboard-topology-degraded.png');
  await geometry(1440,900,'virtual-only','dashboard-topology-virtual-only.png');
  await open();
  await page.locator('#themeButton').click();
  assert.ok(await page.locator('body.light').count());
  await page.screenshot({path:path.join(artifacts,'dashboard-topology-light.png')});
  await page.locator('[data-lang-toggle]').click();
  await page.getByRole('heading',{name:'Infrastructure topology'}).waitFor();
  await page.locator('[data-view-toggle]').click();
  await page.locator('#globalPhysicalCards .global-device-card').first().waitFor();
  await page.screenshot({path:path.join(artifacts,'dashboard-legacy-compatibility.png')});
  await page.locator('[data-view-toggle]').click();
  await page.locator('[data-topology-page="home"]').first().click();
  await page.locator('#homePage:not([hidden])').waitFor();
  for(const target of ['unifi','diagnostics']){
    await page.evaluate(t=>{location.hash='#'+t+'?device=preview-physical-01';},target);
    await page.locator('#'+target+'Page:not([hidden])').waitFor();
  }
  await page.evaluate(()=>{location.hash='#tokens';});
  await page.locator('#tokensPage:not([hidden])').waitFor();
  await page.evaluate(()=>{location.hash='#devices';});
  await page.locator('#topologyView:not([hidden])').waitFor();
  current={...scenarios.normal,topology:undefined,topology_error:'invalid_or_unavailable'};
  await page.reload({waitUntil:'domcontentloaded'});
  await page.locator('#topologyWarning:not([hidden])').waitFor();
  await page.locator('#globalPhysicalCards .global-device-card').first().waitFor();
  assert.deepEqual(errors,[]);
  assert.deepEqual(external,[]);
  await fs.writeFile(path.join(artifacts,'measurements.json'),JSON.stringify(measurements,null,2)+'\n');
  console.log('PASS: '+measurements.length+' viewport/scenario geometry checks; navigation, theme, language and fallback');
} finally {
  await browser.close();
  await new Promise(resolve=>server.close(resolve));
}
