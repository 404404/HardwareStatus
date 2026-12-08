import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(process.env.PREVIEW_DASHBOARD_ROOT || '/tmp/hardwarestatus-dashboard-preview');
const artifacts = path.resolve(process.env.PREVIEW_QA_ARTIFACT_DIR || '/tmp/hardwarestatus-dashboard-qa');
await fs.mkdir(artifacts, {recursive: true});
const fixtureStats = JSON.parse(await fs.readFile(path.join(root, 'json/stats.json'), 'utf8'));
const fixtureTokens = JSON.parse(await fs.readFile(path.join(root, 'json/global/tokens.json'), 'utf8'));
const fixtureModules = JSON.parse(await fs.readFile(path.join(root, 'json/global/modules.json'), 'utf8'));
let selectedStats = fixtureStats;
let moduleMode = 'enabled';
let tokenMode = 'available';
let navigationId = 0;
let activeScenarioKey = null;
const measurements = [];
const externalRequests = [];
const browserErrors = [];
const apiResponses = [];

const contentTypes = new Map([
  ['.html', 'text/html; charset=utf-8'], ['.css', 'text/css; charset=utf-8'],
  ['.js', 'text/javascript; charset=utf-8'], ['.svg', 'image/svg+xml'],
  ['.json', 'application/json; charset=utf-8']
]);
const server = http.createServer(async (request, response) => {
  const pathname = decodeURIComponent(new URL(request.url, 'http://127.0.0.1').pathname);
  const relative = pathname === '/' ? 'web/index.html' : pathname.replace(/^\/+/, '');
  const target = path.resolve(root, relative);
  if(target !== root && !target.startsWith(`${root}${path.sep}`)){
    response.writeHead(403).end('forbidden');
    return;
  }
  try{
    const body = await fs.readFile(target);
    response.writeHead(200, {'content-type': contentTypes.get(path.extname(target)) || 'application/octet-stream', 'cache-control': 'no-store'});
    response.end(body);
  }catch{
    response.writeHead(404).end('not found');
  }
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
const address = server.address();
const origin = `http://127.0.0.1:${address.port}`;
const browser = await chromium.launch({headless: true, executablePath: process.env.PLAYWRIGHT_EXECUTABLE || undefined});
const context = await browser.newContext({acceptDownloads: false});
const page = await context.newPage();
page.on('console', message => { if(message.type() === 'error') browserErrors.push(message.text()); });
page.on('pageerror', error => browserErrors.push(error.message));
page.on('response', response => { if(new URL(response.url()).pathname.startsWith('/json/')) apiResponses.push({url: response.url(), status: response.status()}); });
page.on('request', request => {
  const url = new URL(request.url());
  if(url.hostname !== '127.0.0.1') externalRequests.push(request.url());
});
await page.route('**/json/stats.json*', route => route.fulfill({
  status: 200, contentType: 'application/json', body: JSON.stringify(selectedStats)
}));
await page.route('**/json/global/modules.json*', route => {
  if(moduleMode === 'error') return route.fulfill({status: 503, contentType: 'application/json', body: '{"error":"synthetic_unavailable"}'});
  return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(moduleMode === 'enabled' ? fixtureModules : {modules: []})});
});
await page.route('**/json/global/tokens.json*', route => {
  if(tokenMode === 'error') return route.fulfill({status: 503, contentType: 'application/json', body: '{"error":"synthetic_unavailable"}'});
  let state = structuredClone(fixtureTokens);
  if(tokenMode === 'initial'){
    state.collector = {...state.collector, status: 'initial', last_attempt_at: null, last_success_at: null, upstream_updated_at: null, upstream_last_submission_at: null};
    state.last_good_snapshot = null;
  }else if(tokenMode === 'stale'){
    state.collector = {...state.collector, status: 'stale'};
    state.last_good_snapshot.upstream_is_stale = true;
  }
  return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(state)});
});
await page.route('https://tokens.ci/**', route => route.abort());

function scenario(physical, virtual){
  const selected = [
    ...fixtureStats.servers.filter(device => device.client_type !== 'virtual').slice(0, physical),
    ...fixtureStats.servers.filter(device => device.client_type === 'virtual').slice(0, virtual),
  ];
  return {...fixtureStats, default_device_id: selected[0]?.device_id || fixtureStats.default_device_id, servers: selected};
}

