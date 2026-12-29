/* Browser regression for the frozen Dashboard. Uses synthetic Preview data only. */
const fs = require('node:fs');
const path = require('node:path');
const { chromium, webkit } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.LAB_URL || 'http://127.0.0.1:24135/';
const out = process.env.OUT_DIR || '/tmp/hardwarestatus-frozen-ui';
fs.mkdirSync(out, { recursive: true, mode: 0o700 });
fs.chmodSync(out, 0o700);

const geometry = page => page.evaluate(() => [...document.querySelectorAll('.orbit-dashboard .or-card')]
  .filter(e => !e.closest('.or-card-measure'))
  .map(e => [e.offsetWidth, e.offsetHeight, ...[...e.querySelectorAll('.or-name,.or-name-kind,.or-address,.or-metric,.or-wan-tabs,.or-status')]
    .map(n => { const r = n.getBoundingClientRect(), p = e.getBoundingClientRect();
      return [r.x-p.x,r.y-p.y,r.width,r.height].map(v => Math.round(v*100)/100); })]));
const styles = (page, selector) => page.locator(selector).first().evaluate(e => {
  const s = getComputedStyle(e);
  return { background:s.backgroundColor, color:s.color, border:s.borderTopColor, filter:s.backdropFilter };
});
const shot = async (page, name) => {
  const f = path.join(out, name + '.png');
  await page.screenshot({path:f});
  fs.chmodSync(f, 0o600);
};
const waitLiquid = page => page.waitForFunction(() => document.documentElement.dataset.glassState === 'liquid', null, {timeout:15000});
let phase = 'launch';

