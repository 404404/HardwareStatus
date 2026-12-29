// Optional Playwright qualification against a synthetic Dashboard Preview.
const fs=require('node:fs'),path=require('node:path');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const base=process.env.LAB_URL||'http://127.0.0.1:24135/';
const out=process.env.OUT_DIR||'/tmp/hardwarestatus-liquid-qualification';
fs.mkdirSync(out,{recursive:true,mode:0o700});fs.chmodSync(out,0o700);
const save=(name,data)=>fs.writeFileSync(path.join(out,name),JSON.stringify(data,null,2)+'\n',{mode:0o600});
async function shot(p,name){const f=path.join(out,name+'.png');await p.screenshot({path:f});fs.chmodSync(f,0o600);}
const status=p=>p.evaluate(()=>({state:document.documentElement.dataset.glassState,reason:document.documentElement.dataset.glassReason,
  canvases:document.querySelectorAll('.liquid-glass-canvas').length,cards:document.querySelectorAll('.orbit-dashboard .or-card').length,
  overflow:document.documentElement.scrollWidth>innerWidth}));
const waitState=(p,s)=>p.waitForFunction(s=>{
  if(document.documentElement.dataset.glassState!==s)return false;
  if(s!=='liquid')return true;
  const c=document.querySelector('.liquid-glass-canvas'),d=Math.min(devicePixelRatio||1,1.5,4096/Math.max(1,innerWidth),2160/Math.max(1,innerHeight));
  return !!c&&!c.hidden&&c.width===Math.round(innerWidth*d)&&c.height===Math.round(innerHeight*d);
},s,{timeout:15000});
const geometry=p=>p.evaluate(()=>[...document.querySelectorAll('.orbit-dashboard .or-card')].filter(e=>!e.closest('.or-card-measure')).map(e=>{
  const r=e.getBoundingClientRect(),s=getComputedStyle(e);
  const inner=[...e.querySelectorAll('*')].map(n=>{const b=n.getBoundingClientRect(),f=getComputedStyle(n);
    return [b.x-r.x,b.y-r.y,b.width,b.height].map(v=>+v.toFixed(2)).concat(f.fontFamily,f.fontSize,f.fontWeight);});
  return [+r.width.toFixed(2),+r.height.toFixed(2),s.fontFamily,s.fontSize,inner];
}));
async function run(){const results={realDevices:{windowsChrome:'PENDING',macOSSafari:'PENDING',androidChrome:'PENDING',fold7:'PENDING'}};
 for(const [name,type,options] of [
   ['chromium',chromium,{...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}),args:['--no-sandbox','--enable-unsafe-swiftshader']}],
   ['linuxWebkit',webkit,{}]
 ]){let browser;try{
   browser=await type.launch({headless:true,...options});const p=await browser.newPage({viewport:{width:1440,height:1200}});let errors=0;p.on('pageerror',()=>errors++);
   await p.addInitScript(()=>{window.__rafCount=0;const raf=window.requestAnimationFrame.bind(window);window.requestAnimationFrame=f=>{window.__rafCount++;return raf(f);};});
   const url=(mode,view)=>{const u=new URL(base);u.searchParams.set('mode',mode);u.searchParams.set('scene','lightfield');u.searchParams.set('view',view);return u.href;};
   await p.goto(url('classic','cards'),{waitUntil:'networkidle'});await p.waitForFunction(()=>document.querySelectorAll('.orbit-dashboard .or-card').length>5);await waitState(p,'classic');
   await p.waitForTimeout(500);const classic=await geometry(p);await shot(p,name+'-classic-cards');
   await p.goto(url('liquid','cards'),{waitUntil:'networkidle'});await waitState(p,'liquid');await p.waitForTimeout(500);
   const liquid=await geometry(p),record={cards:await status(p),cardGeometryEqual:JSON.stringify(classic)===JSON.stringify(liquid)};
   record.gatewayHeights=await p.evaluate(()=>[...document.querySelectorAll('.orbit-dashboard .or-gateway')].map(e=>+e.getBoundingClientRect().height.toFixed(2)));
   await shot(p,name+'-liquid-cards');
   await p.setViewportSize({width:1440,height:900});await p.locator('[data-view="topology"]').click();await p.waitForTimeout(500);
   record.topology=await status(p);await shot(p,name+'-liquid-topology');
   const canvas=p.locator('.or-canvas'),r=await canvas.boundingBox();
   const transform=()=>p.locator('.or-canvas-stage').evaluate(e=>e.style.transform);
   const zoom=()=>p.locator('.or-zoom-value').textContent();const beforeDrag=await transform(),beforeZoom=await zoom();
   await p.mouse.move(r.x+30,r.y+30);await p.mouse.down();await p.mouse.move(r.x+100,r.y+65,{steps:10});await p.mouse.up();
   const afterDrag=await transform();await p.mouse.wheel(0,-150);await p.waitForTimeout(400);record.gesture={...await status(p),dragChanged:beforeDrag!==afterDrag,zoomChanged:beforeZoom!==await zoom()};
   await p.locator('[data-lab-fullscreen]').click();await p.waitForTimeout(500);
   record.fullscreen=await p.evaluate(()=>({native:!!document.fullscreenElement,pseudo:!!document.querySelector('.lab-pseudo-fullscreen'),
     canvasInFullscreen:!!document.fullscreenElement?.querySelector('.liquid-glass-canvas')}));
   await p.evaluate(async()=>{if(document.fullscreenElement)await document.exitFullscreen();else document.querySelector('.lab-pseudo-fullscreen')?.classList.remove('lab-pseudo-fullscreen');});
   await p.waitForTimeout(400);
   await p.evaluate(()=>window.scrollTo(0,document.documentElement.scrollHeight));await p.waitForTimeout(400);
   record.scroll={...await status(p),distance:await p.evaluate(()=>scrollY)};
   await p.evaluate(()=>window.scrollTo(0,0));await p.locator('#refreshButton').click();await p.waitForTimeout(600);record.refresh=await status(p);
   await p.evaluate(()=>document.body.classList.toggle('light'));await p.waitForTimeout(300);await waitState(p,'liquid');record.light=await status(p);
   await p.evaluate(async()=>{const c=document.createElement('canvas');c.width=c.height=128;const x=c.getContext('2d');x.fillStyle='#385b82';x.fillRect(0,0,128,128);x.fillStyle='#83c4ba';x.fillRect(20,20,60,60);
     const blob=await new Promise(r=>c.toBlob(r,'image/png'));const url=URL.createObjectURL(blob);window.__testBackground=url;
     const h=document.documentElement;h.style.setProperty('--or-user-background',`url("${url}")`);h.classList.add('has-custom-background');});
   await p.waitForTimeout(300);await waitState(p,'liquid');record.customBackground=await status(p);
   await p.evaluate(()=>{const h=document.documentElement;h.classList.remove('has-custom-background');h.style.removeProperty('--or-user-background');URL.revokeObjectURL(window.__testBackground);document.body.classList.toggle('light');});
   await p.waitForTimeout(300);await waitState(p,'liquid');
   record.viewports={};for(const width of [390,768,1920,2560,3440]){await p.setViewportSize({width,height:900});await p.waitForTimeout(300);await waitState(p,'liquid');record.viewports[width]=await status(p);}
   await p.setViewportSize({width:1440,height:900});await p.waitForTimeout(300);await waitState(p,'liquid');await p.waitForTimeout(400);
   const raf0=await p.evaluate(()=>window.__rafCount);await p.waitForTimeout(1500);record.idleAnimationFrames=await p.evaluate(n=>window.__rafCount-n,raf0);
   await p.emulateMedia({reducedMotion:'reduce'});await p.waitForTimeout(300);await waitState(p,'classic');record.reducedMotion=await status(p);
   await p.emulateMedia({reducedMotion:'no-preference'});await p.waitForTimeout(300);await waitState(p,'liquid');
   await p.locator('.lab-entry').click();await p.selectOption('[data-mode]','auto');await p.waitForTimeout(600);record.auto=await status(p);
   await p.selectOption('[data-mode]','classic');await p.waitForTimeout(300);record.classic=await status(p);
   await p.selectOption('[data-mode]','liquid');await p.locator('[data-close]').click();await waitState(p,'liquid');
   await p.evaluate(()=>document.querySelector('.liquid-glass-canvas').getContext('webgl').getExtension('WEBGL_lose_context')?.loseContext());
   await p.waitForTimeout(500);record.contextLost=await status(p);record.pageErrors=errors;results[name]=record;
   if(name==='chromium'){
     const disabled=await type.launch({headless:true,...options,args:['--no-sandbox','--disable-webgl']});
     try{const q=await disabled.newPage();await q.goto(url('liquid','cards'),{waitUntil:'networkidle'});await waitState(q,'classic');results[name].disabledWebGL=await status(q);}finally{await disabled.close();}
     const proof=await browser.newPage({viewport:{width:1440,height:900}});
     await proof.addInitScript(()=>{
       const proto=WebGLRenderingContext.prototype,locations=new WeakMap(),get=proto.getUniformLocation,write=proto.uniform1f;
       window.__flat=false;window.__overrides=0;
       proto.getUniformLocation=function(program,name){const loc=get.call(this,program,name);if(loc)locations.set(loc,name);return loc;};
       proto.uniform1f=function(loc,value){if(window.__flat&&locations.get(loc)==='uThickness'){window.__overrides++;value=0;}return write.call(this,loc,value);};
     });
     const grid=new URL(url('liquid','cards'));grid.searchParams.set('scene','optics-grid');
     await proof.goto(grid.href,{waitUntil:'networkidle'});await waitState(proof,'liquid');await proof.waitForTimeout(500);
     const box=await proof.locator('.orbit-dashboard .or-gateway').first().boundingBox();
     const clip={x:Math.floor(box.x),y:Math.floor(box.y),width:Math.floor(box.width),height:Math.floor(box.height)};
     for(const [label,flat] of [['refracted',false],['flat',true]]){
       if(flat){await proof.evaluate(()=>{window.__flat=true;window.dispatchEvent(new Event('resize'));});await proof.waitForTimeout(500);}
       const file=path.join(out,'chromium-grid-'+label+'.png');await proof.screenshot({path:file,clip});fs.chmodSync(file,0o600);
     }
     results[name].refractionOverrideCount=await proof.evaluate(()=>window.__overrides);await proof.close();
     const browserCDP=await browser.newBrowserCDPSession();
     const gpuCPU=async()=>{try{return (await browserCDP.send('SystemInfo.getProcessInfo')).processInfo.filter(x=>x.type==='GPU').reduce((a,x)=>a+x.cpuTime,0);}catch{return null;}};
     const perf={};for(const mode of ['classic','liquid']){
       const q=await browser.newPage({viewport:{width:1440,height:900}});await q.goto(url(mode,'cards'),{waitUntil:'networkidle'});await waitState(q,mode);
       const cdp=await q.context().newCDPSession(q);await cdp.send('Performance.enable');await q.waitForTimeout(600);
       const metrics=async()=>Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.filter(m=>['TaskDuration','ScriptDuration','JSHeapUsedSize'].includes(m.name)).map(m=>[m.name,m.value]));
       const a=await metrics(),gpu0=await gpuCPU();await q.waitForTimeout(1500);const b=await metrics(),gpu1=await gpuCPU();
       const scrollMs=await q.evaluate(async()=>{const t=performance.now();for(let i=0;i<30;i++){await new Promise(requestAnimationFrame);window.scrollTo(0,document.documentElement.scrollHeight*(i<15?i:30-i)/15);}return performance.now()-t;});
       const after=await metrics(),gpu2=await gpuCPU();
       const canvas=await q.evaluate(()=>{const c=document.querySelector('.liquid-glass-canvas');return c?{width:c.width,height:c.height,estimatedTextureBytes:c.width*c.height*8}:null;});
       perf[mode]={idleSeconds:1.5,delta:Object.fromEntries(Object.keys(b).map(k=>[k,b[k]-a[k]])),
         scrollDelta:Object.fromEntries(Object.keys(after).map(k=>[k,after[k]-b[k]])),scroll30FramesMs:scrollMs,
         gpuProcessCPUSeconds:{idle:gpu0===null||gpu1===null?null:gpu1-gpu0,scroll:gpu1===null||gpu2===null?null:gpu2-gpu1},canvas};await q.close();
     }results[name].performance=perf;
     results[name].gpuUtilization='Not measured. GPU process CPU time is a proxy, not hardware utilization.';
   }
   await p.close();
 }catch{results[name]={failure:'browser_or_page_unavailable'};}finally{if(browser)await browser.close();}}
 save('dashboard-results.json',results);console.log('Dashboard qualification saved.');
}
run().catch(()=>{console.log('Dashboard qualification failed.');process.exitCode=1;});