async function openDashboard(physical = 6, virtual = 6, hash = '#devices'){
  selectedStats = scenario(physical, virtual);
  moduleMode = 'enabled';
  tokenMode = 'available';
  await page.setViewportSize({width: 1920, height: 1080});
  const key = `${physical}:${virtual}:${hash}`;
  if(activeScenarioKey !== key || new URL(page.url()).hash !== hash){
    await page.goto(`${origin}/web/index.html?case=${++navigationId}${hash}`, {waitUntil: 'domcontentloaded'});
    activeScenarioKey = key;
  }
  try{
    await page.waitForFunction(() => document.querySelectorAll('.global-device-card').length > 0, {timeout: 8000});
    assert.equal(await page.locator('.global-device-card').count(), physical + virtual, 'preview renders exactly the requested physical and virtual sample count');
  }catch(error){
    console.error('BROWSER_DEBUG=' + JSON.stringify({url: page.url(), cards: await page.locator('.global-device-card').count(), dashboardHidden: await page.locator('#dashboard').getAttribute('hidden'), error: await page.locator('#pageState').innerText(), browserErrors, apiResponses}));
    throw error;
  }
  await page.waitForFunction(() => !document.querySelector('#tokensTab').hidden && document.querySelector('#globalTokensSummary').textContent.includes('Tokens.ci'));
}

async function measureLayout(width, height, physical, virtual){
  await openDashboard(physical, virtual);
  await page.setViewportSize({width, height});
  await page.waitForTimeout(40);
  const result = await page.evaluate(() => {
    const grid = element => {
      const bounds = element.getBoundingClientRect();
      const cards = [...element.querySelectorAll('.global-device-card')].map(card => {
        const rect = card.getBoundingClientRect();
        return {x: rect.x, y: rect.y, width: rect.width, height: rect.height, right: rect.right};
      });
      return {x: bounds.x, width: bounds.width, cards};
    };
    const rows = gridValue => {
      const grouped = new Map();
      for(const card of gridValue.cards){
        const key = Math.round(card.y);
        grouped.set(key, (grouped.get(key) || 0) + 1);
      }
      return [...grouped.values()];
    };
    const rowStarts = gridValue => {
      const grouped = new Map();
      for(const card of gridValue.cards){
        const key = Math.round(card.y);
        grouped.set(key, Math.min(grouped.get(key) ?? Infinity, card.x));
      }
      return [...grouped.values()];
    };
    const main = document.querySelector('#dashboardMain').getBoundingClientRect();
    return {
      viewport: {width: innerWidth, height: innerHeight},
      documentWidth: document.documentElement.scrollWidth,
      main: {x: main.x, width: main.width, right: main.right},
      physical: grid(document.querySelector('#globalPhysicalCards')),
      virtual: grid(document.querySelector('#globalVirtualCards')),
      physicalRows: rows(grid(document.querySelector('#globalPhysicalCards'))),
      virtualRows: rows(grid(document.querySelector('#globalVirtualCards'))),
      physicalRowStarts: rowStarts(grid(document.querySelector('#globalPhysicalCards'))),
      virtualRowStarts: rowStarts(grid(document.querySelector('#globalVirtualCards'))),
      longStatusesPresent: ['运行状态未观测', '采集失败 · 另有过期数据', '等待首次上报', '部分可用', '数据过期']
        .map(text => ({text, present: document.querySelector('#devicesPage').innerText.includes(text)})),
    };
  });
  assert.ok(result.documentWidth <= width, `horizontal overflow at ${width}: ${result.documentWidth}`);
  for(const [scope, grid, rows] of [
    ['physical', result.physical, result.physicalRows], ['virtual', result.virtual, result.virtualRows]
  ]){
    if(grid.cards.length === 0){
      assert.equal(scope === 'physical' ? physical : virtual, 0, `${scope} grid unexpectedly empty at ${width}`);
      continue;
    }
    assert.ok(rows.every(count => count <= 3), `${scope} exceeds 3 cards per row at ${width}: ${rows}`);
    assert.ok(grid.cards.every(card => card.width <= 600.5), `${scope} card exceeds 600px at ${width}`);
    const starts = scope === 'physical' ? result.physicalRowStarts : result.virtualRowStarts;
    assert.ok(starts.every(x => Math.abs(x - grid.x) <= 1), `${scope} rows do not retain left alignment at ${width}: ${JSON.stringify(grid)}`);
    if(width >= 721 && grid.width >= 440) assert.ok(grid.cards.every(card => card.width >= 439.5), `${scope} desktop card below 440px at ${width}`);
    if(width >= 1600 && grid.width >= 1348 && grid.cards.length >= 3) assert.equal(Math.max(...rows), 3, `${scope} should use 3 columns when space permits at ${width}`);
  }
  if(result.physical.cards.length && result.virtual.cards.length){
    assert.ok(Math.abs(result.physical.cards[0].width - result.virtual.cards[0].width) <= 1, `Physical/Virtual card width mismatch at ${width}`);
  }
  if(width === 390){
    if(physical) assert.equal(Math.max(...result.physicalRows), 1, 'mobile Physical grid must be a single column');
    if(virtual) assert.equal(Math.max(...result.virtualRows), 1, 'mobile Virtual grid must be a single column');
  }
  if(physical === 6 && virtual === 6){
    for(const status of result.longStatusesPresent){
      assert.ok(status.present, `synthetic fixture should show status text '${status.text}' at ${width}`);
    }
  }
  measurements.push({kind: 'grid', physical, virtual, ...result});
  return result;
}

