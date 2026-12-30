import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const out = process.env.REVIEW_EVIDENCE || '/tmp/hardwarestatus-orbit-evidence';
await fs.mkdir(out,{recursive:true});
const browser = await chromium.launch({
  headless:true, args:['--no-sandbox'],
  ...(process.env.CHROMIUM_PATH ? {executablePath:process.env.CHROMIUM_PATH} : {})
});
const origins = {a:'http://127.0.0.1:24135',b:'http://127.0.0.1:24134'};
const results = {viewports:[],performance:[],checks:[]};
const errors = [];
const sizes = [[1280,720],[1440,900],[1920,1080],[2560,1440],[3440,1440],[820,850],[390,844]];
async function screenshot(page,name,fullPage=false){
  await page.screenshot({path:path.join(out,name+'.png'),fullPage,animations:'disabled'});
}
async function open(name,viewport){
  const context=await browser.newContext({viewport});
  const page=await context.newPage();
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto(origins[name]+'/#devices',{waitUntil:'networkidle'});
  return {context,page};
}
try {
  const [a,b]=await Promise.all(Object.values(origins).map(async origin=>
    (await fetch(origin+'/json/stats.json')).json()));
  assert.deepEqual(a.topology,b.topology);
  assert.deepEqual(a.servers.map(x=>x.device_id),b.servers.map(x=>x.device_id));
  results.checks.push('A and B share the same topology and device identities');
  for(const [width,height] of sizes){
    const {context,page}=await open('b',{width,height});
    await page.locator('#orbitDashboard:not([hidden]) .or-card').first().waitFor();
    for(const view of ['topology','cards','list']){
      await page.locator('button[data-view="'+view+'"]').click();
      const geometry=await page.evaluate(()=>{
        const cards=[...document.querySelectorAll('.or-content .or-card')].map(e=>{
          const r=e.getBoundingClientRect();
          return {id:e.dataset.cardId,x:r.left,y:r.top,right:r.right,bottom:r.bottom,overflow:e.scrollWidth>e.clientWidth+2};
        });
        const overlap=[];
        for(let i=0;i<cards.length;i++) for(let j=i+1;j<cards.length;j++){
          const a=cards[i],b=cards[j];
          if(Math.min(a.right,b.right)-Math.max(a.x,b.x)>2 && Math.min(a.bottom,b.bottom)-Math.max(a.y,b.y)>2) overlap.push([a.id,b.id]);
        }
        const crossed=[];
        for(const svg of document.querySelectorAll('.or-lines')){
          const bounds=svg.getBoundingClientRect();
          if(!bounds.width || !bounds.height) continue;
          for(const line of svg.querySelectorAll('path')){
            const length=line.getTotalLength();
            for(let d=4;d<length-4;d+=4){
              const p=line.getPointAtLength(d), x=p.x+bounds.left,y=p.y+bounds.top;
              const hit=cards.find(c=>x>c.x+2&&x<c.right-2&&y>c.y+2&&y<c.bottom-2);
              if(hit){crossed.push(hit.id);break;}
            }
          }
        }
        return {width:innerWidth,scrollWidth:document.documentElement.scrollWidth,cards:cards.length,
          overflow:cards.filter(c=>c.overflow).map(c=>c.id),overlap,crossed};
      });
      assert.ok(geometry.scrollWidth<=width+1,JSON.stringify({view,...geometry}));
      assert.deepEqual(geometry.overflow,[],JSON.stringify({view,...geometry}));
      assert.deepEqual(geometry.overlap,[],JSON.stringify({view,...geometry}));
      assert.deepEqual(geometry.crossed,[],JSON.stringify({view,...geometry}));
      results.viewports.push({width,height,view,...geometry});
    }
    await context.close();
  }
  const {context,page}=await open('b',{width:1440,height:900});
  await screenshot(page,'b-1440');
  await screenshot(page,'b-full',true);
  await page.locator('button[data-view="cards"]').click();
  await screenshot(page,'b-cards');
  await page.locator('button[data-view="list"]').click();
  await screenshot(page,'b-list');
  await page.reload({waitUntil:'networkidle'});
  assert.equal(await page.locator('button[data-view="list"]').getAttribute('aria-pressed'),'true');
  await page.locator('button[data-view="topology"]').click();
  await page.locator('[data-query]').fill('RS820+');
  assert.ok(await page.locator('.or-content [data-card-id="host-a"]').count());
  assert.equal(await page.locator('.or-content [data-card-id="host-b"]').count(),0);
  await page.locator('[data-query]').fill('');
  await page.locator('[data-filter="site"]').selectOption('site-b');
  assert.equal(await page.locator('.or-content [data-card-id="host-a"]').count(),0);
  await page.locator('[data-filter="site"]').selectOption('');
  await page.locator('[data-filter="service"]').selectOption('easytier');
  assert.ok(await page.locator('.or-content [data-card-id="mesh-a"]').count());
  await page.locator('[data-filter="service"]').selectOption('');
  await page.locator('[data-filter="client"]').selectOption('virtual');
  await page.locator('[data-filter="client"]').selectOption('');
  await page.locator('[data-attention]').check();
  await page.locator('[data-attention]').uncheck();
  await page.locator('[data-fold="site-a"]').click();
  assert.equal(await page.locator('.or-content [data-card-id="host-a"]').count(),0);
  await page.locator('[data-fold="site-a"]').click();
  await page.locator('.or-content [data-open="host-a"]').click();
  assert.ok(await page.locator('dialog[open]').count());
  await screenshot(page,'b-drawer');
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('dialog[open]').count(),0);
  await page.locator('.or-content [data-open="gateway-a"]').click();
  await page.locator('[data-full]').click();
  await page.locator('#unifiPage:not([hidden])').waitFor();
  await page.evaluate(()=>location.hash='#devices');
  await page.locator('#orbitDashboard:not([hidden])').waitFor();
  await page.locator('#themeButton').click();
  assert.ok(await page.locator('body.light').count());
  await screenshot(page,'b-light');
  await page.locator('[data-language]').click();
  assert.equal(await page.locator('#orbitDashboard h1').innerText(),'Infrastructure overview');
  await page.locator('[data-language]').click();
  await page.locator('#themeButton').click();
  await page.setViewportSize({width:390,height:844});
  await screenshot(page,'b-mobile');
  await page.locator('[data-filters-toggle]').click();
  await page.locator('[data-filter="site"]').selectOption('site-b');
  await page.locator('[data-filter="site"]').selectOption('');
  await page.locator('[data-filters-toggle]').click();
  await context.close();
  results.checks.push('Views, preference persistence, search, filters, folding, drawer, full details, theme and language passed');
  const change=await open('b',{width:1440,height:900});
  const position=()=>change.page.locator('.or-content [data-card-id="host-a"]').boundingBox();
  const before=await position();
  await change.page.route('**/json/stats.json*',async route=>{
    const response=await route.fetch(), data=await response.json();
    const host=data.servers.find(s=>s.device_id==='host-a');
    host.status='stale'; host.stale=true;
    await route.fulfill({response,json:data});
  });
  await change.page.locator('#refreshButton').click();
  await change.page.locator('.or-content [data-card-id="host-a"] .or-status').getByText('数据过期').waitFor();
  const after=await position();
  assert.ok(Math.abs(before.height-after.height)<=2,JSON.stringify({before,after}));
  assert.ok(await change.page.locator('.or-content [data-card-id="host-a"] .or-metric b').first().innerText()==='—');
  await change.context.close();
  results.checks.push('Stale data clears metrics without changing the device card height');
  const original=await open('a',{width:1440,height:900});
  await screenshot(original.page,'a-1440');
  await screenshot(original.page,'a-full',true);
  await original.page.setViewportSize({width:390,height:844});
  await screenshot(original.page,'a-mobile');
  await original.context.close();
  for(const name of ['a','b']) for(let i=0;i<3;i++){
    const context=await browser.newContext({viewport:{width:1440,height:900}});
    const page=await context.newPage(), cdp=await context.newCDPSession(page);
    await cdp.send('Performance.enable');
    await page.goto(origins[name]+'/#devices',{waitUntil:'networkidle'});
    const timing=await page.evaluate(()=>{
      const nav=performance.getEntriesByType('navigation')[0];
      const resources=performance.getEntriesByType('resource');
      return {domContentLoadedMs:Math.round(nav.domContentLoadedEventEnd),loadMs:Math.round(nav.loadEventEnd),
        transferBytes:resources.reduce((n,r)=>n+r.transferSize,nav.transferSize),domElements:document.querySelectorAll('*').length};
    });
    const metrics=Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map(m=>[m.name,m.value]));
    results.performance.push({variant:name,run:i+1,...timing,jsHeapUsedBytes:Math.round(metrics.JSHeapUsedSize||0)});
    await context.close();
  }
  assert.deepEqual(errors,[]);
  results.checks.push('No browser page errors');
  await fs.writeFile(path.join(out,'qualification.json'),JSON.stringify(results,null,2)+'\n');
  console.log('PASS',results.viewports.length,'viewport and view checks',results.checks);
} finally {
  await browser.close();
}
