#!/usr/bin/env node

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const app = require('./app.js');
const ROOT = path.resolve(__dirname, '../..');
const indexMarkup = fs.readFileSync(path.join(ROOT, 'web/index.html'), 'utf8');
const appSource = fs.readFileSync(path.join(ROOT, 'web/js/app.js'), 'utf8');
const cssSource = fs.readFileSync(path.join(ROOT, 'web/css/app.css'), 'utf8');

function fixture(name){
  return JSON.parse(fs.readFileSync(path.join(ROOT, `testdata/migration/stats-${name}.json`), 'utf8'));
}

function multiDeviceFixture(name){
  return JSON.parse(fs.readFileSync(
    path.join(ROOT, `testdata/multi_device/valid/${name}.json`),
    'utf8'
  ));
}

function statsDocument(name, overrides = {}){
  const extension = fixture(name);
  return {
    schema_version: 2,
    default_device_id: 'device-alpha',
    updated: Math.floor(new Date(extension.received_at).getTime() / 1000),
    servers: [{
      device_id: 'device-alpha', display_name: 'Fixture Host',
      status: 'online', identity_status: 'matched', protocol_mode: 'device_v2',
      name: 'fixture-host', disabled: false, online4: true, online6: false,
      cpu: 10, memory_used: 7 * 1024 * 1024, memory_total: 10 * 1024 * 1024,
      hdd_used: 90 * 1024, hdd_total: 100 * 1024, uptime: '12 天 3 小时',
      os: 'Example Linux 2.0', hardware: extension.hardware, docker: extension.docker,
      hermes: extension.hermes, lucky: extension.lucky, ...overrides
    }]
  };
}