try{
  const viewportSizes = [[1280,800],[1366,768],[1600,900],[1920,1080],[2560,1440],[3840,2160],[390,844]];
  const combinations = [[1,1],[2,2],[3,3],[4,1],[6,6],[6,0],[0,6]];
  let screenshotDone = new Set();
  for(const [physical, virtual] of combinations){
    for(const [width, height] of viewportSizes){
      const result = await measureLayout(width, height, physical, virtual);
      const shotKey = `${physical}-${virtual}-${width}`;
      const wanted = new Set(['1-1-1920','2-2-1920','6-6-1920','6-6-3840','6-6-390']);
      if(wanted.has(shotKey) && !screenshotDone.has(shotKey)){
        await page.screenshot({path: path.join(artifacts, `dashboard-${shotKey}.png`), fullPage: true});
        screenshotDone.add(shotKey);
      }
    }
  }

  // Compact and expanded sidebar control, width persistence, and refresh stability.
  await openDashboard(6,6);
  const layout = page.locator('.dashboard-layout');
  const collapse = page.locator('#sidebarCollapseButton');
  const initialWidth = await layout.evaluate(element => getComputedStyle(element).getPropertyValue('--device-sidebar-width').trim());
  await collapse.click();
  await assertEventually(() => layout.evaluate(element => element.classList.contains('sidebar-collapsed')));
  assert.equal(await collapse.getAttribute('aria-expanded'), 'false');
  await collapse.click();
  assert.equal(await collapse.getAttribute('aria-expanded'), 'true');
  for(const width of [180,360]){
    const layoutBox = await layout.boundingBox();
    const handleBox = await page.locator('#sidebarResizeHandle').boundingBox();
    const y = handleBox.y + handleBox.height / 2;
    await page.mouse.move(handleBox.x + handleBox.width / 2, y);
    await page.mouse.down();
    await page.mouse.move(layoutBox.x + width, y, {steps: 4});
    await page.mouse.up();
    await page.waitForTimeout(40);
    assert.equal(await layout.evaluate(element => Math.round(parseFloat(getComputedStyle(element).getPropertyValue('--device-sidebar-width')))), width);
  }
  await page.locator('#refreshButton').click();
  await page.waitForTimeout(150);
  assert.equal(await layout.evaluate(element => Math.round(parseFloat(getComputedStyle(element).getPropertyValue('--device-sidebar-width')))), 360);
  await collapse.click();
  await page.reload({waitUntil: 'domcontentloaded'});
  await page.waitForFunction(() => document.querySelectorAll('.global-device-card').length === 12);
  assert.ok(await layout.evaluate(element => element.classList.contains('sidebar-collapsed')), 'manual collapse must survive refresh');
  assert.equal(await collapse.getAttribute('aria-expanded'), 'false');
  await collapse.click();
  assert.equal(await layout.evaluate(element => Math.round(parseFloat(getComputedStyle(element).getPropertyValue('--device-sidebar-width')))), 360, 'expanded sidebar must restore saved width');
  measurements.push({kind: 'sidebar', initialWidth, minWidth: 180, maxWidth: 360, restoredWidth: 360, collapsedVisible: await collapse.isVisible()});

  // Compact viewport auto-collapse is temporary and mobile retains the device selector without horizontal overflow.
  await page.setViewportSize({width: 800, height: 900});
  await page.reload({waitUntil: 'domcontentloaded'});
  await page.waitForFunction(() => document.querySelectorAll('.global-device-card').length === 12);
  assert.ok(await layout.evaluate(element => element.classList.contains('sidebar-collapsed')), 'tablet width should auto-collapse sidebar');
  await page.locator('#sidebarCollapseButton').click();
  assert.ok(!(await layout.evaluate(element => element.classList.contains('sidebar-collapsed'))), 'tablet sidebar can be manually expanded');
  await page.setViewportSize({width: 390, height: 844});
  await page.waitForTimeout(60);
  assert.ok(await page.locator('#deviceSelector').isVisible());
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'mobile sidebar must not cause page overflow');

  // All seven device-detail pages use a centered maximum content width.
  await page.setViewportSize({width: 3840, height: 2160});
  await page.goto(`${origin}/web/index.html?case=${++navigationId}#devices`, {waitUntil: 'domcontentloaded'});
  await page.waitForFunction(() => document.querySelectorAll('.global-device-card').length === 12);
  await page.locator('.global-device-card[data-device-id="preview-physical-01"]').click();
  const detailWidths = [];
  for(const pageName of ['home','hardware','unifi','docker','lucky','easytier','diagnostics']){
    await page.locator(`[data-page-target="${pageName}"]`).click();
    const bounds = await page.locator('#dashboardMain').boundingBox();
    assert.ok(bounds.width <= 1450.5, `${pageName} page exceeds 1450px: ${bounds.width}`);
    assert.ok(bounds.x > 0 && bounds.x + bounds.width <= 3840, `${pageName} main content should be centered inside viewport`);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${pageName} page horizontally overflows`);
    detailWidths.push({page: pageName, width: bounds.width, x: bounds.x});
  }
  await page.screenshot({path: path.join(artifacts, 'device-detail-max-width-3840.png'), fullPage: true});
  measurements.push({kind: 'detail-content-width', maxWidth: 1450, pages: detailWidths});

  // Tokens global navigation, scope, fresh-state semantics, and disabled/unavailable distinction.
  await openDashboard(6,6);
  await page.waitForFunction(() => document.querySelector('#globalTokensSummary').textContent.includes('preview-demo'));
  await page.screenshot({path: path.join(artifacts, 'tokens-summary.png'), fullPage: true});
  await page.locator('#globalTokensSummary').click();
  await page.waitForFunction(() => location.hash === '#tokens');
  assert.ok(await page.locator('#deviceSelector').evaluate(element => element.hidden));
  await page.locator('#tokensContent').locator('.tokens-summary-grid').waitFor();
  for(const range of ['7','30','90']){
    await page.locator('#tokensRange').selectOption(range);
    assert.equal(await page.locator('#tokensRange').inputValue(), range);
  }
  assert.ok((await page.locator('#tokensContent').innerText()).includes('模型分布'));
  assert.ok((await page.locator('#tokensContent').innerText()).includes('客户端分布'));
  await page.screenshot({path: path.join(artifacts, 'tokens-full-page.png'), fullPage: true});
  await page.locator('#devicesTab').click();
  await page.locator('#globalTokensSummary').focus();
  await page.keyboard.press('Space');
  await page.waitForFunction(() => location.hash === '#tokens');
  await page.locator('#devicesTab').click();
  await page.locator('.global-device-card[data-device-id="preview-virtual-01"]').click();
  assert.ok(await page.locator('#tokensTab').evaluate(element => element.hidden));
  assert.ok(await page.locator('[data-page-target="hardware"]').isVisible());
  await page.locator('#allDevicesButton').click();
  assert.ok(await page.locator('#globalTokensSummary').isVisible());

  tokenMode = 'initial';
  await page.reload({waitUntil: 'domcontentloaded'});
  await page.locator('#globalTokensSummary').waitFor({state: 'visible'});
  await page.locator('#globalTokensSummary').click();
  await page.waitForFunction(() => location.hash === '#tokens');
  assert.ok((await page.locator('#tokensContent').innerText()).includes('等待首次采集'));
  assert.doesNotMatch(await page.locator('#tokensContent').innerText(), /累计 Tokens\s*0(?:\s|$)/);
  await page.locator('#devicesTab').click();
  assert.ok((await page.locator('#globalTokensSummary').innerText()).includes('等待首次采集'));

  tokenMode = 'stale';
  await page.reload({waitUntil: 'domcontentloaded'});
  await page.locator('#globalTokensSummary').waitFor({state: 'visible'});
  assert.ok((await page.locator('#globalTokensSummary').innerText()).includes('数据已过期'));

  tokenMode = 'error';
  await page.reload({waitUntil: 'domcontentloaded'});
  await page.locator('#globalTokensSummary').waitFor({state: 'visible'});
  assert.ok((await page.locator('#globalTokensSummary').innerText()).includes('Tokens 缓存暂不可用'));
  assert.doesNotMatch(await page.locator('#globalTokensSummary').innerText(), /20,267,500/);

  moduleMode = 'error';
  await page.locator('#refreshButton').click();
  assert.equal(await page.locator('#tokensTab').evaluate(element => element.hidden), false, 'transient discovery failure must preserve a previously enabled Tokens module');
  await page.locator('#devicesTab').click();
  assert.ok(await page.locator('#globalModuleStatus').isVisible());
  assert.ok((await page.locator('#globalTokensSummary').innerText()).includes('模块状态暂不可用'));
  await page.locator('#tokensTab').click();
  await page.waitForFunction(() => document.querySelector('#tokensPage').innerText.includes('无法确认 Tokens.ci 模块状态'));
  assert.equal(new URL(page.url()).hash, '#tokens', 'discovery failure must not be mistaken for explicit disable');
  assert.equal(await page.locator('#tokensTab').isVisible(), true);
  assert.doesNotMatch(await page.locator('#tokensContent').innerText(), /20,267,500/);
  await page.screenshot({path: path.join(artifacts, 'tokens-discovery-unavailable.png'), fullPage: true});

  moduleMode = 'disabled';
  await page.locator('#refreshButton').click();
  await page.waitForFunction(() => new URL(location.href).hash === '#devices');
  assert.ok(await page.locator('#tokensTab').evaluate(element => element.hidden));
  assert.ok(await page.locator('#globalTokensSummary').evaluate(element => element.hidden && element.innerHTML === ''));
  await page.goto(`${origin}/web/index.html?case=${++navigationId}#tokens`, {waitUntil: 'domcontentloaded'});
  await page.waitForFunction(() => new URL(location.href).hash === '#devices');
  assert.ok(await page.locator('#tokensTab').evaluate(element => element.hidden), 'direct #tokens must fall back only after explicit disabled discovery');
  await page.screenshot({path: path.join(artifacts, 'tokens-explicitly-disabled.png'), fullPage: true});
  measurements.push({kind: 'tokens', enabledNavigation: true, initialState: true, staleState: true, cacheFailure: true, discoveryUnknownIsNotDisabled: true, explicitDisabledFallback: true});

  assert.deepEqual(externalRequests, [], `unexpected external requests: ${externalRequests.join(', ')}`);
  await fs.writeFile(path.join(artifacts, 'browser-measurements.json'), JSON.stringify({
    browser: await browser.version(), sourceRevision: fixtureStats.build?.revision,
    syntheticDevices: {physical: 6, virtual: 6}, tokensData: 'synthetic-only',
    externalRequests, measurements,
  }, null, 2) + '\n');
  console.log(`BROWSER_QUALIFICATION=PASS`);
  console.log(`VIEWPORTS=${viewportSizes.map(([width]) => width).join(',')}`);
  console.log(`GRID_SCENARIOS=${combinations.length * viewportSizes.length}`);
  console.log(`DETAIL_PAGES_MAX_WIDTH=${detailWidths.length}/7`);
  console.log(`TOKENS_INTERACTIONS=PASS`);
  console.log(`SCREENSHOTS=${(await fs.readdir(artifacts)).filter(name => name.endsWith('.png')).length}`);
  console.log(`EXTERNAL_REQUESTS=${externalRequests.length}`);
}finally{
  await context.close();
  await browser.close();
  await new Promise(resolve => server.close(resolve));
}

async function assertEventually(predicate){
  const start = Date.now();
  while(Date.now() - start < 2000){
    if(await predicate()) return;
    await new Promise(resolve => setTimeout(resolve, 20));
  }
  assert.fail('condition did not become true');
}
