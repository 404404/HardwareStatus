// Compare both dashboards against the same synthetic stats document.
import fs from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const roots = {baseline:process.env.BASELINE_WEB_DIR, candidate:process.env.CANDIDATE_WEB_DIR || 'web'};
const stats = await fs.readFile(process.env.PERF_STATS_JSON);
const types = {'.html':'text/html','.css':'text/css','.js':'text/javascript','.svg':'image/svg+xml'};
const browser = await chromium.launch();
const result = {};
try {
  for(const [name,root] of Object.entries(roots)){
    const server = http.createServer(async (req,res)=>{
      const pathname = new URL(req.url,'http://localhost').pathname;
      if(pathname === '/json/stats.json'){res.writeHead(200,{'content-type':'application/json','cache-control':'no-store'});return res.end(stats);}
      const file = path.resolve(root,'.'+(pathname === '/' ? '/index.html' : pathname));
      if(!file.startsWith(path.resolve(root)+path.sep)){res.writeHead(403);return res.end();}
      try {const body=await fs.readFile(file);res.writeHead(200,{'content-type':types[path.extname(file)]||'application/octet-stream'});res.end(body);}
      catch(_e){res.writeHead(404);res.end();}
    });
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    const context=await browser.newContext({viewport:{width:1440,height:900}});
    const page=await context.newPage();
    const samples=[];
    for(let i=0;i<5;i++){
      const start=Date.now();
      await page.goto('http://127.0.0.1:'+server.address().port+'/#devices',{waitUntil:'domcontentloaded'});
      await page.locator(name==='candidate' ? '#topologyView:not([hidden]) .topology-card' : '#globalPhysicalCards .global-device-card').first().waitFor();
      samples.push(Date.now()-start);
    }
    const details=await page.evaluate(()=>{
      window.__lineChanges=0;
      const svg=document.querySelector('.topology-lines');
      if(svg) new MutationObserver(()=>window.__lineChanges++).observe(svg,{childList:true});
      return {domNodes:document.querySelectorAll('*').length};
    });
    const refresh=[];
    for(let i=0;i<20;i++){
      const start=Date.now();
      const response=page.waitForResponse(r=>r.url().includes('/json/stats.json'));
      await page.locator('#refreshButton').click();
      await response;
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      refresh.push(Date.now()-start);
    }
    details.lineChanges=await page.evaluate(()=>window.__lineChanges);
    result[name]={initialMs:samples,refreshMs:refresh,...details};
    await context.close();
    await new Promise(resolve=>server.close(resolve));
  }
  await fs.writeFile(process.env.PERF_OUTPUT,JSON.stringify(result,null,2)+'\n');
} finally {await browser.close();}