async function run(name, engine, options) {
  const browser = await engine.launch(options);
  const result = {checks:[], scenarios:[]};
  try {
    for (const theme of ['dark','light']) for (const scene of ['lightfield','original','optics-grid']) {
      phase='context';
      const context = await browser.newContext({viewport:{width:1440,height:900}});
      await context.addInitScript(theme => localStorage.setItem('hardwarestatus.theme', theme), theme);
      const page = await context.newPage();
      let errors = 0;
      page.on('pageerror', () => errors++);
      const url = new URL(base);
      for (const [k,v] of Object.entries({mode:'liquid',view:'cards',scene})) url.searchParams.set(k,v);
      phase='navigation';
      await page.goto(url.href, {waitUntil:'networkidle'});
      phase='liquid';
      await waitLiquid(page);
      await page.locator('.orbit-dashboard .or-card').first().waitFor();
      phase='controls';
      const liquid = await geometry(page);
      const gateway = await page.locator('.orbit-dashboard .or-gateway').evaluateAll(es => es.map(e => +e.getBoundingClientRect().height.toFixed(2)));
      const selected = await styles(page, '.or-views button[aria-pressed="true"]');
      const inactive = await styles(page, '.or-views button[aria-pressed="false"]');
      const nav = await styles(page, '.topbar');
      const type = await styles(page, '.or-name-kind');
      const wan = await styles(page, '.or-wan-tabs button[aria-selected="true"]');
      const attention = await page.locator('.or-stat').last().evaluate(e => ({count:Number(e.querySelector('strong').textContent),warn:e.classList.contains('or-stat-warn')}));
      const contrast=await page.evaluate(theme=>{
        const ctx=document.createElement('canvas').getContext('2d');
        const rgb=color=>{ctx.fillStyle=color;ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data].slice(0,3);};
        const luminance=c=>c.map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;})
          .reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);
        // Representative card surface samples from the dark and light Preview backgrounds.
        const surface=luminance(rgb(theme==='light'?'#aab6c7':'#29394c'));
        const body=getComputedStyle(document.body);
        const colors=[getComputedStyle(document.querySelector('.or-name-kind')).color,
          ...['--or-good','--or-warn','--or-bad'].map(k=>body.getPropertyValue(k).trim())];
        return colors.map(c=>{const l=luminance(rgb(c));return +((Math.max(l,surface)+.05)/(Math.min(l,surface)+.05)).toFixed(2);});
      },theme);
      const state = {theme,scene,selectedDistinct:selected.background!==inactive.background,
        gatewayAligned:gateway.length>0 && Math.max(...gateway)-Math.min(...gateway)<0.1,
        gatewayHeights:gateway,zeroNeutral:attention.count!==0 || !attention.warn,contrast,nav,type,wan,errors};
      await shot(page,name+'-'+theme+'-'+scene+'-cards');
      phase='dialogs';
      if (scene==='lightfield') {
        const wanTabs=page.locator('.or-wan-tabs').first();
        await wanTabs.locator('button').nth(1).click();
        state.wanSwitch=await wanTabs.locator('button').nth(1).getAttribute('aria-selected')==='true';
        await wanTabs.locator('button').first().click();
        await page.locator('#orbitLanguageButton').click();
        state.languageSwitch=await page.locator('#orbitLanguageButton').innerText()==='中文';
        await page.locator('#orbitLanguageButton').click();
        await page.locator('.lab-entry').click();
        state.settings=await styles(page,'.lab-dialog');
        await shot(page,name+'-'+theme+'-settings');
        await page.keyboard.press('Escape');
        await page.locator('#backgroundButton').click();
        state.backgroundSettings=await styles(page,'.or-background-dialog');
        await page.keyboard.press('Escape');
        await page.locator('[data-view="topology"]').click();
        await page.waitForTimeout(300);
        state.topology=await page.locator('.or-canvas').isVisible();
        await shot(page,name+'-'+theme+'-topology');
        await page.locator('[data-view="cards"]').click();
        await page.evaluate(async () => {
          window.__freezeRendered=false;
          const onStatus=e=>{if(e.detail.state==='liquid'){
            window.__freezeRendered=true;window.removeEventListener('hardware-glass-status',onStatus);
          }};
          window.addEventListener('hardware-glass-status',onStatus);
          const c=document.createElement('canvas');c.width=640;c.height=480;
          const x=c.getContext('2d');x.fillStyle='#526678';x.fillRect(0,0,c.width,c.height);
          x.fillStyle='#bbc4ca';for(let i=0;i<c.width;i+=32)x.fillRect(i,0,8,c.height);
          const blob=await new Promise(resolve=>c.toBlob(resolve));
          window.__freezeBackground=URL.createObjectURL(blob);
          const root=document.documentElement;
          root.style.setProperty('--or-user-background','url("'+window.__freezeBackground+'")');
          root.classList.add('has-custom-background');
        });
        await page.waitForFunction(()=>window.__freezeRendered,null,{timeout:15000});
        state.customRendering=await page.evaluate(()=>({state:document.documentElement.dataset.glassState,reason:document.documentElement.dataset.glassReason}));
        state.customBackground=await page.evaluate(()=>document.documentElement.classList.contains('has-custom-background') && document.documentElement.dataset.glassState==='liquid');
        await shot(page,name+'-'+theme+'-custom');
        await page.evaluate(()=>{
          const root=document.documentElement;root.classList.remove('has-custom-background');
          root.style.removeProperty('--or-user-background');URL.revokeObjectURL(window.__freezeBackground);
        });
      }
      phase='classic';
      await page.evaluate(() => HardwareDesign.setProductMode('classic'));
      await page.waitForFunction(() => document.documentElement.dataset.glassState === 'classic');
      const classic = await geometry(page);
      state.geometryMatches=JSON.stringify(liquid)===JSON.stringify(classic);
      state.classicHasNoLiquidTokens=await page.evaluate(() => !getComputedStyle(document.body).getPropertyValue('--glass-control-surface').trim());
      if(scene==='lightfield') {
        url.searchParams.set('scenario','offline');
        await page.goto(url.href,{waitUntil:'networkidle'});
        await waitLiquid(page);
        const alert=await page.locator('.or-stat').last().evaluate(e=>({count:Number(e.querySelector('strong').textContent),warn:e.classList.contains('or-stat-warn')}));
        state.alertWarning=alert.count>0 && alert.warn;
      }
      state.errors=errors;
      result.scenarios.push(state);
      await context.close();
    }
  } finally { await browser.close(); }
  return result;
}

(async () => {
  const results = {};
  for (const [name,engine,options] of [
    ['chromium',chromium,{args:['--no-sandbox','--enable-unsafe-swiftshader'],...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})}],
    ['webkit',webkit,process.env.WEBKIT_PATH?{executablePath:process.env.WEBKIT_PATH}:{}]
  ]) {
    if(process.env.BROWSER_ONLY && process.env.BROWSER_ONLY!==name) continue;
    phase='launch';
    try { results[name]=await run(name,engine,options); }
    catch (_) { results[name]={failure:phase}; }
  }
  const f=path.join(out,'results.json');fs.writeFileSync(f,JSON.stringify(results,null,2),{mode:0o600});
  const ok=Object.keys(results).length>0 && Object.values(results).every(r=>!r.failure && r.scenarios.length===6 && r.scenarios.every(s=>s.selectedDistinct&&s.gatewayAligned&&s.zeroNeutral&&s.geometryMatches&&s.classicHasNoLiquidTokens&&s.contrast.every(c=>c>=4.5)&&!s.errors&&
    (s.scene!=='lightfield'||(s.topology&&s.wanSwitch&&s.languageSwitch&&s.customBackground&&s.alertWarning))));
  console.log(JSON.stringify({passed:ok,browsers:Object.fromEntries(Object.entries(results).map(([k,v])=>[k,v.failure||v.scenarios.length]))}));
  process.exitCode=ok?0:1;
})().catch(()=>{console.log('{"passed":false,"category":"test_error"}');process.exitCode=1;});
