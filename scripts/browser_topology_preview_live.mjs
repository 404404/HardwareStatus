// Read-only qualification of the isolated, running synthetic preview.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const origin = new URL(process.env.PREVIEW_URL || 'http://127.0.0.1:24133').origin;
const artifacts = path.resolve(process.env.PREVIEW_QA_ARTIFACT_DIR || '/tmp/hardwarestatus33-live-qa');
await fs.mkdir(artifacts,{recursive:true});
const browser = await chromium.launch({
  headless:true,
  ...(process.env.CHROMIUM_PATH ? {executablePath:process.env.CHROMIUM_PATH} : {}),
  args:['--no-sandbox']
});
const context = await browser.newContext();
const errors=[], external=[], measurements=[];
await context.route('**/*',route=>{
  if(new URL(route.request().url()).origin === origin) return route.continue();
  external.push(route.request().url());
  return route.abort();
});
const page=await context.newPage();
page.on('pageerror',error=>errors.push(error.message));
try {
  for(const [width,height,name] of [[1280,720,'1280'],[1440,900,'1440'],[1920,1080,'1920'],
    [2560,1440,'2560'],[3440,1440,'3440'],[5120,2160,'5120'],[820,850,'tablet'],[390,844,'mobile']]){
    await page.setViewportSize({width,height});
    const response=await page.goto(origin+'/?review='+name+'#devices',{waitUntil:'networkidle'});
    assert.equal(response.status(),200);
    await page.locator('#topologyView:not([hidden]) .topology-card').first().waitFor();
    await page.locator('#topologyPreviewNotice:not([hidden])').waitFor();
    await page.waitForTimeout(150);
    const data=await page.evaluate(async()=>await (await fetch('/json/stats.json')).json());
    assert.equal(data.build.version,'3.3-preview');
    if(process.env.PREVIEW_REVISION) assert.equal(data.build.revision,process.env.PREVIEW_REVISION);
    assert.equal(data.topology.nodes.filter(n=>n.type==='gateway').length,3);
    assert.equal(data.topology.nodes.filter(n=>n.type==='device').length,3);
    const result=await page.evaluate(()=>{
      const canvas=document.querySelector('.topology-canvas'), origin=canvas.getBoundingClientRect();
      const cards=[...canvas.querySelectorAll('.topology-card')].map(e=>{
        const r=e.getBoundingClientRect();
        return {id:e.dataset.node,x:r.x,y:r.y,right:r.right,bottom:r.bottom,overflow:e.scrollWidth>e.clientWidth+2};
      });
      const overlaps=[],crossed=[];
      for(let i=0;i<cards.length;i++) for(let j=i+1;j<cards.length;j++){
        const a=cards[i],b=cards[j];
        if(Math.min(a.right,b.right)-Math.max(a.x,b.x)>2 && Math.min(a.bottom,b.bottom)-Math.max(a.y,b.y)>2) overlaps.push([a.id,b.id]);
      }
      for(const line of canvas.querySelectorAll('.topology-lines path')){
        const length=line.getTotalLength();
        for(let d=3;d<length-3;d+=4){
          const p=line.getPointAtLength(d), x=p.x+origin.x,y=p.y+origin.y;
          const hit=cards.find(c=>x>c.x+2&&x<c.right-2&&y>c.y+2&&y<c.bottom-2);
          if(hit){crossed.push(hit.id);break;}
        }
      }
      return {scrollWidth:document.documentElement.scrollWidth,cards:cards.length,overlaps,crossed,
        overflow:cards.filter(c=>c.overflow).map(c=>c.id),lines:canvas.querySelectorAll('.topology-lines path').length};
    });
    measurements.push({width,height,...result});
    assert.ok(result.scrollWidth<=width+1,JSON.stringify(result));
    assert.deepEqual(result.overlaps,[],JSON.stringify(result));
    assert.deepEqual(result.overflow,[],JSON.stringify(result));
    assert.deepEqual(result.crossed,[],JSON.stringify(result));
    if(width>=1100) assert.ok(result.lines>0);
    if(['1440','mobile','5120'].includes(name)) await page.screenshot({path:path.join(artifacts,'preview-'+name+'.png')});
    if(name==='1440') await page.screenshot({path:path.join(artifacts,'preview-full.png'),fullPage:true});
  }
  await page.setViewportSize({width:1440,height:900});
  await page.goto(origin+'/#devices',{waitUntil:'networkidle'});
  await page.locator('#globalTokensSummary:not([hidden])').waitFor();
  await page.locator('[data-lang-toggle]').click();
  await page.getByRole('heading',{name:'Infrastructure topology'}).waitFor();
  await page.locator('#themeButton').click();
  assert.ok(await page.locator('body.light').count());
  await page.locator('[data-view-toggle]').click();
  await page.locator('#globalPhysicalCards .global-device-card').first().waitFor();
  await page.locator('[data-view-toggle]').click();
  await page.locator('[data-node="host-a"] details summary').click();
  assert.ok(await page.locator('[data-node="host-a"] details[open]').count());
  await page.locator('[data-node="gateway-a"] [data-topology-device]').click();
  await page.locator('#unifiPage:not([hidden])').waitFor();
  for(const target of ['diagnostics','tokens','devices']){
    await page.evaluate(t=>{location.hash='#'+t;},target);
    if(target==='devices') await page.locator('#topologyView:not([hidden])').waitFor();
    else await page.locator('#'+target+'Page:not([hidden])').waitFor();
  }
  assert.deepEqual(errors,[]);
  assert.deepEqual(external,[]);
  await fs.writeFile(path.join(artifacts,'measurements.json'),JSON.stringify(measurements,null,2)+'\n');
  console.log('PASS '+measurements.length+' live preview viewport checks and interactions');
} finally {
  await browser.close();
}