async function run(){
  const disk = storage => app.unifiGatewayDiskUsage({storage});
  assert.deepEqual(disk({hdd:{supported:'supported',present:'present',observed:true,usage_percent:50}}), {percent:50,unavailable:false});
  assert.deepEqual(disk({nvme:{supported:'supported',present:'not_populated',observed:false}}), {percent:null,unavailable:true});
  assert.deepEqual(disk({hdd:{supported:'unsupported',present:'unknown',observed:false}}), {percent:null,unavailable:true});
  assert.deepEqual(disk({nvme:{supported:'unknown',present:'unknown',observed:false}}), {percent:null,unavailable:false});
  assert.deepEqual(disk({}), {percent:null,unavailable:false});
  assert.deepEqual(disk({hdd:{observed:true,usage_percent:25,used_bytes:25,filesystem_total_bytes:100},ssd:{observed:true,usage_percent:75,used_bytes:75,filesystem_total_bytes:100}}), {percent:50,unavailable:false});

  const normal = app.buildViewModel(statsDocument('normal'));
  const physicalMarkup = app.physicalOverviewMarkup(normal);
  const physicalLabels = [...physicalMarkup.matchAll(/<h2>(.*?)<\/h2>/g)].map(match => match[1]);
  assert.deepEqual(physicalLabels, ['CPU', '内存', '硬盘', '系统已运行时间', '操作系统版本',
    'CPU温度', '硬盘温度', '硬盘 SMART 状态', '硬盘写入/读取量', '硬盘通电时间', '运行中/容器总数']);
  assert.doesNotMatch(physicalMarkup, /Lucky|EasyTier/i);
  const overviewStatusView = {...normal, host: {status: 'online', protocol_mode: 'device_v2'},
    hardware: {status: 'ok'}, docker: {status: 'ok'}, hermes: {error: {code: 'not_reported'}},
    profiles: [], lucky: {}, easytier: {}};
  assert.equal(app.dashboardCondition(overviewStatusView, null, true).kind, 'ready');
  assert.equal(app.dashboardCondition(overviewStatusView).kind, 'error');
  assert.equal(normal.host.name, 'fixture-host');
  assert.equal(normal.profiles.length, 2);
  assert.equal(normal.containers.length, 3);
  assert.equal(normal.lucky.status, 'ok');
  assert.equal(normal.lucky.certificates.expiring, 1);
  assert.equal(app.luckyIsConfigured(normal.lucky), true);
  assert.equal(app.usageBand(normal.resources.cpuPercent), 'low');
  assert.equal(app.usageBand(normal.resources.memoryPercent), 'medium');
  assert.equal(app.usageBand(normal.resources.diskPercent), 'high');
  assert.equal(app.normalizePageName('home'), 'home');
  assert.equal(app.normalizePageName('devices'), 'devices');
  assert.equal(app.normalizePageName('hardware'), 'hardware');
  assert.equal(app.normalizePageName('docker'), 'docker');
  assert.equal(app.normalizePageName('lucky'), 'lucky');
  assert.equal(app.normalizePageName('unifi'), 'unifi');
  assert.equal(app.normalizePageName('diagnostics'), 'diagnostics');
  assert.equal(app.normalizePageName('unexpected'), 'home');
  assert.equal(app.pageFromHash(''), 'devices');
  assert.equal(app.pageFromHash('#devices'), 'devices');
  assert.equal(app.pageFromHash('#home'), 'home');
  assert.equal(app.pageFromHash('#hardware'), 'hardware');
  assert.equal(app.pageFromHash('#docker'), 'docker');
  assert.equal(app.pageFromHash('#lucky'), 'lucky');
  assert.equal(app.pageFromHash('#unifi'), 'unifi');
  assert.equal(app.pageFromHash('#diagnostics'), 'diagnostics');
  assert.equal(app.pageFromHash('#invalid'), 'home');
  assert.deepEqual(app.parseDashboardHash('#docker?device=device-alpha'), {
    page: 'docker', deviceId: 'device-alpha', needsRewrite: false
  });
  assert.equal(app.parseDashboardHash('#lucky?device=device%2Dbeta').deviceId, 'device-beta');
  assert.equal(app.parseDashboardHash('#home?device=device-a&device=device-b').deviceId, null);
  assert.equal(app.parseDashboardHash('#home?device=device-a&unexpected=1').needsRewrite, true);
  assert.equal(app.parseDashboardHash('#home?device=%3Cscript%3E').deviceId, null);
  assert.equal(app.canonicalDashboardHash('docker', 'device-alpha'), '#docker?device=device-alpha');
  assert.equal(app.canonicalDashboardHash('diagnostics', null), '#diagnostics');
  assert.equal(app.canonicalDashboardHash('devices', 'device-alpha'), '#devices');
  assert.equal(app.canonicalDashboardHash('tokens', 'device-alpha'), '#tokens');
  assert.equal(app.canonicalDashboardHash('unexpected', null), '#home');
  assert.equal(app.validDeviceId('device-alpha'), true);
  assert.equal(app.validDeviceId('DEVICE-ALPHA'), false);
  assert.equal(app.validDeviceId('<script>'), false);
  const virtualDevice = {
    device_id: 'site-68', display_name: 'Site 68', client_type: 'virtual',
    configured_collectors: ['unifi'], status: 'online', cpu: 99,
    memory_total: 123, hdd_total: 456,
    unifi: {status: 'available', updated_at: '2026-12-06T00:00:00Z'}
  };
  const virtualCard = app.globalDeviceCardMarkup(virtualDevice);
  assert.match(virtualCard, /Site 68/);
  assert.doesNotMatch(virtualCard, /global-resource-rings|99%|123|456/);
  assert.match(virtualCard, /UniFi/);
  const physicalCard = app.globalDeviceCardMarkup(statsDocument('normal').servers[0]);
  assert.match(physicalCard, /global-resource-rings/);
  assert.doesNotMatch(app.globalDeviceCardMarkup({...virtualDevice, display_name: '<script>'}), /<script>/);
  assert.equal(app.deviceConfiguredCollectors({...virtualDevice, configured_collectors: ['unifi', 'unknown']}).join(','), 'unifi');
  assert.equal(app.collectorRuntimeState(virtualDevice, 'unifi'), 'not_observed');
  assert.equal(app.collectorDataState(virtualDevice, 'unifi'), 'available');
  assert.equal(app.collectorDataState({...virtualDevice, received_at: '2026-12-07T00:00:00Z', unifi: {}}, 'unifi'), 'not_observed');
  assert.equal(app.collectorDataState({...virtualDevice, unifi: {status: 'available', updated_at: '2026-12-07T00:00:00Z', stale: true}}, 'unifi'), 'stale');
  assert.equal(app.collectorDataState({...virtualDevice, configured_collectors: [], allowed_collectors: ['unifi']}, 'unifi'), 'disabled');
  assert.equal(app.collectorConfigurationState({...virtualDevice, allowed_collectors: ['unifi'], configured_collectors: []}, 'unifi'), 'disabled');
  assert.equal(app.collectorConfigurationState({...virtualDevice, allowed_collectors: ['unifi'], configured_collectors: []}, 'docker'), 'not_applicable');
  assert.equal(app.collectorConfigurationState({...virtualDevice, allowed_collectors: ['unifi'], configured_collectors: []}, 'hardware'), 'not_applicable');
  const legacyEmpty = {device_id: 'old-physical', client_type: 'physical', hardware: {}, docker: {}, lucky: {}, received_at: '2026-12-07T00:00:00Z'};
  assert.deepEqual(app.deviceConfiguredCollectors(legacyEmpty), []);
  assert.equal(app.collectorDataState(legacyEmpty, 'hardware'), 'not_observed');
  assert.deepEqual(app.deviceConfiguredCollectors({...legacyEmpty, hardware: {updated_at: 'not-a-timestamp'}}), []);
  const legacyObserved = {...legacyEmpty, lucky: {status: 'available', updated_at: '2026-12-07T00:00:00Z'}};
  assert.deepEqual(app.deviceConfiguredCollectors(legacyObserved), ['lucky']);
  assert.match(app.globalComponentRows(legacyObserved), /未声明组件配置/);
  assert.doesNotMatch(app.globalComponentRows(legacyObserved), /旧客户端/);
  const currentWithoutDeclaration = {...legacyObserved, client_build: {version: '3.2'}};
  assert.doesNotMatch(app.globalComponentRows(currentWithoutDeclaration), /旧客户端/);
  const dockerObserved = {
    client_type: 'physical', configured_collectors: ['docker'], stale: false,
    docker: {running: 0, total: 0, updated_at: '2026-12-08T00:00:00Z', stale: false, error: null},
    collection_diagnostics: [{domain: 'docker', component: 'docker', status: 'available'}]
  };
  assert.equal(app.collectorRuntimeState(dockerObserved, 'docker'), 'running');
  for (const changes of [{stale: true}, {error: {code: 'docker_unavailable'}}, {updated_at: null}, {running: 2}]) {
    assert.equal(app.collectorRuntimeState({...dockerObserved, docker: {...dockerObserved.docker, ...changes}}, 'docker'), 'not_observed');
  }
  assert.equal(app.collectorRuntimeState({...dockerObserved, stale: true}, 'docker'), 'not_observed');
  assert.equal(app.collectorRuntimeState({...dockerObserved, collection_diagnostics: [{domain: 'docker', component: 'docker', status: 'unavailable'}]}, 'docker'), 'not_observed');
  const disabledHermes = {client_type: 'physical', hermes: {stale: true, error: {code: 'not_configured'}}};
  assert.equal(app.collectorRuntimeState(disabledHermes, 'hermes'), 'disabled');
  assert.equal(app.collectorDataState(disabledHermes, 'hermes'), 'disabled');
  assert.match(app.globalComponentRows(disabledHermes), /Hermes/);
  assert.doesNotMatch(app.globalComponentRows({...disabledHermes, client_type: 'virtual', configured_collectors: ['unifi']}), /Hermes/);
  assert.equal(app.collectorDataState({...disabledHermes, hermes: {stale: true, error: {code: 'not_reported'}}}, 'hermes'), 'not_observed');
  assert.match(app.globalComponentRows(legacyObserved), /采集成功/);
  const mixedHardwareDiagnostics = [
    {domain: 'hardware', component: 'hardware', status: 'available'},
    {domain: 'hardware', component: 'storage.physical_disks', status: 'degraded', code: 'smart_failed'}
  ];
  const mixedHardware = {device_id: 'p1', client_type: 'physical', configured_collectors: ['hardware', 'smart'], hardware: {updated_at: '2026-12-07T00:00:00Z', storage: {updated_at: '2026-12-07T00:00:00Z'}}, collection_diagnostics: mixedHardwareDiagnostics};
  assert.equal(app.collectorDataState(mixedHardware, 'hardware'), 'available');
  assert.equal(app.collectorDataState(mixedHardware, 'smart'), 'failed');
  const filesystemFailure = {...mixedHardware, configured_collectors: ['filesystem'], collection_diagnostics: [
    {domain: 'hardware', component: 'storage.filesystems', status: 'error'}
  ]};
  assert.equal(app.collectorDataState(filesystemFailure, 'filesystem'), 'failed');
  const compactDeviceIds = app.sidebarCompactIds([
    {device_id: 'gk50-site'}, {device_id: 'gk50-lab'}, {device_id: 'rs820'}
  ]);
  assert.equal(new Set(compactDeviceIds).size, 3);
  assert.equal(compactDeviceIds[0], 'gk50-s');
  assert.equal(compactDeviceIds[1], 'gk50-l');
  assert.equal(compactDeviceIds[2], 'rs8');
  const mixedSameComponent = {...mixedHardware, collection_diagnostics: [
    {domain: 'unifi', component: 'unifi', status: 'available'},
    {domain: 'unifi', component: 'api', status: 'degraded'}
  ], configured_collectors: ['unifi'], unifi: {status: 'available'}};
  assert.equal(app.collectorDataState(mixedSameComponent, 'unifi'), 'partial');
  const unsupportedEndpoint = {...mixedSameComponent, unifi: {
    status: 'partial', updated_at: '2026-12-07T00:00:00Z', error: {code: 'api_partial_failure'}
  }, collection_diagnostics: [
    {domain: 'unifi', component: 'api', status: 'unsupported'},
    {domain: 'unifi', component: 'unifi', status: 'degraded'}
  ]};
  assert.equal(app.collectorDataState(unsupportedEndpoint, 'unifi'), 'partial');
  assert.equal(app.collectorDataState({...unsupportedEndpoint, unifi: {}, collection_diagnostics: [
    {domain: 'unifi', component: 'api', status: 'unsupported'}
  ]}, 'unifi'), 'not_applicable');
  const failedStaleComponent = {...mixedSameComponent, collection_diagnostics: [
    {domain: 'unifi', component: 'api', status: 'unavailable'}
  ], unifi: {status: 'unavailable', stale: true}};
  assert.match(app.globalComponentRows(failedStaleComponent), /采集失败 · 另有过期数据/);
  assert.equal(app.collectorRuntimeState({...virtualDevice, configured_collectors: ['lucky'], lucky: {service: {state: 'stopped'}}}, 'lucky'), 'failed');
  assert.equal(app.collectorRuntimeState({...virtualDevice, configured_collectors: ['easytier'], easytier: {node: {state: 'running'}}}, 'easytier'), 'running');
  const partialEasyTier = {...virtualDevice, configured_collectors: ['easytier'], easytier: {
    node: {state: 'running'}, stale: false, error: {code: 'partial_failure'}
  }};
  assert.equal(app.collectorRuntimeState(partialEasyTier, 'easytier'), 'running');
  assert.equal(app.collectorRuntimeState({...partialEasyTier, easytier: {...partialEasyTier.easytier, stale: true}}, 'easytier'), 'not_observed');
  assert.equal(app.collectorRuntimeState({...virtualDevice, unifi: {api: {telemetry: {controller: {state: 'offline'}}}}}, 'unifi'), 'failed');
  assert.equal(app.collectorRuntimeState({...virtualDevice, unifi: {api: {telemetry: {controller: {state: 'online'}}}}}, 'unifi'), 'running');
  assert.equal(app.collectorRuntimeState({...virtualDevice, unifi: {api: {telemetry: {}}}}, 'unifi'), 'not_observed');
  const firstReport = {device_id: 'new-physical', client_type: 'physical', configured_collectors: ['hardware'], hardware: {stale: true, error: {code: 'not_reported'}}};
  assert.deepEqual(app.collectorDataEvidence(firstReport, 'hardware'), {state: 'not_observed', stale: false});
  assert.equal(app.collectorDataState({...firstReport, hardware: {stale: true, error: {code: 'collector_failure'}}}, 'hardware'), 'failed');
  assert.equal(app.collectorDataState({...firstReport, hardware: {stale: true, error: {code: 'not_reported'}, updated_at: '2026-12-08T00:00:00Z'}}, 'hardware'), 'not_observed');
  const staleOverview = app.tokensOverviewMarkup({
    collector: {status: 'stale', last_success_at: '2026-12-07T00:00:00Z'},
    last_good_snapshot: {account: {username: 'fixture'}, daily_records: [], totals: {}, history_window_days: 90, upstream_is_stale: true}
  });
  assert.match(staleOverview, /采集状态/);
  assert.match(staleOverview, /数据已过期/);
  assert.match(staleOverview, /数据已过期（最近成功：2026-12-07 \d{2}:\d{2}:\d{2}）/);
  const overviewOrder = ['账号', '今日 Tokens', '累计 Tokens', '累计费用估算', '排名', '采集状态']
    .map(label => staleOverview.indexOf(`<span>${label}</span>`));
  assert.ok(overviewOrder.every((offset, index) => index === 0 || overviewOrder[index - 1] < offset));
  assert.match(cssSource, /#deviceSelector\[hidden\] \+ \.dashboard-main\{grid-column:1 \/ -1\}/);
  const unavailableOverview = app.tokensOverviewMarkup({
    collector: {status: 'available'},
    last_good_snapshot: {account: {username: 'synthetic-demo'}, totals: {total_tokens: 987654321}, daily_records: []}
  }, 'module_discovery_unavailable');
  assert.match(unavailableOverview, /模块状态暂不可用/);
  assert.doesNotMatch(unavailableOverview, /987,654,321|9\.88 亿 Tokens/);
  assert.match(cssSource, /global-component-cell\{[^}]*white-space:normal/);
  assert.match(cssSource, /global-component-cell\{[^}]*overflow-wrap:anywhere/);
  assert.match(cssSource, /sidebar-collapsed \.sidebar-collapse-button\{display:inline-grid/);
  assert.match(cssSource, /data-device-short/);
  assert.match(cssSource, /max-width:720px/);
  assert.match(appSource, /hardwarestatus\.sidebarWidth/);
  assert.match(appSource, /hardwarestatus\.sidebarCollapsed/);
  const sidebarPreferenceStore = new Map([
    ['hardwarestatus.sidebarWidth', '322'],
    ['hardwarestatus.sidebarCollapsed', 'false']
  ]);
  const sidebarStorage = {getItem: key => sidebarPreferenceStore.get(key) ?? null};
  assert.deepEqual(app.sidebarLayoutPreferences(sidebarStorage, true, false, false), {
    width: 322, manuallyCollapsed: false, autoCollapsed: true, collapsed: true, visuallyCollapsed: true
  });
  assert.deepEqual(app.sidebarLayoutPreferences(sidebarStorage, true, false, true), {
    width: 322, manuallyCollapsed: false, autoCollapsed: false, collapsed: false, visuallyCollapsed: false
  });
  assert.deepEqual(app.sidebarLayoutPreferences(sidebarStorage, false, false, false), {
    width: 322, manuallyCollapsed: false, autoCollapsed: false, collapsed: false, visuallyCollapsed: false
  });
  assert.equal(sidebarPreferenceStore.get('hardwarestatus.sidebarWidth'), '322');
  assert.deepEqual(app.sidebarLayoutPreferences(sidebarStorage, false, true, false), {
    width: 322, manuallyCollapsed: false, autoCollapsed: false, collapsed: false, visuallyCollapsed: false
  });
  assert.deepEqual(app.sidebarLayoutPreferences({getItem: key => key === 'hardwarestatus.sidebarWidth' ? '999' : 'true'}, false, false, false), {
    width: null, manuallyCollapsed: true, autoCollapsed: false, collapsed: true, visuallyCollapsed: true
  });
  assert.doesNotMatch(indexMarkup, /Lucky Monitoring|luckyHomeSummary|luckyHomeMeta/);
  assert.match(appSource, /<h2>EasyTier运行状态\/版本<\/h2>/);
  assert.match(appSource, /<h2>系统已运行时间<\/h2>/);
  assert.match(appSource, /<dt>指令集<\/dt>/);
  assert.match(appSource, /<h2>运行中\/容器总数<\/h2>/);
  assert.match(appSource, /<h2>Lucky运行状态\/版本<\/h2>/);
  assert.match(appSource, /采集状态/);
  assert.match(appSource, /EasyTier远端节点数/);
  assert.match(appSource, /EasyTier流量统计/);
  assert.match(indexMarkup, /id="unifiPorts"/);
  assert.match(indexMarkup, /id="diagnosticsTab"/);
  assert.match(indexMarkup, /id="diagnosticsPage"/);
  assert.match(indexMarkup, /id="collectionDiagnostics"/);
  assert.ok(indexMarkup.indexOf('id="devicesTab"') < indexMarkup.indexOf('id="tokensTab"'));
  assert.ok(indexMarkup.indexOf('id="tokensTab"') < indexMarkup.indexOf('id="diagnosticsTab"'));
  assert.match(appSource, /组件诊断/);
  const diagnosticsPageMarkup = indexMarkup.slice(indexMarkup.indexOf('id="diagnosticsPage"'), indexMarkup.indexOf('id="hardwarePage"'));
  const unifiPageMarkup = indexMarkup.slice(indexMarkup.indexOf('id="unifiPage"'), indexMarkup.indexOf('id="dockerPage"'));
  assert.doesNotMatch(diagnosticsPageMarkup, /id="unifiDiagnostics"/);
  assert.doesNotMatch(unifiPageMarkup, /id="unifiDiagnostics"/);
  assert.match(indexMarkup, /id="unifiEmptyState"/);
  assert.match(appSource, /invalid_value/);
  assert.match(appSource, /未配置 UniFi 目标/);
  assert.equal(app.unifiErrorText({error: {code: 'payload_too_large'}}), 'UniFi 遥测数据过大');
  assert.equal(app.unifiErrorText({error: {code: 'api_normalization_failure'}}), 'UniFi API 数据归一化失败');
  assert.equal(app.unifiErrorText({error: {code: 'api_target_identity_unresolved'}}), '无法将 UniFi API 网关与 SSH 设备身份匹配');
  const targetIdentityDiagnostic = app.collectionDiagnosticsMarkup([], {configured: true, api: {endpoints: [{name: 'target_identity', required: true, status: 'error', error: {code: 'api_target_identity_unresolved', message: 'fallback'}}]}});
  assert.match(targetIdentityDiagnostic, /缺少可将 UniFi API 网关与 SSH 设备匹配的身份观测/);
  assert.doesNotMatch(appSource, /已配置 UniFi 目标，但访问失败，请检查 SSH 密码和 API Key/);
  const collectionDiagnostics = app.collectionDiagnosticsMarkup([{domain: "hardware", component: "storage.physical_disks", status: "degraded", code: "smart_value_invalid", field: "hardware.storage.physical_disks[].error", reason: "<script>", source: "smartctl"}]);
  assert.match(collectionDiagnostics, /smart_value_invalid/);
  assert.match(collectionDiagnostics, /hardware/);
  assert.doesNotMatch(collectionDiagnostics, /<script>/);
  const truncationDiagnostics = app.collectionDiagnosticsMarkup([{domain: 'collection_diagnostics', component: 'collection_diagnostics', resource: 'collection_diagnostics', status: 'partial', code: 'diagnostics_truncated', observed_count: 70, displayed_count: 63}]);
  assert.match(truncationDiagnostics, /collection_diagnostics/);
  assert.match(truncationDiagnostics, /诊断已截断：观察到 70 条，显示 63 条/);
  assert.match(truncationDiagnostics, /资源/);
  const disabledDiagnostics = app.collectionDiagnosticsMarkup([{domain: 'easytier', component: 'easytier', status: 'not_configured'}]);
  assert.match(collectionDiagnostics, /<th>对应标签页<\/th>/);
  assert.match(disabledDiagnostics, /EasyTier/);
  assert.match(disabledDiagnostics, /该组件未在配置文件中开启采集/);
  const smartFallbackDiagnostics = app.collectionDiagnosticsMarkup([{
    domain: 'hardware', component: 'storage.physical_disks', status: 'partial',
    code: 'smart_return_status_unavailable', field: 'hardware.storage.physical_disks[].error',
    reason: 'SMART 原生状态不可用，已使用属性检查结果', source: 'smartctl'
  }]);
  assert.match(smartFallbackDiagnostics, /部分成功/);
  assert.doesNotMatch(smartFallbackDiagnostics, /部分异常/);
  assert.match(cssSource, /\.unifi-network-tabs\{[^}]*flex-wrap:wrap/);
  assert.match(cssSource, /\.unifi-network-tab\{[^}]*white-space:nowrap/);

	assert.doesNotMatch(appSource, /easytierCommandsBody/);
  assert.match(appSource, /easytierPeersBody/);
  assert.match(appSource, /easytierExpectationBody/);
  assert.match(appSource, /function expectationBadge\(value\)/);
  assert.match(appSource, /expectationBadge\(expectation\.result/);
  assert.match(appSource, /const peerSummary = !commandAvailable\('peer_list'\)/);
	assert.match(appSource, /const tcpConnectorText = commandAvailable\('connector_list'\)/);
	assert.match(appSource, /const trafficText = commandAvailable\('stats_show'\)/);
	assert.match(appSource, /peer\.established_tunnels/);
  assert.doesNotMatch(appSource, /CPU温度\/硬盘温度/);
  assert.doesNotMatch(appSource, /已运行时间\/操作系统/);
	assert.doesNotMatch(indexMarkup, /easytierCommandsTitle/);
	assert.match(indexMarkup, /<th>已建立隧道<\/th>/);
	assert.ok(
		indexMarkup.indexOf('easytierSummaryTitle') < indexMarkup.indexOf('easytierPeersTitle')
		&& indexMarkup.indexOf('easytierPeersTitle') < indexMarkup.indexOf('easytierRoutesTitle')
		&& indexMarkup.indexOf('easytierRoutesTitle') < indexMarkup.indexOf('easytierConnectorsTitle')
		&& indexMarkup.indexOf('easytierConnectorsTitle') < indexMarkup.indexOf('easytierExpectationTitle')
	);
  assert.doesNotMatch(indexMarkup, /<th>说明<\/th>/);
  assert.equal(app.formatUptimeHours(90061), '25 h (约1.04天)');
  assert.equal(app.formatCelsius(47), '47℃');
  assert.equal(app.formatCelsius(47.25), '47.3℃');
  assert.equal(
    app.cpuLogicalProcessorText({logical_cpus: 16, sockets: 2, cores_per_socket: 4, threads_per_core: 2}),
    '16（2 插槽 / 8 核心 / 16 线程）'
  );
  assert.equal(app.formatTrafficBytes(0), '0.0B');
  assert.equal(app.formatTrafficBytes(1000000), '1.0MB');
	assert.deepEqual(app.easytierOverviewText({
		command_status: {peer_list: {status: 'healthy'}, stats_show: {status: 'healthy'}},
		peers: {total: 0, direct: 0, relay: 0, unknown_path: 0},
		traffic: {bytes_rx: 0, bytes_tx: 0, bytes_forwarded: 0}
	}), {peers: '0（— / — / —）', traffic: '0.0B / 0.0B / 0.0B'});
	assert.deepEqual(app.easytierOverviewText({
		command_status: {peer_list: {status: 'unavailable'}, stats_show: {status: 'invalid_data'}},
		peers: {direct: 0, relay: 0, unknown_path: 0},
		traffic: {bytes_rx: 0, bytes_tx: 0, bytes_forwarded: 0}
	}), {peers: '数据不可用', traffic: '数据不可用'});
	assert.deepEqual(app.easytierOverviewText({}), {peers: '数据不可用', traffic: '数据不可用'});
	assert.equal(app.ipv6UdpDirectText({ipv6_udp_direct: null}, true), '未观察到');
	assert.equal(app.ipv6UdpDirectText({ipv6_udp_direct: true}, true), '是');
	assert.equal(app.ipv6UdpDirectText({ipv6_udp_direct: null}, false), '数据不可用');
  assert.equal(app.profileSummary([{agent_version: '0.19.0'}, {agent_version: '0.19.0'}, {agent_version: '0.19.0'}]), 'Agent版本: 0.19.0，3个配置');
  assert.equal(
    app.modelBreakdown({model: 'example-model', usage_mode: 'api', provider: 'OpenCode Go'}),
    'example-model / api / OpenCode Go'
  );

  const udwUniFi = {
    configured: true, profile: 'udw', stale: false, updated_at: '2026-08-27T01:02:03Z', error: null,
    transport: {status: 'available', last_attempt: '2026-08-27T01:02:03Z', last_success: '2026-08-27T01:02:03Z'},
    system: {
      cpu_model: 'Annapurna AL324',
      cpu_usage_percent: 12.5, cpu_usage_reason: null, cpu_temperature_c: 64.2, uptime_seconds: 123456,
      memory: {used_bytes: 2_000_000_000, total_bytes: 4_000_000_000, used_percent: 50, available_source: 'mem_available'},
      load_average: {one_minute: 1.16, five_minutes: 1.29, fifteen_minutes: 1.17}
    },
    fans: [
      {id: 'fan1', supported: 'supported', present: 'present', observed: true, rpm: 1698, state: 'observed', error: null},
      {id: 'fan2', supported: 'supported', present: 'present', observed: true, rpm: 2752, state: 'observed', error: null}
    ],
    power: {supported: true, psu_slots: 2, max_power_w: 550},
    power_supplies: [{id: 'psu1', supported: 'supported', present: 'unknown', observed: true, state: 'observed', power_w: 47, max_power_w: 550, error: null}],
    poe: {supported: true, total_max_power_w: 420, port_max_power_w: {1: 15.4, 2: 15.4, 3: 15.4, 4: 15.4, 5: 30, 6: 30, 7: 30, 8: 30, 9: 60, 10: 60, 11: 60, 12: 60}},
    storage: {
      nvme: {supported: 'unsupported', present: 'not_present', observed: false, capacity_bytes: null},
      ssd: {supported: 'supported', present: 'present', observed: false, capacity_bytes: 128000000000},
      tf: {supported: 'supported', present: 'not_present', observed: false, capacity_bytes: null}
    },
    diagnostics: {collection_status: 'available', ignored_observations: [{id: 'fan3', reason: 'profile_not_populated'}]}
  };
  const ucgMaxUniFi = {
    ...udwUniFi, profile: 'ucg-max',
    system: {...udwUniFi.system, cpu_usage_percent: null, cpu_usage_reason: 'insufficient_delta', cpu_temperature_c: null,
      memory: {...udwUniFi.system.memory, available_source: 'fallback_memfree_buffers_cached'}},
    fans: [{id: 'fan1', supported: 'supported', present: 'present', observed: true, rpm: 0, state: 'observed_zero_rpm', error: null}],
    power: {supported: false, psu_slots: 0, max_power_w: null},
    power_supplies: [], poe: {supported: false, total_max_power_w: null, port_max_power_w: {}}, storage: {
      nvme: {supported: 'supported', present: 'unknown', observed: false, capacity_bytes: null},
      sata_ssd: {supported: 'unsupported', present: 'not_present', observed: false, capacity_bytes: null},
      tf: {supported: 'unsupported', present: 'not_present', observed: false, capacity_bytes: null}
    }
  };
  const unifiView = app.buildViewModel(statsDocument('normal', {unifi: udwUniFi}));
  assert.equal(unifiView.unifi.profile, 'udw');
  assert.equal(app.unifiIsConfigured(udwUniFi), true);
  assert.equal(app.unifiIsConfigured({configured: false, transport: {status: 'disabled'}}), false);
  assert.deepEqual(app.unifiTransportSummary({configured: false, transport: {status: 'disabled'}}), {status: 'disabled', text: '未配置'});
  assert.deepEqual(app.unifiTransportSummary({...udwUniFi, stale: true}), {status: 'stale', text: '数据陈旧'});
  assert.deepEqual(app.unifiTransportSummary({...udwUniFi, transport: {status: 'unavailable'}}), {status: 'unavailable', text: '不可用'});
  assert.equal(app.unifiApiStatusText(udwUniFi), '可用（SSH）');
  assert.deepEqual(app.unifiCollectionStatus({...udwUniFi, api: {status: 'available'}}), {ssh: '成功', api: '成功'});
  assert.deepEqual(app.unifiCollectionStatus({...udwUniFi, stale: true, api: {status: 'partial'}}), {ssh: '失败', api: '部分成功'});
  assert.equal(app.unifiApiStatusText({...udwUniFi, api_reachable: false}), '不可用');
  assert.equal(app.unifiApiStatusText({...udwUniFi, api: {status: 'available'}}), '可用');
  assert.equal(app.unifiApiStatusText({...udwUniFi, api: {status: 'unavailable', error: {code: 'api_auth_failure'}}}), '认证失败');
  assert.match(app.unifiSystemRows(udwUniFi).map(row => row.join(' ')).join(' '), /64\.2℃/);
  assert.match(app.unifiSystemRows(udwUniFi).map(row => row.join(' ')).join(' '), /2\.00 GB \/ 4\.00 GB/);
  assert.match(app.unifiSystemRows(ucgMaxUniFi).map(row => row.join(' ')).join(' '), /CPU 使用率[\s\S]*usage-bar[\s\S]*-/);
  assert.match(app.unifiSystemRows(ucgMaxUniFi).map(row => row.join(' ')).join(' '), /可用内存回退估算/);
  assert.match(app.unifiFanRows(udwUniFi), /1,698 RPM/);
  assert.match(app.unifiFanRows(ucgMaxUniFi), /0 RPM/);
  assert.doesNotMatch(app.unifiFanRows(ucgMaxUniFi), /支持能力/);
  assert.match(app.unifiFanRows(ucgMaxUniFi), /已安装/);
  assert.doesNotMatch(app.unifiFanRows(ucgMaxUniFi), /观测/);
  assert.doesNotMatch(app.unifiFanRows(ucgMaxUniFi), /失败/);
  assert.match(app.unifiFanRows({...ucgMaxUniFi, fans: [{id: 'fan1', supported: 'supported', present: 'unknown', observed: false, rpm: null, state: 'not_observed'}]}), /—/);
  assert.match(app.unifiPowerRows(udwUniFi), /47 W \/ 550 W/);
  assert.match(app.unifiPowerRows(udwUniFi), /unifi-power-inline/);
  assert.match(app.unifiPowerRows(udwUniFi), /usage-bar/);
  const udwStorageRows = app.unifiStorageRows(udwUniFi).map(row => row.join(' ')).join(' ');
  assert.match(udwStorageRows, /SSD/);
  assert.match(udwStorageRows, /128 GB/);
  assert.match(udwStorageRows, /TF/);
  assert.match(udwStorageRows, /未安装/);
  assert.doesNotMatch(udwStorageRows, /NVMe/);
  const udmStorageMarkup = app.unifiStorageMarkup({...udwUniFi, storage: {
    emmc: {supported: 'supported', present: 'present', observed: false, capacity_bytes: 16000000000},
    ssd: {supported: 'supported', present: 'present', observed: false, capacity_bytes: 128000000000},
    hdd: {supported: 'supported', present: 'unknown', observed: false, capacity_bytes: null},
    nvme: {supported: 'unsupported', present: 'not_present', observed: false, capacity_bytes: null},
    sata_ssd: {supported: 'unsupported', present: 'not_present', observed: false, capacity_bytes: null},
    tf: {supported: 'unsupported', present: 'not_present', observed: false, capacity_bytes: null}
  }});
  assert.doesNotMatch(udmStorageMarkup, /eMMC/);
  assert.match(udmStorageMarkup, /SSD/);
  assert.match(udmStorageMarkup, /HDD/);
  assert.match(udmStorageMarkup, /未知/);
  assert.doesNotMatch(udmStorageMarkup, /NVMe|SATA SSD|TF/);
  const ucgStorageRows = app.unifiStorageRows(ucgMaxUniFi).map(row => row.join(' ')).join(' ');
  assert.match(ucgStorageRows, /NVMe/);
  assert.doesNotMatch(ucgStorageRows, /SATA SSD|TF/);
  const storageWithUsage = {...udwUniFi, storage: {
    ...udwUniFi.storage,
    ssd: {...udwUniFi.storage.ssd, filesystem_total_bytes: 110000000000, used_bytes: 64000000000, usage_percent: 50}
  }};
  const storageMarkup = app.unifiStorageMarkup(storageWithUsage);
  assert.match(storageMarkup, /unifi-storage-table/);
  assert.doesNotMatch(storageMarkup, /支持能力/);
  assert.match(storageMarkup, /64\.0 GB \/ 110 GB/);
  assert.match(storageMarkup, /50%/);
  const storageWithoutFilesystemTotal = app.unifiStorageMarkup({...udwUniFi, storage: {
    ...udwUniFi.storage,
    ssd: {...udwUniFi.storage.ssd, used_bytes: 64000000000, usage_percent: 50}
  }});
  assert.match(storageWithoutFilesystemTotal, /未采集/);
  assert.doesNotMatch(storageWithoutFilesystemTotal, /64\.0 GB \/ 128 GB/);
  const notInstalledStorage = app.unifiStorageMarkup(udwUniFi);
  const tfRow = notInstalledStorage.match(/<tr>[^]*?<\/tr>/g).find(row => row.includes('>TF<'));
  assert.match(tfRow, /未安装/);
  assert.equal((tfRow.match(/(?:<td>-<\/td>|<td class=\"table-usage\">-<\/td>)/g) || []).length, 4);
  const unsupportedStorageMarkup = app.unifiStorageMarkup({...udwUniFi, storage: {
    nvme: {supported: 'unsupported', present: 'not_present', observed: false, capacity_bytes: 1000000000, used_bytes: 100},
  }});
  assert.match(unsupportedStorageMarkup, /暂无可显示的存储能力/);
  assert.doesNotMatch(unsupportedStorageMarkup, /NVMe|不支持/);
  const unsupportedPowerObservation = {...udwUniFi, power_supplies: [{id: 'psu1', supported: 'unsupported', present: 'not_present', observed: false, state: 'not_observed'}]};
  assert.equal(app.unifiPowerRows(unsupportedPowerObservation), '');
  assert.equal(app.unifiPowerSectionVisible(unsupportedPowerObservation), false);
  assert.match(app.unifiPowerRows(udwUniFi), /未提供/);
  assert.equal(app.unifiPowerRows(ucgMaxUniFi), '');
  assert.equal(app.unifiPowerSectionVisible(ucgMaxUniFi), false);
  assert.equal(app.unifiPowerSectionVisible(udwUniFi), true);
  const udwZeroPower = {...udwUniFi, power_supplies: [{id: 'psu1', supported: 'supported', present: 'present', observed: true, power_w: 0, max_power_w: 550}]};
  assert.equal(app.unifiPowerSectionVisible(udwZeroPower), true);
  assert.match(app.unifiPowerRows(udwZeroPower), /0 W \/ 550 W/);
  const udmSEWithoutPMBus = {...udwUniFi, profile: 'auto',
    power: {supported: true, psu_slots: 1, psu_unit_capacity_w: 240},
    power_supplies: [{id: 'psu1', supported: 'supported', present: 'unknown', observed: false, state: 'not_observed'}],
    storage: {emmc: {supported: 'supported', present: 'present', capacity_bytes: 16000000000},
      ssd: {supported: 'supported', present: 'present', capacity_bytes: 128000000000},
      hdd: {supported: 'supported', present: 'unknown', capacity_bytes: null}}
  };
  assert.equal(app.unifiPowerSectionVisible(udmSEWithoutPMBus), false);
  assert.equal(app.unifiPowerRows(udmSEWithoutPMBus), '');
  assert.doesNotMatch(app.unifiStorageMarkup(udmSEWithoutPMBus), /eMMC/);
  assert.doesNotMatch(app.unifiStorageRows(udmSEWithoutPMBus).map(row => row.join(' ')).join(' '), /eMMC/);
  assert.match(app.unifiStorageMarkup(udmSEWithoutPMBus), /SSD/);
  assert.match(app.unifiStorageMarkup(udmSEWithoutPMBus), /HDD/);
  const apiFixture = {enabled: true, status: 'available', telemetry: {
    identity: {model: 'UniFi Dream Wall', display_name: 'UDW', firmware: '5.1.31', status: 'ONLINE'},
    controller: {application_version: '10.5.67', state: 'ONLINE'},
    uplinks: [
      {name: 'UniFi Dream Wall', device_id: 'udw-1', model: 'UDW', model_profile_status: 'known', device_type: 'gateway', management_ip: '192.168.1.1', online: true, link_state: 'ONLINE', speed_mbps: 2500},
      {name: 'USW Flex Mini', device_id: 'switch-1', model: 'USW Flex Mini', model_profile_status: 'known', device_type: 'switch', management_ip: '192.168.1.2', online: false, link_state: 'OFFLINE', speed_mbps: 1000}
    ],
    clients: {total: 19, wired: 14, wireless: 5, observed: true},
    networks: {total: 3, vlan: 3},
    devices: {total: 2, online: 1, offline: 1, by_type: {gateway: 1, switch: 1}, items: [
      {device_id: 'udw-1', name: 'UniFi Dream Wall', model: 'UniFi Dream Wall', model_id: 'UDW', model_profile_status: 'known', device_type: 'gateway', management_ip: '192.168.1.1', online: true,
        capabilities: {poe: {absolute_max_poe_budget_w: 420}}, poe: {current_power_w: 6.64, current_source: 'device_reported'}},
      {device_id: 'switch-1', name: 'USW Flex Mini', model: 'USW Flex Mini', model_id: 'USW-Flex-Mini', model_profile_status: 'known', device_type: 'switch', management_ip: '192.168.1.2', online: false,
        capabilities: {poe: {absolute_max_poe_budget_w: 0}}, poe: {current_source: 'unavailable'}}
    ]},
    ports: [
      {device_id: 'udw-1', port_idx: 10, name: 'Port 10', media: 'GE', poe_out: false, up: false, enabled: true, uplink: false, speed_mbps: 0, max_speed_mbps: 1000, rx_bytes: 0, tx_bytes: 0, poe: {supported: false}},
      {device_id: 'udw-1', port_idx: 2, name: 'Port 2', media: 'GE', poe_out: true, up: true, enabled: true, uplink: false, speed_mbps: 1000, max_speed_mbps: 2500, rx_bytes: 1000, tx_bytes: 2000, tx_errors: 2, tx_dropped: 3, rx_errors: 0, rx_dropped: 1, poe: {supported: true, active: true, power_w: 3.32, max_power_w: 30}, peer_count: 1},
      {device_id: 'udw-1', port_idx: 7, name: 'Port 7', connector: 'sfp_plus', media: '2.5GE', poe_out: true, up: true, enabled: true, uplink: true, speed_mbps: 2500, max_speed_mbps: 2500, rx_bytes: 1000, tx_bytes: 2000, rx_bps: 1000000, tx_bps: 2000000, poe: {supported: true, active: true, power_w: 3.32, max_power_w: 30}, peer_count: 1},
      {device_id: 'switch-1', port_idx: 1, name: 'Port 1', media: 'GE', poe_out: false, up: true, enabled: true, uplink: false, speed_mbps: 1000, max_speed_mbps: 1000, rx_bytes: 0, tx_bytes: 0, poe: {supported: false}}
    ],
    port_summary: {total: 1, up: 1, down: 0, poe_active: 1, poe_total_power_w: 3.32},
    lags: [], topology: null, anomalies: null
  }};
  const systemCards = app.unifiSystemCards({...udwUniFi, api: apiFixture});
  const udmSESystemCards = app.unifiSystemCards({...udwUniFi, profile: 'auto',
    system: {...udwUniFi.system, cpu_model: 'Annapurna AL324'},
    api: {...apiFixture, telemetry: {...apiFixture.telemetry,
      identity: {...apiFixture.telemetry.identity, model: 'UniFi Dream Machine PRO SE', display_name: 'UDM SE'}
    }}
  });
  const apiTelemetryMarkup = app.unifiApiTelemetryMarkup({...udwUniFi, api: apiFixture});
  const apiDiagnosticsMarkup = app.collectionDiagnosticsMarkup([], {...udwUniFi, api: {
    ...apiFixture,
    endpoints: [
      {name: 'device_detail', required: true, status: 'ok', http_status: 200, error: null},
      {name: 'topology', required: false, status: 'unsupported', http_status: 404, error: {code: 'api_endpoint_unsupported'}}
    ]
  }});
  assert.equal((apiDiagnosticsMarkup.match(/<table/g) || []).length, 1);
  assert.match(apiDiagnosticsMarkup, /<th>对应标签页<\/th>/);
  assert.match(apiDiagnosticsMarkup, /<th>必需<\/th>/);
  const portTelemetryMarkup = app.unifiPortTelemetryMarkup({...udwUniFi, api: apiFixture});
  const normalizationDiagnosticsMarkup = app.collectionDiagnosticsMarkup([], {...udwUniFi, api: {
    enabled: true, endpoints: [{name: 'normalization', required: true, status: 'error', error: {
      code: 'api_normalization_failure', message: 'UniFi API data could not be normalized', source: 'unifi-api'
    }}]
  }});
  assert.match(normalizationDiagnosticsMarkup, /api_normalization_failure/);
  assert.match(normalizationDiagnosticsMarkup, /UniFi API data could not be normalized/);
  const noPoeApiFixture = {...apiFixture, telemetry: {...apiFixture.telemetry,
    identity: {...apiFixture.telemetry.identity, model: 'UCG Max', display_name: 'UCG Max'},
    uplinks: [{name: 'UCG Max', device_id: 'ucg-1', model: 'UCG Max', model_profile_status: 'known', device_type: 'gateway', management_ip: '192.168.1.1', online: true, link_state: 'ONLINE'}],
    ports: [1, 2, 3].map(port_idx => ({device_id: 'ucg-1', port_idx, name: `Port ${port_idx}`, poe_out: false, up: true, speed_mbps: 2500, max_speed_mbps: 2500}))
  }};
  const numericIpMarkup = app.unifiPortTelemetryMarkup({...udwUniFi, api: {...apiFixture, telemetry: {...apiFixture.telemetry,
    devices: {...apiFixture.telemetry.devices, items: apiFixture.telemetry.devices.items.map((item, index) => ({...item, management_ip: index === 0 ? '192.168.1.10' : '192.168.1.2'}))},
    uplinks: [
      {...apiFixture.telemetry.uplinks[0], management_ip: '192.168.1.10'},
      {...apiFixture.telemetry.uplinks[1], management_ip: '192.168.1.2'}
    ]
  }}});
  const wanMarkup = app.unifiWanMarkup({...udwUniFi, api: {...apiFixture, telemetry: {...apiFixture.telemetry, wans: [{id: 'wan1', name: 'WAN', online: true, role: 'active', isp: 'Example ISP', asn: '64500', link_speed_mbps: 2500, latency_ms: 12.3, speedtest: {observed: true, timestamp: '2026-01-01T00:00:00Z', latency_ms: 2.5, download_mbps: 900, upload_mbps: 100}}]}}});
  const rpsFixture = {
    supported: true, observed: true, collection_status: 'available', stale: false,
    devices: [{model: 'USP RPS', model_id: 'USP-RPS', status: 'online', stale: false, observed_at: '2026-11-30T03:19:00Z',
      capabilities: {dc_outputs: {items: Array.from({length: 6}, (_, index) => ({index: index + 1, kind: 'dc_power_output'}))},
        dc_power_rails: [{id: 'rail-11v5', nominal_voltage_v: 11.5, max_capacity_w: 350}, {id: 'rail-52v', nominal_voltage_v: 52, max_capacity_w: 600}]},
      total_output_power_w: 101, total_output_power_quality: 'same_sample_port_sum',
      ports: [
        ...[1, 2, 3, 4].map(index => ({index, connection_state: index === 4 ? 'connected_standby' : 'disconnected', power_active: false, power_delivering: false, relationship_status: 'not_observed', measured_power_w: 0, power_quality: 'measured_output_sum', output_12v: {power_w: 0}, output_54v: {power_w: 0}})),
        {index: 5, connection_state: 'delivering_power', power_active: true, power_delivering: true, relationship_status: 'matched', protected_device_id: 'protected-1', protected_device_model: 'USW Pro HD 24', measured_power_w: 21, power_quality: 'measured_output_sum', output_12v: {power_w: 21}, output_54v: {power_w: 0}},
        {index: 6, connection_state: 'delivering_power', power_active: true, power_delivering: true, relationship_status: 'matched', protected_device_id: 'protected-2', protected_device_model: 'UniFi Dream Machine PRO SE', measured_power_w: 80, power_quality: 'measured_output_sum', output_12v: {power_w: 13}, output_54v: {power_w: 67}}
      ]
    }]
  };
  const rpsDeviceItems = [
    {device_id: 'protected-1', name: 'Closet Switch', model: 'USW Pro HD 24'},
    {device_id: 'protected-2', name: 'UDM SE', model: 'UniFi Dream Machine PRO SE'}
  ];
  const rpsUniFi = {...udwUniFi, api: {telemetry: {devices: {items: rpsDeviceItems}}}, rps: rpsFixture};
  const rpsMarkup = app.unifiRPSMarkup(rpsUniFi);
  assert.equal(app.unifiRPSSectionVisible(rpsUniFi), true);
  assert.match(rpsMarkup, /冗余电源系统（RPS）[\s\S]*<span class="badge ok">在线<\/span>/);
  assert.match(rpsMarkup, /采样：/);
  assert.match(rpsMarkup, /RPS 输出状态不代表受保护设备的 AC 电源故障/);
  assert.match(rpsMarkup, /总功率[\s\S]*101 W \/ 950 W/);
  assert.match(rpsMarkup, /12V功率[\s\S]*34 W \/ 350 W/);
  assert.match(rpsMarkup, /54V功率[\s\S]*67 W \/ 600 W/);
  assert.match(rpsMarkup, /总功率使用率/);
  assert.match(rpsMarkup, /12V功率使用率/);
  assert.match(rpsMarkup, /54V功率使用率/);
  assert.match(rpsMarkup, /已连接（待命）/);
  assert.match(rpsMarkup, /正在供电/);
  assert.match(rpsMarkup, /101 W/);
  assert.match(rpsMarkup, /<td>21 W<\/td><td>0 W<\/td><td>21 W<\/td>/);
  assert.match(rpsMarkup, /<td>13 W<\/td><td>67 W<\/td><td>80 W<\/td>/);
  assert.doesNotMatch(rpsMarkup, /11\.5V 21 W|52V 67 W/);
  assert.match(rpsMarkup, /<td title="型号：USW Pro HD 24">Closet Switch<\/td>/);
  assert.match(rpsMarkup, /<td title="型号：UniFi Dream Machine SE">UDM SE<\/td>/);
  assert.match(rpsMarkup, /<th>端口号<\/th>[\s\S]*<th>状态<\/th>[\s\S]*<th>电源激活<\/th>[\s\S]*<th>正在供电<\/th>[\s\S]*<th>关联设备<\/th>[\s\S]*<th>设备编号<\/th>[\s\S]*<th>12V功率<\/th>[\s\S]*<th>54V功率<\/th>[\s\S]*<th>总计功率<\/th>/);
  assert.match(rpsMarkup, /<td class="strong-cell">5<\/td>/);
  assert.doesNotMatch(rpsMarkup, /<td class="strong-cell">DC [0-9]/);
  assert.doesNotMatch(rpsMarkup, /<img src=x/);
  assert.doesNotMatch(rpsMarkup, /AC 故障|AC failure|power_source/);
  const udmSEPort = {...rpsFixture.devices[0].ports[4], protected_device_id: 'c960443c-dd2a-3826-b01e-df361e332f14', protected_device_model: 'UniFi Dream Machine PRO SE'};
  const udmSERpsMarkup = app.unifiRPSMarkup({
    ...rpsUniFi,
    api: {telemetry: {devices: {items: [{device_id: udmSEPort.protected_device_id, name: 'UDM SE', model: 'UniFi Dream Machine PRO SE'}]}}},
    rps: {...rpsFixture, devices: [{...rpsFixture.devices[0], ports: [...rpsFixture.devices[0].ports.slice(0, 4), udmSEPort, ...rpsFixture.devices[0].ports.slice(5)]}]}
  });
  assert.match(udmSERpsMarkup, /<td title="型号：UniFi Dream Machine SE">UDM SE<\/td><td class="mono">c960443c-dd2a-3826-b01e-df361e332f14<\/td>/);
  const consistentName = 'Warehouse UDM SE';
  const consistentId = 'udm-se-target';
  const consistentTelemetry = {...apiFixture.telemetry,
    identity: {model: 'UniFi Dream Machine PRO SE', display_name: consistentName, status: 'ONLINE'},
    devices: {...apiFixture.telemetry.devices, items: [{device_id: consistentId, name: consistentName,
      model: 'UniFi Dream Machine PRO SE', model_id: 'UDM-SE', model_profile_status: 'known', online: true}]},
    uplinks: [{device_id: consistentId, name: consistentName, model: 'UniFi Dream Machine PRO SE', model_id: 'UDM-SE', model_profile_status: 'known', online: true}],
    ports: [{device_id: consistentId, port_idx: 1, name: 'Port 1', poe_out: false, up: true, speed_mbps: 1000, max_speed_mbps: 1000}]
  };
  const consistentUniFi = {...udwUniFi, api: {...apiFixture, telemetry: consistentTelemetry}};
  const consistentCards = app.unifiSystemCards(consistentUniFi);
  const consistentPorts = app.unifiPortTelemetryMarkup(consistentUniFi);
  const consistentRpsPort = {...rpsFixture.devices[0].ports[4], protected_device_id: consistentId,
    protected_device_model: 'UniFi Dream Machine PRO SE'};
  const consistentRps = app.unifiRPSMarkup({...consistentUniFi, rps: {...rpsFixture,
    devices: [{...rpsFixture.devices[0], ports: [consistentRpsPort]}]}});
  assert.match(consistentCards, new RegExp(`title="${consistentName}">${consistentName}<\\/div>`));
  assert.match(consistentPorts, new RegExp(`>${consistentName}<\\/button>`));
  assert.match(consistentRps, new RegExp(`<td title="型号：UniFi Dream Machine SE">${consistentName}<\\/td>`));
  const duplicateNameTelemetry = {...consistentTelemetry,
    devices: {...consistentTelemetry.devices, items: [
      {device_id: 'same-model-a', name: 'Twin Gateway', model: 'UniFi Dream Machine PRO SE', model_profile_status: 'known'},
      {device_id: 'same-model-b', name: 'Twin Gateway', model: 'UniFi Dream Machine PRO SE', model_profile_status: 'known'}
    ]},
    ports: ['same-model-a', 'same-model-b'].map(device_id => ({device_id, port_idx: 1, name: 'Port 1', up: true}))
  };
  const duplicateNamePorts = app.unifiPortTelemetryMarkup({...udwUniFi,
    api: {...apiFixture, telemetry: duplicateNameTelemetry}});
  assert.equal((duplicateNamePorts.match(/>Twin Gateway<\/button>/g) || []).length, 2,
    'same-named devices with the same model remain separate by exact device ID');
  const missingNameTelemetry = {...consistentTelemetry,
    identity: {model: 'UniFi Dream Machine PRO SE', display_name: '   ', name: 42},
    devices: {...consistentTelemetry.devices, items: [{device_id: consistentId, name: {}, model: 'UniFi Dream Machine PRO SE', model_profile_status: 'known'}]},
    uplinks: [],
    ports: [{device_id: consistentId, port_idx: 1, name: 'Port 1', up: true}]
  };
  const missingNameUniFi = {...udwUniFi, api: {...apiFixture, telemetry: missingNameTelemetry}};
  const missingNameCards = app.unifiSystemCards(missingNameUniFi);
  const missingNamePorts = app.unifiPortTelemetryMarkup(missingNameUniFi);
  const missingNameRps = app.unifiRPSMarkup({...missingNameUniFi, rps: {...rpsFixture,
    devices: [{...rpsFixture.devices[0], ports: [{...consistentRpsPort}]}]}});
  assert.match(missingNameCards, /title="设备名称未观测">设备名称未观测<\/div>[\s\S]*<div class="card-subvalue" title="UniFi Dream Machine SE">UniFi Dream Machine SE<\/div>/);
  assert.match(missingNamePorts, /设备名称未观测/);
  assert.match(missingNameRps, /设备名称未观测；型号：UniFi Dream Machine SE/);
  assert.doesNotMatch(missingNamePorts, /UniFi Dream Machine PRO SE/);
  const disconnectedPort = {...rpsFixture.devices[0].ports[0], relationship_status: 'matched', protected_device_id: 'protected-1'};
  const disconnectedMarkup = app.unifiRPSMarkup({...rpsUniFi, rps: {...rpsFixture, devices: [{...rpsFixture.devices[0], ports: [disconnectedPort]}]}});
  const disconnectedRow = disconnectedMarkup.match(/<tr><td class="strong-cell">1<\/td>[^]*?<\/tr>/)?.[0] || '';
  assert.match(disconnectedRow, /<td title="设备未连接">设备未连接<\/td>/);
  assert.match(disconnectedRow, /<td class="mono">—<\/td>/);
  assert.doesNotMatch(disconnectedRow, /未观测到精确关联/);
  assert.equal(disconnectedPort.protected_device_id, 'protected-1', 'display masking must not mutate raw telemetry');
  const connectedUnmatched = app.unifiRPSMarkup({...rpsUniFi, rps: {...rpsFixture, devices: [{...rpsFixture.devices[0], ports: [{...rpsFixture.devices[0].ports[4], relationship_status: 'not_observed', connection_state: 'connected_standby'}]}]}});
  assert.match(connectedUnmatched, /未观测到精确关联/);
  const ambiguousRps = app.unifiRPSMarkup({...rpsUniFi, rps: {...rpsFixture, devices: [{...rpsFixture.devices[0], ports: [{...rpsFixture.devices[0].ports[4], relationship_status: 'ambiguous'}]}]}});
  assert.match(ambiguousRps, /关联不唯一/);
  const missingInventory = app.unifiRPSMarkup({...rpsUniFi, api: {telemetry: {devices: {items: []}}}, rps: {...rpsFixture, devices: [{...rpsFixture.devices[0], ports: [rpsFixture.devices[0].ports[4]]}]}});
  assert.match(missingInventory, /关联设备信息不可用/);
  const missingName = app.unifiRPSMarkup({...rpsUniFi, api: {telemetry: {devices: {items: [{device_id: 'protected-1', model: 'USW Pro HD 24'}]}}}, rps: {...rpsFixture, devices: [{...rpsFixture.devices[0], ports: [rpsFixture.devices[0].ports[4]]}]}});
  assert.match(missingName, /title="设备名称未观测；型号：USW Pro HD 24">设备名称未观测<\/td>/);
  const duplicateId = app.unifiRPSMarkup({...rpsUniFi, api: {telemetry: {devices: {items: [rpsDeviceItems[0], {...rpsDeviceItems[0], name: 'Duplicate ID'}]}}}, rps: {...rpsFixture, devices: [{...rpsFixture.devices[0], ports: [rpsFixture.devices[0].ports[4]]}]}});
  assert.match(duplicateId, /关联不唯一/);
  const duplicateNames = app.unifiRPSMarkup({...rpsUniFi,
    api: {telemetry: {devices: {items: [
      {device_id: 'protected-1', name: 'Duplicate name', model: 'USW Pro HD 24'},
      {device_id: 'protected-2', name: 'Duplicate name', model: 'UniFi Dream Machine PRO SE'}
    ]}}}
  });
  assert.match(duplicateNames, /<td title="型号：USW Pro HD 24">Duplicate name<\/td><td class="mono">protected-1<\/td>/);
  assert.match(duplicateNames, /<td title="型号：UniFi Dream Machine SE">Duplicate name<\/td><td class="mono">protected-2<\/td>/);
  const sameModelDevices = app.unifiRPSMarkup({...rpsUniFi,
    api: {telemetry: {devices: {items: [
      {device_id: 'protected-1', name: 'Switch A', model: 'USW Pro HD 24'},
      {device_id: 'protected-2', name: 'Switch B', model: 'USW Pro HD 24'}
    ]}}}
  });
  assert.match(sameModelDevices, /<td title="型号：USW Pro HD 24">Switch A<\/td><td class="mono">protected-1<\/td>/);
  assert.match(sameModelDevices, /<td title="型号：USW Pro HD 24">Switch B<\/td><td class="mono">protected-2<\/td>/);
  const escapedName = app.unifiRPSMarkup({...rpsUniFi,
    api: {telemetry: {devices: {items: [
      {device_id: 'protected-1', name: '<img src=x onerror=alert(1)>', model: 'USW Pro HD 24'}
    ]}}},
    rps: {...rpsFixture, devices: [{...rpsFixture.devices[0], ports: [rpsFixture.devices[0].ports[4]]}]}
  });
  assert.match(escapedName, /&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.doesNotMatch(escapedName, /<img src=x/);
  const rpsUnavailable = app.unifiRPSMarkup({...udwUniFi, rps: {...rpsFixture, collection_status: 'unavailable'}});
  assert.match(rpsUnavailable, /RPS 遥测源不可用/);
  assert.equal(app.unifiRPSSectionVisible({...udwUniFi, rps: {supported: true, observed: false, collection_status: 'not_observed', devices: []}}), false);
  assert.match(portTelemetryMarkup, /unifi-ports-table/);
  assert.match(portTelemetryMarkup, /Port 7/);
  assert.match(portTelemetryMarkup, /2\.5 GbE/);
  assert.match(portTelemetryMarkup, /<th>端口<\/th>/);
  assert.ok(portTelemetryMarkup.indexOf('<th>端口</th>') < portTelemetryMarkup.indexOf('<th>编号</th>'));
  assert.ok(portTelemetryMarkup.indexOf('<th>编号</th>') < portTelemetryMarkup.indexOf('<th>类型</th>'));
  assert.ok(portTelemetryMarkup.indexOf('<th>类型</th>') < portTelemetryMarkup.indexOf('<th>状态</th>'));
  assert.ok(portTelemetryMarkup.indexOf('<th>状态</th>') < portTelemetryMarkup.indexOf('<th>已连接 / 最大速率</th>'));
  assert.match(portTelemetryMarkup, /<th>编号<\/th>/);
  assert.match(portTelemetryMarkup, /<th>类型<\/th>/);
  assert.match(portTelemetryMarkup, /<th>已连接 \/ 最大速率<\/th>/);
  assert.match(portTelemetryMarkup, /SFP\+/);
  assert.doesNotMatch(portTelemetryMarkup, /端口编号/);
  assert.doesNotMatch(portTelemetryMarkup, />上行</);
  assert.match(portTelemetryMarkup, /2\.5 GbE \/ 2\.5 GbE/);
  assert.match(portTelemetryMarkup, /30 W/);
  assert.match(portTelemetryMarkup, /2\.00 KB/);
  assert.match(portTelemetryMarkup, /1\.00 KB/);
  assert.match(portTelemetryMarkup, /3\.32 W/);
  assert.match(portTelemetryMarkup, /发送 \/ 接收 \(错误\/丢弃\)/);
  assert.match(portTelemetryMarkup, /2 \/ 3 \/ 0 \/ 1/);
  assert.match(portTelemetryMarkup, /PoE 总功率 6\.64 W \/ 420 W/);
  assert.doesNotMatch(portTelemetryMarkup, /PoE 总功率 6\.64 W \/ 60 W/);
  assert.match(portTelemetryMarkup, /PoE 总功率使用率/);
  assert.match(portTelemetryMarkup, /unifi-poe-summary-value[\s\S]*usage-bar/);
  assert.match(portTelemetryMarkup, /<span class="badge warn">未连接<\/span>/);
  assert.match(portTelemetryMarkup, /<td>- \/ 1 GbE<\/td>/);
  assert.match(portTelemetryMarkup, /发送 \/ 接收 \(错误\/丢弃\)/);
  assert.match(wanMarkup, /Example ISP/);
  assert.match(wanMarkup, /<th>延迟<\/th>/);
  assert.match(wanMarkup, /12\.3 ms/);
  assert.match(wanMarkup, /最近测速 2\.5 ms \/ ↓ 900\.0 Mbps \/ ↑ 100\.0 Mbps/);
  assert.match(wanMarkup, /AS64500/);
  assert.doesNotMatch(wanMarkup, /丢包|抖动|实时/);
  assert.doesNotMatch(portTelemetryMarkup, /<th>RX<\/th>|<th>TX<\/th>|<th>连接<\/th>/);
  assert.equal(app.unifiPortLinkText({up: false, speed_mbps: 1000, max_speed_mbps: 10000}), '- / 10 GbE');
  assert.equal(app.unifiPortLinkText({up: true, speed_mbps: 1000}), '1 GbE / -');
  assert.equal(app.unifiPortLinkText({up: true, speed_mbps: 1000, max_speed_mbps: 10000}, false), '1 GbE');
  assert.equal(app.unifiPortLinkText({max_speed_mbps: 1000}, false), '-');
  assert.equal(app.unifiPortConnectorText('sfp_plus'), 'SFP+');
  assert.equal(app.unifiPortConnectorText('qsfp28'), 'QSFP28');
  assert.equal(app.unifiPortConnectorText('unknown'), '-');
  assert.equal(app.unifiPortPoeText({poe: {supported: false, power_w: 0}}), '-');
  assert.equal(app.unifiPortPoeText({poe_in: true, poe_out: false}), 'PoE IN');
  assert.equal(app.unifiPortPoeText({roles: ['poe_passthrough'], poe_out: true, poe_passthrough_enabled: true}), '透传');
  assert.equal(app.unifiPortPoeText({roles: ['poe_passthrough'], poe_out: true, poe_passthrough_enabled: false}), '-');
  assert.doesNotMatch(portTelemetryMarkup, /mac_table|mac_address|192\\.168/);
  assert.match(apiTelemetryMarkup, /UniFi 设备型号/);
  assert.match(apiTelemetryMarkup, /UniFi Dream Wall/);
  assert.match(apiTelemetryMarkup, /在线/);
  assert.match(apiTelemetryMarkup, /2\.5 GbE/);
  const bandwidthCases = new Map([[10, '10 Mbps'], [100, '100 Mbps'], [1000, '1 GbE'], [2500, '2.5 GbE'], [5000, '5 GbE'], [10000, '10 GbE'], [25000, '25 GbE'], [100000, '100 GbE']]);
  for(const [value, expected] of bandwidthCases) assert.equal(app.unifiLinkBandwidth(value), expected);
  assert.doesNotMatch(apiTelemetryMarkup, /WAN|双工|速率|设备身份|连接客户端/);
  assert.match(apiTelemetryMarkup, /unifi-api-table/);
  assert.match(apiDiagnosticsMarkup, /device_detail/);
  assert.match(apiDiagnosticsMarkup, /topology/);
  assert.match(apiDiagnosticsMarkup, /不支持/);
  assert.match(apiDiagnosticsMarkup, /api_endpoint_unsupported/);
  assert.match(apiDiagnosticsMarkup, /HTTP/);
  assert.doesNotMatch(indexMarkup, /id="unifiDiagnostics"/);
  assert.match(systemCards, /<h2>设备名称\/型号<\/h2>/);
  assert.match(systemCards, /UDW/);
  assert.match(systemCards, /UniFi Dream Wall/);
  assert.match(systemCards, /<h2>CPU<\/h2>/);
  assert.match(udmSESystemCards, /Annapurna AL324/);
  assert.match(udmSESystemCards, /UniFi Dream Machine SE/);
  assert.match(udmSESystemCards, /title="UDM SE">UDM SE<\/div>[\s\S]*<div class="card-subvalue" title="UniFi Dream Machine SE">UniFi Dream Machine SE<\/div>/);
  assert.doesNotMatch(udmSESystemCards, /UniFi Dream Machine PRO SE/);
  const renamedGatewayCards = app.unifiSystemCards({...udwUniFi, api: {...apiFixture, telemetry: {...apiFixture.telemetry,
    identity: {...apiFixture.telemetry.identity, model: 'UniFi Dream Machine PRO SE', display_name: 'East Wing Gateway'}
  }}});
  assert.match(renamedGatewayCards, /title="East Wing Gateway">East Wing Gateway<\/div>/);
  assert.match(app.unifiSystemCards({...udwUniFi, api: {...apiFixture, telemetry: {...apiFixture.telemetry,
    identity: {...apiFixture.telemetry.identity, model: 'UniFi Dream Machine PRO SE', display_name: 'North UDM'}
  }}}), /title="North UDM">North UDM<\/div>/);
  const escapedGatewayCards = app.unifiSystemCards({...udwUniFi, api: {...apiFixture, telemetry: {...apiFixture.telemetry,
    identity: {...apiFixture.telemetry.identity, display_name: '<img src=x onerror=alert(1)>', model: 'UniFi Dream Machine PRO SE'}
  }}});
  assert.match(escapedGatewayCards, /&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.doesNotMatch(escapedGatewayCards, /<img src=x/);
  const modelFallbackCards = app.unifiSystemCards({...udwUniFi, api: {...apiFixture, telemetry: {...apiFixture.telemetry,
    identity: {model: 'UniFi Dream Machine PRO SE'}
  }}});
  assert.match(modelFallbackCards, /title="设备名称未观测">设备名称未观测<\/div>[\s\S]*<div class="card-subvalue" title="UniFi Dream Machine SE">UniFi Dream Machine SE<\/div>/);
  assert.match(indexMarkup, /js\/app\.js\?v=orbit-11/);
  assert.match(systemCards, /<h2>内存<\/h2>/);
  assert.doesNotMatch(systemCards, /<h2>CPU 使用率<\/h2>/);
  assert.doesNotMatch(systemCards, /<h2>内存使用率<\/h2>/);
  assert.match(systemCards, /CPU 温度/);
  assert.match(systemCards, /负载/);
  assert.match(systemCards, /19 \(14 \/ 5\)/);
  assert.match(systemCards, /总数 \(有线 \/ 无线\)/);
  assert.match(systemCards, /运行时间/);
  assert.match(systemCards, /控制器状态 \(版本\)/);
  assert.match(systemCards, /在线.*5\.1\.31/);
  assert.match(systemCards, /网络应用状态 \(版本\)/);
  assert.match(systemCards, /10\.5\.67/);
  assert.match(systemCards, /网络摘要/);
  assert.match(systemCards, /3 \/ 3 <span class="card-mini-meta">\(网络 \/ VLAN\)<\/span>/);
  assert.match(systemCards, /3 \/ 3/);
  assert.match(systemCards, /power-on-days/);
  assert.match(systemCards, /data-fit-single-line="unifi-primary-value"/);
  assert.match(systemCards, /Annapurna AL324/);
  const unavailableCards = app.unifiSystemCards({...ucgMaxUniFi, api: {...apiFixture, telemetry: {...apiFixture.telemetry, identity: {model: 'UDW', display_name: 'UDW', status: 'ONLINE'}}}});
  assert.match(unavailableCards, /<div class="usage-bar"[\s\S]*<span>-<\/span>/);
  assert.match(systemCards, /2\.00 GB \/ 4\.00 GB/);
  assert.match(systemCards, /<h2>CPU<\/h2>[\s\S]*Annapurna AL324/);
  assert.match(portTelemetryMarkup, /UniFi Dream Wall/);
  assert.match(portTelemetryMarkup, /USW Flex Mini \(离线\)/);
  assert.ok(numericIpMarkup.indexOf('USW Flex Mini (离线)') < numericIpMarkup.indexOf('UniFi Dream Wall'));
  assert.ok(portTelemetryMarkup.indexOf('>Port 2</td>') < portTelemetryMarkup.indexOf('>Port 7</td>'));
  assert.ok(portTelemetryMarkup.indexOf('>Port 7</td>') < portTelemetryMarkup.indexOf('>Port 10</td>'));
  assert.doesNotMatch(portTelemetryMarkup, /已连接 · 上联/);
  assert.doesNotMatch(portTelemetryMarkup, /switch-1/);
  const noPoeMarkup = app.unifiPortTelemetryMarkup({...ucgMaxUniFi, api: noPoeApiFixture});
  assert.doesNotMatch(noPoeMarkup, /<th>PoE<\/th>|PoE 总功率/);
  assert.match(portTelemetryMarkup, /<th>PoE<\/th>/);
  const unknownApiFixture = {...apiFixture, telemetry: {...apiFixture.telemetry,
    identity: {...apiFixture.telemetry.identity, model: 'Future Gateway'},
    uplinks: [{name: 'Future Gateway', device_id: 'future-1', model: 'Future Gateway', model_profile_status: 'unknown', management_ip: '192.168.1.3', online: true, link_state: 'ONLINE'}],
    ports: [{device_id: 'future-1', port_idx: 1, name: 'Port 1', up: true, speed_mbps: 1000}]
  }};
  const unknownMarkup = app.unifiPortTelemetryMarkup({...ucgMaxUniFi, api: unknownApiFixture});
  assert.doesNotMatch(unknownMarkup, /<th>PoE<\/th>/);
  assert.doesNotMatch(unknownMarkup, /PoE 总功率/);
  const unknownRuntimeMarkup = app.unifiPortTelemetryMarkup({...ucgMaxUniFi, api: {...unknownApiFixture, telemetry: {...unknownApiFixture.telemetry,
    ports: [{device_id: 'future-1', port_idx: 1, name: 'Port 1', up: true, speed_mbps: 1000, poe: {active: true, power_w: 7.5}}]
  }}});
  assert.match(unknownRuntimeMarkup, /<th>PoE<\/th>/);
  assert.match(unknownRuntimeMarkup, /PoE 总功率 7\.5 W \/ -/);
  assert.doesNotMatch(systemCards, /card-mini-meta"[^>]*>\(网络 \/ VLAN\)<\/div>/);
  const cardLabels = ['设备名称/型号', 'CPU', '内存', '负载', '连接客户端', 'CPU 温度', '运行时间', '控制器状态 (版本)', '网络应用状态 (版本)', '网络摘要'];
  let previous = -1;
  for(const label of cardLabels){
    const position = systemCards.indexOf(`<h2>${label}</h2>`);
    assert.ok(position > previous, `${label} card order`);
    previous = position;
  }
  assert.doesNotMatch(app.unifiFanRows(udwUniFi), /fan3|fan4/);
  const unavailableUniFi = {...ucgMaxUniFi, stale: true, system: null, fans: [], power_supplies: [], updated_at: null,
    transport: {status: 'unavailable', last_attempt: '2026-08-27T01:02:04Z', last_success: '2026-08-27T01:02:03Z'},
    error: {code: 'ssh_timeout'}};
  assert.deepEqual(app.unifiTransportSummary(unavailableUniFi), {status: 'unavailable', text: '不可用'});
  assert.match(app.unifiFanRows(unavailableUniFi), /暂无可显示的风扇观测/);
  assert.match(app.unifiSystemRows(ucgMaxUniFi).map(row => row.join(' ')).join(' '), /CPU 温度 -/);
  assert.doesNotMatch(app.unifiSystemRows(ucgMaxUniFi).map(row => row.join(' ')).join(' '), /CPU 温度 0℃/);

  const multiDiskHardware = {
    cpu_temperatures: [
      {label: 'CPU Package', value: 44}, {label: 'CPU0', value: 47}
    ],
    storage: {
      physical_disks: [
        {id: 'sda', device: '/dev/sda', model: 'Disk A', temperature_c: 42, smart_status: 'passed', power_on_hours: 12000, written_bytes: 2_000_000_000_000, read_bytes: 1_000_000_000_000},
        {id: 'sdb', device: '/dev/sdb', model: 'Disk B', temperature_c: 50, smart_status: 'failed', power_on_hours: 22344, written_bytes: 4_730_000_000_000, read_bytes: 2_500_000_000_000},
        {id: 'sdc', device: '/dev/sdc', model: 'Disk C', temperature_c: 39, smart_status: 'passed', power_on_hours: 3000, written_bytes: null, read_bytes: null}
      ],
      filesystems: [{
        source: '/dev/mapper/vg-root', mountpoint: '/', fs_type: 'ext4',
        used_bytes: 32_500_000_000, total_bytes: 110_000_000_000,
        usage_percent: 29.5, backing_disk_ids: ['sda', 'sdb']
      }]
    }
  };
  assert.deepEqual(
    app.physicalDisksForView(multiDiskHardware).map(disk => disk.id),
    ['sda', 'sdb', 'sdc']
  );
  assert.equal(app.filesystemItemsForView(multiDiskHardware).length, 1);
  assert.deepEqual(app.dataFilesystemItemsForView(multiDiskHardware).map(item => item.mountpoint), ['/']);
  assert.equal(app.diskPowerOnText({power_on_hours: 1970}), '1,970 h (约82.08天)');
  assert.deepEqual(
    app.maximumTemperature(app.temperatureSensorEntries(multiDiskHardware)),
    {label: 'CPU0', value: 47}
  );
  assert.deepEqual(app.filesystemBackingDisks(multiDiskHardware.storage.filesystems[0]), {
    text: '2 块磁盘', title: 'sda / sdb'
  });
  const linkedFilesystemMarkup = app.renderFilesystemDetails(multiDiskHardware);
  assert.match(linkedFilesystemMarkup, /2 块磁盘/);
  assert.match(linkedFilesystemMarkup, /title="sda \/ sdb"/);
  assert.match(app.smartHomeMarkup(multiDiskHardware.storage.physical_disks, multiDiskHardware), /2 \/ 3 通过/);
  assert.match(app.smartHomeMarkup(multiDiskHardware.storage.physical_disks, multiDiskHardware), /sdb故障/);
  const legacyDisk = app.physicalDisksForView({
    disk_device: '/dev/sda', disk_smart_status: 'passed', disk_power_on_hours: 12000,
    disk_written_bytes: 2_000_000_000_000, disk_read_bytes: 1_000_000_000_000,
    disk_temperature: {current: 42}
  });
  assert.equal(legacyDisk.length, 1);
  assert.equal(legacyDisk[0].id, 'sda');
  assert.equal(app.smartHomeMarkup(legacyDisk, {}), '通过');
  const attributeFallbackDisk = [{
    id: 'sdu', smart_status: 'passed', completeness: 'partial', health_source: 'attribute_check'
  }];
  assert.equal(app.smartHomeMarkup(attributeFallbackDisk, {}), '通过（属性检查）');
  const diagnosticMarkup = app.deviceDiagnosticsMarkup({
    host: {
      device_id: 'device-alpha', display_name: '<script>display</script>', status: 'online',
      identity_status: 'matched', protocol_mode: 'device_v2', disabled: false,
      ingestion_mode: 'device_v2', last_seen_at: '2026-08-01T00:00:00Z',
      last_accepted_at: '2026-08-01T00:00:01Z', source_ip: '192.0.2.1', fqdn: 'hidden.example'
    },
    hardware: {},
    easytierExpectation: {
      configured: true,
      expected: {network_name: '<img src=x>', overlay_ipv4: '10.250.250.1', proxy_cidrs: ['192.168.68.0/24']}
    }
  });
  assert.match(diagnosticMarkup, /&lt;script&gt;display/);
  assert.doesNotMatch(diagnosticMarkup, /<script>|<img src=x>|source_ip|192\.0\.2\.1|hidden\.example/);
	const unconfiguredDiagnostics = app.deviceDiagnosticsMarkup({
		host: {}, hardware: {},
		easytierExpectation: {configured: false, expected: {network_name: 'must-not-render', proxy_cidrs: ['192.168.68.0/24']}}
	});
	assert.match(unconfiguredDiagnostics, /EasyTier 预期已配置[\s\S]*否/);
	assert.doesNotMatch(unconfiguredDiagnostics, /must-not-render/);
	assert.doesNotMatch(unconfiguredDiagnostics, /192\.168\.68\.0\/24/);
  const virtualDeviceInfo = app.deviceDiagnosticsMarkup({
    host: {device_id: 'site-68', client_type: 'virtual', execution_location: 'runner-a', client_build: {version: '3.2-dev', revision: '0123456789abcdef'}},
    hardware: {}
  });
  assert.match(virtualDeviceInfo, /Virtual/);
  assert.match(virtualDeviceInfo, /runner-a/);
  assert.match(virtualDeviceInfo, /3\.2-dev/);
  assert.match(virtualDeviceInfo, /0123456789ab/);

  const empty = app.buildViewModel(statsDocument('empty'));
  assert.equal(empty.profiles.length, 0);
  assert.equal(empty.containers.length, 0);
  assert.equal(empty.hardware.cpu_temperature, null);
  assert.equal(app.luckyIsConfigured(empty.lucky), false);
  assert.deepEqual(app.luckyServiceSummaryItems({status: 'not_configured'}), [
    ['进程状态', '未配置'], ['API 可用性', '未配置'], ['API 错误', '-']
  ]);
  assert.deepEqual(app.luckyServiceSummaryItems({
    status: 'unavailable', service: {process_running: false, api_reachable: false, error: {code: 'connection_refused'}}
  }), [['进程状态', '未运行'], ['API 可用性', '不可用'], ['API 错误', 'connection_refused']]);

  const dsmHardware = {
    system_identity: {distribution: 'Synology DSM', source: 'dsm-version', version: '7.2.1-69057 Update 1'},
    storage: {
      physical_disks: [
        {id: 'sda', device: '/dev/sda', model: 'DSM Disk A', capacity_bytes: 8_000_000_000_000, temperature_c: 37, smart_status: 'passed', power_on_hours: 1970},
        {id: 'sdb', device: '/dev/sdb', model: 'DSM Disk B', capacity_bytes: 8_000_000_000_000, temperature_c: 38, smart_status: 'passed', power_on_hours: 1971},
        {id: 'sdc', device: '/dev/sdc', model: 'DSM Disk C', capacity_bytes: 8_000_000_000_000, temperature_c: 39, smart_status: 'passed', power_on_hours: 1972},
        {id: 'sdd', device: '/dev/sdd', model: 'DSM Disk D', capacity_bytes: 8_000_000_000_000, temperature_c: 40, smart_status: 'passed', power_on_hours: 1973}
      ],
      filesystems: [
        {mountpoint: '/volume1', source: '/dev/md2', fs_type: 'btrfs', total_bytes: 911000000000, used_bytes: 101000000000, usage_percent: 11.1, collection_status: 'healthy', backing_disk_ids: []},
        {mountpoint: '/volume2', source: '/dev/md3', fs_type: 'ext4', total_bytes: 7930000000000, used_bytes: 4039000000000, usage_percent: 50.9, collection_status: 'healthy', backing_disk_ids: []},
        {mountpoint: '/var/packages/example', source: 'tmpfs', fs_type: 'tmpfs', total_bytes: 990000000000, collection_status: 'healthy'},
        {mountpoint: '/dev/shm', source: 'tmpfs', fs_type: 'tmpfs', total_bytes: 1000000000000, collection_status: 'healthy'}
      ]
    }
  };
  const dsmHost = {hdd_used: 4039000, hdd_total: 7930000, os: 'Synology DSM 7.2.1-69057 Update 1'};
  const dsmDiskUsage = app.homeDiskUsage(dsmHost, dsmHardware);
  assert.equal(dsmDiskUsage.text, '4.04 TB / 7.93 TB (vol2)');
  assert.equal(dsmDiskUsage.valueText, '4.04 TB / 7.93 TB');
  assert.equal(dsmDiskUsage.label, 'vol2');
  assert.equal(app.conciseOsVersion(dsmHost, dsmHardware), 'DSM 7.2.1');
  assert.deepEqual(app.dataFilesystemItemsForView(dsmHardware).map(item => item.mountpoint), ['/volume1', '/volume2']);
  const dsmFilesystemMarkup = app.renderFilesystemDetails(dsmHardware);
  assert.match(dsmFilesystemMarkup, /\/volume1/);
  assert.match(dsmFilesystemMarkup, /\/dev\/md2/);
  assert.match(dsmFilesystemMarkup, /btrfs/);
  assert.match(dsmFilesystemMarkup, /\/volume2/);
  assert.match(dsmFilesystemMarkup, /\/dev\/md3/);
  assert.match(dsmFilesystemMarkup, /ext4/);
  assert.match(dsmFilesystemMarkup, /4\.04 TB/);
  assert.match(dsmFilesystemMarkup, /7\.93 TB/);
  assert.match(dsmFilesystemMarkup, /50\.9%/);
	assert.match(dsmFilesystemMarkup, /<td title="-">-<\/td>/);
  assert.doesNotMatch(dsmFilesystemMarkup, /\/dev\/shm|\/var\/packages/);
  const dsmPhysicalDiskMarkup = app.renderPhysicalDiskRows(dsmHardware);
  for(const device of ['sda', 'sdb', 'sdc', 'sdd']) {
    assert.equal((dsmPhysicalDiskMarkup.match(new RegExp(`/dev/${device}`, 'g')) || []).length, 1);
  }
  assert.match(dsmPhysicalDiskMarkup, /1,970 h \(约82\.08天\)/);
  assert.doesNotMatch(dsmPhysicalDiskMarkup, /\/dev\/md2|分区 \/ 格式|已用 \/ 总容量|使用率/);
  const incompleteFilesystemMarkup = app.renderFilesystemDetails({storage: {filesystems: [{
    mountpoint: '/', source: '/dev/mapper/linux-root', fs_type: 'ext4',
    used_bytes: 1_000_000_000, total_bytes: 10_000_000_000,
    usage_percent: 10, collection_status: 'partial'
  }, {
    mountpoint: '/data', source: '/dev/mapper/linux-data', fs_type: 'xfs',
    used_bytes: 2_000_000_000, total_bytes: 10_000_000_000, usage_percent: 20
  }]}});
  assert.match(incompleteFilesystemMarkup, /部分采集/);
  assert.match(incompleteFilesystemMarkup, /<td>-<\/td>/);
  assert.match(appSource, /parenthesizedMeta\(resources\.diskLabel\)/);
  assert.equal(app.homeDiskUsage({hdd_used: 1, hdd_total: 2}, dsmHardware).label, null);
  assert.match(appSource, /view\.hermes\?\.error\?\.code === 'not_installed'/);

  const noHermesAgent = statsDocument('normal');
  noHermesAgent.servers[0].hermes = {
    profiles: [], updated_at: '2026-08-20T00:00:00Z', stale: false,
    error: {code: 'not_installed'}
  };
  const noHermesAgentView = app.buildViewModel(noHermesAgent);
  assert.equal(app.collectWarnings(noHermesAgentView).length, 0);
  assert.equal(app.dashboardCondition(noHermesAgentView).kind, 'ready');

  const degraded = app.buildViewModel(statsDocument('degraded'));
  assert.equal(app.collectWarnings(degraded).length, 5);
  assert.equal(degraded.hardware.disk_smart_status, 'unknown');
  assert.deepEqual(degraded.profiles.map(profile => profile.api_status), ['unauthorized', 'timeout']);

  const longValues = app.buildViewModel(statsDocument('long-values'));
  assert.ok(longValues.profiles[0].model.length > 180);
  assert.ok(longValues.containers[0].status.length > 100);
  assert.ok(longValues.containers[0].image.length > 160);
  assert.doesNotMatch(indexMarkup, /<th>命令<\/th>/);
  assert.doesNotMatch(appSource, /container\.command/);
  assert.deepEqual(Object.keys(longValues.containers[0]).sort(), ['image', 'names', 'ports', 'status']);

  const modalMarkup = app.profileModalMarkup({
    profile: 'profile-a',
    agent_version: '0.3.0',
    api_status: 'ok',
    service_status: 'healthy',
    gateway_service: 'running',
    manager_mode: 'docker (foreground)',
    usage_mode: 'auth_provider',
    provider: 'Example Provider',
    model: 'example-model',
    auth_refreshed_at: '2026-07-15T00:00:00Z',
    scheduled_jobs_active: 2,
    scheduled_jobs_total: 3,
    sessions_active: 4,
    sessions_total: 5,
    sessions_has_more: true,
    usage: {input_tokens: 100, output_tokens: 20, total_tokens: 120, estimated: true, source: 'local_logs', window_start: '2026-07-14T00:00:00Z', window_end: '2026-07-15T00:00:00Z'},
    config_summary: {
      config_found: true,
      main_model: {provider: 'Example Provider', model: 'example-model', base_url: 'provider default', concurrency: 4, timeout_seconds: 120},
      auxiliary_models: [{name: 'vision', provider: 'auto', model: '', effective_provider: 'Example Provider', effective_model: 'example-model', source: 'main_model', base_url_display: 'provider default', timeout_seconds: 120, max_concurrency: null}],
      delegation: {provider: 'Example Provider', model: 'delegate-model', reasoning_effort: 'medium', max_concurrent_children: 2, max_spawn_depth: 1, child_timeout_seconds: 300},
      docker_volumes: ['/srv/example/workspace:/workspace']
    },
    mixture_of_agents: {available: true, label: 'Mixture of Agents', configured: true, enabled: true, tools: ['mixture_of_agents'], error: null},
    updated_at: '2026-07-15T00:00:00Z',
    received_at: '2026-07-15T00:00:01Z',
    stale: false,
    error: null
  });
  for(const label of [
    '服务状态', '网关状态', 'API 状态', '运行模式', 'Agent 版本',
    '主模型', '模型提供商', '使用模式', 'Provider/模型配置刷新时间', '定时任务 活动/总数',
    '会话 活动/总数', '输入/输出/总 Token', 'Token 来源',
    '配置摘要', '辅助模型', '容器挂载点', 'Mixture of Agents',
    '数据更新时间', '采集错误'
  ]){
    assert.match(modalMarkup, new RegExp(label));
  }
  assert.match(modalMarkup, /本地运行快照/);
  assert.match(modalMarkup, /继承主模型/);
  assert.match(modalMarkup, /\/srv\/example\/workspace:\/workspace/);
  const escapedMarkup = app.profileModalMarkup({profile: '<script>throw 1</script>', usage: {}, config_summary: {}, mixture_of_agents: {}, error: {message: '<img src=x>'}});
  assert.doesNotMatch(escapedMarkup, /<script>|<img src=x>/);
  assert.match(escapedMarkup, /&lt;script&gt;/);

  assert.equal(app.buildViewModel({ servers: [] }).host, null);
  const registrylessStats = {
    servers: [{name: 'legacy-registryless', online4: true, online6: false, cpu: 17}]
  };
  assert.equal(app.dashboardPageForDocument(registrylessStats, 'devices', 'unknown'), 'home');
  assert.equal(app.dashboardPageForDocument(registrylessStats, 'tokens', 'disabled'), 'home');
  assert.equal(app.dashboardPageForDocument(registrylessStats, 'tokens', 'available'), 'tokens');
  assert.equal(app.dashboardPageForDocument(registrylessStats, 'hardware', 'disabled'), 'hardware');
  assert.equal(app.dashboardPageForDocument(statsDocument('normal'), 'devices', 'unknown'), 'devices');
  assert.equal(app.dashboardPageForDocument(statsDocument('normal'), 'tokens', 'disabled'), 'devices');
  assert.equal(app.buildViewModel(registrylessStats).host.name, 'legacy-registryless');
  const firstDisabled = { name: 'disabled', disabled: true };
  const firstEnabled = { name: 'enabled', disabled: false };
  assert.equal(app.selectSingleHost([firstDisabled, firstEnabled]).name, 'enabled');
  assert.equal(app.selectSingleHost([firstDisabled]).name, 'disabled');

  const missingExtensions = app.buildViewModel({
    servers: [{ name: 'native-only', cpu: 0, memory_used: 0, memory_total: 0, hdd_used: 0, hdd_total: 0 }]
  });
  assert.equal(missingExtensions.host.name, 'native-only');
  assert.equal(missingExtensions.resources.cpuPercent, 0);
  assert.equal(missingExtensions.resources.memoryPercent, null);
  assert.deepEqual(missingExtensions.profiles, []);
  assert.deepEqual(missingExtensions.containers, []);

  const alpha = statsDocument('normal').servers[0];
  const beta = {
    ...alpha,
    device_id: 'device-beta',
    display_name: 'Beta',
    name: 'beta-host',
    status: 'offline',
    cpu: 77,
    docker: {...alpha.docker, running: 1, total: 2},
    lucky: {...alpha.lucky, status: 'not_configured'}
  };
  const neverSeen = {
    ...alpha,
    device_id: 'device-gamma',
    display_name: 'Gamma',
    name: 'gamma-host',
    status: 'never_seen',
    hardware: {},
    docker: {},
    hermes: {},
    lucky: {}
  };
  const disabled = {
    ...alpha,
    device_id: 'device-disabled',
    display_name: 'Disabled',
    status: 'disabled'
  };
  const multi = {
    schema_version: 2,
    default_device_id: 'device-beta',
    servers: [alpha, beta, neverSeen, disabled]
  };
  const frozenFour = multiDeviceFixture('stats-v2-four');
  assert.equal(
    app.resolveDeviceSelection(frozenFour, null, null).selectedDeviceId,
    'device-beta'
  );
  assert.deepEqual(
    app.selectableDevices(frozenFour).map(device => device.device_id),
    ['device-beta', 'device-gamma', 'device-alpha']
  );
  assert.equal(
    app.dashboardCondition(app.buildViewModel(frozenFour, 'device-beta')).kind,
    'never-seen'
  );
  assert.deepEqual(
    app.selectableDevices(multi).map(device => device.device_id),
    ['device-alpha', 'device-beta', 'device-gamma']
  );
  assert.equal(app.resolveDeviceSelection(multi, 'device-alpha', 'device-gamma').selectedDeviceId, 'device-alpha');
  assert.equal(app.resolveDeviceSelection(multi, null, 'device-gamma').selectedDeviceId, 'device-gamma');
  assert.equal(app.resolveDeviceSelection(multi, null, null).selectedDeviceId, 'device-beta');
  const recovered = app.resolveDeviceSelection(multi, null, 'removed-device');
  assert.equal(recovered.selectedDeviceId, 'device-beta');
  assert.equal(recovered.recovered, true);
  const betaView = app.buildViewModel(multi, 'device-beta');
  assert.equal(betaView.host.name, 'beta-host');
  assert.equal(betaView.resources.cpuPercent, 77);
  assert.equal(betaView.docker.running, 1);
  assert.equal(betaView.lucky.status, 'not_configured');
  assert.equal(app.dashboardCondition(betaView).kind, 'offline');
  assert.equal(app.dashboardCondition(app.buildViewModel(multi, 'device-gamma')).kind, 'never-seen');
  assert.equal(app.buildViewModel(multi, 'device-disabled').host, null);

  const stored = new Map();
  const storage = {
    getItem: key => stored.get(key) ?? null,
    setItem: (key, value) => stored.set(key, value),
    removeItem: key => stored.delete(key)
  };
  app.writeStoredDeviceId(storage, 'device-beta');
  assert.equal(app.readStoredDeviceId(storage), 'device-beta');
  app.writeStoredDeviceId(storage, '<script>');
  assert.equal(app.readStoredDeviceId(storage), null);
  assert.equal(stored.has(app.DEVICE_STORAGE_KEY), false);
  stored.set(app.LEGACY_DEVICE_STORAGE_KEY, 'device-alpha');
  assert.equal(app.readStoredDeviceId(storage), 'device-alpha');
  assert.equal(stored.get(app.DEVICE_STORAGE_KEY), 'device-alpha');
  assert.equal(stored.has(app.LEGACY_DEVICE_STORAGE_KEY), false);
  assert.match(indexMarkup, /<title>HardwareStatus<\/title>/);
  const hostile = {
    servers: [{
      ...alpha,
      device_id: '<img-src=x>',
      display_name: '<script>throw 1</script>'
    }]
  };
  assert.deepEqual(app.selectableDevices(hostile), []);
  assert.equal(app.deviceDisplayName({display_name: '界'.repeat(200)}).length, 128);
  assert.deepEqual(app.selectableDevices({
    servers: [alpha, {...alpha}]
  }), []);
  assert.deepEqual(app.normalizeStatsPayload({
    servers: Array.from({length: app.MAX_UI_DEVICES + 1}, (_, index) => ({
      ...alpha,
      device_id: `device-${index}`
    }))
  }).servers, []);
  assert.equal(
    app.deviceDisplayName({
      device_id: 'device-alpha',
      display_name: 'Registry Name',
      name: 'Reported Name',
      reported_name: 'Untrusted Name',
      hostname: 'untrusted-host',
      reported_fqdn: 'untrusted.example.invalid'
    }),
    'Registry Name'
  );
  const sixteen = multiDeviceFixture('stats-v2-sixteen');
  assert.equal(app.selectableDevices(sixteen).length, app.MAX_UI_DEVICES);
  assert.equal(
    app.selectableDevices(sixteen).map(app.deviceDisplayName).join('|'),
    sixteen.servers.map(server => server.display_name).join('|')
  );
  const hostileError = '<img src=x onerror=throw(1)>';
  assert.equal(
    app.dashboardCondition(normal, new Error(hostileError)).message,
    hostileError
  );

  assert.equal(app.usageBand(0), 'low');
  assert.equal(app.usageBand(60), 'low');
  assert.equal(app.usageBand(60.01), 'medium');
  assert.equal(app.usageBand(80), 'medium');
  assert.equal(app.usageBand(80.01), 'high');
  assert.equal(app.usageBand(null), 'unknown');
  assert.equal(
    app.cleanCpuModel('Intel(R) Pentium(R) Silver N5030 CPU @ 1.10GHz'),
    'Intel Pentium Silver N5030'
  );
  assert.equal(
    app.cleanCpuModel('Intel(R) Atom(TM) CPU C3538 @ 2.10GHz'),
    'Intel Atom CPU C3538'
  );
  assert.equal(app.cleanCpuModel('Intel Celeron J4125'), 'Intel Celeron J4125');
  assert.equal(app.cleanCpuModel('Example(TM) Processor'), 'Example Processor');

  assert.equal(app.dashboardCondition(normal).kind, 'ready');
  assert.equal(app.dashboardCondition(app.buildViewModel({servers: []})).kind, 'empty');
  assert.equal(app.dashboardCondition(app.buildViewModel(statsDocument('normal', {online4: false, online6: false}))).kind, 'ready');
  assert.equal(app.dashboardCondition(app.buildViewModel({servers: [{name: 'legacy-offline', online4: false, online6: false}]})).kind, 'offline');
  assert.equal(app.dashboardCondition(degraded).kind, 'error');
  assert.equal(app.dashboardCondition(empty).kind, 'stale');
  const staleDocument = statsDocument('normal');
  staleDocument.servers[0].hardware.stale = true;
  assert.equal(app.dashboardCondition(app.buildViewModel(staleDocument)).kind, 'stale');
  assert.equal(app.dashboardCondition(app.buildViewModel({servers: [{name: 'native-only', online4: true, online6: false}]})).kind, 'unknown');
  assert.equal(app.dashboardCondition(normal, new Error('offline')).kind, 'error');

  let visibleDocument = { marker: 'old' };
  let errorCount = 0;
  let busyTransitions = [];
  const failedController = app.createRefreshController({
    fetchStats: async () => { throw new Error('offline'); },
    onSuccess: documentValue => { visibleDocument = documentValue; },
    onError: () => { errorCount += 1; },
    onBusy: busy => { busyTransitions.push(busy); }
  });
  assert.equal(await failedController.refresh('manual'), false);
  assert.deepEqual(visibleDocument, { marker: 'old' });
  assert.equal(errorCount, 1);
  assert.deepEqual(busyTransitions, [true, false]);

  const scheduled = [];
  const cleared = [];
  const reasons = [];
  let timerId = 0;
  const controller = app.createRefreshController({
    fetchStats: async reason => { reasons.push(reason); return { ok: true }; },
    setIntervalFn: (callback, delay) => {
      const id = ++timerId;
      scheduled.push({ id, callback, delay });
      return id;
    },
    clearIntervalFn: id => cleared.push(id)
  });
  controller.start();
  controller.start();
  assert.equal(scheduled[0].delay, 600000);
  assert.equal(scheduled[1].delay, app.REFRESH_INTERVAL_MS);
  assert.deepEqual(cleared, [1]);
  assert.equal(await controller.refresh('manual'), true);
  await scheduled[1].callback();
  assert.deepEqual(reasons, ['manual', 'auto']);
  controller.stop();
  assert.deepEqual(cleared, [1, 2]);

  let releaseFetch;
  const pendingController = app.createRefreshController({
    fetchStats: () => new Promise(resolve => { releaseFetch = resolve; })
  });
  const firstRefresh = pendingController.refresh('manual');
  assert.equal(await pendingController.refresh('manual'), false);
  releaseFetch({ ok: true });
  assert.equal(await firstRefresh, true);

  assert.match(app.statsUrl(), /^\/json\/stats\.json\?_=/);
  assert.equal(app.fittedFontSize(23, 11, 240, 200), 23);
  assert.equal(app.fittedFontSize(23, 11, 240, 480), 11.5);
  assert.equal(app.fittedFontSize(23, 11, 240, 2400), 11);
  assert.equal(app.approximateDays(12000), 500);
  assert.equal(app.approximateDays(null), null);

  const frontendSource = [
    fs.readFileSync(path.join(ROOT, 'web/index.html'), 'utf8'),
    fs.readFileSync(path.join(ROOT, 'web/js/app.js'), 'utf8')
  ].join('\n');
  assert.doesNotMatch(frontendSource, /Bearer|ADMIN_TOKEN|Authorization\s*[:=]|api[_ -]?key\s*[:=]/i);

  const css = fs.readFileSync(path.join(ROOT, 'web/css/app.css'), 'utf8');
  assert.match(css, /overflow-x:hidden/);
  assert.match(css, /overflow-x:auto/);
  assert.match(css, /max-height:calc\(100dvh - 2rem\)/);
  assert.match(css, /\.resource-value\{[^}]*height:27px;min-height:27px/);
  assert.match(css, /@media \(max-width:1180px\)/);
  assert.match(css, /@media \(max-width:720px\)/);
  assert.match(css, /\.detail-list\.unifi-summary\{grid-template-columns:repeat\(3,minmax\(0,1fr\)\)\}/);
  assert.match(css, /\.unifi-system-cards\{grid-template-columns:repeat\(5,minmax\(0,1fr\)\)/);
  assert.match(css, /\.unifi-storage-table\{min-width:940px!important;table-layout:auto\}/);
  assert.match(css, /@media \(max-width:720px\)[\s\S]*\.unifi-system-cards\{grid-template-columns:1fr\}/);
  assert.match(css, /@media \(max-width:720px\)[\s\S]*\.detail-list\.unifi-summary\{grid-template-columns:1fr\}/);
  assert.match(css, /\.device-buttons\{[^}]*overflow-x:auto/);
  assert.match(css, /\.nav\{[^}]*overflow-x:auto/);
  assert.match(css, /@media \(max-width:720px\)[\s\S]*\.device-buttons[^}]*display:flex/);
  assert.match(css, /@media \(max-width:720px\)\{[\s\S]*\.device-select-label\{display:none\}/);

  assert.match(indexMarkup, /id="refreshButton"/);
  assert.match(indexMarkup, /id="deviceSelector"/);
  assert.match(indexMarkup, /id="deviceButtons"/);
  assert.match(indexMarkup, /id="deviceSelect"/);
  assert.match(indexMarkup, /id="deviceSelectionNotice"[^>]*aria-live="polite"/);
  assert.match(indexMarkup, /id="deviceDiagnosticsButton"[^>]*aria-haspopup="dialog"/);
  assert.match(indexMarkup, /id="deviceDiagnosticsModal"[^>]*hidden/);
  assert.doesNotMatch(indexMarkup, /aboutButton|aboutModal|aboutClose/);
  assert.match(indexMarkup, /id="devicesTab"[^>]*data-page-target="devices"/);
  assert.match(indexMarkup, /id="devicesPage"[^>]*data-page="devices"/);
  assert.match(indexMarkup, /id="sidebarResizeHandle"/);
  assert.match(indexMarkup, /id="deviceHeader"/);
  assert.match(indexMarkup, /id="serverBuildFooter"/);
  assert.match(indexMarkup, /id="homeTab"[^>]*>主页<\/button>/);
  assert.match(indexMarkup, /id="hardwareTab"[^>]*>硬件信息<\/button>/);
  assert.match(indexMarkup, /id="dockerTab"[^>]*>Docker<\/button>/);
  assert.match(indexMarkup, /id="luckyTab"[^>]*>Lucky<\/button>/);
  assert.match(indexMarkup, /id="unifiTab"[^>]*>UniFi<\/button>/);
  assert.ok(
    indexMarkup.indexOf('id="hardwareTab"') < indexMarkup.indexOf('id="unifiTab"')
      && indexMarkup.indexOf('id="unifiTab"') < indexMarkup.indexOf('id="dockerTab"'),
    'UniFi tab must remain between hardware and Docker'
  );
  assert.match(indexMarkup, /id="unifiPage"[^>]*data-page="unifi"[^>]*hidden/);
  assert.match(indexMarkup, /id="luckyServiceSummary"/);
  assert.match(appSource, /\['API 可用性', service\.api_reachable/);
  assert.doesNotMatch(indexMarkup, /data-page-target="[^"]+"[^>]*>主机<\/button>/);
  assert.match(indexMarkup, /id="unifiSummary"/);
  assert.match(indexMarkup, /id="unifiSystem"/);
  assert.match(indexMarkup, /id="unifiFansBody"/);
  assert.match(indexMarkup, /id="unifiPowerBody"/);
  assert.match(indexMarkup, /id="unifiStorage"/);
  assert.ok(
    indexMarkup.indexOf('id="unifiSystem"') < indexMarkup.indexOf('unifiSummaryTitle')
      && indexMarkup.indexOf('unifiSummaryTitle') < indexMarkup.indexOf('unifiStorageTitle')
      && indexMarkup.indexOf('unifiStorageTitle') < indexMarkup.indexOf('unifiFansTitle')
      && indexMarkup.indexOf('unifiFansTitle') < indexMarkup.indexOf('unifiPowerTitle')
  );
  assert.doesNotMatch(indexMarkup, /<h2[^>]*>通用遥测<\/h2>/);
  assert.match(indexMarkup, /<th>转速<\/th>/);
  assert.match(indexMarkup, /<th>功率<\/th>/);
  assert.match(indexMarkup, /<th>风扇转速<\/th>/);
  assert.match(indexMarkup, /未安装时容量与使用情况显示为 -/);
  assert.doesNotMatch(indexMarkup, /<th>观测<\/th>/);
  assert.doesNotMatch(indexMarkup, /raw thermal|PWM|cpuload|remote command/i);
  assert.match(appSource, /function renderUniFi\(view\)/);
  assert.match(appSource, /function unifiTransportSummary\(unifi\)/);
  assert.match(appSource, /observed_zero_rpm/);
  assert.match(indexMarkup, /id="homePage"[^>]*data-page="home"/);
  assert.match(indexMarkup, /id="hardwarePage"[^>]*data-page="hardware"[^>]*hidden/);
  assert.match(indexMarkup, /id="dockerPage"[^>]*data-page="docker"[^>]*hidden/);
  assert.match(indexMarkup, /id="luckyPage"[^>]*data-page="lucky"[^>]*hidden/);
  assert.doesNotMatch(indexMarkup, /id="dockerSummary"/);
  const homeMarkup = indexMarkup.slice(indexMarkup.indexOf('id="homePage"'), indexMarkup.indexOf('id="hardwarePage"'));
  const hardwareMarkup = indexMarkup.slice(indexMarkup.indexOf('id="hardwarePage"'), indexMarkup.indexOf('id="dockerPage"'));
  const dockerMarkup = indexMarkup.slice(indexMarkup.indexOf('id="dockerPage"'), indexMarkup.indexOf('id="luckyPage"'));
  const luckyMarkup = indexMarkup.slice(indexMarkup.indexOf('id="luckyPage"'), indexMarkup.indexOf('id="profileModal"'));
  assert.match(homeMarkup, /id="overviewCards"/);
  assert.match(homeMarkup, /id="profilesBody"/);
  assert.doesNotMatch(homeMarkup, /id="containersBody"/);
  assert.match(hardwareMarkup, /id="hardwareSystemInfo"/);
  assert.match(hardwareMarkup, /id="hardwareCpuInfo"/);
  assert.doesNotMatch(hardwareMarkup, /hardwareCpuInstructionSets/);
  assert.match(hardwareMarkup, /id="hardwareCpuUsage"/);
  assert.match(hardwareMarkup, /class="hardware-cpu-columns"/);
  assert.match(hardwareMarkup, /class="hardware-cpu-column"/);
  assert.match(hardwareMarkup, /id="hardwareMemoryInfo"/);
  assert.doesNotMatch(hardwareMarkup, /hardwareMemoryPrimary|hardwareMemorySecondary|hardwareMemoryTertiary/);
  assert.match(hardwareMarkup, /id="hardwareFilesystemsBody"/);
  assert.match(hardwareMarkup, /卷 \/ 文件系统/);
  assert.match(indexMarkup, /css\/app\.css\?v=20261228-2/);
  assert.match(indexMarkup, /js\/app\.js\?v=orbit-11/);
  assert.match(indexMarkup, /css\/orbit\.css\?v=33/);
  assert.match(indexMarkup, /js\/orbit\.js\?v=34/);
  assert.match(cssSource, /--dashboard-content-max:1450px/);
  assert.match(cssSource, /max-width:var\(--dashboard-content-max\)/);
  assert.match(cssSource, /@container global-device-content \(min-width:894px\)/);
  assert.match(cssSource, /@container global-device-content \(min-width:1348px\)/);
  assert.doesNotMatch(cssSource, /global-device-grid\{display:grid;grid-template-columns:repeat\(auto-fit/);
  assert.match(indexMarkup, /id="globalModuleStatus"[^>]*role="status"/);
  assert.match(indexMarkup, /id="tokensTab"[^>]*data-page-target="tokens"[^>]*hidden/);
  assert.match(indexMarkup, /id="tokensPage"[^>]*data-page="tokens"[^>]*hidden/);
  assert.match(hardwareMarkup, /id="hardwareDisksBody"/);
  assert.deepEqual(
    [...hardwareMarkup.matchAll(/<th>([^<]+)<\/th>/g)].map(match => match[1]),
    ['设备', '型号', '容量', '温度', 'SMART', '通电时间', '挂载点', '来源', '格式', '关联物理磁盘', '已用 / 总容量', '使用率', '采集状态']
  );
  assert.match(dockerMarkup, /id="containersBody"/);
  assert.deepEqual(
    [...dockerMarkup.matchAll(/<th>([^<]+)<\/th>/g)]
      .map(match => match[1])
      .slice(-4),
    ['容器名称', '镜像', '状态', '端口']
  );
  assert.doesNotMatch(luckyMarkup, /id="luckyOverview"/);
  assert.match(luckyMarkup, /id="luckyConfigBody"/);
  assert.doesNotMatch(luckyMarkup, /id="luckyDDNSBody"/);
  assert.doesNotMatch(luckyMarkup, /id="luckyNetworkBody"/);
  assert.doesNotMatch(luckyMarkup, /id="luckyWebBody"/);
  assert.doesNotMatch(luckyMarkup, /id="luckyForwardBody"/);
  assert.match(luckyMarkup, /id="luckyCertificateBody"/);
  assert.deepEqual(
    [...luckyMarkup.matchAll(/<th(?: [^>]*)?>([^<]+)<\/th>/g)].map(match => match[1]).slice(0, 10),
    ['DDNS服务商', '地址获取方式', '本地记录状态', '最近同步时间/下次同步时间', '已更新/总域名记录', 'Web服务', '已启用/端口转发总和', '监听端口', '连接数', '已启用/规则总和']
  );
  assert.doesNotMatch(luckyMarkup, /id="luckyConfigMeta"/);
  assert.doesNotMatch(appSource, /接口 \/ Web/);
  assert.match(appSource, /refresh\('initial'\)/);
  assert.match(appSource, /setActivePage\(tab\.dataset\.pageTarget\)/);
  assert.match(appSource, /parseDashboardHash\(window\.location\.hash\)/);
  assert.match(appSource, /'diagnostics', 'tokens'/);
  const homeHardwareSource = appSource.slice(appSource.indexOf('function renderHardware'), appSource.indexOf('function filesystemBackingDisks'));
  assert.deepEqual(
    [...homeHardwareSource.matchAll(/<h2>([^<]+)<\/h2>/g)].map(match => match[1]),
    ['硬盘 SMART 状态', '硬盘写入/读取量', '硬盘通电时间', 'CPU温度', '硬盘温度', '运行中/容器总数', 'Lucky运行状态/版本', 'EasyTier运行状态/版本', '系统已运行时间', '操作系统版本']
  );
  assert.match(homeHardwareSource, /smartHomeMarkup\(physicalDisks, hardware\)/);
  assert.match(homeHardwareSource, /maxDiskBy\(physicalDisks, diskTemperatureC\)/);
  assert.match(homeHardwareSource, /maximumTemperature\(temperatureSensorEntries\(hardware\)\)/);
  assert.match(appSource, /function deviceDiagnosticsMarkup\(view\)/);
  assert.doesNotMatch(appSource, /function buildProvenanceMarkup\(view\)/);
  assert.match(appSource, /function cpuDetailsForView\(hardware\)/);
  assert.match(appSource, /function cpuLogicalProcessorText\(cpu\)/);
  assert.match(css, /\.hardware-cpu-columns\{display:grid;grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/);
  assert.match(css, /\.hardware-cpu-info\{grid-template-columns:repeat\(2,minmax\(0,1fr\)\)\}/);
  assert.match(css, /\.hardware-cpu-info \.hardware-cpu-instruction-row\{grid-column:1\/-1\}/);
  assert.match(css, /#hardwareCpuUsage\.hardware-cpu-usage-grid\{grid-template-columns:repeat\(2,minmax\(0,1fr\)\)\}/);
  assert.match(css, /\.hardware-usage-item\{display:grid;grid-template-columns:minmax\(0,auto\) minmax\(96px,1fr\)/);
  assert.match(css, /\.hardware-memory-grid\{display:grid;grid-template-columns:minmax\(460px,1\.6fr\) minmax\(260px,1fr\) minmax\(220px,\.9fr\)/);
  assert.match(css, /\.hardware-memory-grid \.detail-row dt,\.hardware-memory-grid \.detail-row dd\{white-space:nowrap\}/);
  assert.match(css, /\.detail-list\.hardware-three-column-info\{grid-template-columns:repeat\(3,minmax\(0,1fr\)\)\}/);
  assert.match(css, /@media \(max-width:720px\)\{[\s\S]*\.detail-list\.hardware-three-column-info\{grid-template-columns:1fr\}/);
  assert.match(appSource, /\['物理内存已用 \/ 可用 \/ 总量'/);
  assert.match(appSource, /\['Swap 内存已用 \/ 可用 \/ 总量'/);
  const memorySource = appSource.slice(appSource.indexOf('const memoryRows'), appSource.indexOf('const memoryPlaceholders'));
  assert.deepEqual(
    [...memorySource.matchAll(/\['([^']+)'/g)].map(match => match[1]),
    ['物理内存已用 / 可用 / 总量', '活动 / 非活动', '可回收 Slab', 'Swap 内存已用 / 可用 / 总量', 'Buffers', 'Slab', '空闲内存', '页面缓存', 'Swap Cache', 'Dirty / Writeback']
  );
  assert.match(appSource, /const memoryPlaceholders = Array\.from\(\{length: Math\.max\(0, 12 - memoryRows\.length\)/);
  assert.match(appSource, /\['频率（最低 \/ 最高）'/);
  assert.match(appSource, /\['当前频率', formatMHz\(cpu\.current_mhz\)\]/);
  assert.match(appSource, /function cpuInstructionDetailRow\(value\)/);
  assert.match(appSource, /hardware-cpu-instruction-row/);
  assert.doesNotMatch(appSource, /\['步进', textOrDash\(cpu\.stepping\)\]/);
  assert.doesNotMatch(appSource, /\['虚拟化', textOrDash\(cpu\.virtualization\)\]/);
  assert.doesNotMatch(appSource, /\['空闲', cpuUsage\.idle_percent\]/);
  assert.doesNotMatch(appSource, /\['Nice', cpuUsage\.nice_percent\]/);
  assert.doesNotMatch(appSource, /\['Steal', cpuUsage\.steal_percent\]/);
  assert.doesNotMatch(appSource, /\['中断 IRQ', cpuUsage\.irq_percent\]/);
  assert.doesNotMatch(appSource, /\['软中断 SoftIRQ', cpuUsage\.softirq_percent\]/);
  assert.doesNotMatch(appSource, /发行版.*distribution|发行版本.*release/);
  assert.match(appSource, /I\/O 等待/);
  assert.match(appSource, /function renderPhysicalDiskRows\(hardware\)/);
  assert.match(appSource, /function renderFilesystemDetails\(hardware\)/);
  assert.doesNotMatch(appSource, /function partitionRowsForDisk\(disk, filesystems\)|function filesystemBelongsToDisk\(filesystem, disk\)/);
  assert.match(appSource, /function diskSmartMarkup\(disk\)/);
  assert.match(appSource, /属性检查/);
  assert.doesNotMatch(
    appSource.slice(appSource.indexOf('function deviceDiagnosticsMarkup'), appSource.indexOf('function renderDeviceDiagnostics')),
    /source_ip|fqdn|token|digest|credential|Authorization/i
  );
  assert.match(appSource, /if\(!byId\('deviceDiagnosticsModal'\)\.hidden\) closeDeviceDiagnostics\(\)/);
  assert.doesNotMatch(appSource, /aboutModal|aboutButton|openAbout|closeAbout/);
  assert.doesNotMatch(appSource, /renderDockerSummary|renderLuckyOverview/);
  const pageSwitchSource = appSource.slice(appSource.indexOf('function setActivePage'), appSource.indexOf('function detailRow'));
  assert.doesNotMatch(pageSwitchSource, /fetchStats|controller\.refresh|setInterval/);
  assert.doesNotMatch(appSource, /WebSocket|EventSource|\/api\/|\/testdata\//);
  assert.equal((appSource.match(/\/json\/stats\.json/g) || []).length, 1);
  assert.equal((appSource.match(/setIntervalImplementation\(/g) || []).length, 1);
  assert.equal((appSource.match(/fetchStats\(\)/g) || []).length, 1);
  assert.equal((appSource.match(/currentStats:/g) || []).length, 1);
  assert.match(appSource, /\['配置状态\/配置文件'/);
  assert.doesNotMatch(appSource, /\['配置状态\/配置提示'/);
  assert.match(appSource, /配置文件：/);
  assert.doesNotMatch(appSource, /配置提示：/);
  assert.doesNotMatch(appSource, /Profile：\$\{textOrDash\(unifi\.profile\)\}/);
  assert.doesNotMatch(appSource, /lastDocument/);
  const selectorSource = appSource.slice(
    appSource.indexOf('function renderDeviceSelector'),
    appSource.indexOf('function renderDashboard')
  );
  assert.match(selectorSource, /\.textContent = label/);
  assert.match(selectorSource, /option\.textContent/);
  assert.doesNotMatch(selectorSource, /\.innerHTML/);
  const pageStateSource = appSource.slice(
    appSource.indexOf('function setPageState'),
    appSource.indexOf('function resourceBar')
  );
  assert.match(pageStateSource, /pageStateMessage'\)\.textContent = state\.message/);
  assert.doesNotMatch(pageStateSource, /\.innerHTML/);
  const deviceSwitchSource = appSource.slice(
    appSource.indexOf('function selectDevice'),
    appSource.indexOf('function applyPageVisibility')
  );
  assert.doesNotMatch(deviceSwitchSource, /fetchStats|controller\.refresh|setInterval/);
  assert.match(appSource, /event\.key === 'Escape'/);
  assert.match(appSource, /event\.target === byId\('profileModal'\)/);

  assert.equal(app.parseDashboardHash('#tokens?device=device-alpha').page, 'tokens');
  assert.equal(app.canonicalDashboardHash('tokens', 'device-alpha'), '#tokens');
  const tokenSnapshot = {
    account: {username: 'public-user', rank: 0},
    history_window_days: 90,
    upstream_ranges: {chart_range: {start: '2026-01-01', end: '2026-12-02'}},
    totals: {total_tokens: 0, estimated_cost: 0},
    daily_records: [{
      date: '2026-12-02',
      usage: {total_tokens: 0, input_tokens: 0, output_tokens: 0, cache_read_tokens: null, cache_write_tokens: null, reasoning_tokens: 0, estimated_cost: 0},
      clients: [{client: '<script>', tokens: 0, models: [{model: '<img>', tokens: 0, estimated_cost: 0}]}]
    }]
  };
  const tokenRange = app.tokensRangeUsage(tokenSnapshot, 7);
  assert.equal(tokenRange.start, '2026-11-26');
  assert.equal(tokenRange.end, '2026-12-02');
  assert.equal(tokenRange.observedDays, 1);
  assert.equal(tokenRange.usage.total_tokens, 0);
  assert.equal(tokenRange.complete, false);
  assert.equal(app.tokensDistribution(tokenRange, 'model')[0].share, null);
  assert.equal(app.tokensCompactCount(0), '0 Tokens');
  assert.equal(app.tokensCompactCount(12345), '1.23 万 Tokens');
  assert.equal(app.tokensCompactCount(123456789), '1.23 亿 Tokens');
  assert.equal(app.tokensCompactCount(99999999), '1 亿 Tokens');
  assert.equal(app.tokensCompactCount(999999999999), '1 万亿 Tokens');
  assert.equal(app.tokensCompactCount(9007199254740992), '—');
  const tokenMarkup = app.tokensGlobalMarkup({collector: {status: 'partial', last_success_at: '2026-12-02T00:00:00Z', last_error: {code: 'partial_data'}}, last_good_snapshot: tokenSnapshot});
  assert.match(tokenMarkup, /0 Tokens/);
  assert.match(tokenMarkup, /上游公开数据不含提交设备标识，当前按客户端汇总。/);
  const compactTokenMarkup = app.tokensGlobalMarkup({collector: {status: 'available', last_success_at: '2026-12-02T00:00:00Z'}, last_good_snapshot: {
    ...tokenSnapshot,
    totals: {total_tokens: 123456789, estimated_cost: 0},
    daily_records: [{date: '2026-12-02', usage: {total_tokens: 12345, estimated_cost: 0}, clients: []}]
  }});
  assert.match(compactTokenMarkup, /title="12,345 Tokens">1\.23 万 Tokens/);
  assert.match(compactTokenMarkup, /title="123,456,789 Tokens">1\.23 亿 Tokens/);
  assert.match(tokenMarkup, /部分数据/);
  assert.doesNotMatch(tokenMarkup, /<script>|<img>/);
  assert.match(tokenMarkup, /&lt;script&gt;/);
  assert.doesNotMatch(tokenMarkup, /messages/);
  const initialTokensMarkup = app.tokensGlobalMarkup({collector: {
    status: 'unavailable',
    last_attempt_at: '2026-12-02T00:00:00Z',
    last_success_at: null,
    retry_not_before_at: '2026-12-02T00:10:00Z',
    upstream_updated_at: null,
    upstream_last_submission_at: null,
    last_error: {code: 'rate_limited'}
  }, last_good_snapshot: null});
  assert.match(initialTokensMarkup, /最近尝试/);
  assert.match(initialTokensMarkup, /不早于此时间重试/);
  assert.match(initialTokensMarkup, /rate_limited/);

  console.log('HardwareStatus dashboard tests passed');
}

run().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
