import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';

const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(process.env.PREVIEW_DASHBOARD_ROOT || '/tmp/hardwarestatus33-preview-fixtures');
const artifacts = path.resolve(process.env.PREVIEW_QA_ARTIFACT_DIR || '/tmp/hardwarestatus33-browser');
await fs.mkdir(artifacts,{recursive:true,mode:0o700});
const scenarios = Object.fromEntries(await Promise.all(['normal','stress','multiwan','degraded','virtual-only'].map(async name =>
  [name,JSON.parse(await fs.readFile(path.join(root,'scenarios',name+'.json'),'utf8'))])));
let current = scenarios.normal;
const types = {'.html':'text/html','.css':'text/css','.js':'text/javascript','.svg':'image/svg+xml','.json':'application/json','.webp':'image/webp'};
const server = http.createServer(async (req,res) => {
  const pathname=decodeURIComponent(new URL(req.url,'http://127.0.0.1').pathname);
  if(pathname==='/json/stats.json') {res.writeHead(200,{'content-type':'application/json','cache-control':'no-store'});return res.end(JSON.stringify(current));}
  if(pathname.startsWith('/json/')) {res.writeHead(404);return res.end();}
  const file=path.resolve(root,pathname.replace(/^\/+/,''));
  if(!file.startsWith(root+path.sep)){res.writeHead(403);return res.end();}
  try {const data=await fs.readFile(file);res.writeHead(200,{'content-type':types[path.extname(file)]||'application/octet-stream','cache-control':'no-store'});res.end(data);}
  catch {res.writeHead(404);res.end();}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const origin='http://127.0.0.1:'+server.address().port;
const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_EXECUTABLE||undefined});
const context=await browser.newContext({viewport:{width:1440,height:900}});
const page=await context.newPage();
const errors=[], external=[], measurements=[];
page.on('pageerror',()=>errors.push('pageerror'));
page.on('request',r=>{if(!r.url().startsWith(origin+'/'))external.push('external');});

async function open(scenario='normal') {
  current=scenarios[scenario];
  await page.goto(origin+'/web/index.html?mode=classic&view=topology#devices',{waitUntil:'domcontentloaded'});
  await page.locator('.or-canvas .or-canvas-node').first().waitFor();
  await page.waitForFunction(()=>document.querySelectorAll('.or-canvas-lines path').length>0);
}

async function geometry(width,height,scenario='normal',shot='') {
  await page.setViewportSize({width,height});
  await open(scenario);
  await page.waitForTimeout(100);
  const result=await page.evaluate(()=>{
    const canvas=document.querySelector('.or-canvas');
    const nodes=[...canvas.querySelectorAll('.or-canvas-node')].map(e=>{
      const r=e.getBoundingClientRect();return {index:+e.dataset.layoutIndex,x:r.x,y:r.y,right:r.right,bottom:r.bottom};
    });
    const overlaps=[];
    for(let i=0;i<nodes.length;i++) for(let j=i+1;j<nodes.length;j++){
      const a=nodes[i],b=nodes[j];
      if(Math.min(a.right,b.right)-Math.max(a.x,b.x)>2 && Math.min(a.bottom,b.bottom)-Math.max(a.y,b.y)>2) overlaps.push([i,j]);
    }
    const crossed=[];
    const paths=[...canvas.querySelectorAll('.or-canvas-lines path[data-from]:not(.lab-flow)')];
    for(const line of paths){
      const matrix=line.getScreenCTM();if(!matrix)continue;
      for(let d=3;d<line.getTotalLength()-3;d+=4){
        const p=line.getPointAtLength(d), q=new DOMPoint(p.x,p.y).matrixTransform(matrix);
        const n=nodes.find(n=>n.index!==+line.dataset.from && n.index!==+line.dataset.to && q.x>n.x+2&&q.x<n.right-2&&q.y>n.y+2&&q.y<n.bottom-2);
        if(n){crossed.push(n.index);break;}
      }
    }
    return {width:innerWidth,scrollWidth:document.documentElement.scrollWidth,nodes:nodes.length,lines:paths.length,overlaps,crossed};
  });
  assert.ok(result.scrollWidth<=width+1,'page must not overflow');
  assert.ok(result.nodes>1 && result.lines>0,'topology must contain nodes and connections');
  assert.deepEqual(result.overlaps,[],'topology cards must not overlap');
  assert.deepEqual(result.crossed,[],'connections must not cross unrelated cards');
  measurements.push({...result,scenario});
  if(shot)await page.screenshot({path:path.join(artifacts,'topology-'+shot+'.png')});
}

try {
  for(const [w,h] of [[1280,720],[1440,900],[1920,1080],[2560,1440],[3440,1440],[5120,2160],[768,1024],[820,1024],[1024,768],[360,800],[390,844],[430,932]])
    await geometry(w,h,'normal',[1440,820,390].includes(w)?String(w):'');
  for(const scenario of ['stress','multiwan','degraded','virtual-only']) await geometry(1440,900,scenario,scenario);
  await open();
  const before=await page.locator('.or-canvas-node').count();
  const fold=page.locator('.or-edge-toggle[aria-expanded="true"]').first();
  await fold.click();
  assert.ok(await page.locator('.or-canvas-node').count()<before,'fold removes descendants');
  await page.locator('.or-edge-toggle[aria-expanded="false"]').first().click();
  assert.equal(await page.locator('.or-canvas-node').count(),before,'expand restores descendants');
  const stage=page.locator('.or-canvas-stage');
  const transform=()=>stage.evaluate(e=>e.style.transform);
  const initial=await transform();await page.locator('[data-camera="in"]').click();
  assert.notEqual(await transform(),initial,'zoom changes the stage');
  await page.locator('[data-camera="fit"]').click();
  const canvas=await page.locator('.or-canvas').boundingBox();
  await page.mouse.move(canvas.x+12,canvas.y+12);await page.mouse.down();
  await page.mouse.move(canvas.x+45,canvas.y+45,{steps:5});await page.mouse.up();
  await page.locator('[data-open]').first().click();
  await page.locator('.or-drawer[open]').waitFor();
  await page.locator('.or-drawer [data-close]').click();
  await page.locator('#orbitLanguageButton').click();
  await page.getByRole('heading',{name:'Infrastructure overview'}).waitFor();
  await page.evaluate(()=>localStorage.setItem('hardwarestatus.theme','light'));
  await page.reload({waitUntil:'domcontentloaded'});
  await page.locator('.or-canvas .or-canvas-node').first().waitFor();
  assert.ok(await page.locator('body.light').count(),'light theme restored');
  await page.screenshot({path:path.join(artifacts,'topology-light.png')});
  await page.locator('[data-view="cards"]').click();
  await page.locator('.or-site-section .or-card').first().waitFor();
  current={...scenarios.normal,topology:undefined,topology_error:'invalid_or_unavailable'};
  await page.reload({waitUntil:'domcontentloaded'});
  await page.locator('#topologyWarning:not([hidden])').waitFor({timeout:5000});
  await page.locator('#globalPhysicalCards .global-device-card').first().waitFor();
  assert.deepEqual(errors,[]);assert.deepEqual(external,[]);
  await fs.writeFile(path.join(artifacts,'measurements.json'),JSON.stringify(measurements,null,2)+'\n',{mode:0o600});
  console.log('PASS: '+measurements.length+' topology viewport and scenario checks');
} finally {await browser.close();await new Promise(resolve=>server.close(resolve));}
