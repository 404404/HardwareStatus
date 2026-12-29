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
  if(process.env.CORE_PREVIEW_ARTIFACT_DIR) {
    await mkdir(process.env.CORE_PREVIEW_ARTIFACT_DIR, {recursive:true,mode:0o700});
    await page.screenshot({path:join(process.env.CORE_PREVIEW_ARTIFACT_DIR,'cards.png'),fullPage:true});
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
    await page.screenshot({path:join(process.env.CORE_PREVIEW_ARTIFACT_DIR,'topology.png'),fullPage:true});
  }
  assert.deepEqual(errors, []);
  console.log('PASS: isolated preview browser');
} catch {
  console.error('FAIL browser ' + stage);
  process.exitCode = 1;
} finally {
  await browser.close();
}
