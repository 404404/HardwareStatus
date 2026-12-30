// Optional browser qualification. Install Playwright outside the application.
// PLAYWRIGHT_MODULE, CHROME_PATH, LAB_URL and OUT_DIR may be supplied locally.
const fs=require('node:fs');
const path=require('node:path');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const url=process.env.LAB_URL || 'http://127.0.0.1:24135/material-lab.html';
const out=process.env.OUT_DIR || '/tmp/hardwarestatus-material-lab-qualification';
fs.mkdirSync(out,{recursive:true,mode:0o700});fs.chmodSync(out,0o700);
const save=(name,data)=>fs.writeFileSync(path.join(out,name),JSON.stringify(data,null,2)+'\n',{mode:0o600});
async function shot(page,name,opts={}) {
  const file=path.join(out,name+'.png');await page.screenshot({path:file,...opts});fs.chmodSync(file,0o600);
}
async function cardShot(page,engine,key,state) {
  const file=path.join(out,`${engine}-${key}-${state}.png`);
  await page.locator(`[data-renderer="${key}"] .lab-stage`).screenshot({path:file});fs.chmodSync(file,0o600);
}
async function geometry(page) {
  return page.evaluate(()=>{
    const groups=[...document.querySelectorAll('.lab-panel')].map(p=>[...p.querySelectorAll('.or-card')].map(c=>{
      const r=c.getBoundingClientRect(),s=c.closest('.lab-stage').getBoundingClientRect(),f=getComputedStyle(c);
      return [+(r.x-s.x).toFixed(2),+(r.y-s.y).toFixed(2),+r.width.toFixed(2),+r.height.toFixed(2),f.fontFamily,f.fontSize,c.textContent.replace(/\s+/g,' ').trim()];
    }));
    const inner=[...document.querySelectorAll('.lab-panel')].map(p=>[...p.querySelectorAll('.or-card')].map(c=>{
      const origin=c.getBoundingClientRect();return [...c.querySelectorAll('*')].map(e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return [r.x-origin.x,r.y-origin.y,r.width,r.height,s.fontFamily,s.fontSize,s.fontWeight].map(v=>typeof v==='number'?Math.round(v*4)/4:v);});
    }));
    const internalEqual=inner.length===4&&inner.every(g=>JSON.stringify(g)===JSON.stringify(inner[0]));
    return {equal:groups.length===4&&groups.every(g=>JSON.stringify(g)===JSON.stringify(groups[0])),internalEqual,overflow:document.documentElement.scrollWidth>innerWidth};
  });
}
async function run() {
  const result={};
  for(const [name,type,options] of [
    ['chromium',chromium,{...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}),args:['--no-sandbox','--enable-unsafe-swiftshader']}],
    ['webkit',webkit,{}]
  ]) {
    let browser;
    try {
      browser=await type.launch({headless:true,...options});
      const page=await browser.newPage({viewport:{width:1440,height:1100},deviceScaleFactor:1});
      let errors=0;page.on('pageerror',()=>errors++);
      await page.goto(url,{waitUntil:'networkidle'});
      await page.waitForFunction(()=>window.materialLab?.getDiagnostics().context!==undefined && document.querySelectorAll('.lab-panel').length===4);
      await page.waitForTimeout(1800);
      const record={geometry:await geometry(page),diagnostics:await page.evaluate(()=>materialLab.getDiagnostics()),status:await page.evaluate(()=>materialLab.getStatus())};
      await shot(page,`${name}-comparison`,{fullPage:true});
      await page.locator('[data-renderer="classic"] [data-wan-index="1"]').click();
      record.wanSynchronized=await page.evaluate(()=>[...document.querySelectorAll('.lab-panel')].every(p=>p.querySelector('[data-wan-index="1"]')?.getAttribute('aria-selected')==='true'));
      record.wanGeometry=await geometry(page);
      await page.locator('[data-renderer="classic"] [data-wan-index="0"]').click();
      await page.selectOption('#scene','grid');
      await page.evaluate(()=>materialLab.setParams({blur:0,refraction:0,edge:0,transparency:1,dispersion:0,shadow:0}));
      await page.waitForTimeout(1600);
      for(const k of ['a1','a2','b']) await cardShot(page,name,k,'off');
      await page.evaluate(()=>materialLab.setParams({refraction:1.5}));await page.waitForTimeout(1600);
      for(const k of ['a1','a2','b']) await cardShot(page,name,k,'on');
      await shot(page,`${name}-grid`,{fullPage:true});
      await page.evaluate(()=>materialLab.setParams({dispersion:1}));await page.waitForTimeout(1300);
      record.dispersionPasses=await page.locator('[data-renderer="b"] [data-lab-dispersion]').count();
      await page.setInputFiles('#upload',path.join(__dirname,'../assets/optics-grid.svg'));await page.waitForTimeout(400);
      record.localImageLoaded=await page.evaluate(()=>[...document.querySelectorAll('.lab-stage')].every(s=>getComputedStyle(s).backgroundImage.includes('blob:')));
      await page.check('#light-theme');await page.selectOption('#scene','solid');await page.waitForTimeout(400);
      await shot(page,`${name}-light-solid`,{fullPage:true});
      record.viewports={};
      for(const width of [390,768,1920,2560,3440]) {
        await page.setViewportSize({width,height:900});record.viewports[width]=await geometry(page);
      }
      record.pageErrors=errors;
      if(name==='chromium') {
        const cdp=await page.context().newCDPSession(page);await cdp.send('Performance.enable');
        const browserCDP=await browser.newBrowserCDPSession();
        const metrics=async()=>Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.filter(x=>['TaskDuration','ScriptDuration','JSHeapUsedSize'].includes(x.name)).map(x=>[x.name,x.value]));
        const cpu=async()=>{try{return (await browserCDP.send('SystemInfo.getProcessInfo')).processInfo.reduce((a,x)=>(a[x.type]=(a[x.type]||0)+x.cpuTime,a),{});}catch{return {};}};
        const delta=(a,b)=>Object.fromEntries(Object.keys(b).map(k=>[k,+(b[k]-(a[k]||0)).toFixed(4)]));
        await page.setViewportSize({width:1440,height:900});await page.uncheck('#light-theme');await page.selectOption('#scene','light');
        await page.evaluate(()=>{const spacer=document.createElement('div');spacer.id='qualification-spacer';spacer.style.height='1800px';document.body.append(spacer);});
        record.performance={};
        for(const key of ['classic','a1','a2','b']) {
          await page.evaluate(k=>{document.querySelectorAll('.lab-panel').forEach(p=>p.hidden=p.dataset.renderer!==k);window.scrollTo(0,0);},key);
          await page.waitForTimeout(700);const m0=await metrics(),c0=await cpu();await page.waitForTimeout(1000);
          const m1=await metrics(),c1=await cpu();
          const interaction=await page.evaluate(async()=>{
            const start=performance.now();let distance=0,prev=window.scrollY;for(let i=0;i<30;i++){await new Promise(requestAnimationFrame);window.scrollTo(0,document.documentElement.scrollHeight*(i<15?i:30-i)/15);distance+=Math.abs(window.scrollY-prev);prev=window.scrollY;}
            const scrollMs=performance.now()-start,t=performance.now();for(let i=0;i<30;i++)materialLab.refresh(document.querySelector('.lab-panel:not([hidden])').dataset.renderer);
            return {scrollFrames:30,scrollMs,scrollDistancePx:distance,refresh30Ms:performance.now()-t};
          });
          record.performance[key]={idleSeconds:1,metricsDelta:delta(m0,m1),processCpuSecondsDelta:delta(c0,c1),interaction};
        }
        record.gpuUtilization='Not measured; GPU process CPU time is a proxy only.';
        await page.evaluate(()=>document.querySelector('#qualification-spacer').remove());
        const noGL=await type.launch({headless:true,...options,args:['--no-sandbox','--disable-webgl']});
        try {const fallback=await noGL.newPage();await fallback.goto(url,{waitUntil:'networkidle'});await fallback.waitForFunction(()=>document.querySelectorAll('.lab-panel').length===4);record.disabledWebGL=await fallback.evaluate(()=>materialLab.getDiagnostics());} finally {await noGL.close();}
      }
      result[name]=record;
    } catch {result[name]={failure:'browser_or_page_unavailable'};}
    finally {if(browser)await browser.close();}
  }
  save('browser-results.json',result);console.log('Qualification results saved.');
}
run().catch(()=>{console.log('Qualification failed.');process.exitCode=1;});
