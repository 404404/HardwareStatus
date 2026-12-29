import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
import {join} from 'node:path';

const url = new URL(process.env.CORE_PREVIEW_URL || 'http://127.0.0.1');
if(url.protocol !== 'http:' || url.hostname !== '127.0.0.1') throw new Error('Loopback preview required');
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const browser = await chromium.launch({headless:true, executablePath:process.env.PLAYWRIGHT_EXECUTABLE || undefined});
let stage = 'cards';
try {
  const page = await browser.newPage({viewport:{width:1440,height:900}});
  page.setDefaultTimeout(8000);
  const errors = [];
  page.on('pageerror', () => errors.push('pageerror'));
  await page.goto(new URL('/#devices', url).href, {waitUntil:'domcontentloaded'});
  await page.locator('.or-card').first().waitFor();
  await page.locator('button[data-view="cards"]').click();
  await page.locator('.or-site-section .or-card').first().waitFor();
  const geometry = await page.evaluate(() => {
    const cards = () => [...document.querySelectorAll('.or-site-section .or-card')].map(element => {
      const r = element.getBoundingClientRect();
      return [r.x, r.y, r.width, r.height];
    });
    const body = document.body, original = body.style.display;
    const current = cards();
    body.style.display = 'block';
    const previous = cards();
    body.style.display = original;
    return {current, previous, paintedHeight:body.getBoundingClientRect().bottom + scrollY,
      documentHeight:document.documentElement.scrollHeight};
  });
  assert.equal(geometry.current.length, geometry.previous.length);
  for(let i=0; i<geometry.current.length; i++) for(let j=0; j<4; j++) {
    assert.ok(Math.abs(geometry.current[i][j] - geometry.previous[i][j]) <= 0.5, 'card geometry unchanged');
  }
  assert.ok(geometry.paintedHeight >= geometry.documentHeight - 1, 'background covers document bottom');
  if(process.env.CORE_PREVIEW_ARTIFACT_DIR) {
    await mkdir(process.env.CORE_PREVIEW_ARTIFACT_DIR, {recursive:true,mode:0o700});
    await page.screenshot({path:join(process.env.CORE_PREVIEW_ARTIFACT_DIR,'cards.png')});
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    await page.waitForTimeout(150);
    assert.ok(await page.evaluate(() => window.scrollY > 0), 'card page can scroll');
    await page.screenshot({path:join(process.env.CORE_PREVIEW_ARTIFACT_DIR,'cards-scroll.png')});
    await page.evaluate(() => window.scrollTo(0, 0));
  }
  stage = 'switch';
  await page.locator('button[data-view="topology"]').click();
  stage = 'topology';
  await page.locator('.or-canvas .or-canvas-node').first().waitFor();
  stage = 'drawer';
  await page.locator('[data-open]').first().click();
  await page.locator('.or-drawer[open]').waitFor();
  await page.locator('.or-drawer [data-close]').click();
  if(process.env.CORE_PREVIEW_ARTIFACT_DIR) {
    await page.screenshot({path:join(process.env.CORE_PREVIEW_ARTIFACT_DIR,'topology.png')});
  }
  assert.deepEqual(errors, []);
  console.log('PASS: isolated preview browser');
} catch {
  console.error('FAIL browser ' + stage);
  process.exitCode = 1;
} finally {
  await browser.close();
}
