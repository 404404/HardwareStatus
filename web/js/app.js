const REFRESH_INTERVAL_MS = 10 * 60 * 1000;
const MAX_UI_DEVICES = 16;
const DEVICE_STORAGE_KEY = 'hardwarestatus.selectedDeviceId';
const LEGACY_DEVICE_STORAGE_KEY = 'hermesstatus.selectedDeviceId';
const DEVICE_ID_PATTERN = /^[a-z0-9][a-z0-9._-]{0,62}$/;
const DEVICE_STATUSES = new Set([
  'online', 'degraded', 'stale', 'offline', 'never_seen', 'disabled',
  'identity_error'
]);

const dashboardState = {
  controller: null,
  currentStats: null,
  view: null,
  lastSuccessAt: null,
  selectedDeviceId: null,
  deviceSelectionNotice: '',
  selectedProfileIndex: null,
  modalTrigger: null,
  deviceDiagnosticsTrigger: null,
  activePage: 'devices',
  globalModulesLoaded: false,
  globalModulesStatus: 'unknown',
  globalModulesError: null,
  globalModulesGeneration: 0,
  globalModulesRequestId: 0,
  globalTokensEnabled: false,
  globalTokensState: null,
  globalTokensError: null,
  tokensRangeDays: 7,
  pagehideHandler: null,
  hashchangeHandler: null,
  resizeHandler: null,
  resizeFrame: null,
  sidebarAutoExpanded: false
};

const byId = id => document.getElementById(id);
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, character => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
}[character]));

function finiteNumber(value){
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function clamp(value, minimum, maximum){
  return Math.max(minimum, Math.min(maximum, value));
}

function textOrDash(value){
  return value === null || value === undefined || value === '' ? '-' : String(value);
}

function formatInteger(value){
  const number = finiteNumber(value);
  return number === null ? '-' : Math.round(number).toLocaleString('zh-CN');
}

function approximateDays(hours){
  const number = finiteNumber(hours);
  return number === null || number < 0 ? null : Math.floor(number / 24);
}

function formatBytes(value){
  const number = finiteNumber(value);
  if(number === null || number < 0) return '-';
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
  let size = number;
  let unit = 0;
  while(size >= 1000 && unit < units.length - 1){
    size /= 1000;
    unit += 1;
  }
  const digits = size >= 100 ? 0 : size >= 10 ? 1 : 2;
  return `${size.toFixed(digits)} ${units[unit]}`;
}

function formatTrafficBytes(value){
  const number = finiteNumber(value);
  if(number === null || number < 0) return '-';
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
  let size = number;
  let unit = 0;
  while(size >= 1000 && unit < units.length - 1){
    size /= 1000;
    unit += 1;
  }
  return `${size.toFixed(1)}${units[unit]}`;
}

function percentage(used, total){
  const usedNumber = finiteNumber(used);
  const totalNumber = finiteNumber(total);
  if(usedNumber === null || totalNumber === null || totalNumber <= 0) return null;
  return clamp(usedNumber / totalNumber * 100, 0, 100);
}

function usageBand(value){
  const number = finiteNumber(value);
  if(number === null) return 'unknown';
  if(number <= 60) return 'low';
  if(number <= 80) return 'medium';
  return 'high';
}

function formatPercentage(value){
  const number = finiteNumber(value);
  return number === null ? '-' : `${Math.round(clamp(number, 0, 100))}%`;
}

function cleanCpuModel(value){
  const model = textOrDash(value);
  if(model === '-') return model;
  return model
    .replace(/\((?:R|TM|C)\)/gi, '')
    .replace(/\s+CPU\s*@\s*[\d.]+\s*(?:[GMK]?Hz)?\s*$/i, '')
    .replace(/\s+@\s*[\d.]+\s*(?:[GMK]?Hz)?\s*$/i, '')
    .replace(/\s+/g, ' ')
    .trim() || '-';
}

function formatTemperature(value){
  const number = finiteNumber(value);
  if(number === null) return '-';
  return `${Number.isInteger(number) ? number : number.toFixed(1)} °C`;
}

function formatCelsius(value){
  const number = finiteNumber(value);
  if(number === null) return '-';
  return `${Number.isInteger(number) ? number : number.toFixed(1)}℃`;
}

function formatUptime(value){
  if(typeof value === 'string' && value.trim()) return value.trim();
  const seconds = finiteNumber(value);
  if(seconds === null || seconds < 0) return '-';
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor(seconds % 86400 / 3600);
  const minutes = Math.floor(seconds % 3600 / 60);
  return `${days} 天 ${hours} 小时 ${minutes} 分`;
}

function formatUptimeHours(seconds){
  const number = finiteNumber(seconds);
  if(number === null || number < 0) return '-';
  const hours = number / 3600;
  return `${formatInteger(Math.floor(hours))} h (约${(hours / 24).toFixed(2)}天)`;
}

function uptimeHoursMetric(seconds){
  const number = finiteNumber(seconds);
  if(number === null || number < 0) return null;
  const hours = number / 3600;
  return {hours: Math.floor(hours), days: (hours / 24).toFixed(2)};
}

function formatDateTime(value){
  if(!value) return '-';
  const date = value instanceof Date ? value : new Date(value);
  if(Number.isNaN(date.getTime())) return '-';
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
  }).format(date).replaceAll('/', '-');
}

function formatPair(active, total){
  const left = finiteNumber(active);
  const right = finiteNumber(total);
  if(left === null && right === null) return '-';
  return `${left === null ? '-' : formatInteger(left)} / ${right === null ? '-' : formatInteger(right)}`;
}

function tokenBreakdown(usage){
  if(!usage || typeof usage !== 'object') return '- / - / -';
  return [usage.input_tokens, usage.output_tokens, usage.total_tokens]
    .map(value => finiteNumber(value) === null ? '-' : formatInteger(value))
    .join(' / ');
}

function modelBreakdown(profile){
  return [profile?.model, profile?.usage_mode, profile?.provider].map(textOrDash).join(' / ');
}

function normalizePageName(value){
	return ['devices', 'home', 'hardware', 'diagnostics', 'unifi', 'docker', 'lucky', 'easytier', 'tokens'].includes(value) ? value : 'home';
}

function tokensInteger(value){
  const number = finiteNumber(value);
  return number === null || number < 0 ? '—' : formatInteger(number);
}

function tokensCompactCount(value){
  const number = finiteNumber(value);
  if(number === null || !Number.isSafeInteger(number) || number < 0) return '—';
  if(number < 10000) return `${formatInteger(number)} Tokens`;
  const units = [
    {label: '万亿', divisor: 1_000_000_000_000},
    {label: '亿', divisor: 100_000_000},
    {label: '万', divisor: 10_000}
  ];
  let {label, divisor} = units.find(unit => number >= unit.divisor);
  let rounded = Number((number / divisor).toFixed(2));
  const nextUnit = units[units.findIndex(unit => unit.label === label) - 1];
  if(nextUnit && rounded >= 10000){
    label = nextUnit.label;
    divisor = nextUnit.divisor;
    rounded = Number((number / divisor).toFixed(2));
  }
  const compact = rounded.toLocaleString('zh-CN', {maximumFractionDigits: 2});
  return `${compact} ${label} Tokens`;
}

function tokensCost(value){
  const number = finiteNumber(value);
  return number === null || number < 0 ? '—' : `$${number.toFixed(2)}`;
}

function tokensRangeStart(end, days){
  if(typeof end !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(end)) return null;
  const date = new Date(`${end}T00:00:00Z`);
  if(Number.isNaN(date.getTime())) return null;
  date.setUTCDate(date.getUTCDate() - days + 1);
  return date.toISOString().slice(0, 10);
}

function tokensRangeUsage(snapshot, days){
  const empty = {start: null, end: null, records: [], expectedDays: days, observedDays: 0, complete: false, usage: null};
  if(!snapshot || ![7, 30, 90].includes(days) || days > Number(snapshot.history_window_days)) return empty;
  const range = safeObject(snapshot.upstream_ranges).chart_range;
  const end = range?.end;
  const start = tokensRangeStart(end, days);
  if(!start) return empty;
  const records = (Array.isArray(snapshot.daily_records) ? snapshot.daily_records : [])
    .filter(record => typeof record?.date === 'string' && record.date >= start && record.date <= end);
  const fields = ['total_tokens', 'input_tokens', 'output_tokens', 'cache_read_tokens', 'cache_write_tokens', 'reasoning_tokens', 'estimated_cost'];
  const usage = {};
  let complete = records.length === days;
  for(const field of fields){
    let total = 0;
    let observed = records.length > 0;
    for(const record of records){
      const value = finiteNumber(record?.usage?.[field]);
      if(value === null){ observed = false; break; }
      total += value;
    }
    usage[field] = observed ? total : null;
    if(!observed) complete = false;
  }
  return {start, end, records, expectedDays: days, observedDays: records.length, complete, usage};
}

function tokensDistribution(range, kind){
  const totals = new Map();
  let incomplete = range.observedDays !== range.expectedDays;
  for(const day of range.records){
    const clients = Array.isArray(day?.clients) ? day.clients : [];
    if(kind === 'client'){
      for(const client of clients){
        if(typeof client?.client !== 'string') continue;
        if(!totals.has(client.client)) totals.set(client.client, {value: 0, complete: true});
        const item = totals.get(client.client);
        const value = finiteNumber(client.tokens);
        if(value === null){ item.complete = false; incomplete = true; }
        else item.value += value;
      }
    }else{
      for(const client of clients){
        const models = Array.isArray(client?.models) ? client.models : [];
        for(const model of models){
          if(typeof model?.model !== 'string') continue;
          if(!totals.has(model.model)) totals.set(model.model, {value: 0, complete: true});
          const item = totals.get(model.model);
          const value = finiteNumber(model.tokens);
          if(value === null){ item.complete = false; incomplete = true; }
          else item.value += value;
        }
      }
    }
  }
  const entries = [...totals.entries()].map(([name, item]) => ({name, value: item.value, complete: item.complete && !incomplete}));
  const denominator = entries.reduce((sum, item) => sum + item.value, 0);
  return entries.sort((a, b) => b.value - a.value || a.name.localeCompare(b.name)).slice(0, 20)
    .map(item => ({...item, share: item.complete && denominator > 0 ? item.value / denominator * 100 : null, denominator}));
}

function tokensStatusText(state){
  const status = String(state?.collector?.status || 'initial');
  return ({initial: '等待首次采集', available: '可用', partial: '部分数据', stale: '数据已过期', unavailable: '上游暂不可用', invalid_data: '上游数据无效'})[status] || '状态未知';
}

function tokensGlobalMarkup(state, selectedDays = 7, error = null){
  const collector = safeObject(state?.collector);
  const snapshot = safeObject(state?.last_good_snapshot);
  const display = safeObject(state?.display_options);
  const showCosts = display.show_cost_estimates !== false;
  const showRank = display.show_rank !== false;
  const showModels = display.show_model_distribution !== false;
  const showClients = display.show_client_distribution !== false;
  const showTrend = display.show_daily_trend !== false;
  const hasSnapshot = Boolean(state?.last_good_snapshot && typeof state.last_good_snapshot === 'object');
  const statusText = tokensStatusText(state);
  const safeError = String(collector.last_error?.code || (error ? 'dashboard_read_failed' : ''));
  const status = String(collector.status || 'initial');
  const lastSuccessAt = collector.last_success_at ? formatDateTime(collector.last_success_at) : '';
  const stale = (collector.status === 'stale' || snapshot.upstream_is_stale === true) && collector.status !== 'stale';
  if(!hasSnapshot){
    const timestamp = value => typeof value === 'string' ? formatDateTime(value) : '未观测';
    return `<div class="tokens-state-message" data-status="${escapeHtml(status)}"><strong>${escapeHtml(statusText)}</strong>${safeError ? `<span>原因代码：${escapeHtml(safeError)}</span>` : ''}<span>最近尝试：${escapeHtml(timestamp(collector.last_attempt_at))} · 最近成功：${escapeHtml(timestamp(collector.last_success_at))}</span><span>上游更新时间：${escapeHtml(timestamp(collector.upstream_updated_at))} · 最近提交：${escapeHtml(timestamp(collector.upstream_last_submission_at))}</span>${collector.retry_not_before_at ? `<span>不早于此时间重试：${escapeHtml(timestamp(collector.retry_not_before_at))}</span>` : ''}</div>`;
  }
  const daily = Array.isArray(snapshot.daily_records) ? snapshot.daily_records : [];
  const rangeMax = Number(snapshot.history_window_days) || 0;
  const availableRanges = [7, 30, 90].filter(days => days <= rangeMax);
  const days = availableRanges.includes(selectedDays) ? selectedDays : (availableRanges[0] || 7);
  const chartRange = safeObject(safeObject(snapshot.upstream_ranges).chart_range);
  const today = daily.find(record => record?.date === chartRange.end);
  const todayUsage = today?.usage;
  const interval = tokensRangeUsage(snapshot, days);
  const modelRows = tokensDistribution(interval, 'model');
  const clientRows = tokensDistribution(interval, 'client');
  const usageRows = [
    ['输入', 'input_tokens'], ['输出', 'output_tokens'], ['Cache Read', 'cache_read_tokens'],
    ['Cache Write', 'cache_write_tokens'], ['Reasoning', 'reasoning_tokens']
  ].map(([label, key]) => `<div class="tokens-breakdown-item"><span>${label}</span><strong>${tokensInteger(interval.usage?.[key])}</strong></div>`).join('');
  const rows = interval.records.map(record => `<tr><td>${escapeHtml(record.date)}</td><td>${tokensInteger(record.usage?.total_tokens)}</td>${showCosts ? `<td>${tokensCost(record.usage?.estimated_cost)}</td>` : ''}</tr>`).join('');
  const distributionTable = (title, entries, note = '') => `<section class="tokens-subsection"><h3>${title}</h3>${note ? `<p class="tokens-meta">${note}</p>` : ''}<div class="table-wrap"><table class="data"><thead><tr><th>名称</th><th>Tokens</th><th>占已知分母</th></tr></thead><tbody>${entries.length ? entries.map(item => `<tr><td>${escapeHtml(item.name)}</td><td>${tokensInteger(item.value)}</td><td>${item.share === null ? '部分/不可计算' : `${item.share.toFixed(1)}%`}</td></tr>`).join('') : '<tr><td colspan="3" class="table-empty">没有区间明细</td></tr>'}</tbody></table></div></section>`;
  const todayCost = showCosts ? `<em>预估费用 ${tokensCost(todayUsage?.estimated_cost)}</em>` : '';
  const totalCost = showCosts ? `<em>预估费用 ${tokensCost(snapshot.totals?.estimated_cost)}</em>` : '';
  return `<div class="tokens-summary-grid">
    <article class="tokens-card"><span>今日 Tokens <small>${escapeHtml(chartRange.end || '日期未观测')}</small></span><strong title="${escapeHtml(tokensInteger(todayUsage?.total_tokens))} Tokens">${escapeHtml(tokensCompactCount(todayUsage?.total_tokens))}</strong>${todayCost}</article>
    <article class="tokens-card"><span>累计 Tokens</span><strong title="${escapeHtml(tokensInteger(snapshot.totals?.total_tokens))} Tokens">${escapeHtml(tokensCompactCount(snapshot.totals?.total_tokens))}</strong>${totalCost}</article>
    ${showRank ? `<article class="tokens-card"><span>All-time 排名</span><strong>${tokensInteger(snapshot.account?.rank)}</strong><em>${escapeHtml(snapshot.account?.username || '')}</em></article>` : ''}
  </div>
  <div class="tokens-range-row"><label for="tokensRange">趋势与分布区间</label><select id="tokensRange">${availableRanges.map(value => `<option value="${value}"${value === days ? ' selected' : ''}>最近 ${value} 天</option>`).join('')}</select><span>${escapeHtml(interval.start || '—')} 至 ${escapeHtml(interval.end || '—')} · 覆盖 ${interval.observedDays}/${interval.expectedDays} 天${interval.complete ? '' : ' · 部分数据'}</span></div>
  <div class="tokens-breakdown-grid">${usageRows}</div>
  <div class="tokens-range-total"><strong>区间合计 ${tokensInteger(interval.usage?.total_tokens)} Tokens${interval.complete ? '' : '（部分）'}</strong>${showCosts ? `<span>预估费用 ${tokensCost(interval.usage?.estimated_cost)}${interval.complete ? '' : '（部分）'}</span>` : ''}</div>
  ${showTrend ? `<section class="tokens-subsection"><h3>每日趋势（保留源日期，不补造缺失日）</h3><div class="table-wrap"><table class="data"><thead><tr><th>UTC日期</th><th>Tokens</th>${showCosts ? '<th>预估费用</th>' : ''}</tr></thead><tbody>${rows || `<tr><td colspan="${showCosts ? 3 : 2}" class="table-empty">区间内无可观测日期</td></tr>`}</tbody></table></div></section>` : ''}
  ${showModels ? distributionTable('模型分布', modelRows) : ''}${showClients ? distributionTable('客户端分布', clientRows, '上游公开数据不含提交设备标识，当前按客户端汇总。') : ''}
  <p class="tokens-meta">采集状态：${escapeHtml(`${statusText}${stale ? ' · 已过期' : ''}${lastSuccessAt && lastSuccessAt !== '-' ? `（最近成功：${lastSuccessAt}）` : ''}`)} · 上游更新时间：${escapeHtml(snapshot.upstream_updated_at || '未观测')} · 最近提交：${escapeHtml(snapshot.upstream_last_submission_at || '未观测')} ${snapshot.upstream_is_stale === true ? '· 上游标记为陈旧' : ''}${safeError ? ` · 错误代码：${escapeHtml(safeError)}` : ''}</p>`;
}

function valueAt(objectValue, keys){
  const object = safeObject(objectValue);
  for(const key of keys){
    const value = finiteNumber(object[key]);
    if(value !== null) return value;
  }
  return null;
}

function deviceShortName(value){
  const text = textOrDash(value);
  if(text === '-') return text;
  const segments = text.split('/').filter(Boolean);
  return segments.length ? segments[segments.length - 1] : text;
}

function diskName(disk){
  return textOrDash(disk?.id || deviceShortName(disk?.device));
}

function diskTemperatureC(disk){
  return valueAt(disk, ['temperature_c', 'temperature', 'current_temperature_c']) ??
    valueAt(disk?.temperature, ['current', 'value', 'temperature_c']);
}

function diskPowerOnHours(disk){
  return valueAt(disk, ['power_on_hours', 'power_on_time_hours']);
}

function diskWrittenBytes(disk){
  return valueAt(disk, ['written_bytes', 'bytes_written']);
}

function diskReadBytes(disk){
  return valueAt(disk, ['read_bytes', 'bytes_read']);
}

function isSynologyHost(hardware){
  const identity = safeObject(hardware?.system_identity);
  return /synology\s+dsm/i.test(String(identity.distribution || identity.pretty_name || '')) ||
    String(identity.source || '').toLowerCase() === 'dsm-version';
}

function largestDiskByCapacity(disks){
  return maxDiskBy(disks, disk => finiteNumber(disk?.capacity_bytes));
}

function synologyVolumeLabel(filesystems){
  const candidate = (Array.isArray(filesystems) ? filesystems : [])
    .map(filesystem => ({filesystem, total: finiteNumber(filesystem?.total_bytes)}))
    .filter(item => item.total !== null)
    .sort((left, right) => right.total - left.total)[0]?.filesystem;
  const mountpoint = String(candidate?.mountpoint || '');
  const match = /^\/volume(\d+)(?:\/|$)/.exec(mountpoint);
  return match ? `vol${match[1]}` : '-';
}

function homeDiskUsage(host, hardware){
  const used = finiteNumber(host?.hdd_used);
  const total = finiteNumber(host?.hdd_total);
  if(used === null || total === null) return {text: '-', valueText: '-', label: null, percent: null};
  const filesystems = dataFilesystemItemsForView(hardware);
  const selectedFilesystem = filesystems
    .filter(item => item?.collection_status === 'healthy' && finiteNumber(item?.total_bytes) !== null && finiteNumber(item?.used_bytes) !== null)
    .sort((left, right) => finiteNumber(right.total_bytes) - finiteNumber(left.total_bytes))[0];
  const reportedTotalBytes = total * 1000 * 1000;
  const matchesSelectedFilesystem = selectedFilesystem && Math.abs(finiteNumber(selectedFilesystem.total_bytes) - reportedTotalBytes) < 1000 * 1000;
  const label = matchesSelectedFilesystem
    ? (isSynologyHost(hardware)
      ? synologyVolumeLabel([selectedFilesystem])
      : (filesystemBackingDisks(selectedFilesystem).text))
    : '-';
  const valueText = `${formatBytes(used * 1000 * 1000)} / ${formatBytes(total * 1000 * 1000)}`;
  return {
    text: `${valueText}${label === '-' ? '' : ` (${label})`}`,
    valueText,
    label: label === '-' ? null : label,
    percent: percentage(used, total)
  };
}

function conciseOsVersion(host, hardware){
  const identity = safeObject(hardware?.system_identity);
  if(isSynologyHost(hardware)){
    const version = String(identity.version || host?.os || '');
    const match = /(?:dsm\s*)?(\d+\.\d+(?:\.\d+)?)/i.exec(version);
    return match ? `DSM ${match[1]}` : 'DSM';
  }
  return textOrDash(host?.os);
}

function storageState(hardware){
  const storage = safeObject(hardware?.storage);
  const physicalDisks = Array.isArray(storage.physical_disks)
    ? storage.physical_disks.filter(item => item && typeof item === 'object')
    : [];
  const filesystems = Array.isArray(storage.filesystems)
    ? storage.filesystems.filter(item => item && typeof item === 'object')
    : [];
  return {storage, physicalDisks, filesystems};
}

function legacyPhysicalDisk(hardware){
  const temperature = safeObject(hardware?.disk_temperature);
  const hasLegacyValue = [
    hardware?.disk_device,
    hardware?.disk_smart_status,
    hardware?.disk_power_on_hours,
    hardware?.disk_written_bytes,
    hardware?.disk_read_bytes,
    temperature.current,
    temperature.value
  ].some(value => value !== null && value !== undefined && value !== 'unknown');
  if(!hasLegacyValue) return null;
  const device = textOrDash(hardware?.disk_device);
  return {
    id: deviceShortName(device),
    device: device === '-' ? null : device,
    model: null,
    capacity_bytes: null,
    temperature_c: valueAt(temperature, ['current', 'value', 'highest']),
    smart_status: hardware?.disk_smart_status,
    power_on_hours: hardware?.disk_power_on_hours,
    written_bytes: hardware?.disk_written_bytes,
    read_bytes: hardware?.disk_read_bytes,
    smart_source: hardware?.disk_smart_source
  };
}

function physicalDisksForView(hardware){
  const state = storageState(hardware);
  if(state.physicalDisks.length) return state.physicalDisks;
  const legacy = legacyPhysicalDisk(hardware);
  return legacy ? [legacy] : [];
}

function filesystemItemsForView(hardware){
  return storageState(hardware).filesystems;
}

function dataFilesystemItemsForView(hardware){
  const filesystems = filesystemItemsForView(hardware);
  if(!isSynologyHost(hardware)) return filesystems;
  // DSM exposes small internal, boot and package filesystems too. The
  // explicitly configured /volumeN probes are its operator data volumes.
  return filesystems.filter(filesystem => /^\/volume\d+(?:\/|$)/.test(String(filesystem?.mountpoint || '')));
}

function temperatureSensorEntries(hardware){
  const cpuTemperature = safeObject(hardware?.cpu_temperature);
  const groups = [
    hardware?.cpu_temperatures,
    hardware?.cpu_temperature_sensors,
    cpuTemperature.sensors,
    safeObject(hardware?.sensors).cpu
  ];
  const entries = groups.flatMap(group => Array.isArray(group) ? group : [])
    .filter(item => item && typeof item === 'object')
    .map(item => ({
      value: valueAt(item, ['value', 'temperature_c', 'temperature', 'current']),
      label: textOrDash(item.label || item.name || item.sensor || item.id)
    }))
    .filter(item => item.value !== null);
  if(entries.length) return entries;
  const value = valueAt(cpuTemperature, ['value', 'temperature_c', 'current', 'highest']);
  if(value === null) return [];
  return [{value, label: textOrDash(cpuTemperature.label || cpuTemperature.sensor || cpuTemperature.name)}];
}

function maximumTemperature(entries){
  const valid = entries.filter(entry => finiteNumber(entry?.value) !== null);
  if(!valid.length) return null;
  return valid.reduce((highest, entry) => entry.value > highest.value ? entry : highest);
}

function cpuTemperatureValue(hardware){
  return maximumTemperature(temperatureSensorEntries(hardware))?.value ?? null;
}

function maxDiskBy(disks, metric){
  const candidates = disks
    .map(disk => ({disk, value: metric(disk)}))
    .filter(item => item.value !== null);
  if(!candidates.length) return null;
  return candidates.reduce((highest, entry) => entry.value > highest.value ? entry : highest).disk;
}

function diskIoCandidate(disks){
  return maxDiskBy(disks, diskWrittenBytes) || maxDiskBy(disks, diskReadBytes);
}

function parenthesizedMeta(value){
  const text = textOrDash(value);
  return text === '-' ? '' : `<span class="power-on-days">(${escapeHtml(text)})</span>`;
}

function smartHomeMarkup(disks, hardware){
  if(disks.length === 1){
    const disk = disks[0];
    const state = disk.smart_status ?? hardware?.disk_smart_status;
    const fallback = disk?.completeness === 'partial' && disk?.health_source === 'attribute_check';
    return escapeHtml(fallback ? `${statusText(state)}（属性检查）` : statusText(state));
  }
  if(disks.length > 1){
    const passed = disks.filter(disk => String(disk.smart_status ?? '').toLowerCase() === 'passed');
    const attributeFallback = passed
      .filter(disk => disk?.completeness === 'partial' && disk?.health_source === 'attribute_check')
      .length;
    const failed = disks
      .filter(disk => String(disk.smart_status ?? '').toLowerCase() === 'failed')
      .map(diskName)
      .filter(name => name !== '-');
    const unknown = disks.filter(disk => {
      const status = String(disk.smart_status ?? '').toLowerCase();
      return status !== 'passed' && status !== 'failed';
    }).length;
    const details = failed.length
      ? `${failed.join('、')}故障`
      : unknown ? `${unknown} 块未知`
      : attributeFallback ? `${attributeFallback} 块属性检查` : '';
    return `${escapeHtml(`${passed.length} / ${disks.length} 通过`)}${parenthesizedMeta(details)}`;
  }
  return escapeHtml(statusText(hardware?.disk_smart_status ?? 'unknown'));
}

function diskSmartMarkup(disk){
  const state = String(disk?.smart_status ?? 'unknown').toLowerCase();
  const fallback = disk?.completeness === 'partial' && disk?.health_source === 'attribute_check';
  const label = fallback ? `${statusText(state)}（属性检查）` : statusText(state);
  const detail = fallback ? '原生 SMART RETURN STATUS 不可用；已使用属性阈值检查结果。' : '';
  return `<span class="badge ${statusTone(state)}"${detail ? ` title="${escapeHtml(detail)}"` : ''}>${escapeHtml(label)}</span>`;
}

function validDeviceId(value){
  return typeof value === 'string' && DEVICE_ID_PATTERN.test(value);
}

function parseDashboardHash(hashValue){
  const raw = String(hashValue ?? '').replace(/^#/, '');
  const separator = raw.indexOf('?');
  const rawPage = separator === -1 ? raw : raw.slice(0, separator);
  const query = separator === -1 ? '' : raw.slice(separator + 1);
  const page = rawPage === '' ? 'devices' : normalizePageName(rawPage.toLowerCase());
  const parameters = new URLSearchParams(query);
  const values = parameters.getAll('device');
  const unknownParameters = [...parameters.keys()].some(key => key !== 'device');
  const deviceId = values.length === 1 && validDeviceId(values[0]) ? values[0] : null;
  return {
    page,
    deviceId,
    needsRewrite:
      (rawPage !== '' && rawPage !== page) ||
      unknownParameters ||
      values.length > 1 ||
      (values.length === 1 && deviceId === null)
  };
}

function pageFromHash(hashValue){
  return parseDashboardHash(hashValue).page;
}

function canonicalDashboardHash(page, deviceId){
  const normalizedPage = normalizePageName(page);
  return !['devices', 'tokens'].includes(normalizedPage) && validDeviceId(deviceId)
    ? `#${normalizedPage}?device=${encodeURIComponent(deviceId)}`
    : `#${normalizedPage}`;
}

function selectableDevices(documentValue){
  const servers = Array.isArray(documentValue?.servers) ? documentValue.servers : [];
  if(servers.length > MAX_UI_DEVICES) return [];
  const validIDs = servers
    .filter(server => server && typeof server === 'object' && validDeviceId(server.device_id))
    .map(server => server.device_id);
  if(new Set(validIDs).size !== validIDs.length) return [];
  return servers.filter(server => {
    if(!server || typeof server !== 'object' || !validDeviceId(server.device_id)) return false;
    const status = String(server.status ?? '').toLowerCase();
    return DEVICE_STATUSES.has(status) &&
      server.disabled !== true &&
      status !== 'disabled';
  });
}

function resolveDeviceSelection(documentValue, routeDeviceId, storedDeviceId){
  const devices = selectableDevices(documentValue);
  const allowed = new Set(devices.map(device => device.device_id));
  const candidates = [
    routeDeviceId,
    storedDeviceId,
    documentValue?.default_device_id,
    devices[0]?.device_id
  ];
  const selectedDeviceId = candidates.find(value => allowed.has(value)) || null;
  const requestedInvalid = (
    (routeDeviceId !== null && routeDeviceId !== undefined && !allowed.has(routeDeviceId)) ||
    (!routeDeviceId && storedDeviceId && !allowed.has(storedDeviceId))
  );
  return {selectedDeviceId, devices, recovered: requestedInvalid};
}

function readStoredDeviceId(storage){
  try{
    const current = storage?.getItem?.(DEVICE_STORAGE_KEY);
    if(validDeviceId(current)) return current;
    const legacy = storage?.getItem?.(LEGACY_DEVICE_STORAGE_KEY);
    if(!validDeviceId(legacy)) return null;
    storage?.setItem?.(DEVICE_STORAGE_KEY, legacy);
    storage?.removeItem?.(LEGACY_DEVICE_STORAGE_KEY);
    return legacy;
  }catch(_error){
    return null;
  }
}

function writeStoredDeviceId(storage, deviceId){
  try{
    if(validDeviceId(deviceId)) storage?.setItem?.(DEVICE_STORAGE_KEY, deviceId);
    else storage?.removeItem?.(DEVICE_STORAGE_KEY);
    storage?.removeItem?.(LEGACY_DEVICE_STORAGE_KEY);
  }catch(_error){
    // Browser storage may be disabled; selection remains in memory.
  }
}

function browserStorage(){
  try{
    return typeof window === 'undefined' ? null : window.localStorage;
  }catch(_error){
    return null;
  }
}

function selectSingleHost(servers){
  if(!Array.isArray(servers) || servers.length === 0) return null;
  return servers.find(server => server && server.disabled !== true) || servers[0] || null;
}

function dashboardPageForDocument(documentValue, requestedPage, globalModulesStatus = 'unknown'){
  let page = normalizePageName(requestedPage);
  if(page === 'tokens' && globalModulesStatus === 'disabled') page = 'devices';
  const servers = Array.isArray(documentValue?.servers) ? documentValue.servers : [];
  const hasDeviceV2Identity = servers.some(
    server => server && typeof server === 'object' && validDeviceId(server.device_id)
  );
  if(!hasDeviceV2Identity && page === 'devices' && selectSingleHost(servers)) return 'home';
  return page;
}

function normalizeStatsPayload(documentValue){
  const documentObject = documentValue && typeof documentValue === 'object' ? documentValue : {};
  if(Array.isArray(documentObject.servers) &&
    documentObject.servers.length <= MAX_UI_DEVICES) return documentObject;
  return { ...documentObject, servers: [] };
}

function safeObject(value){
  return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
}

function buildViewModel(documentValue, selectedDeviceId = null){
  const documentObject = normalizeStatsPayload(documentValue);
  const devices = selectableDevices(documentObject);
  const hasV2Devices = documentObject.servers.some(
    server => server && typeof server === 'object' && validDeviceId(server.device_id)
  );
  const host = devices.find(device => device.device_id === selectedDeviceId) ||
    (selectedDeviceId === null ? devices[0] : null) ||
    (!hasV2Devices ? selectSingleHost(documentObject.servers) : null);
	if(!host) return { host: null, devices, document: documentObject, hardware: {}, docker: {}, hermes: {}, lucky: {}, easytier: {}, unifi: {}, collectionDiagnostics: [], easytierExpectation: {}, profiles: [], containers: [] };

  const hardware = safeObject(host.hardware);
  const docker = safeObject(host.docker);
	const hermes = safeObject(host.hermes);
	const lucky = safeObject(host.lucky);
	const easytier = safeObject(host.easytier);
	const unifi = safeObject(host.unifi);
  const memoryPercent = percentage(host.memory_used, host.memory_total);
  const diskUsage = homeDiskUsage(host, hardware);
  const cpuPercent = finiteNumber(host.cpu) === null ? null : clamp(host.cpu, 0, 100);

  return {
    document: documentObject,
    devices,
    host,
    hardware,
    docker,
		hermes,
		lucky,
		easytier,
		unifi,
		collectionDiagnostics: Array.isArray(host.collection_diagnostics) ? host.collection_diagnostics : [],
		easytierExpectation: safeObject(host.easytier_expectation),
    profiles: Array.isArray(hermes.profiles) ? hermes.profiles : [],
    containers: Array.isArray(docker.containers) ? docker.containers : [],
    resources: {
      cpuPercent,
      memoryPercent,
      diskPercent: diskUsage.percent,
      cpuModel: cleanCpuModel(hardware.cpu_model ?? host.cpu_model),
      memoryText: finiteNumber(host.memory_used) === null || finiteNumber(host.memory_total) === null
        ? '-'
        : `${formatBytes(host.memory_used * 1000)} / ${formatBytes(host.memory_total * 1000)}`,
      diskText: diskUsage.text,
      diskValueText: diskUsage.valueText,
      diskLabel: diskUsage.label
    }
  };
}

function collectWarnings(view, physicalOverview = false){
	if(!view.host) return [];
	const domains = physicalOverview ? [view.hardware, view.docker] : [view.hardware, view.docker, view.hermes, ...view.profiles];
	if(!physicalOverview && luckyIsConfigured(view.lucky)) domains.push(view.lucky);
	if(!physicalOverview && easytierIsConfigured(view.easytier)) domains.push(view.easytier);
	return domains
    .map(domain => domain?.error)
    .filter(error => error && typeof error === 'object' && error.code !== 'not_installed')
    .map(error => textOrDash(error.message || error.code))
    .filter(message => message !== '-');
}

function statusTone(value){
  const status = String(value ?? '').toLowerCase();
  if(status.startsWith('up ') || status.includes('(healthy)')) return 'ok';
  if(status.startsWith('exited') || status.startsWith('dead')) return 'err';
  if(status.startsWith('created') || status.startsWith('paused') || status.startsWith('restarting') || status.startsWith('removing')) return 'warn';
	if(['passed', 'running', 'ok', 'healthy', 'up', 'active', 'valid', 'available', 'observed'].includes(status)) return 'ok';
	if(['degraded', 'partial', 'stale', 'never_seen', 'expiring', 'not_yet_valid', 'identity_error', 'mismatch', 'unsupported', 'unsupported_version', 'not_collected', 'not_observed'].includes(status)) return 'warn';
	if(['failed', 'down', 'offline', 'disabled', 'stopped', 'unauthorized', 'timeout', 'dead', 'exited', 'error', 'expired', 'invalid', 'unavailable'].includes(status)) return 'err';
  return 'neutral';
}

function statusText(value){
  const status = String(value ?? '').toLowerCase();
  const labels = {
    passed: '通过', failed: '失败', unknown: '未知', unavailable: '不可用', available: '可用', not_collected: '尚未采集', not_observed: '未观察到', observed: '已观察到', observed_zero_rpm: '已观察到 0 RPM',
    running: '运行中', healthy: '正常', ok: '正常', active: '活动',
    stopped: '已停止', down: '离线', unauthorized: '未授权', timeout: '超时',
		exited: '已退出', dead: '异常', degraded: '部分异常', partial: '部分采集', stale: '已陈旧',
		not_configured: '未配置', not_reported: '未报告', not_installed: '未安装', error: '异常', valid: '有效', expiring: '即将到期',
		expired: '已过期', not_yet_valid: '尚未生效', invalid: '无效',
		supported: '支持', unsupported: '不支持', matched: '匹配', mismatch: '不匹配', not_observable: '未观察到',
    online: '在线', offline: '离线', up: '在线', connected: '在线', adopted: '在线', active: '在线', down: '离线', disconnected: '离线', never_seen: '从未上线', disabled: '已禁用',
    identity_error: '身份异常', matched: '身份匹配', missing_fqdn: '缺少身份信息',
    fqdn_mismatch: '身份不匹配'
  };
  return labels[status] || textOrDash(value);
}

function badge(value){
  return `<span class="badge ${statusTone(value)}">${escapeHtml(statusText(value))}</span>`;
}

function expectationBadge(value){
  const labels = {matched: '匹配', mismatch: '不匹配', not_observable: '未观察到', not_configured: '未配置'};
  return `<span class="badge ${statusTone(value)}">${escapeHtml(labels[value] || textOrDash(value))}</span>`;
}

function domainIsUnknown(value){
  return !value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).length === 0;
}

function luckyIsConfigured(lucky){
	return !domainIsUnknown(lucky) && lucky.status !== 'not_configured' && lucky.error?.code !== 'not_reported';
}

function easytierIsConfigured(easytier){
	return !domainIsUnknown(easytier) && easytier.status !== 'not_configured' && easytier.error?.code !== 'not_reported';
}

function unifiIsConfigured(unifi){
  return !domainIsUnknown(unifi) && unifi.configured === true;
}

function unifiTransportSummary(unifi){
  if(!unifiIsConfigured(unifi)) return {status: 'disabled', text: '未配置'};
  const transport = safeObject(unifi.transport);
  const status = String(transport.status || 'not_collected').toLowerCase();
  if(status === 'available') return {status: unifi.stale ? 'stale' : 'available', text: unifi.stale ? '数据陈旧' : '可用'};
  if(status === 'not_collected') return {status, text: '尚未采集'};
  if(status === 'disabled') return {status, text: '已禁用'};
  return {status: 'unavailable', text: '不可用'};
}

function unifiErrorText(unifi){
  const code = String(safeObject(unifi.error).code || '').toLowerCase();
  const labels = {
    invalid_value: 'UniFi 遥测数据校验失败',
    invalid_json: 'UniFi 遥测 JSON 无效',
    missing_field: 'UniFi 遥测字段缺失',
    payload_too_large: 'UniFi 遥测数据过大',
    api_configuration: 'UniFi API 配置无效',
    api_key_file_error: 'UniFi API 密钥文件不可用',
    api_auth_failure: 'UniFi API 身份验证失败',
    api_tls_failure: 'UniFi API TLS 校验失败',
    api_transport_failure: 'UniFi API 传输不可用',
    api_timeout: 'UniFi API 请求超时',
    api_http_error: 'UniFi API 返回错误',
    api_parse_failure: 'UniFi API 响应解析失败',
    api_normalization_failure: 'UniFi API 数据归一化失败',
    api_endpoint_unsupported: 'UniFi API 端点不支持',
    api_partial_failure: 'UniFi API 部分采集失败',
    api_target_identity_mismatch: 'UniFi API 与 SSH 设备身份冲突',
    api_target_identity_unresolved: '无法将 UniFi API 网关与 SSH 设备身份匹配',
    api_target_ambiguity: 'UniFi API 网关身份存在歧义',
    host_key_failure: 'SSH 主机密钥验证失败',
    ssh_auth_failure: 'SSH 身份验证失败',
    ssh_timeout: 'SSH 采集超时',
    ssh_transport_failure: 'SSH 传输不可用',
    parse_failure: '遥测解析失败',
    not_collected: '尚未完成首次采集',
    stale: '遥测数据已陈旧'
  };
  return labels[code] || (code ? 'UniFi 遥测暂不可用' : '-');
}

function unifiPresenceText(value){
  return ({present: '已安装', not_present: '未安装', not_populated: '未装配', unknown: '未知'})[String(value || '').toLowerCase()] || '未知';
}

function unifiObservationText(value, rpm = null){
  const state = String(value || '').toLowerCase();
  if(state === 'observed_zero_rpm') return '已观察到 0 RPM';
  if(state === 'observed') return finiteNumber(rpm) === null ? '已观察到' : `${formatInteger(rpm)} RPM`;
  if(state === 'not_observed') return '未观察到';
  return '未知';
}

function unifiErrorDisplay(unifi){
  const error = unifiErrorText(unifi);
  return error === '-' ? '无' : error;
}

function unifiApiStatusText(unifi){
  const api = safeObject(unifi?.api);
  if(api.status){
    const status = String(api.status).toLowerCase();
    if(status === 'available') return '可用';
    if(status === 'unavailable') return api.error?.code === 'api_auth_failure' ? '认证失败' : '不可用';
    if(status === 'disabled') return '已禁用';
  }
  const explicit = unifi?.api_status ?? unifi?.api_reachable;
  if(typeof explicit === 'boolean') return explicit ? '可用' : '不可用';
  if(explicit && typeof explicit === 'object'){
    const status = String(explicit.status || '').toLowerCase();
    if(['healthy', 'available', 'ok', 'pass'].includes(status)) return '可用';
    if(['unavailable', 'error', 'failed', 'fail'].includes(status)) return '不可用';
  }
  const transport = String(safeObject(unifi?.transport).status || '').toLowerCase();
  if(transport === 'available') return '可用（SSH）';
  if(transport === 'unavailable') return '不可用';
  if(transport === 'not_collected') return '尚未采集';
  return '不适用（SSH）';
}

function unifiCollectionStatus(unifi){
  const transport = safeObject(unifi?.transport);
  const transportStatus = String(transport.status || '').toLowerCase();
  const ssh = transportStatus === 'available' && unifi.stale !== true
    ? '成功'
    : transportStatus === 'disabled' || transportStatus === 'not_configured'
      ? '未配置'
      : transportStatus === 'not_collected'
        ? '未采集'
        : '失败';
  const api = safeObject(unifi?.api);
  const apiStatus = String(api.status || '').toLowerCase();
  const apiText = apiStatus === 'available'
    ? '成功'
    : apiStatus === 'partial'
      ? '部分成功'
      : apiStatus === 'disabled' || (!apiStatus && unifi?.api_reachable === undefined)
        ? '未配置'
        : apiStatus === 'not_collected'
          ? '未采集'
          : '失败';
  return {ssh, api: apiText};
}

function dashboardCondition(view, refreshError = null, physicalOverview = false){
  if(refreshError) return {kind: 'error', title: '刷新失败', message: textOrDash(refreshError.message || refreshError)};
  if(!view.host) return {kind: 'empty', title: '暂无主机数据', message: 'stats.json 暂无可显示的主机。'};
  const deviceStatus = String(view.host.status ?? '').toLowerCase();
  if(deviceStatus === 'never_seen'){
    return {kind: 'never-seen', title: '设备从未上线', message: '该设备尚未提交任何有效状态。'};
  }
  if(deviceStatus === 'offline'){
    return {kind: 'offline', title: '设备离线', message: '当前显示该设备最后一次可用的状态数据。'};
  }
  if(deviceStatus === 'identity_error'){
    return {kind: 'error', title: '设备身份异常', message: '该设备最近的身份信息未通过验证。'};
  }
  if(deviceStatus === 'stale'){
    return {kind: 'stale', title: '设备数据已陈旧', message: '该设备的数据已超过刷新时限。'};
  }
  if(deviceStatus === 'degraded'){
    return {kind: 'error', title: '设备部分数据不可用', message: '该设备仍在线，详细原因请查看“组件诊断”。'};
  }
  // Device v2 has an authoritative server-side lifecycle status. Its legacy
  // IPv4/IPv6 probe fields are informational and must not mark an online
  // authenticated device as offline.
  const isDeviceV2 = String(view.host.protocol_mode ?? '').toLowerCase() === 'device_v2';
  if(!isDeviceV2 && view.host.online4 === false && view.host.online6 === false){
    return {kind: 'offline', title: '主机离线', message: '当前显示最后一次可用的状态数据。'};
  }
  const warnings = collectWarnings(view, physicalOverview);
  if(warnings.length){
    return {kind: 'error', title: '部分数据不可用', message: warnings.join('；')};
  }
	const staleDomains = [
		['硬件', view.hardware], ['Docker', view.docker], ...(physicalOverview ? [] : [['Hermes', view.hermes]])
	].filter(([, domain]) => domain?.stale === true).map(([name]) => name);
	if(!physicalOverview && luckyIsConfigured(view.lucky) && view.lucky?.stale === true) staleDomains.push('Lucky');
	if(!physicalOverview && easytierIsConfigured(view.easytier) && view.easytier?.stale === true) staleDomains.push('EasyTier');
  if(!physicalOverview && view.profiles.some(profile => profile?.stale === true)) staleDomains.push('Profile');
  if(staleDomains.length){
    return {kind: 'stale', title: '数据已陈旧', message: `${[...new Set(staleDomains)].join('、')} 数据超过刷新时限。`};
  }
  if((physicalOverview ? [view.hardware, view.docker] : [view.hardware, view.docker, view.hermes]).some(domainIsUnknown)){
    return {kind: 'unknown', title: '状态未知', message: 'stats.json 未包含完整扩展状态。'};
  }
  return {kind: 'ready', title: '', message: ''};
}

function collectionDiagnosticsMarkup(value, unifi = null, collectionContext = null, clientType = 'physical'){
  const rawDiagnostics = Array.isArray(value)
    ? value
    : Array.isArray(value?.collectionDiagnostics)
      ? value.collectionDiagnostics
      : [];
  const diagnostics = rawDiagnostics.slice();
  const endpointByComponent = new Map();
  const endpointStatus = {
    ok: 'available', available: 'available', unsupported: 'unsupported',
    partial: 'partial', disabled: 'not_configured', not_configured: 'not_configured',
    not_collected: 'not_observed'
  };
  const endpointErrorLabels = {
    api_target_identity_mismatch: 'UniFi API 与 SSH 观测到的设备身份冲突',
    api_target_identity_unresolved: '缺少可将 UniFi API 网关与 SSH 设备匹配的身份观测',
    api_target_ambiguity: '存在多个无法唯一匹配的 UniFi 网关',
    api_target_resolution: '未找到可验证的 UniFi 网关目标'
  };
  const endpoints = unifiIsConfigured(unifi) && Array.isArray(unifi?.api?.endpoints) ? unifi.api.endpoints : [];
  for(const endpoint of endpoints){
    const name = typeof endpoint?.name === 'string' && endpoint.name.trim() ? endpoint.name.trim().slice(0, 160) : 'unknown';
    const component = `api.endpoint.${name}`;
    endpointByComponent.set(component, endpoint);
    if(!diagnostics.some(item => item?.domain === 'unifi' && item?.component === component)){
      diagnostics.push({domain: 'unifi', component, status: endpointStatus[String(endpoint?.status || '').toLowerCase()] || 'degraded'});
    }
  }
  if(!diagnostics.length) return '<div class="table-empty">\u6682\u65e0\u91c7\u96c6\u8bca\u65ad\u8bb0\u5f55\u3002</div>';
  const domainLabels = {
    hardware: '硬件信息', docker: 'Docker', hermes: 'Hermes', lucky: 'Lucky',
    easytier: 'EasyTier', unifi: 'UniFi', client_build: '构建信息'
  };
  const sourceLabels = {local: '本地采集', remote_api: '远程API', remote_ssh: '远程SSH', push: '外部上报'};
  const sourceDescription = diagnostic => {
    if(clientType !== 'virtual') return {label: '本地采集', target: textOrDash(diagnostic.resource)};
    const collector = safeObject(safeObject(collectionContext?.collectors)[diagnostic.domain]);
    const sources = Array.isArray(collector.sources) ? [...new Set(collector.sources)] : [];
    const label = sources.length > 1 ? '复合来源' : (sourceLabels[sources[0]] || '未观测或不适用');
    return {label, target: collector.target_id ? `观测对象：${collector.target_id}` : '观测对象未观测'};
  };
  const rows = diagnostics.map(item => {
    const diagnostic = safeObject(item);
    if(diagnostic.domain === 'unifi' && diagnostic.component === 'api.endpoint' && endpointByComponent.size) return '';
    const endpoint = endpointByComponent.get(diagnostic.component);
    const endpointError = safeObject(endpoint?.error);
    const status = textOrDash(diagnostic.status);
    const statusLabel = status === 'partial' && diagnostic.code === 'smart_return_status_unavailable'
      ? '部分成功'
      : statusText(status);
    const observedCount = finiteNumber(diagnostic.observed_count);
    const displayedCount = finiteNumber(diagnostic.displayed_count);
    const truncationReason = diagnostic.code === 'diagnostics_truncated' && observedCount !== null && displayedCount !== null
      ? `诊断已截断：观察到 ${formatInteger(observedCount)} 条，显示 ${formatInteger(displayedCount)} 条`
      : '';
    const code = diagnostic.code || endpointError.code || '';
    const source = diagnostic.source || endpointError.source || '';
    const reason = truncationReason || diagnostic.reason || endpointErrorLabels[endpointError.code] || endpointError.message || (status === 'not_configured' ? '该组件未在配置文件中开启采集' : '');
    const required = typeof endpoint?.required === 'boolean' ? (endpoint.required ? '是' : '否') : '-';
    const httpStatus = finiteNumber(endpoint?.http_status) === null ? '-' : formatInteger(endpoint.http_status);
    const component = endpoint?.name || diagnostic.component;
    const resource = diagnostic.resource || endpoint?.name || '';
    const informationSource = sourceDescription(diagnostic);
    return '<tr><td class="strong-cell">' + escapeHtml(domainLabels[diagnostic.domain] || textOrDash(diagnostic.domain)) + '</td><td class="wide-cell mono">' + escapeHtml(textOrDash(component)) + '</td><td class="mono">' + escapeHtml(textOrDash(resource)) + '</td><td><span class="badge ' + statusTone(status) + '">' + escapeHtml(statusLabel) + '</span></td><td>' + escapeHtml(required) + '</td><td>' + escapeHtml(httpStatus) + '</td><td class="mono">' + escapeHtml(textOrDash(code)) + '</td><td class="wide-cell mono">' + escapeHtml(textOrDash(diagnostic.field)) + '</td><td class="wide-cell">' + escapeHtml(textOrDash(reason)) + '</td><td class="diagnostic-information-source"><strong>' + escapeHtml(informationSource.label) + '</strong><small>' + escapeHtml(informationSource.target) + '</small></td><td class="mono">' + escapeHtml(textOrDash(source)) + '</td></tr>';
  }).join('');
  return '<div class="table-wrap"><table class="data collection-diagnostics-table"><thead><tr><th>对应标签页</th><th>组件</th><th>资源</th><th>采集状态</th><th>必需</th><th>HTTP</th><th>代码</th><th>字段</th><th>原因</th><th>信息来源 / 观测对象</th><th>诊断来源</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
}

function renderDiagnosticsDeviceTabs(view){
  const tabs = byId('diagnosticsDeviceTabs');
  if(!tabs) return;
  const html = (view.devices || []).map(device => {
    const selected = device.device_id === view.host?.device_id;
    return '<button type="button" role="tab" data-diagnostic-device="' + escapeHtml(device.device_id) +
      '" aria-selected="' + selected + '" tabindex="' + (selected ? '0' : '-1') + '">' +
      escapeHtml(deviceDisplayName(device)) + '</button>';
  }).join('');
  // Compare the serialized source to avoid replacing focused tabs on each refresh.
  if(tabs.dataset.markup !== html){
    tabs.innerHTML = html;
    tabs.dataset.markup = html;
  }
}

function renderCollectionDiagnostics(view){
  const element = byId('collectionDiagnostics');
  if(element) element.innerHTML = collectionDiagnosticsMarkup(view.collectionDiagnostics, view.unifi, view.host?.collection_context, view.host?.client_type || 'physical');
}

function setPageState(condition){
  const state = condition || {kind: 'ready', title: '', message: ''};
  const element = byId('pageState');
  element.hidden = state.kind === 'ready';
  element.dataset.state = state.kind;
  const icons = {loading: '↻', empty: '—', offline: '×', error: '!', stale: '◷', unknown: '?', 'never-seen': '○'};
  byId('pageStateIcon').textContent = icons[state.kind] || '';
  byId('pageStateTitle').textContent = state.title;
  byId('pageStateMessage').textContent = state.message;
}

function resourceBar(value, label){
  const number = finiteNumber(value);
  const width = number === null ? 0 : clamp(number, 0, 100);
  return `<div class="usage-bar" data-band="${usageBand(number)}" aria-label="${escapeHtml(label)} ${escapeHtml(formatPercentage(number))}">
    <i style="width:${width.toFixed(1)}%"></i><span>${escapeHtml(formatPercentage(number))}</span>
  </div>`;
}

function fittedFontSize(preferredSize, minimumSize, availableWidth, naturalWidth){
  if(availableWidth <= 0 || naturalWidth <= availableWidth) return preferredSize;
  return Math.max(minimumSize, Math.floor(preferredSize * availableWidth / naturalWidth * 10) / 10);
}

function fitSingleLineValue(selector, preferredSize = 23, minimumSize = 10){
  const element = document.querySelector(selector);
  if(!element || element.clientWidth <= 0) return;
  element.style.fontSize = `${preferredSize}px`;
  if(element.scrollWidth <= element.clientWidth) return;
  let size = fittedFontSize(preferredSize, minimumSize, element.clientWidth, element.scrollWidth);
  element.style.fontSize = `${size}px`;
  while(size > minimumSize && element.scrollWidth > element.clientWidth){
    size = Math.max(minimumSize, size - 0.5);
    element.style.fontSize = `${size}px`;
  }
}

function fitSingleLineValues(selector, preferredSize = 23, minimumSize = 10){
  for(const element of document.querySelectorAll(selector)){
    if(element.clientWidth <= 0) continue;
    element.style.fontSize = `${preferredSize}px`;
    if(element.scrollWidth <= element.clientWidth) continue;
    let size = fittedFontSize(preferredSize, minimumSize, element.clientWidth, element.scrollWidth);
    element.style.fontSize = `${size}px`;
    while(size > minimumSize && element.scrollWidth > element.clientWidth){
      size = Math.max(minimumSize, size - 0.5);
      element.style.fontSize = `${size}px`;
    }
  }
}

function fitOverviewSingleLineValues(){
  fitSingleLineValue('[data-fit-single-line="cpu-model"]', 23, 11);
  fitSingleLineValue('[data-fit-single-line="easytier-traffic"]', 23, 10);
  fitSingleLineValues('[data-fit-single-line="hardware-home"]', 23, 10);
}

function fitUniFiSingleLineValues(){
  fitSingleLineValues('[data-fit-single-line="unifi-primary-value"]', 23, 11);
  fitSingleLineValue('[data-fit-single-line="unifi-load"]', 23, 11);
}

function easytierCommandAvailable(easytier, name){
  const commands = safeObject(safeObject(easytier).command_status);
  return safeObject(commands[name]).status === 'healthy';
}

function easytierOverviewText(easytier){
  const peers = safeObject(easytier?.peers);
  const traffic = safeObject(easytier?.traffic);
  return {
    peers: easytierCommandAvailable(easytier, 'peer_list')
      ? finiteNumber(peers.total) === 0
        ? '0（— / — / —）'
        : `${formatInteger(peers.direct)} / ${formatInteger(peers.relay)} / ${formatInteger(peers.unknown_path)}`
      : '数据不可用',
    traffic: easytierCommandAvailable(easytier, 'stats_show')
      ? `${formatTrafficBytes(traffic.bytes_rx)} / ${formatTrafficBytes(traffic.bytes_tx)} / ${formatTrafficBytes(traffic.bytes_forwarded)}`
      : '数据不可用'
  };
}

function physicalOverviewMarkup(view){
  const resources = view.resources;
  const hardware = view.hardware;
  const disks = physicalDisksForView(hardware);
  const ioDisk = diskIoCandidate(disks);
  const powerDisk = maxDiskBy(disks, diskPowerOnHours);
  const hotDisk = maxDiskBy(disks, diskTemperatureC);
  const hotCpu = maximumTemperature(temperatureSensorEntries(hardware));
  const card = (label, value) => '<article class="summary-card physical-overview-card"><h2>' +
    escapeHtml(label) + '</h2><div class="physical-overview-value">' + value + '</div></article>';
  const resource = (label, value, percent, usageLabel, meta = '') =>
    '<article class="summary-card resource-card physical-overview-card"><h2>' + escapeHtml(label) +
    '</h2><div class="card-detail resource-value">' + escapeHtml(value) + meta + '</div>' +
    resourceBar(percent, usageLabel) + '</article>';
  const io = ioDisk ? formatBytes(diskWrittenBytes(ioDisk)) + ' / ' + formatBytes(diskReadBytes(ioDisk)) : '-';
  return [
    resource('CPU', resources.cpuModel, resources.cpuPercent, 'CPU 使用率'),
    resource('内存', resources.memoryText, resources.memoryPercent, '内存使用率'),
    resource('硬盘', resources.diskValueText, resources.diskPercent, '硬盘使用率', parenthesizedMeta(resources.diskLabel)),
    card('系统已运行时间', escapeHtml(formatUptime(view.host?.uptime_seconds ?? view.host?.uptime))),
    card('操作系统版本', escapeHtml(conciseOsVersion(view.host, hardware))),
    card('CPU温度', hotCpu ? escapeHtml(formatCelsius(hotCpu.value)) + parenthesizedMeta(hotCpu.label) : '-'),
    card('硬盘温度', hotDisk ? escapeHtml(formatCelsius(diskTemperatureC(hotDisk))) + parenthesizedMeta(diskName(hotDisk)) : '-'),
    card('硬盘 SMART 状态', smartHomeMarkup(disks, hardware)),
    card('硬盘写入/读取量', escapeHtml(io) + parenthesizedMeta(ioDisk ? diskName(ioDisk) : null)),
    card('硬盘通电时间', powerDisk ? escapeHtml(diskPowerOnText(powerDisk)) + parenthesizedMeta(diskName(powerDisk)) : '-'),
    card('运行中/容器总数', escapeHtml(formatPair(view.docker?.running, view.docker?.total)))
  ].join('');
}

function renderOverview(view){
  if(document.documentElement.classList.contains('orbit-embedded-physical')){
    byId('overviewCards').innerHTML = physicalOverviewMarkup(view);
    requestAnimationFrame(fitOverviewSingleLineValues);
    return;
  }
  const resources = view.resources;
  const easytierOverview = easytierOverviewText(view.easytier);
  const peerText = easytierOverview.peers;
  const trafficText = easytierOverview.traffic;
  byId('overviewCards').innerHTML = `
    <article class="summary-card resource-card">
      <h2>CPU</h2>
      <div class="card-detail resource-value" data-fit-single-line="cpu-model" title="${escapeHtml(resources.cpuModel)}">${escapeHtml(resources.cpuModel)}</div>
      ${resourceBar(resources.cpuPercent, 'CPU 使用率')}
    </article>
    <article class="summary-card resource-card">
      <h2>内存</h2>
      <div class="card-detail resource-value">${escapeHtml(resources.memoryText)}</div>
      ${resourceBar(resources.memoryPercent, '内存使用率')}
    </article>
    <article class="summary-card resource-card">
      <h2>硬盘</h2>
      <div class="card-detail resource-value single-line-value" data-fit-single-line="overview-disk" title="${escapeHtml(resources.diskText)}">${escapeHtml(resources.diskValueText)}${parenthesizedMeta(resources.diskLabel)}</div>
      ${resourceBar(resources.diskPercent, '硬盘使用率')}
    </article>
    <article class="summary-card metric-card">
      <h2>EasyTier远端节点数</h2>
      <div class="card-value">${escapeHtml(peerText)}</div>
      <div class="card-mini-meta">直连 / 中继 / 未知</div>
    </article>
    <article class="summary-card metric-card">
      <h2>EasyTier流量统计</h2>
      <div class="card-value traffic-value" data-fit-single-line="easytier-traffic" title="${escapeHtml(trafficText)}">${escapeHtml(trafficText)}</div>
      <div class="card-mini-meta">接收 / 发送 / 转发</div>
    </article>`;
  requestAnimationFrame(fitOverviewSingleLineValues);
}

const COLLECTOR_LABELS = {
  hardware: '硬件', filesystem: '文件系统', smart: 'SMART / RAID', docker: 'Docker',
  hermes: 'Hermes', unifi: 'UniFi', lucky: 'Lucky', easytier: 'EasyTier'
};
const COLLECTOR_DOMAINS = {
  hardware: 'hardware', filesystem: 'hardware', smart: 'hardware', docker: 'docker',
  hermes: 'hermes', unifi: 'unifi', lucky: 'lucky', easytier: 'easytier'
};
const COMPONENT_DIAGNOSTIC_MATCHES = {
  hardware: item => item?.domain === 'hardware' && !String(item?.component || '').startsWith('storage.' ) && item?.component !== 'storage',
  filesystem: item => item?.domain === 'hardware' && ['storage', 'storage.filesystems'].includes(item?.component),
  smart: item => item?.domain === 'hardware' && ['storage', 'storage.physical_disks'].includes(item?.component),
  docker: item => item?.domain === 'docker' && item?.component === 'docker',
  hermes: item => item?.domain === 'hermes',
  unifi: item => item?.domain === 'unifi',
  lucky: item => item?.domain === 'lucky',
  easytier: item => item?.domain === 'easytier'
};

function componentEvidenceObject(device, name){
  const hardware = safeObject(device?.hardware);
  const storage = safeObject(hardware.storage);
  if(name === 'filesystem') return storage;
  if(name === 'smart') return storage;
  return safeObject(device?.[COLLECTOR_DOMAINS[name]]);
}

function componentDiagnostics(device, name){
  const matches = COMPONENT_DIAGNOSTIC_MATCHES[name];
  return (Array.isArray(device?.collection_diagnostics) ? device.collection_diagnostics : [])
    .filter(item => typeof matches === 'function' && matches(item));
}

function collectorConfigurationState(device, name){
  if(Array.isArray(device?.configured_collectors)) {
    if(device.configured_collectors.includes(name)) return 'enabled';
    if(device?.client_type === 'virtual') {
      return Array.isArray(device?.allowed_collectors) && device.allowed_collectors.includes(name)
        ? 'disabled' : 'not_applicable';
    }
    return 'disabled';
  }
  if(device?.client_type === 'virtual') {
    return Array.isArray(device?.allowed_collectors) && device.allowed_collectors.includes(name)
      ? 'disabled' : 'not_applicable';
  }
  return 'not_observed';
}

function legacyObservedCollectors(device){
  if(device?.client_type === 'virtual' || Array.isArray(device?.configured_collectors)) return [];
  const diagnostics = Array.isArray(device?.collection_diagnostics) ? device.collection_diagnostics : [];
  return Object.keys(COLLECTOR_LABELS).filter(name => {
    const domain = componentEvidenceObject(device, name);
    const diagnostic = componentDiagnostics(device, name).some(item => !['not_reported', 'not_configured', 'not_installed', 'not_observed'].includes(String(item?.status || '').toLowerCase()));
    const placeholder = ['not_reported', 'not_configured', 'not_installed'].includes(domain.error?.code);
    const explicit = typeof domain.status === 'string' && Boolean(domain.status.trim())
      || typeof domain.updated_at === 'string' && Number.isFinite(Date.parse(domain.updated_at))
      || domain.error !== undefined && domain.error !== null && !placeholder;
    return diagnostic || explicit;
  });
}

function deviceConfiguredCollectors(device){
  if(Array.isArray(device?.configured_collectors)){
    return [...new Set(device.configured_collectors.filter(name => Object.hasOwn(COLLECTOR_LABELS, name)))];
  }
  // Registry configuration is never inferred. This list only supports an
  // explicit legacy display of domains carrying their own timestamp/status
  // or diagnostics; empty extension objects provide no evidence.
  return legacyObservedCollectors(device);
}

function collectorRuntimeState(device, name){
  const configuration = collectorConfigurationState(device, name);
  if(configuration === 'disabled') return 'disabled';
  if(configuration === 'not_applicable') return 'not_applicable';
  const domain = componentEvidenceObject(device, name);
  if(domain.error?.code === 'not_configured') return 'disabled';
  if(device?.stale === true || domain.stale === true) return 'not_observed';
  if(name === 'docker'){
    if(domain.error) return 'not_observed';
    // A successful, fresh Docker API response proves the daemon answered.
    // Zero running containers is valid and does not mean the daemon stopped.
    const validCounts = Number.isSafeInteger(domain.running) && Number.isSafeInteger(domain.total)
      && domain.running >= 0 && domain.total >= domain.running;
    const validTime = typeof domain.updated_at === 'string' && Number.isFinite(Date.parse(domain.updated_at));
    const evidence = collectorDataEvidence(device, name);
    return validCounts && validTime && evidence.state === 'available' && !evidence.stale
      ? 'running' : 'not_observed';
  }
  const explicit = domain.service?.state || domain.node?.state || domain.runtime_status || domain.service_status;
  if(typeof explicit === 'string' && explicit.trim()) {
    const status = explicit.trim().toLowerCase();
    if(['running', 'healthy', 'ok', 'active', 'online'].includes(status)) return 'running';
    if(['failed', 'error', 'stopped', 'offline', 'unavailable', 'down'].includes(status)) return 'failed';
    if(['not_configured', 'disabled'].includes(status)) return 'disabled';
    return 'not_observed';
  }
  if(name === 'unifi'){
    const state = device?.unifi?.api?.telemetry?.controller?.state;
    if(typeof state === 'string' && state.trim()) {
      const normalized = state.trim().toLowerCase();
      if(['online', 'connected', 'adopted', 'running'].includes(normalized)) return 'running';
      if(['offline', 'disconnected', 'down'].includes(normalized)) return 'failed';
    }
  }
  return 'not_observed';
}

function collectorDataEvidence(device, name){
  const configuration = collectorConfigurationState(device, name);
  if(configuration === 'disabled') return {state: 'disabled', stale: false};
  if(configuration === 'not_applicable') return {state: 'not_applicable', stale: false};
  const domain = componentEvidenceObject(device, name);
  const diagnostics = componentDiagnostics(device, name);
  const statuses = diagnostics.map(item => String(item?.status || '').toLowerCase());
  const hasTimestamp = typeof domain.updated_at === 'string' && Number.isFinite(Date.parse(domain.updated_at));
  const timestamp = name === 'filesystem'
    ? hasTimestamp && Array.isArray(domain.filesystems)
    : name === 'smart'
      ? hasTimestamp && Array.isArray(domain.physical_disks)
      : hasTimestamp;
  const stale = domain.stale === true || statuses.includes('stale');
  if(domain.error?.code === 'not_configured' || domain.status === 'not_configured' || statuses.includes('not_configured'))
    return {state: 'disabled', stale: false};
  if(domain.error?.code === 'not_installed' || statuses.includes('not_installed'))
    return {state: 'not_applicable', stale: false};
  const notReported = domain.error?.code === 'not_reported' || statuses.includes('not_reported');
  const hasCollectionDiagnostic = statuses.some(value => !['not_reported', 'not_observed'].includes(value));
  if(notReported && !hasCollectionDiagnostic) return {state: 'not_observed', stale: false};
  const moduleError = domain.error !== undefined && domain.error !== null;
  const domainStatus = String(domain.status || '').toLowerCase();
  const failures = statuses.some(value => ['unavailable', 'degraded', 'error', 'failed'].includes(value))
    || ['unavailable', 'error', 'failed'].includes(domainStatus) || moduleError;
  const partial = statuses.includes('partial') || ['partial', 'degraded'].includes(domainStatus) || domain.completeness === 'partial';
  const successes = statuses.some(value => ['available', 'ok', 'healthy'].includes(value))
    || ['available', 'healthy', 'ok'].includes(domainStatus) || timestamp;
  if(failures) return {state: successes || partial ? 'partial' : 'failed', stale};
  if(partial) return {state: 'partial', stale};
  if(stale || domain.status === 'stale') return {state: 'stale', stale: true};
  if(domain.status === 'not_configured' || statuses.includes('not_configured')) return {state: 'disabled', stale: false};
  if(domain.status === 'not_installed' || statuses.includes('not_installed') || domain.status === 'unsupported' || statuses.includes('unsupported')) return {state: 'not_applicable', stale: false};
  if(successes) return {state: 'available', stale: false};
  return {state: 'not_observed', stale: false};
}

function collectorDataState(device, name){
  return collectorDataEvidence(device, name).state;
}

function compactStatusMarkup(value, label){
  const tone = ['not_observed', 'unknown', 'not_configured', 'disabled', 'not_applicable'].includes(String(value)) ? 'neutral' : statusTone(value);
  return `<span class="global-component-cell"><i class="status-light ${tone}" aria-hidden="true"></i>${escapeHtml(label)}</span>`;
}

function globalComponentRows(device){
  const names = deviceConfiguredCollectors(device);
  // Physical Hermes has an explicit disabled state even when it is not in
  // the enabled list. Virtual devices never expose host-only collectors.
  const hermesDisabled = device?.client_type !== 'virtual' && (
    Array.isArray(device?.configured_collectors)
      ? !device.configured_collectors.includes('hermes')
      : device?.hermes?.error?.code === 'not_configured'
  );
  if(hermesDisabled && !names.includes('hermes')) names.push('hermes');
  if(!names.length) return '<div class="table-empty">未观测已启用组件</div>';
  const legacy = !Array.isArray(device?.configured_collectors);
  return `${legacy ? '<p class="global-component-compat">未声明组件配置；仅显示有独立采集证据的模块。</p>' : ''}<div class="global-component-list"><strong>组件</strong><strong>运行状态</strong><strong>采集状态</strong>${names.map(name => {
    const runtime = collectorRuntimeState(device, name);
    const runtimeLabel = runtime === 'not_observed' ? '运行状态未观测' : statusText(runtime);
    const evidence = collectorDataEvidence(device, name);
    const collection = evidence.state;
    const collectionLabel = ({available: '采集成功', failed: '采集失败', partial: '部分可用', stale: '数据过期', not_observed: '等待首次上报', disabled: '已关闭', not_applicable: '不适用'})[collection] || statusText(collection);
    const finalCollectionLabel = evidence.stale && collection !== 'stale' ? `${collectionLabel} · 另有过期数据` : collectionLabel;
    return `<span class="global-component-cell">${escapeHtml(COLLECTOR_LABELS[name])}</span>${compactStatusMarkup(runtime, runtimeLabel)}${compactStatusMarkup(collection, finalCollectionLabel)}`;
  }).join('')}</div>`;
}

function topologyComponentEvidence(device){
  const names = deviceConfiguredCollectors(device);
  if(device?.client_type !== 'virtual' && Array.isArray(device?.configured_collectors) &&
    !device.configured_collectors.includes('hermes') && !names.includes('hermes')) names.push('hermes');
  return names.map(name => ({name, runtime:collectorRuntimeState(device, name),
    collection:collectorDataEvidence(device, name).state}));
}

function resourceRing(value, label, emptyLabel = '—', hint = ''){
  const numeric = finiteNumber(value);
  const known = numeric !== null && numeric >= 0;
  const percent = known ? clamp(numeric, 0, 100) : null;
  const tone = usageBand(percent);
  const display = known ? `${Math.round(percent)}%` : emptyLabel;
  const description = !known && hint ? `${label} ${display}，${hint}` : `${label} ${known ? display : emptyLabel === '—' ? '未知' : display}`;
  return `<div class="resource-ring" style="--ring-value:${known ? percent : 0}%;--ring-color:var(--${tone === 'unknown' ? 'neutral' : tone === 'low' ? 'ok' : tone === 'medium' ? 'warn' : 'danger'})" aria-label="${escapeHtml(description)}"${!known && hint ? ` title="${escapeHtml(hint)}"` : ''}><strong>${escapeHtml(display)}</strong><span>${escapeHtml(label)}</span></div>`;
}

function clientFunctionName(device){
  if(device?.client_type !== 'virtual') return '物理机';
  const names = {unifi:'UniFi', easytier:'EasyTier', lucky:'Lucky', keystone:'Keystone'};
  const collectors = Array.isArray(device.configured_collectors) ? device.configured_collectors : [];
  return collectors.map(name => names[name]).filter(Boolean).join(' / ') + (collectors.some(name => names[name]) ? ' 采集客户端' : '采集客户端');
}

function globalDeviceCardMarkup(device){
  const type = device?.client_type === 'virtual' ? 'virtual' : 'physical';
  const view = buildViewModel({servers: [device]}, device?.device_id);
  const label = deviceDisplayName(device);
  const status = normalizedDeviceStatus(device);
  const rings = type === 'physical' && view.host
    ? `<div class="global-resource-rings">${resourceRing(view.resources.cpuPercent, 'CPU')}${resourceRing(view.resources.memoryPercent, '内存')}${resourceRing(view.resources.diskPercent, '硬盘')}</div>`
    : '';
  const icon = type === 'virtual' ? '◉' : '▣';
  return `<article class="global-device-card" role="button" tabindex="0" data-device-id="${escapeHtml(device.device_id)}" aria-label="打开 ${escapeHtml(label)}">
    <div class="global-device-card-head"><span class="global-device-icon" aria-hidden="true">${icon}</span><strong title="${escapeHtml(label)}">${escapeHtml(label)}</strong><span class="device-status ${statusTone(status)}"><i class="status-light ${statusTone(status)}" aria-hidden="true"></i>${escapeHtml(statusText(status))}</span></div>
    <span class="global-client-kind">${escapeHtml(clientFunctionName(device))}</span>
    ${rings}${globalComponentRows(device)}
  </article>`;
}

function tokensOverviewMarkup(state, error = null){
  if(error){
    const message = error === 'module_discovery_unavailable'
      ? '模块状态暂不可用'
      : 'Tokens 缓存暂不可用';
    return `<h2>Tokens.ci</h2><div class="tokens-summary-metrics"><div class="tokens-summary-metric tokens-overview-state"><span>采集状态</span><strong>${message}</strong><small>暂不显示旧快照；请稍后重试。</small></div></div><span class="section-meta">查看详情 →</span>`;
  }
  const collector = safeObject(state?.collector);
  const snapshot = safeObject(state?.last_good_snapshot);
  const daily = Array.isArray(snapshot.daily_records) ? snapshot.daily_records : [];
  const end = safeObject(safeObject(snapshot.upstream_ranges).chart_range).end;
  const today = daily.find(item => item?.date === end)?.usage;
  const totals = safeObject(snapshot.totals);
  const display = safeObject(state?.display_options);
  const costs = display.show_cost_estimates !== false;
  const rank = display.show_rank !== false;
  const status = tokensStatusText(state);
  const statusTime = collector.last_success_at ? formatDateTime(collector.last_success_at) : '';
  const stale = (collector.status === 'stale' || snapshot.upstream_is_stale === true) && collector.status !== 'stale';
  const statusSummary = `${status}${stale ? ' · 已过期' : ''}${statusTime && statusTime !== '-' ? `（最近成功：${statusTime}）` : ''}`;
  return `<h2>Tokens.ci</h2><div class="tokens-summary-metrics">
    <div class="tokens-summary-metric"><span>账号</span><strong>${escapeHtml(textOrDash(snapshot.account?.username))}</strong></div>
    <div class="tokens-summary-metric"><span>今日 Tokens</span><strong title="${escapeHtml(tokensInteger(today?.total_tokens))}">${escapeHtml(tokensCompactCount(today?.total_tokens))}</strong></div>
    <div class="tokens-summary-metric"><span>累计 Tokens</span><strong title="${escapeHtml(tokensInteger(totals.total_tokens))}">${escapeHtml(tokensCompactCount(totals.total_tokens))}</strong></div>
    ${costs ? `<div class="tokens-summary-metric"><span>累计费用估算</span><strong>${escapeHtml(tokensCost(totals.estimated_cost))}</strong></div>` : ''}
    ${rank ? `<div class="tokens-summary-metric"><span>排名</span><strong>${escapeHtml(tokensInteger(snapshot.account?.rank))}</strong></div>` : ''}
    <div class="tokens-summary-metric tokens-overview-state"><span>采集状态</span><strong>${escapeHtml(statusSummary)}</strong></div>
  </div><span class="section-meta">查看详情 →</span>`;
}
function renderGlobalOverview(devices){
  const physical = devices.filter(device => device?.client_type !== 'virtual');
  const virtual = devices.filter(device => device?.client_type === 'virtual');
  byId('globalPhysicalDevices').hidden = physical.length === 0;
  byId('globalVirtualDevices').hidden = virtual.length === 0;
  byId('globalPhysicalCards').innerHTML = physical.map(globalDeviceCardMarkup).join('');
  byId('globalVirtualCards').innerHTML = virtual.map(globalDeviceCardMarkup).join('');
  byId('globalDevicesEmpty').hidden = devices.length > 0;
  const moduleStatus = byId('globalModuleStatus');
  if(moduleStatus){
    moduleStatus.hidden = dashboardState.globalModulesStatus !== 'unavailable';
    moduleStatus.textContent = dashboardState.globalModulesStatus === 'unavailable'
      ? '全局模块状态暂时无法读取；这不等同于 Tokens.ci 已禁用。恢复连接后会自动重新检查。'
      : '';
  }
  const tokens = byId('globalTokensSummary');
  tokens.hidden = true;
  tokens.innerHTML = '';
}

function renderHardware(view){
  if(document.documentElement.classList.contains('orbit-embedded-physical')){
    byId('hardwareHealth').replaceChildren();
    return;
  }
  const hardware = view.hardware;
  const docker = view.docker;
  const physicalDisks = physicalDisksForView(hardware);
  const ioDisk = diskIoCandidate(physicalDisks);
  const powerOnDisk = maxDiskBy(physicalDisks, diskPowerOnHours);
  const hottestDisk = maxDiskBy(physicalDisks, diskTemperatureC);
  const hottestCpuSensor = maximumTemperature(temperatureSensorEntries(hardware));
  const readWrite = ioDisk
    ? `${formatBytes(diskWrittenBytes(ioDisk))} / ${formatBytes(diskReadBytes(ioDisk))}`
    : '-';
  const powerOnHours = powerOnDisk ? diskPowerOnHours(powerOnDisk) : null;
  const powerOnDays = approximateDays(powerOnHours);
  const uptime = uptimeHoursMetric(view.host.uptime_seconds);
  byId('hardwareHealth').innerHTML = `
    <article class="health-card"><h2>硬盘 SMART 状态</h2><div class="health-value single-line-value" data-fit-single-line="hardware-home">${smartHomeMarkup(physicalDisks, hardware)}</div></article>
    <article class="health-card"><h2>硬盘写入/读取量</h2><div class="health-value power-on-value single-line-value" data-fit-single-line="hardware-home" title="${escapeHtml(ioDisk ? `${readWrite} (${diskName(ioDisk)})` : readWrite)}">${escapeHtml(readWrite)}${parenthesizedMeta(ioDisk ? diskName(ioDisk) : null)}</div></article>
    <article class="health-card"><h2>硬盘通电时间</h2><div class="health-value power-on-value single-line-value" data-fit-single-line="hardware-home" title="${escapeHtml(powerOnDisk ? `${formatInteger(powerOnHours)} h (约${formatInteger(powerOnDays)}天，${diskName(powerOnDisk)})` : '-')}">${powerOnHours === null ? '-' : `${formatInteger(powerOnHours)} h <span class="power-on-days">(约${formatInteger(powerOnDays)}天，${escapeHtml(diskName(powerOnDisk))})</span>`}</div></article>
    <article class="health-card"><h2>CPU温度</h2><div class="health-value power-on-value single-line-value" data-fit-single-line="hardware-home">${hottestCpuSensor === null ? '-' : `${escapeHtml(formatCelsius(hottestCpuSensor.value))}${parenthesizedMeta(hottestCpuSensor.label)}`}</div></article>
    <article class="health-card"><h2>硬盘温度</h2><div class="health-value power-on-value single-line-value" data-fit-single-line="hardware-home">${hottestDisk === null ? '-' : `${escapeHtml(formatCelsius(diskTemperatureC(hottestDisk)))}${parenthesizedMeta(diskName(hottestDisk))}`}</div></article>
    <article class="health-card"><h2>运行中/容器总数</h2><div class="health-value">${escapeHtml(formatPair(docker.running, docker.total))}</div></article>
    <article class="health-card"><h2>Lucky运行状态/版本</h2><div class="health-value power-on-value">${escapeHtml(statusText(view.lucky.status))}<span class="power-on-days">(${escapeHtml(textOrDash(view.lucky.version?.current))})</span></div></article>
    <article class="health-card"><h2>EasyTier运行状态/版本</h2><div class="health-value power-on-value">${escapeHtml(statusText(view.easytier.status))}<span class="power-on-days">(${escapeHtml(textOrDash(view.easytier.node?.version))})</span></div></article>
    <article class="health-card"><h2>系统已运行时间</h2><div class="health-value power-on-value">${uptime === null ? '-' : `${formatInteger(uptime.hours)} h <span class="power-on-days">(约${uptime.days}天)</span>`}</div></article>
    <article class="health-card"><h2>操作系统版本</h2><div class="health-value health-text" title="${escapeHtml(conciseOsVersion(view.host, view.hardware))}">${escapeHtml(conciseOsVersion(view.host, view.hardware))}</div></article>`;
  requestAnimationFrame(fitOverviewSingleLineValues);
}

function filesystemBackingDisks(filesystem){
  const ids = Array.isArray(filesystem?.backing_disk_ids)
    ? filesystem.backing_disk_ids.map(value => deviceShortName(value)).filter(value => value !== '-')
    : [];
  if(!ids.length) return {text: '-', title: '-'};
  return {
    text: ids.length === 1 ? ids[0] : `${ids.length} 块磁盘`,
    title: ids.join(' / ')
  };
}

function filesystemUsage(filesystem){
  const used = valueAt(filesystem, ['used_bytes']);
  const total = valueAt(filesystem, ['total_bytes', 'capacity_bytes']);
  if(used === null && total === null) return '-';
  return `${formatBytes(used)} / ${formatBytes(total)}`;
}

function cpuDetailsForView(hardware){
  return safeObject(hardware?.cpu_details);
}

function memoryDetailsForView(hardware){
  return safeObject(hardware?.memory_details);
}

function formatMHz(value){
  const number = finiteNumber(value);
  if(number === null) return '-';
  return `${Number.isInteger(number) ? number : number.toFixed(1)} MHz`;
}

function cpuLogicalProcessorText(cpu){
  const logical = finiteNumber(cpu.logical_cpus);
  const sockets = finiteNumber(cpu.sockets);
  const coresPerSocket = finiteNumber(cpu.cores_per_socket);
  const threadsPerCore = finiteNumber(cpu.threads_per_core);
  if(logical === null && sockets === null && coresPerSocket === null && threadsPerCore === null) return '-';
  const cores = sockets !== null && coresPerSocket !== null ? sockets * coresPerSocket : null;
  const threads = logical ?? (cores !== null && threadsPerCore !== null ? cores * threadsPerCore : null);
  const parts = [
    sockets === null ? null : `${formatInteger(sockets)} 插槽`,
    cores === null ? null : `${formatInteger(cores)} 核心`,
    threads === null ? null : `${formatInteger(threads)} 线程`
  ].filter(Boolean);
  const topology = parts.length ? `（${parts.join(' / ')}）` : '';
  return logical === null ? (parts.join(' / ') || '-') : `${formatInteger(logical)}${topology}`;
}

function memoryUsedPercent(memory){
  return percentage(memory?.used_bytes, memory?.total_bytes);
}

function hardwareUsageMarkup(label, value){
  const number = finiteNumber(value);
  return `<article class="hardware-usage-item"><strong>${escapeHtml(label)}</strong>${resourceBar(number, label)}</article>`;
}

function cpuInstructionDetailRow(value){
  return `<div class="detail-row hardware-cpu-instruction-row"><dt>指令集</dt><dd class="wrap-value">${escapeHtml(textOrDash(value))}</dd></div>`;
}

function diskPowerOnText(disk){
  const hours = diskPowerOnHours(disk);
  if(hours === null) return '-';
  return `${formatInteger(hours)} h (约${(hours / 24).toFixed(2)}天)`;
}

function renderPhysicalDiskRows(hardware){
  const physicalDisks = physicalDisksForView(hardware);
  if(!physicalDisks.length) return '<tr><td colspan="6" class="table-empty">暂无可显示的物理磁盘数据</td></tr>';
  return physicalDisks.map(disk => {
    const device = textOrDash(disk.device || disk.id);
    const model = textOrDash(disk.model);
    return `<tr><td class="mono">${escapeHtml(device)}</td><td class="wide-cell" title="${escapeHtml(model)}">${escapeHtml(model)}</td><td>${escapeHtml(formatBytes(valueAt(disk, ['capacity_bytes', 'size_bytes'])))}</td><td>${escapeHtml(formatCelsius(diskTemperatureC(disk)))}</td><td>${diskSmartMarkup(disk)}</td><td>${escapeHtml(diskPowerOnText(disk))}</td></tr>`;
  }).join('');
}

function renderFilesystemDetails(hardware){
  const filesystems = dataFilesystemItemsForView(hardware);
  if(!filesystems.length) return '<tr><td colspan="7" class="table-empty">暂无可显示的卷或文件系统数据</td></tr>';
  return filesystems.map(filesystem => {
    const usage = valueAt(filesystem, ['usage_percent', 'used_percent']);
    const status = filesystem?.collection_status;
    const backing = filesystemBackingDisks(filesystem);
    return `<tr><td class="mono">${escapeHtml(textOrDash(filesystem.mountpoint))}</td><td class="wide-cell mono" title="${escapeHtml(textOrDash(filesystem.source))}">${escapeHtml(textOrDash(filesystem.source))}</td><td>${escapeHtml(textOrDash(filesystem.fs_type || filesystem.filesystem_type))}</td><td title="${escapeHtml(backing.title)}">${escapeHtml(backing.text)}</td><td>${escapeHtml(filesystemUsage(filesystem))}</td><td class="table-usage">${resourceBar(usage, '文件系统使用率')}</td><td>${status === null || status === undefined || status === '' ? '-' : badge(status)}</td></tr>`;
  }).join('');
}

function renderHardwareDetails(view){
  const hardware = view.hardware;
  const cpu = cpuDetailsForView(hardware);
  const cpuUsage = safeObject(cpu.usage);
  const memory = memoryDetailsForView(hardware);
  const identity = safeObject(hardware.system_identity);
  const system = Object.keys(identity).length ? identity : safeObject(hardware.system);
  const prettyName = textOrDash(system.pretty_name || view.host.os);
  const cpuInfo = [
    ['架构', textOrDash(cpu.architecture)],
    ['频率（最低 / 最高）', `${formatMHz(cpu.min_mhz)} / ${formatMHz(cpu.max_mhz)}`],
    ['逻辑处理器', cpuLogicalProcessorText(cpu)],
    ['当前频率', formatMHz(cpu.current_mhz)]
  ];
  byId('hardwareCpuInfo').innerHTML = cpuInfo
    .map(([label, value]) => detailRow(label, escapeHtml(value), 'wrap-value'))
    .concat(cpuInstructionDetailRow(cpu.instruction_sets)).join('');

  const usageItems = [
    ['总使用率', cpuUsage.total_percent], ['I/O 等待', cpuUsage.iowait_percent],
    ['用户态', cpuUsage.user_percent], ['内核态', cpuUsage.system_percent]
  ].filter(([, value]) => finiteNumber(value) !== null);
  byId('hardwareCpuUsageMeta').textContent = usageItems.length ? '短时采样' : '数据不可用';
  byId('hardwareCpuUsage').innerHTML = usageItems.length
    ? usageItems.map(([label, value]) => hardwareUsageMarkup(label, value)).join('')
    : '<div class="table-empty">暂无可显示的 CPU 使用率数据</div>';
  const memoryRows = [
    ['物理内存已用 / 可用 / 总量', finiteNumber(memory.used_bytes) === null && finiteNumber(memory.available_bytes) === null && finiteNumber(memory.total_bytes) === null ? '-' : `${formatBytes(memory.used_bytes)} / ${formatBytes(memory.available_bytes)} / ${formatBytes(memory.total_bytes)} (${formatPercentage(memoryUsedPercent(memory))})`],
    ['活动 / 非活动', `${formatBytes(memory.active_bytes)} / ${formatBytes(memory.inactive_bytes)}`],
    ['可回收 Slab', formatBytes(memory.reclaimable_bytes)],
    ['Swap 内存已用 / 可用 / 总量', finiteNumber(memory.swap_used_bytes) === null && finiteNumber(memory.swap_free_bytes) === null && finiteNumber(memory.swap_total_bytes) === null ? '-' : `${formatBytes(memory.swap_used_bytes)} / ${formatBytes(memory.swap_free_bytes)} / ${formatBytes(memory.swap_total_bytes)} (${formatPercentage(percentage(memory.swap_used_bytes, memory.swap_total_bytes))})`],
    ['Buffers', formatBytes(memory.buffers_bytes)],
    ['Slab', formatBytes(memory.slab_bytes)],
    ['空闲内存', formatBytes(memory.free_bytes)],
    ['页面缓存', formatBytes(memory.cached_bytes)],
    ['Swap Cache', formatBytes(memory.swap_cached_bytes)],
    ['Dirty / Writeback', `${formatBytes(memory.dirty_bytes)} / ${formatBytes(memory.writeback_bytes)}`]
  ];
  const memoryPlaceholders = Array.from({length: Math.max(0, 12 - memoryRows.length)}, () => '<div class="hardware-memory-placeholder" aria-hidden="true"></div>');
  byId('hardwareMemoryInfo').innerHTML = memoryRows
    .map(([label, value]) => detailRow(label, escapeHtml(value), 'memory-value'))
    .concat(memoryPlaceholders).join('');

  byId('hardwareSystemInfo').innerHTML = [
    ['操作系统版本', prettyName],
    ['架构', textOrDash(system.architecture || hardware.architecture)],
    ['内核', textOrDash(system.kernel_release || hardware.kernel_release)]
  ].map(([label, value]) => detailRow(label, escapeHtml(value), 'wrap-value')).join('');

  byId('hardwareDisksBody').innerHTML = renderPhysicalDiskRows(hardware);
  byId('hardwareFilesystemsBody').innerHTML = renderFilesystemDetails(hardware);
}

function renderLuckyTables(view){
	const lucky = view.lucky;
	const ddns = safeObject(lucky.dynamic_dns);
	const records = Array.isArray(ddns.records) ? ddns.records : [];
	const web = safeObject(lucky.web_services);
	const services = Array.isArray(web.services) ? web.services : [];
	const forwards = safeObject(lucky.port_forwards);
	const rules = Array.isArray(forwards.rules) ? forwards.rules : [];
	const configRows = records.length ? records : (services.length || rules.length ? [{}] : []);
	const ports = [...new Set(services.map(item => Number(item.listen_port)).filter(Number.isFinite))].sort((left, right) => left - right);
	const connections = sumLuckyValues(services, 'connection_count');
	const enabledSubrules = sumLuckyValues(services, 'enabled_subrules');
	const totalSubrules = sumLuckyValues(services, 'total_subrules');
	byId('luckyConfigBody').innerHTML = configRows.length ? configRows.map(item => `<tr><td class="strong-cell">${escapeHtml(textOrDash(item.provider))}</td><td>${escapeHtml(textOrDash(item.address_method))}</td><td>${escapeHtml(luckyChangeStatus(item.local_record_change_status))}</td><td class="lucky-sync-cell"><span>${escapeHtml(formatDateTime(item.last_update_at))}</span><span>${escapeHtml(formatDateTime(item.next_sync_at))}</span></td><td>${escapeHtml(formatLuckyCount(item.updated_records, item.total_records))}</td><td>${escapeHtml(ports.length ? ports.join('、') : '-')}</td><td>${escapeHtml(formatInteger(connections))}</td><td>${escapeHtml(formatLuckyCount(enabledSubrules, totalSubrules))}</td><td>${escapeHtml(formatLuckyCount(forwards.enabled, forwards.total))}</td></tr>`).join('') : '<tr><td colspan="9" class="table-empty">暂无配置信息</td></tr>';

	const certs = safeObject(lucky.certificates);
	const items = Array.isArray(certs.items) ? certs.items : [];
	byId('luckyCertificateBody').innerHTML = items.length ? items.map(item => `<tr><td class="strong-cell">${escapeHtml(textOrDash(item.display_name))}</td><td class="bounded-cell">${escapeHtml(textOrDash(item.issuer))}</td><td>${escapeHtml(formatDateTime(item.not_before))}</td><td>${escapeHtml(formatDateTime(item.not_after))}</td><td>${escapeHtml(formatInteger(item.remaining_days))}</td><td>${escapeHtml(item.auto_renew === null || item.auto_renew === undefined ? '-' : item.auto_renew ? '是' : '否')}</td><td>${badge(item.status)}</td></tr>`).join('') : '<tr><td colspan="7" class="table-empty">暂无证书数据</td></tr>';
}

function luckyChangeStatus(value){
	const normalized = String(value ?? '').trim().toLowerCase();
	if(normalized === 'changed' || normalized === 'true') return '已变化';
	if(normalized === 'unchanged' || normalized === 'false') return '无变化';
	return textOrDash(value);
}

function formatLuckyCount(current, total){
	if((current === null || current === undefined) && (total === null || total === undefined)) return '-';
	return `${formatInteger(current)} / ${formatInteger(total)}`;
}

function sumLuckyValues(items, field){
	const values = items.map(item => item?.[field]).filter(value => value !== null && value !== undefined).map(Number).filter(value => Number.isFinite(value) && value >= 0);
	return values.length ? values.reduce((sum, value) => sum + value, 0) : null;
}

function luckyServiceSummaryItems(lucky){
	const normalized = safeObject(lucky);
	if(normalized.status === 'not_configured'){
		return [['进程状态', '未配置'], ['API 可用性', '未配置'], ['API 错误', '-']];
	}
	const service = safeObject(normalized.service);
	const serviceError = safeObject(service.error);
	const apiError = serviceError.http_status
		? `HTTP ${serviceError.http_status}`
		: textOrDash(serviceError.code || serviceError.message);
	return [
		['进程状态', service.process_running === null || service.process_running === undefined ? '未知' : service.process_running ? '运行中' : '未运行'],
		['API 可用性', service.api_reachable ? '可用' : '不可用'],
		['API 错误', service.api_reachable ? '-' : apiError]
	];
}

function renderLucky(view){
	byId('luckyServiceSummary').innerHTML = luckyServiceSummaryItems(view.lucky)
		.map(([label, value]) => detailRow(label, escapeHtml(value), 'wrap-value')).join('');
	renderLuckyTables(view);
}

function ipv6UdpDirectText(peers, peerListAvailable){
	if(!peerListAvailable) return '数据不可用';
	return peers.ipv6_udp_direct === null || peers.ipv6_udp_direct === undefined
		? '未观察到'
		: peers.ipv6_udp_direct ? '是' : '否';
}

function renderEasyTier(view){
	const easytier = view.easytier;
	const node = safeObject(easytier.node);
	const peers = safeObject(easytier.peers);
	const routes = safeObject(easytier.routes);
	const connectors = safeObject(easytier.connectors);
	const traffic = safeObject(easytier.traffic);
	const commands = safeObject(easytier.command_status);
	const commandAvailable = name => easytierCommandAvailable(easytier, name);
	const tcpListenerText = commandAvailable('node_info') || commandAvailable('stats_show')
		? booleanText(connectors.tcp_listener_available)
		: '数据不可用';
	const tcpConnectorText = commandAvailable('connector_list')
		? booleanText(connectors.tcp_configured)
		: '数据不可用';
	const tcpActiveText = commandAvailable('connector_list')
		? booleanText(connectors.tcp_active)
		: '数据不可用';
	const trafficText = commandAvailable('stats_show')
		? `${formatBytes(traffic.bytes_rx)} / ${formatBytes(traffic.bytes_tx)} / ${formatBytes(traffic.bytes_forwarded)}`
		: '数据不可用';
	const boundedCountText = (value, displayed, truncated) => {
		const total = finiteNumber(value);
		const shown = finiteNumber(displayed);
		return total === null ? '—' : truncated === true && shown !== null ? `${formatInteger(total)}（显示 ${formatInteger(shown)}）` : formatInteger(total);
	};
	const peerSummary = !commandAvailable('peer_list')
		? '数据不可用'
		: peers.total === 0
		? '0（直连：— / 中继：— / 未知：—）'
		: `${formatInteger(peers.total)}（直连：${formatInteger(peers.direct)} / 中继：${formatInteger(peers.relay)} / 未知：${formatInteger(peers.unknown_path)}）`;
	const details = [
		['网络', escapeHtml(textOrDash(node.network_name))],
		['Overlay IPv4', escapeHtml(textOrDash(node.overlay_ipv4))],
		['节点状态', badge(node.state)],
		['版本兼容性', escapeHtml(easyTierCompatibilityText(node.schema_compatibility))],
		['远端节点', escapeHtml(peerSummary)],
		['IPv6 UDP Direct', escapeHtml(ipv6UdpDirectText(peers, commandAvailable('peer_list')))],
		['路由数', escapeHtml(commandAvailable('route_list') ? boundedCountText(routes.total, routes.displayed_total, routes.truncated) : '数据不可用')],
		['TCP Listener / Connector / Active', escapeHtml(`${tcpListenerText} / ${tcpConnectorText} / ${tcpActiveText}`)],
		['接收 / 发送 / 转发', escapeHtml(trafficText)]
	];
	byId('easytierSummary').innerHTML = details.map(([label, value]) => detailRow(label, value)).join('');
	byId('easytierMeta').textContent = `更新时间：${formatDateTime(easytier.updated_at)}${easytier.error ? ` · ${textOrDash(easytier.error.message || easytier.error.code)}` : ''}`;
	const expectation = safeObject(view.easytierExpectation);
	const expected = safeObject(expectation.expected);
	const observed = safeObject(expectation.observed);
	const expectationRows = expectation.configured === true ? [
		['Network', textOrDash(expected.network_name), textOrDash(observed.network_name)],
		['Overlay IP', textOrDash(expected.overlay_ipv4), textOrDash(observed.overlay_ipv4)],
		['Proxy CIDRs', listText(expected.proxy_cidrs), listText(observed.proxy_cidrs)],
		['Administrative Role', textOrDash(expected.administrative_role), textOrDash(observed.administrative_role)]
	] : [['EasyTier expectation', '未配置', '—']];
	byId('easytierExpectationBody').innerHTML = expectationRows.map(([label, expectedValue, observedValue], index) => `<tr><td class="strong-cell">${escapeHtml(label)}</td><td>${escapeHtml(expectedValue)}</td><td>${escapeHtml(observedValue)}</td>${index === 0 ? `<td rowspan="${expectationRows.length}">${expectationBadge(expectation.result || 'not_configured')}</td>` : ''}</tr>`).join('');
	const peerItems = Array.isArray(peers.items) ? peers.items : [];
	const peerRows = peerItems.map(peer => `<tr><td>${escapeHtml(textOrDash(peer.hostname || peer.peer_id))}</td><td>${escapeHtml(textOrDash(peer.overlay_ipv4))}</td><td>${escapeHtml(easyTierPathText(peer.path_state))}</td><td>${escapeHtml(listText(peer.established_tunnels))}</td><td>${escapeHtml(textOrDash(peer.address_family))}</td><td>${escapeHtml(formatLatency(peer.latency_ms))}</td><td>${escapeHtml(formatLoss(peer.loss_rate))}</td><td>${escapeHtml(textOrDash(peer.rx_display || formatBytes(peer.rx_bytes)))}</td><td>${escapeHtml(textOrDash(peer.tx_display || formatBytes(peer.tx_bytes)))}</td><td>${escapeHtml(textOrDash(peer.version))}</td></tr>`);
	byId('easytierPeersBody').innerHTML = !commandAvailable('peer_list') ? '<tr><td colspan="10" class="table-empty">节点数据当前不可用。</td></tr>' : peerRows.length ? `${peers.truncated === true ? `<tr><td colspan="10" class="table-empty">观察到 ${escapeHtml(boundedCountText(peers.total, peers.displayed_total, true))} 个远端节点；其余明细未显示。</td></tr>` : ''}${peerRows.join('')}` : '<tr><td colspan="10" class="table-empty">当前未观察到 EasyTier 节点。</td></tr>';
	const routeItems = Array.isArray(routes.items) ? routes.items : [];
	const routeRows = routeItems.map(route => `<tr><td>${escapeHtml(route.is_local ? '本地' : textOrDash(route.hostname || route.peer_id))}</td><td>${escapeHtml(textOrDash(route.overlay_ipv4))}</td><td>${escapeHtml(listText(route.proxy_cidrs))}</td><td class="mono">${escapeHtml(textOrDash(route.next_hop_peer_id))}</td><td>${escapeHtml(easyTierPathText(route.path_state))}</td><td>${escapeHtml(formatLatency(route.path_latency_ms))}</td><td>${escapeHtml(formatInteger(route.cost))}</td></tr>`);
	byId('easytierRoutesBody').innerHTML = !commandAvailable('route_list') ? '<tr><td colspan="7" class="table-empty">路由数据当前不可用。</td></tr>' : routeRows.length ? `${routes.truncated === true ? `<tr><td colspan="7" class="table-empty">观察到 ${escapeHtml(boundedCountText(routes.total, routes.displayed_total, true))} 条路由；其余明细未显示。</td></tr>` : ''}${routeRows.join('')}` : '<tr><td colspan="7" class="table-empty">当前未观察到 EasyTier 路由。</td></tr>';
	const connectorItems = Array.isArray(connectors.items) ? connectors.items : [];
	const connectorRows = connectorItems.map(connector => `<tr><td>${escapeHtml(textOrDash(connector.transport))}</td><td>${escapeHtml(textOrDash(connector.endpoint || connector.url))}</td><td>${badge(connector.status)}</td></tr>`);
	byId('easytierConnectorsBody').innerHTML = !commandAvailable('connector_list') ? '<tr><td colspan="3" class="table-empty">连接器数据当前不可用。</td></tr>' : connectorRows.length ? `${connectors.truncated === true ? `<tr><td colspan="3" class="table-empty">观察到 ${escapeHtml(boundedCountText(connectors.total, connectors.displayed_total, true))} 个连接器；其余明细未显示。</td></tr>` : ''}${connectorRows.join('')}` : '<tr><td colspan="3" class="table-empty">未配置出站连接器。</td></tr>';
}

function listText(value){ return Array.isArray(value) && value.length ? value.map(textOrDash).join('、') : '-'; }
function easyTierPathText(value){ return ({direct: '直连', relayed: '中继', unknown: '未观察到'})[String(value || '').toLowerCase()] || '-'; }
function easyTierCompatibilityText(value){ return ({supported: '支持', unsupported: '不支持', unknown: '未知'})[String(value || '').toLowerCase()] || '未知'; }
function formatLatency(value){ const number = finiteNumber(value); return number === null ? '-' : `${number.toFixed(1)} ms`; }
function formatLoss(value){ const number = finiteNumber(value); return number === null ? '-' : `${number.toFixed(2)}%`; }


function unifiSystemValues(unifi){
  const system = safeObject(unifi.system);
  const memory = safeObject(system.memory);
  const load = safeObject(system.load_average);
  const cpu = finiteNumber(system.cpu_usage_percent);
  const memoryPercent = finiteNumber(memory.used_percent);
  const loadValues = [load.one_minute, load.five_minutes, load.fifteen_minutes]
    .map(value => finiteNumber(value) === null ? null : finiteNumber(value));
  const loadText = loadValues.map(value => value === null ? '-' : value.toFixed(2)).join(' / ');
  return {
    system,
    memory,
    cpu,
    memoryPercent,
    loadValues,
    loadText,
    cpuText: cpu === null ? '-' : formatPercentage(cpu),
    memoryText: finiteNumber(memory.used_bytes) === null || finiteNumber(memory.total_bytes) === null
      ? '-'
      : `${formatBytes(memory.used_bytes)} / ${formatBytes(memory.total_bytes)}`,
    memorySource: memory.available_source === 'fallback_memfree_buffers_cached'
      ? '（可用内存回退估算）' : ''
  };
}

function unifiSystemRows(unifi){
  const values = unifiSystemValues(unifi);
  const {system, memory, cpu, cpuText, memoryText, memorySource, loadText} = values;
  return [
    ['CPU 使用率', resourceBar(cpu, 'UniFi CPU 使用率')],
    ['CPU 温度', escapeHtml(formatCelsius(system.cpu_temperature_c))],
    ['内存已用 / 总量', `${escapeHtml(memoryText)}${memorySource ? `<span class="health-inline-meta">${escapeHtml(memorySource)}</span>` : ''}`],
    ['内存使用率', values.memoryPercent === null ? '-' : resourceBar(values.memoryPercent, 'UniFi 内存使用率')],
    ['运行时间', escapeHtml(formatUptime(system.uptime_seconds))],
    ['负载 (1 / 5 / 15m)', escapeHtml(loadText)]
  ];
}

function unifiCpuModel(unifi){
  const system = safeObject(unifi?.system);
  const candidate = system.cpu_model ?? system.processor_model ?? unifi?.cpu_model;
  const model = textOrDash(candidate);
  return model === '-' ? 'CPU 型号未提供' : model;
}

function unifiDeviceIdentityLabel(value){
  const label = textOrDash(value);
  const normalized = label.toLowerCase().replace(/\s+/g, ' ').trim();
  if(['unifi dream machine pro se', 'unifi dream machine se', 'udm-se', 'udm se', 'udmprose'].includes(normalized)){
    return 'UniFi Dream Machine SE';
  }
  return label;
}

function unifiActualDeviceName(value){
  if(typeof value !== 'string') return null;
  const name = value.trim();
  return name || null;
}

function unifiSystemCards(unifi){
  const values = unifiSystemValues(unifi);
  const {system, cpu, memoryPercent, loadText, cpuText, memoryText} = values;
  const hasSystem = Object.keys(system).length > 0;
  if(!hasSystem) return '<div class="table-empty">暂无可显示的 UniFi 遥测。</div>';
  const api = safeObject(unifi?.api);
  const telemetry = safeObject(api.telemetry);
  const identity = safeObject(telemetry.identity);
  const controller = safeObject(telemetry.controller);
  const clients = safeObject(telemetry.clients);
  const networks = safeObject(telemetry.networks);
  const deviceModel = unifiDeviceIdentityLabel(identity.model);
  const observedDeviceName = unifiActualDeviceName(identity.display_name)
    || unifiActualDeviceName(identity.name);
  const deviceName = observedDeviceName || '设备名称未观测';
  const deviceNameTitle = observedDeviceName || '设备名称未观测';
  const deviceStatus = identity.status ? statusText(identity.status) : '-';
  const deviceVersion = textOrDash(identity.firmware);
  const appStatus = controller.state ? statusText(controller.state) : '-';
  const appVersion = textOrDash(controller.application_version);
  const connectedClientParts = [clients.total, clients.wired, clients.wireless].map(formatInteger);
  const connectedClientText = `${connectedClientParts[0]} (${connectedClientParts[1]} / ${connectedClientParts[2]})`;
  const networkSummary = [networks.total, networks.vlan].map(formatInteger).join(' / ');
  const uptime = formatUptimeHours(system.uptime_seconds);
  const model = unifiCpuModel(unifi);
  const memoryValue = memoryText === '-' ? '内存数据不可用' : memoryText;
  const secondary = value => `<div class="card-mini-meta">${escapeHtml(value)}</div>`;
  const version = value => value === '-' ? '' : ` <span class="unifi-status-version">(${escapeHtml(value)})</span>`;
  return `<div class="unifi-system-cards overview-grid" aria-label="UniFi 摘要">
    <article class="summary-card metric-card unifi-device-card">
      <h2>设备名称/型号</h2>
      <div class="card-value" data-fit-single-line="unifi-device-name" title="${escapeHtml(deviceNameTitle)}">${escapeHtml(deviceName)}</div>
      <div class="card-subvalue" title="${escapeHtml(deviceModel)}">${escapeHtml(deviceModel)}</div>
    </article>
    <article class="summary-card resource-card">
      <h2>CPU</h2>
      <div class="card-detail resource-value unifi-primary-value" data-fit-single-line="unifi-primary-value" title="${escapeHtml(model)}">${escapeHtml(model)}</div>
      ${resourceBar(cpu, 'UniFi CPU 使用率')}
    </article>
    <article class="summary-card resource-card">
      <h2>内存</h2>
      <div class="card-detail resource-value unifi-memory-detail" title="${escapeHtml(memoryValue)}">${escapeHtml(memoryValue)}</div>
      ${memoryPercent === null ? '<div class="card-value unifi-card-unavailable">数据不可用</div>' : resourceBar(memoryPercent, 'UniFi 内存使用率')}
    </article>
    <article class="summary-card metric-card unifi-load-card">
      <h2>负载</h2>
      <div class="card-value" data-fit-single-line="unifi-load" title="${escapeHtml(loadText)}">${escapeHtml(loadText)}</div>
      ${secondary('1m / 5m / 15m')}
    </article>
    <article class="summary-card metric-card unifi-client-card">
      <h2>连接客户端</h2>
      <div class="card-value" data-fit-single-line="unifi-client-counts" title="${escapeHtml(connectedClientText)}">${escapeHtml(connectedClientText)}</div>
      ${secondary('总数 (有线 / 无线)')}
    </article>
    <article class="summary-card metric-card">
      <h2>CPU 温度</h2>
      <div class="card-value unifi-primary-value" data-fit-single-line="unifi-primary-value">${escapeHtml(formatCelsius(system.cpu_temperature_c))}</div>
    </article>
    <article class="summary-card metric-card">
      <h2>运行时间</h2>
      <div class="card-value unifi-uptime-value">${escapeHtml(uptime.split(' (')[0])}${uptime.includes(' (') ? ` <span class="power-on-days">(${escapeHtml(uptime.split(' (')[1].replace(/\)$/, ''))})</span>` : ''}</div>
    </article>
    <article class="summary-card metric-card unifi-status-card">
      <h2>控制器状态 (版本)</h2>
      <div class="card-value">${escapeHtml(deviceStatus)}${version(deviceVersion)}</div>
    </article>
    <article class="summary-card metric-card unifi-status-card">
      <h2>网络应用状态 (版本)</h2>
      <div class="card-value">${escapeHtml(appStatus)}${version(appVersion)}</div>
    </article>
    <article class="summary-card metric-card unifi-network-card">
      <h2>网络摘要</h2>
      <div class="card-value" data-fit-single-line="unifi-network-summary">${escapeHtml(networkSummary)} <span class="card-mini-meta">(网络 / VLAN)</span></div>
    </article>
  </div>`;
}

function unifiFanRows(unifi){
  const fans = Array.isArray(unifi.fans) ? unifi.fans : [];
  if(!fans.length) return '<tr><td colspan="4" class="table-empty">暂无可显示的风扇观测。</td></tr>';
  return fans.map(fan => {
    const rpm = finiteNumber(fan.rpm);
    const rpmText = rpm === null ? '—' : `${formatInteger(rpm)} RPM`;
    return `<tr><td class="strong-cell mono">${escapeHtml(textOrDash(fan.id))}</td><td>${escapeHtml(unifiPresenceText(fan.present))}</td><td>${escapeHtml(rpmText)}</td><td>${fan.error ? escapeHtml(unifiErrorText({error: fan.error})) : '无'}</td></tr>`;
  }).join('');
}

function unifiPowerProfile(unifi){
  return safeObject(unifi?.power);
}

function unifiPowerSectionVisible(unifi){
  const powerProfile = unifiPowerProfile(unifi);
  const supplies = Array.isArray(unifi?.power_supplies) ? unifi.power_supplies : [];
  const measuredPowerAvailable = supplies.some(supply => {
    if(supply?.supported === false || supply?.supported === 'unsupported') return false;
    const watts = finiteNumber(supply?.power_watts ?? supply?.power_w ?? supply?.watts);
    return watts !== null && watts >= 0;
  });
  return powerProfile.supported === true
    && Number.isInteger(powerProfile.psu_slots) && powerProfile.psu_slots > 0
    && measuredPowerAvailable;
}

function unifiPowerRows(unifi){
  const supplies = Array.isArray(unifi?.power_supplies) ? unifi.power_supplies : [];
  const powerProfile = unifiPowerProfile(unifi);
  if(!unifiPowerSectionVisible(unifi)) return '';
  if(!supplies.length) return '<tr><td colspan="5" class="table-empty">暂无可显示的电源观测。</td></tr>';
  return supplies.map(supply => {
    const watts = finiteNumber(supply.power_watts ?? supply.power_w ?? supply.watts);
    const maximum = finiteNumber(supply.max_power_w ?? supply.power_max_w ?? supply.max_watts ?? powerProfile.max_device_consumption_w ?? powerProfile.max_power_w);
    const fanRpm = finiteNumber(supply.fan_rpm ?? supply.cooling_fan_rpm);
    const unsupported = supply.supported === 'unsupported' || supply.supported === false;
    const powerText = unsupported ? '-' : watts === null && maximum === null ? '-' : `${watts === null ? '-' : unifiPowerText(watts)}${maximum === null ? '' : ` / ${unifiPowerText(maximum)}`}`;
    const powerPercent = !unsupported && watts !== null && maximum !== null && maximum > 0 ? (watts / maximum) * 100 : null;
    const powerMarkup = `<div class="unifi-power-inline"><div class="unifi-power-value">${escapeHtml(powerText)}</div>${powerPercent === null ? '' : resourceBar(powerPercent, '电源功率使用率')}</div>`;
    const fanText = fanRpm === null ? '未提供' : `${formatInteger(fanRpm)} RPM`;
    return `<tr><td class="strong-cell mono">${escapeHtml(textOrDash(supply.id))}</td><td>${escapeHtml(unifiPresenceText(supply.present))}</td><td>${powerMarkup}</td><td>${escapeHtml(fanText)}</td><td>${supply.error ? escapeHtml(unifiErrorText({error: supply.error})) : '无'}</td></tr>`;
  }).join('');
}

function unifiStorageUsage(capability){
  const used = valueAt(capability, ['used_bytes', 'bytes_used']);
  const total = valueAt(capability, ['filesystem_total_bytes', 'total_bytes']);
  const percent = valueAt(capability, ['usage_percent', 'used_percent']);
  return {
    usedText: used === null || total === null ? '未采集' : `${formatBytes(used)} / ${formatBytes(total)}`,
    percentMarkup: percent === null ? '未采集' : resourceBar(percent, '存储使用率')
  };
}

function unifiGatewayDiskUsage(unifi){
  const storage = safeObject(unifi?.storage);
  const media = ['hdd', 'ssd', 'nvme', 'sata_ssd', 'tf'].map(key => storage[key])
    .filter(value => value && typeof value === 'object');
  const unavailable = value => value.supported === 'unsupported' || value.supported === false ||
    ['not_present', 'not_populated'].includes(value.present);
  const observed = media.filter(value => !unavailable(value) && value.observed === true &&
    finiteNumber(value.usage_percent) !== null && value.usage_percent >= 0 && value.usage_percent <= 100);
  if(observed.length === 1) return {percent:observed[0].usage_percent, unavailable:false};
  if(observed.length > 1 && observed.every(value => finiteNumber(value.used_bytes) !== null && value.used_bytes >= 0 &&
    finiteNumber(value.filesystem_total_bytes) !== null && value.filesystem_total_bytes > 0)){
    const used = observed.reduce((sum, value) => sum + value.used_bytes, 0);
    const total = observed.reduce((sum, value) => sum + value.filesystem_total_bytes, 0);
    if(used <= total) return {percent:used / total * 100, unavailable:false};
  }
  return {percent:null, unavailable:media.length > 0 && media.every(unavailable)};
}

function unifiStorageRows(unifi){
  const storage = safeObject(unifi?.storage);
  // Board eMMC remains a Catalog fact but is not a user-facing storage
  // volume; only expose storage media/slots with operational value here.
  const labels = {ssd: 'SSD', hdd: 'HDD', nvme: 'NVMe', sata_ssd: 'SATA SSD', tf: 'TF'};
  return Object.entries(labels).filter(([key]) => {
    if(!Object.prototype.hasOwnProperty.call(storage, key)) return false;
    const capability = safeObject(storage[key]);
    return capability.supported !== 'unsupported' && capability.supported !== false;
  }).map(([key, label]) => {
    const capability = safeObject(storage[key]);
    const unsupported = capability.supported === 'unsupported';
    const notInstalled = capability.present === 'not_present' || capability.present === 'not_populated';
    const capacity = finiteNumber(capability.capacity_bytes);
    const capacityText = unsupported || notInstalled ? '-' : capacity === null ? '容量未知' : formatBytes(capacity);
    const observation = unsupported || notInstalled ? '-' : capability.observed === true ? '已观察到' : '未观察到';
    const usage = unsupported || notInstalled ? {usedText: '-', percentMarkup: '-'} : unifiStorageUsage(capability);
    const value = [
      escapeHtml(unsupported ? '-' : unifiPresenceText(capability.present)),
      escapeHtml(observation),
      `<span class="health-inline-meta">${escapeHtml(capacityText)}</span>`,
      `<span class="health-inline-meta">${escapeHtml(usage.usedText)}</span>`
    ].join(' · ');
    return [label, value];
  });
}

function unifiStorageMarkup(unifi){
  const storage = safeObject(unifi?.storage);
  const labels = {ssd: 'SSD', hdd: 'HDD', nvme: 'NVMe', sata_ssd: 'SATA SSD', tf: 'TF'};
  const entries = Object.entries(labels).filter(([key]) => {
    if(!Object.prototype.hasOwnProperty.call(storage, key)) return false;
    const capability = safeObject(storage[key]);
    return capability.supported !== 'unsupported' && capability.supported !== false;
  });
  if(!entries.length) return '<div class="table-empty">暂无可显示的存储能力。</div>';
  const rows = entries.map(([key, label]) => {
    const capability = safeObject(storage[key]);
    const unsupported = capability.supported === 'unsupported';
    const notInstalled = capability.present === 'not_present' || capability.present === 'not_populated';
    const usage = unsupported || notInstalled ? {usedText: '-', percentMarkup: '-'} : unifiStorageUsage(capability);
    const capacity = finiteNumber(capability.capacity_bytes);
    const presence = unsupported ? '-' : unifiPresenceText(capability.present);
    const observation = unsupported || notInstalled ? '-' : capability.observed === true ? '已观察到' : '未观察到';
    const capacityText = unsupported || notInstalled ? '-' : capacity === null ? '容量未知' : formatBytes(capacity);
    return `<tr><td class="strong-cell">${escapeHtml(label)}</td><td>${escapeHtml(presence)}</td><td>${escapeHtml(observation)}</td><td>${escapeHtml(capacityText)}</td><td>${escapeHtml(usage.usedText)}</td><td class="table-usage">${usage.percentMarkup}</td></tr>`;
  }).join('');
  return `<div class="table-wrap"><table class="data unifi-storage-table"><thead><tr><th>类型</th><th>在位</th><th>观测</th><th>容量</th><th>文件系统已用 / 总容量</th><th>使用率</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function unifiApiBoolean(value){
  return value === true ? '在线' : value === false ? '离线' : '未知';
}

function unifiApiNumber(value, suffix = ''){
  const number = finiteNumber(value);
  return number === null ? '-' : `${formatInteger(number)}${suffix}`;
}

function unifiApiTelemetryMarkup(unifi){
  const api = safeObject(unifi?.api);
  if(!api.enabled || api.status === 'disabled') return '<div class="unifi-api-unavailable">API 未启用；SSH 遥测仍作为主数据源。</div>';
  const telemetry = safeObject(api.telemetry);
  if(!Object.keys(telemetry).length) return `<div class="unifi-api-unavailable">API ${api.status === 'partial' ? '部分可用' : '暂无可用'}，未取得可显示摘要。</div>`;
  const identity = safeObject(telemetry.identity);
  const rawUplinks = Array.isArray(telemetry.uplinks) ? telemetry.uplinks : [];
  const uplinks = rawUplinks.length ? rawUplinks : (identity.model ? [{name: identity.model, link_state: identity.status}] : []);
  if(!uplinks.length) return '<div class="unifi-api-unavailable">API 已连接，但当前响应未提供可显示的 UniFi 设备。</div>';
  const rows = uplinks.map(item => `<tr><td class="strong-cell">${escapeHtml(textOrDash(item.name))}</td><td>${escapeHtml(item.link_state ? statusText(item.link_state) : '-')}</td><td>${escapeHtml(unifiLinkBandwidth(item.speed_mbps))}</td></tr>`).join('');
  return `<div class="table-wrap"><table class="data unifi-api-table"><thead><tr><th>UniFi 设备型号</th><th>状态</th><th>链路</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function unifiLinkBandwidth(value){
  const number = finiteNumber(value);
  if(number === null || number <= 0) return '-';
  if(number < 1000) return `${formatInteger(number)} Mbps`;
  const gbe = number / 1000;
  const formatted = Number.isInteger(gbe) ? String(gbe) : String(Number(gbe.toFixed(3)));
  return `${formatted} GbE`;
}

function unifiPortRate(value){
  const number = finiteNumber(value);
  if(number === null || number < 0) return '-';
  if(number >= 1e9) return `${(number / 1e9).toFixed(number >= 1e10 ? 0 : 1)} Gbps`;
  if(number >= 1e6) return `${(number / 1e6).toFixed(number >= 1e7 ? 0 : 1)} Mbps`;
  if(number >= 1e3) return `${(number / 1e3).toFixed(number >= 1e4 ? 0 : 1)} Kbps`;
  return `${formatInteger(number)} bps`;
}

function unifiPortStatus(port){
  if(port?.up === true) return '已连接';
  if(port?.up === false || port?.enabled === false) return '未连接';
  return '-';
}

function unifiPortStatusMarkup(port){
  const text = unifiPortStatus(port);
  const tone = text === '已连接' ? 'ok' : text === '未连接' ? 'warn' : 'neutral';
  return `<span class="badge ${tone}">${text}</span>`;
}

function unifiPowerText(value){
  const number = finiteNumber(value);
  if(number === null || number < 0) return '-';
  return `${Number(number.toFixed(number >= 10 ? 1 : 2))} W`;
}

function unifiRPSPowerText(value){
  const number = finiteNumber(value);
  if(number === null) return '—';
  return `${Number(number.toFixed(number >= 10 ? 1 : 2))} W`;
}

function unifiRPSStateText(value){
  return ({
    disconnected: '未连接', connecting: '连接中', connected_standby: '已连接（待命）',
    delivering_power: '正在供电', insufficient_power: '供电能力不足',
    power_overload: '输出过载', psu_power_overload: '电源过载', disabled: '已禁用', unknown: '未知'
  })[value] || '未知';
}

function unifiRPSBooleanText(value){
  return value === true ? '是' : value === false ? '否' : '未知';
}

function unifiRPSStateMarkup(value){
  const tones = {
    disconnected: 'warn', connecting: 'warn', connected_standby: 'ok',
    connected: 'ok', delivering_power: 'ok', insufficient_power: 'err',
    power_overload: 'err', psu_power_overload: 'err', disabled: 'neutral', unknown: 'neutral'
  };
  return `<span class="badge ${tones[value] || 'neutral'}">${escapeHtml(unifiRPSStateText(value))}</span>`;
}

function unifiRPSBooleanMarkup(value){
  const tone = value === true ? 'ok' : 'neutral';
  return `<span class="badge ${tone}">${escapeHtml(unifiRPSBooleanText(value))}</span>`;
}

function unifiRPSStatusMarkup(value){
  const tone = value === 'online' ? 'ok' : value === 'offline' ? 'warn' : 'neutral';
  const label = value === 'online' ? '在线' : value === 'offline' ? '离线' : '未知';
  return `<span class="badge ${tone}">${label}</span>`;
}

function unifiRPSObservedSum(device, railKey){
  const ports = Array.isArray(device?.ports) ? device.ports : [];
  if(ports.length !== 6) return null;
  const values = ports.map(port => finiteNumber(safeObject(port?.[railKey]).power_w));
  return values.every(value => value !== null && value >= 0)
    ? values.reduce((sum, value) => sum + value, 0)
    : null;
}

function unifiRPSPowerSummary(label, current, capacity){
  const currentValue = finiteNumber(current);
  const capacityValue = finiteNumber(capacity);
  const value = `${unifiRPSPowerText(currentValue)} / ${unifiRPSPowerText(capacityValue)}`;
  const percent = currentValue !== null && capacityValue !== null && capacityValue > 0
    ? (currentValue / capacityValue) * 100
    : null;
  return `<div class="unifi-rps-metric"><strong>${escapeHtml(label)}</strong><span class="unifi-rps-metric-value">${escapeHtml(value)}</span>${percent === null ? '' : resourceBar(percent, `${label}使用率`)}</div>`;
}

function unifiRPSAssociation(port, deviceItems){
  if(port?.connection_state === 'disconnected'){
    return {label: '设备未连接', title: '设备未连接'};
  }
  if(port?.relationship_status === 'ambiguous'){
    return {label: '关联不唯一', title: '关联设备身份不唯一'};
  }
  if(port?.relationship_status !== 'matched'){
    return {label: '未观测到精确关联', title: '未观测到精确设备关联'};
  }
  const deviceId = typeof port.protected_device_id === 'string' ? port.protected_device_id : '';
  if(!deviceId) return {label: '关联设备信息不可用', title: '缺少已验证的设备编号'};
  const matches = deviceItems.filter(item => item && item.device_id === deviceId);
  if(matches.length > 1) return {label: '关联不唯一', title: '设备清单中存在重复设备编号'};
  if(matches.length !== 1) return {label: '关联设备信息不可用', title: '精确设备编号未出现在当前设备清单中'};
  const device = matches[0];
  const name = unifiActualDeviceName(device.name);
  const model = unifiDeviceIdentityLabel(device.model);
  if(name) return {label: name, title: model === '-' ? '' : `型号：${model}`};
  if(model !== '-') return {label: '设备名称未观测', title: `设备名称未观测；型号：${model}`};
  return {label: '设备名称未观测', title: '设备名称和产品型号均未观测'};
}

function unifiRPSSectionVisible(unifi){
  const rps = safeObject(unifi?.rps);
  return rps.observed === true && Array.isArray(rps.devices) && rps.devices.length > 0;
}

function unifiRPSMarkup(unifi){
  const rps = safeObject(unifi?.rps);
  const telemetry = safeObject(safeObject(unifi?.api).telemetry);
  const inventoryItems = Array.isArray(telemetry.devices?.items) ? telemetry.devices.items : [];
  if(!unifiRPSSectionVisible(unifi)){
    return rps.collection_status === 'unavailable'
      ? '<div class="table-empty">RPS 设备已识别，但当前没有可用的 RPS 遥测。</div>'
      : '<div class="table-empty">当前未观测到 USP-RPS。</div>';
  }
  const rpsDevices = rps.devices.slice(0, 8);
  const aggregateStatus = rpsDevices.every(device => device.status === 'online')
    ? 'online'
    : rpsDevices.every(device => device.status === 'offline') ? 'offline' : 'unknown';
  const observedAt = rpsDevices.map(device => device.observed_at).filter(value => typeof value === 'string' && value)
    .sort((left, right) => Date.parse(right) - Date.parse(left))[0] || null;
  const devices = rpsDevices.map(device => {
    const capabilities = safeObject(device.capabilities);
    const staticRails = Array.isArray(capabilities.dc_power_rails) ? capabilities.dc_power_rails : [];
    const sortedRails = staticRails.slice().sort((left, right) => (finiteNumber(left?.nominal_voltage_v) ?? Infinity) - (finiteNumber(right?.nominal_voltage_v) ?? Infinity));
    const twelveCapacity = finiteNumber(sortedRails[0]?.max_capacity_w);
    const fiftyFourCapacity = finiteNumber(sortedRails[1]?.max_capacity_w);
    const totalCapacity = staticRails.length > 0 && staticRails.every(rail => finiteNumber(rail?.max_capacity_w) !== null)
      ? staticRails.reduce((sum, rail) => sum + finiteNumber(rail.max_capacity_w), 0)
      : null;
    const totalObserved = device.total_output_power_quality === 'same_sample_port_sum'
      ? finiteNumber(device.total_output_power_w)
      : null;
    const powerSummary = [
      unifiRPSPowerSummary('总功率', totalObserved, totalCapacity),
      unifiRPSPowerSummary('12V功率', unifiRPSObservedSum(device, 'output_12v'), twelveCapacity),
      unifiRPSPowerSummary('54V功率', unifiRPSObservedSum(device, 'output_54v'), fiftyFourCapacity)
    ].join('');
    const portRows = (Array.isArray(device.ports) ? device.ports : []).slice(0, 6).map(port => {
      const matched = port.relationship_status === 'matched';
      const association = unifiRPSAssociation(port, inventoryItems);
      const protectedId = matched && port.connection_state !== 'disconnected'
        ? textOrDash(port.protected_device_id)
        : '—';
      const measured = port.power_quality === 'measured_output_sum' ? unifiRPSPowerText(port.measured_power_w) : '—';
      return `<tr><td class="strong-cell">${escapeHtml(String(port.index ?? '—'))}</td><td>${unifiRPSStateMarkup(port.connection_state)}</td><td>${unifiRPSBooleanMarkup(port.power_active)}</td><td>${unifiRPSBooleanMarkup(port.power_delivering)}</td><td${association.title ? ` title="${escapeHtml(association.title)}"` : ''}>${escapeHtml(association.label)}</td><td class="mono">${escapeHtml(protectedId)}</td><td>${escapeHtml(unifiRPSPowerText(safeObject(port.output_12v).power_w))}</td><td>${escapeHtml(unifiRPSPowerText(safeObject(port.output_54v).power_w))}</td><td>${escapeHtml(measured)}</td></tr>`;
    }).join('') || '<tr><td colspan="9" class="table-empty">当前未取得输出口状态。</td></tr>';
    const deviceName = textOrDash(device.model) === '-' ? 'USP-RPS' : device.model;
    return `<article class="unifi-rps-device"><div class="unifi-rps-device-name">${escapeHtml(deviceName)}</div><div class="unifi-rps-summary">${powerSummary}</div><div class="table-wrap"><table class="data unifi-rps-table"><thead><tr><th>端口号</th><th>状态</th><th>电源激活</th><th>正在供电</th><th>关联设备</th><th>设备编号</th><th>12V功率</th><th>54V功率</th><th>总计功率</th></tr></thead><tbody>${portRows}</tbody></table></div></article>`;
  }).join('');
  const stale = rpsDevices.some(device => device.stale === true);
  const staleText = stale ? ' · 数据陈旧' : '';
  const notice = rps.collection_status === 'unavailable'
    ? '<div class="unifi-api-unavailable">已识别 RPS，但当前 RPS 遥测源不可用。</div>'
    : rps.collection_status === 'partial'
      ? '<div class="unifi-api-unavailable">部分 RPS 设备/输出观测不可用。</div>'
      : '';
  return `<div class="unifi-rps-content"><div class="unifi-rps-head"><div class="unifi-rps-title"><h2 id="unifiRPSTitle">冗余电源系统（RPS）</h2>${unifiRPSStatusMarkup(aggregateStatus)}</div><div class="section-meta"><span>采样：${escapeHtml(formatDateTime(observedAt))}${staleText}</span> <span>(RPS 输出状态不代表受保护设备的 AC 电源故障)</span></div></div>${notice}${devices}</div>`;
}

function unifiPortPoeText(port){
  const roles = Array.isArray(port?.roles) ? port.roles : [];
  if(roles.includes('poe_passthrough')) return port?.poe_passthrough_enabled === true ? '透传' : '-';
  if(port?.poe_in === true && port?.poe_out !== true) return 'PoE IN';
  if(port?.poe_out !== true) return '-';
  const poe = safeObject(port?.poe);
  if(!Object.keys(poe).length || poe.supported === false) return '-';
  const current = unifiPowerText(poe.power_w);
  const maximum = unifiPowerText(poe.max_power_w);
  if(current === '-' && maximum === '-') return '-';
  return `${current} / ${maximum}`;
}

function unifiPortConnectorText(value){
  const connector = typeof value === 'string' ? value.trim().toLowerCase() : '';
  return ({rj45: 'RJ45', sfp: 'SFP', sfp_plus: 'SFP+', 'sfp+': 'SFP+', sfp28: 'SFP28', qsfp28: 'QSFP28'})[connector] || '-';
}

function unifiPortMaxSpeedText(port){
  return unifiLinkBandwidth(port?.max_speed_mbps);
}

function unifiPortLinkText(port, allowMaximum = true){
  const maximum = allowMaximum ? unifiLinkBandwidth(port?.max_speed_mbps) : '-';
  if(!allowMaximum) return port?.up === true ? unifiLinkBandwidth(port.speed_mbps) : '-';
  const notConnected = port?.up === false || (port?.up === undefined && port?.enabled === false);
  const current = port?.up === true ? unifiLinkBandwidth(port.speed_mbps) : '-';
  if(notConnected || port?.up !== true) return `${current} / ${maximum}`;
  return `${current} / ${maximum}`;
}

function unifiPortTraffic(value){
  const number = finiteNumber(value);
  return number === null || number < 0 ? '-' : formatBytes(number);
}

function unifiPortErrorText(port){
  const values = [port?.tx_errors, port?.tx_dropped, port?.rx_errors, port?.rx_dropped]
    .map(value => finiteNumber(value));
  if(values.every(value => value === null)) return '-';
  return values.map(value => value === null ? '-' : formatInteger(value)).join(' / ');
}

function unifiWanMarkup(unifi){
  const telemetry = safeObject(safeObject(unifi?.api).telemetry);
  const wans = Array.isArray(telemetry.wans) ? telemetry.wans : [];
  if(!wans.length) return '<div class="unifi-api-unavailable">未观察到 WAN 数据。</div>';
  const roleText = role => role === 'active' ? '主用' : role === 'backup' ? '备用' : '未知';
  const speedTestText = speedtest => {
    if(!speedtest || speedtest.observed !== true) return '-';
    const parts = [];
    const latency = finiteNumber(speedtest.latency_ms);
    const download = finiteNumber(speedtest.download_mbps);
    const upload = finiteNumber(speedtest.upload_mbps);
    if(latency !== null) parts.push(`${latency.toFixed(1)} ms`);
    if(download !== null) parts.push(`↓ ${download.toFixed(1)} Mbps`);
    if(upload !== null) parts.push(`↑ ${upload.toFixed(1)} Mbps`);
    return parts.length ? `最近测速 ${parts.join(' / ')}` : '-';
  };
  const rows = wans.map(wan => {
    const state = textOrDash(wan.link_state || (wan.online === true ? 'ONLINE' : wan.online === false ? 'OFFLINE' : null));
    const provider = [textOrDash(wan.isp), wan.asn ? `AS${String(wan.asn)}` : null].filter(value => value && value !== '-').join(' / ') || '-';
    const link = unifiLinkBandwidth(wan.link_speed_mbps);
    const latency = formatLatency(wan.latency_ms);
    return `<tr><td class="strong-cell">${escapeHtml(textOrDash(wan.name || wan.id))}</td><td>${escapeHtml(statusText(state))}</td><td>${escapeHtml(roleText(wan.role))}</td><td>${escapeHtml(provider)}</td><td>${escapeHtml(link)}</td><td>${escapeHtml(latency)}</td><td>${escapeHtml(speedTestText(wan.speedtest))}</td></tr>`;
  }).join('');
  return `<div class="table-wrap"><table class="data unifi-wan-table"><thead><tr><th>WAN</th><th>状态</th><th>角色</th><th>ISP / ASN</th><th>链路</th><th>延迟</th><th>最近测速</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function unifiIpSortKey(value){
  let text = typeof value === 'string' ? value.trim() : '';
  if(!text) return null;
  const zone = text.indexOf('%');
  if(zone >= 0) text = text.slice(0, zone);
  if(text.startsWith('[') && text.endsWith(']')) text = text.slice(1, -1);
  const ipv4 = text.split('.');
  if(ipv4.length === 4 && ipv4.every(part => /^(0|[1-9][0-9]*)$/.test(part) && Number(part) <= 255)){
    return {family: 4, value: ipv4.reduce((sum, part) => sum * 256n + BigInt(Number(part)), 0n), text};
  }
  const lower = text.toLowerCase();
  const sections = lower.split('::');
  if(sections.length > 2) return null;
  const expand = part => {
    if(!part) return [];
    const values = part.split(':');
    const result = [];
    for(const value of values){
      if(value.includes('.')){
        const octets = value.split('.');
        if(octets.length !== 4 || !octets.every(item => /^(0|[1-9][0-9]*)$/.test(item) && Number(item) <= 255)) return null;
        result.push((Number(octets[0]) * 256 + Number(octets[1])).toString(16));
        result.push((Number(octets[2]) * 256 + Number(octets[3])).toString(16));
      }else if(/^[0-9a-f]{1,4}$/.test(value)){
        result.push(value);
      }else{
        return null;
      }
    }
    return result;
  };
  const left = expand(sections[0]);
  const right = sections.length === 2 ? expand(sections[1]) : [];
  if(!left || !right || (sections.length === 1 && left.length !== 8) || (sections.length === 2 && left.length + right.length >= 8)) return null;
  const groups = sections.length === 2 ? left.concat(Array(8 - left.length - right.length).fill('0'), right) : left;
  if(groups.length !== 8) return null;
  const valueNumber = groups.reduce((sum, part) => sum * 65536n + BigInt(parseInt(part, 16)), 0n);
  return {family: 6, value: valueNumber, text: lower};
}

function compareUnifiManagementIp(left, right){
  const leftKey = unifiIpSortKey(left);
  const rightKey = unifiIpSortKey(right);
  if(!leftKey && !rightKey) return String(left || '').localeCompare(String(right || ''));
  if(!leftKey) return 1;
  if(!rightKey) return -1;
  if(leftKey.family !== rightKey.family) return leftKey.family - rightKey.family;
  if(leftKey.value < rightKey.value) return -1;
  if(leftKey.value > rightKey.value) return 1;
  return leftKey.text.localeCompare(rightKey.text);
}

function unifiPortTelemetryMarkup(unifi){

  const api = safeObject(unifi?.api);
  if(!api.enabled || api.status === 'disabled') return '<div class="unifi-api-unavailable">API 未启用；端口遥测不可用。</div>';
  const telemetry = safeObject(api.telemetry);
  const ports = Array.isArray(telemetry.ports) ? telemetry.ports.slice() : [];
  const identity = safeObject(telemetry.identity);
  const descriptors = new Map();
  const mergeDescriptor = item => {
    const id = typeof item?.device_id === 'string' ? item.device_id.trim() : '';
    if(!id) return;
    const current = descriptors.get(id) || {device_id: id};
    for(const field of ['name', 'model', 'model_id', 'model_profile_status', 'device_type', 'management_ip']){
      if(field === 'name'){
        const name = unifiActualDeviceName(item?.name);
        if(!unifiActualDeviceName(current.name) && name) current.name = name;
      }else if((current[field] === undefined || current[field] === null || current[field] === '') && item?.[field] !== undefined && item?.[field] !== null){
        current[field] = String(item[field]);
      }
    }
    if(typeof item?.online === 'boolean' && typeof current.online !== 'boolean') current.online = item.online;
    if(item?.capabilities && !current.capabilities) current.capabilities = item.capabilities;
    if(item?.poe && !current.poe) current.poe = item.poe;
    descriptors.set(id, current);
  };
  const deviceItems = Array.isArray(telemetry.devices?.items) ? telemetry.devices.items : [];
  deviceItems.forEach(mergeDescriptor);
  const uplinks = Array.isArray(telemetry.uplinks) ? telemetry.uplinks : [];
  uplinks.forEach(mergeDescriptor);
  const groups = new Map();
  ports.forEach((port, index) => {
    const id = typeof port?.device_id === 'string' ? port.device_id.trim() : '';
    const key = id || 'default';
    if(!groups.has(key)) groups.set(key, []);
    groups.get(key).push({port, index});
  });
  if(!groups.size) groups.set('default', []);
  const deviceLabel = (key, descriptor) => {
    let label = unifiActualDeviceName(descriptor?.name)
      || (key === 'default' && (unifiActualDeviceName(identity.display_name) || unifiActualDeviceName(identity.name)))
      || '设备名称未观测';
    if(descriptor?.online === false) label += ' (离线)';
    return label;
  };
  const orderedGroups = [...groups.entries()].sort((left, right) => {
    const leftDescriptor = descriptors.get(left[0]);
    const rightDescriptor = descriptors.get(right[0]);
    const ipOrder = compareUnifiManagementIp(leftDescriptor?.management_ip, rightDescriptor?.management_ip);
    if(ipOrder) return ipOrder;
    const idOrder = String(left[0]).localeCompare(String(right[0]));
    if(idOrder) return idOrder;
    return left[1][0]?.index - right[1][0]?.index;
  }).map(([key, entries]) => {
    entries.sort((left, right) => {
      const leftPort = finiteNumber(left.port?.port_idx) ?? Number.MAX_SAFE_INTEGER;
      const rightPort = finiteNumber(right.port?.port_idx) ?? Number.MAX_SAFE_INTEGER;
      return leftPort - rightPort || left.index - right.index;
    });
    return [key, entries.map(entry => entry.port)];
  });
  const groupEntries = orderedGroups.map(([key, items], index) => {
    const descriptor = descriptors.get(key);
    const modelProfileStatus = descriptor?.model_profile_status
      || items.find(port => port?.model_profile_status)?.model_profile_status
      || 'unknown';
    const staticPoePort = items.some(port => port?.poe_in === true || port?.poe_out === true
      || (Array.isArray(port?.roles) && port.roles.includes('poe_passthrough')));
    const runtimePoeObserved = items.some(port => {
      const poe = safeObject(port?.poe);
      return finiteNumber(poe.power_w) !== null || poe.active === true;
    });
    return {
      key: 'unifi-device-' + index,
      sourceKey: key,
      label: deviceLabel(key, descriptor),
      modelProfileStatus,
      descriptor,
      showPoe: modelProfileStatus === 'known' ? staticPoePort : runtimePoeObserved,
      ports: items
    };
  });
  const tabs = groupEntries.map((group, index) => `<button id="${group.key}-tab" class="unifi-network-tab" type="button" role="tab" aria-selected="${index === 0 ? 'true' : 'false'}" aria-controls="${group.key}-panel" data-unifi-device-tab="${group.key}" tabindex="${index === 0 ? '0' : '-1'}">${escapeHtml(group.label)}</button>`).join('');
  const groupPoeSummary = (ports, descriptor) => {
    const devicePoe = safeObject(descriptor?.poe);
    const explicitCurrent = devicePoe.current_source === 'unavailable' ? null : finiteNumber(devicePoe.current_power_w);
    const poe = ports.map(port => safeObject(port?.poe)).filter(item => item.supported !== false);
    const portCurrent = poe.map(item => finiteNumber(item.power_w)).filter(value => value !== null);
    const staticPoe = safeObject(safeObject(descriptor?.capabilities).poe);
    return {
      current: explicitCurrent !== null ? explicitCurrent : portCurrent.length ? portCurrent.reduce((sum, value) => sum + value, 0) : null,
      maximum: finiteNumber(staticPoe.absolute_max_poe_budget_w)
    };
  };
  const poeSummaryMarkup = (summary, showPoe) => {
    if(!showPoe || (summary.current === null && summary.maximum === null)) return '';
    const current = unifiPowerText(summary.current);
    const maximum = unifiPowerText(summary.maximum);
    const poeText = current === '-' && maximum === '-' ? '-' : `${current} / ${maximum}`;
    const percent = finiteNumber(summary.current) !== null && finiteNumber(summary.maximum) > 0 ? (finiteNumber(summary.current) / finiteNumber(summary.maximum)) * 100 : null;
    return `<div class="unifi-port-summary"><div class="unifi-poe-summary-value">PoE 总功率 ${escapeHtml(poeText)}</div>${percent === null ? '' : resourceBar(percent, 'PoE 总功率使用率')}</div>`;
  };
  const panels = groupEntries.map((group, index) => {
    const rows = group.ports.map(port => {
    const portNumber = Number.isInteger(finiteNumber(port?.port_idx)) ? formatInteger(port.port_idx) : '-';
    const catalogLabel = typeof port?.name === 'string' && port.name.trim() ? port.name.trim() : `Port ${portNumber}`;
    const poeCell = group.showPoe ? `<td>${escapeHtml(unifiPortPoeText(port))}</td>` : '';
    return `<tr><td class="strong-cell">${escapeHtml(catalogLabel)}</td><td>${escapeHtml(portNumber)}</td><td>${escapeHtml(unifiPortConnectorText(port.connector))}</td><td>${unifiPortStatusMarkup(port)}</td><td>${escapeHtml(unifiPortLinkText(port))}</td>${poeCell}<td>${escapeHtml(unifiPortTraffic(port.tx_bytes))}</td><td>${escapeHtml(unifiPortTraffic(port.rx_bytes))}</td><td>${escapeHtml(unifiPortErrorText(port))}</td></tr>`;
    }).join('');
    const body = rows || `<tr><td colspan="${group.showPoe ? 9 : 8}" class="table-empty">当前未取得该设备端口数据。</td></tr>`;
    const summary = groupPoeSummary(group.ports, group.descriptor);
    const modelNotice = group.modelProfileStatus === 'unknown' ? '<div class="unifi-model-unavailable">机型端口参数未维护</div>' : '';
    const poeHeader = group.showPoe ? '<th>PoE</th>' : '';
    return `<section id="${group.key}-panel" class="unifi-device-panel" role="tabpanel" aria-labelledby="${group.key}-tab" data-unifi-device-panel="${group.key}"${index === 0 ? '' : ' hidden'}>${modelNotice}${poeSummaryMarkup(summary, group.showPoe)}<div class="table-wrap"><table class="data unifi-ports-table"><thead><tr><th>端口</th><th>编号</th><th>类型</th><th>状态</th><th>已连接 / 最大速率</th>${poeHeader}<th>累计发送流量</th><th>累计接收流量</th><th>发送 / 接收 (错误/丢弃)</th></tr></thead><tbody>${body}</tbody></table></div></section>`;
  }).join('');
  return `<div class="unifi-device-tabs" role="tablist" aria-label="UniFi 设备"><div class="unifi-network-tabs">${tabs}</div>${panels}</div>`;
}
function unifiCollectionStatusText(unifi){
  const status = unifiCollectionStatus(unifi);
  if(status.ssh === '成功' && status.api === '成功') return '成功';
  if(status.ssh === '未配置' && status.api === '未配置') return '未配置';
  if(status.ssh === '未采集' || status.api === '未采集') return '未采集';
  if(status.ssh === '失败' && status.api === '失败') return '失败';
  return '部分成功';
}

function unifiCollectionStatusMarkup(unifi, channel = null){
  const status = unifiCollectionStatus(unifi);
  const text = channel ? status[channel] : unifiCollectionStatusText(unifi);
  const tone = text === '成功' ? 'ok' : text === '未配置' || text === '未采集' ? 'neutral' : 'warn';
  return `<span class="badge ${tone}">${text}</span>`;
}

function renderUniFi(view){
  const unifi = safeObject(view.unifi);
  const summary = unifiTransportSummary(unifi);
  const transport = safeObject(unifi.transport);
  const configured = unifiIsConfigured(unifi);
  const hasSystem = Object.keys(safeObject(unifi.system)).length > 0;
  const pageUnavailable = !configured || !hasSystem;
  const emptyState = byId('unifiEmptyState');
  if(emptyState){
    emptyState.hidden = !pageUnavailable;
    emptyState.textContent = configured
      ? (unifi.error && unifiErrorText(unifi) !== '-' ? `UniFi 访问失败：${unifiErrorText(unifi)}` : '已配置 UniFi 目标，但访问失败，请检查 UniFi 采集配置')
      : '未配置 UniFi 目标';
  }
  for(const section of document.querySelectorAll('#unifiPage > section')) section.hidden = pageUnavailable;
  const powerSection = document.querySelector('#unifiPage section[aria-labelledby="unifiPowerTitle"]');
  if(powerSection) powerSection.hidden = pageUnavailable || !unifiPowerSectionVisible(unifi);
  const rpsSection = document.querySelector('#unifiPage section[aria-labelledby="unifiRPSTitle"]');
  if(rpsSection) rpsSection.hidden = pageUnavailable || !unifiRPSSectionVisible(unifi);
  const summaryRows = [
    ['配置状态/配置文件', configured ? `已配置 / ${textOrDash(unifi.profile)}` : '未配置 / -', '传输状态', `<span class="badge ${statusTone(summary.status)}">${escapeHtml(summary.text)}</span>`, '数据状态', unifi.stale ? '<span class="badge warn">已陈旧</span>' : configured && summary.status === 'available' ? '<span class="badge ok">最新</span>' : '-'],
    ['上次尝试', formatDateTime(transport.last_attempt), '最近成功', formatDateTime(transport.last_success), '数据更新时间', formatDateTime(unifi.updated_at)],
    ['SSH采集状态', unifiCollectionStatusMarkup(unifi, 'ssh'), 'API采集状态', unifiCollectionStatusMarkup(unifi, 'api'), '采集错误', escapeHtml(unifiErrorDisplay(unifi))]
  ];
  byId('unifiSystem').innerHTML = configured && hasSystem
    ? unifiSystemCards(unifi)
    : `<div class="table-empty">${escapeHtml(summary.text === '尚未采集' ? '等待首次 UniFi 采集。' : summary.text === '未配置' ? '未配置 UniFi 目标。' : '暂无可显示的通用遥测。')}</div>`;
  byId('unifiSummary').innerHTML = summaryRows.flatMap(row => [0, 2, 4].map(index => detailRow(row[index], row[index + 1], 'wrap-value'))).join('');
  byId('unifiMeta').textContent = configured ? `配置文件：${textOrDash(unifi.profile)} · ${summary.text}` : '未配置 UniFi 目标';
  const apiTelemetry = byId('unifiApiTelemetry');
  if(apiTelemetry) apiTelemetry.innerHTML = '';
  byId('unifiPorts').innerHTML = configured ? unifiPortTelemetryMarkup(unifi) : '<div class="unifi-api-unavailable">未配置 UniFi 目标。</div>';
  const rpsContainer = byId('unifiRPS');
  if(rpsContainer) rpsContainer.innerHTML = configured ? unifiRPSMarkup(unifi) : '';
  byId('unifiWan').innerHTML = configured ? unifiWanMarkup(unifi) : '<div class="table-empty">未配置 UniFi 目标。</div>';
  byId('unifiStorage').innerHTML = configured ? unifiStorageMarkup(unifi) : '<div class="table-empty">未配置 UniFi 目标。</div>';
  byId('unifiFansBody').innerHTML = configured ? unifiFanRows(unifi) : '<tr><td colspan="6" class="table-empty">未配置 UniFi 目标。</td></tr>';
  byId('unifiPowerBody').innerHTML = configured ? unifiPowerRows(unifi) : '';
  requestAnimationFrame(fitUniFiSingleLineValues);
}

function setUniFiDeviceTab(container, tabName){
  for(const tab of container.querySelectorAll('[data-unifi-device-tab]')){
    const active = tab.dataset.unifiDeviceTab === tabName;
    tab.setAttribute('aria-selected', String(active));
    tab.tabIndex = active ? 0 : -1;
  }
  for(const panel of container.querySelectorAll('[data-unifi-device-panel]')){
    panel.hidden = panel.dataset.unifiDevicePanel !== tabName;
  }
}

function profileSummary(profiles){
  if(!profiles.length) return '';
  const versions = [...new Set(profiles
    .map(profile => textOrDash(profile.agent_version))
    .filter(version => version !== '-'))];
  const version = versions.length === 1 ? versions[0] : versions.length > 1 ? '多个版本' : '-';
  return `Agent版本: ${version}，${profiles.length}个配置`;
}

function renderProfiles(view){
  byId('profilesMeta').textContent = profileSummary(view.profiles);
  byId('profilesBody').innerHTML = view.profiles.length ? view.profiles.map((profile, index) => `
    <tr class="profile-row" data-profile-index="${index}" tabindex="0" role="button" aria-label="查看 ${escapeHtml(textOrDash(profile.profile))} 详情">
      <td class="strong-cell">${escapeHtml(textOrDash(profile.profile))}</td>
      <td>${badge(profile.service_status)}</td>
      <td>${badge(profile.gateway_service)}</td>
      <td>${badge(profile.api_status)}</td>
      <td class="bounded-cell" title="${escapeHtml(textOrDash(profile.manager_mode))}">${escapeHtml(textOrDash(profile.manager_mode))}</td>
      <td class="wide-cell" title="${escapeHtml(modelBreakdown(profile))}">${escapeHtml(modelBreakdown(profile))}</td>
      <td>${escapeHtml(formatPair(profile.scheduled_jobs_active, profile.scheduled_jobs_total))}</td>
      <td>${escapeHtml(formatPair(profile.sessions_active, profile.sessions_total))}</td>
      <td class="token-cell">${escapeHtml(tokenBreakdown(profile.usage))}${profile.usage?.estimated ? '<span class="estimate-mark" title="估算值">估算</span>' : ''}</td>
    </tr>`).join('') : `<tr><td colspan="9" class="table-empty">${view.hermes?.error?.code === 'not_installed' ? '未安装 Hermes Agent' : '暂无 Hermes Profile 数据'}</td></tr>`;
}

function renderContainers(view){
  const running = finiteNumber(view.docker.running);
  const total = finiteNumber(view.docker.total);
  byId('containersMeta').textContent = running === null || total === null ? '' : `${formatInteger(running)} / ${formatInteger(total)} 运行中`;
  byId('containersBody').innerHTML = view.containers.length ? view.containers.map(container => `
    <tr>
      <td class="strong-cell" title="${escapeHtml(textOrDash(container.names))}">${escapeHtml(textOrDash(container.names))}</td>
      <td class="wide-cell mono" title="${escapeHtml(textOrDash(container.image))}">${escapeHtml(textOrDash(container.image))}</td>
      <td class="bounded-cell" title="${escapeHtml(textOrDash(container.status))}">${badge(container.status)}</td>
      <td class="ports-cell mono" title="${escapeHtml(textOrDash(container.ports))}">${escapeHtml(textOrDash(container.ports))}</td>
    </tr>`).join('') : '<tr><td colspan="4" class="table-empty">暂无 Docker 容器数据</td></tr>';
}

function normalizedDeviceStatus(device){
  const status = String(device?.status ?? '').toLowerCase();
  return DEVICE_STATUSES.has(status) ? status : 'unknown';
}

function deviceDisplayName(device){
  const label = textOrDash(device?.display_name || device?.name || device?.device_id);
  return [...label].slice(0, 128).join('');
}

function sidebarCompactIds(devices){
  const ids = devices.map(device => String(device?.device_id || 'device'));
  return ids.map(id => {
    for(let length = 3; length <= id.length; length++){
      const candidate = id.slice(0, length);
      if(ids.filter(other => other.startsWith(candidate)).length === 1) return candidate;
    }
    return id;
  });
}

function sidebarLayoutPreferences(storage, compactViewport, mobileViewport, autoExpanded){
  const width = Number(storage?.getItem?.('hardwarestatus.sidebarWidth'));
  const validWidth = Number.isFinite(width) && width >= 180 && width <= 360 ? width : null;
  const manuallyCollapsed = storage?.getItem?.('hardwarestatus.sidebarCollapsed') === 'true';
  const autoCollapsed = compactViewport && !manuallyCollapsed && !autoExpanded;
  const collapsed = manuallyCollapsed || autoCollapsed;
  return {
    width: validWidth,
    manuallyCollapsed,
    autoCollapsed,
    collapsed,
    visuallyCollapsed: collapsed && !mobileViewport
  };
}

function applySidebarLayout(layout){
  if(!layout) return;
  const storage = browserStorage();
  const compactViewport = window.matchMedia?.('(min-width: 721px) and (max-width: 1024px)').matches === true;
  const mobileViewport = window.matchMedia?.('(max-width: 720px)').matches === true;
  if(!compactViewport) dashboardState.sidebarAutoExpanded = false;
  const preferences = sidebarLayoutPreferences(
    storage, compactViewport, mobileViewport, dashboardState.sidebarAutoExpanded
  );
  if(preferences.width !== null) layout.style.setProperty('--device-sidebar-width', `${preferences.width}px`);
  layout.classList.toggle('sidebar-collapsed', preferences.collapsed);
  layout.classList.toggle('sidebar-auto-collapsed', preferences.autoCollapsed);
  const button = byId('sidebarCollapseButton');
  if(button){
    button.setAttribute('aria-label', preferences.visuallyCollapsed ? '展开设备列表' : '折叠设备列表');
    button.setAttribute('aria-expanded', String(!preferences.visuallyCollapsed));
    button.title = preferences.visuallyCollapsed ? '展开设备列表' : '折叠设备列表';
  }
}

function renderDeviceSelector(view){
  const selector = byId('deviceSelector');
  const physical = byId('physicalDeviceButtons');
  const virtual = byId('virtualDeviceButtons');
  const select = byId('deviceSelect');
  const notice = byId('deviceSelectionNotice');
  if(!selector || !physical || !virtual || !select || !notice) return;
  physical.replaceChildren();
  virtual.replaceChildren();
  const legacyButtons = byId('deviceButtons');
  if(legacyButtons) legacyButtons.replaceChildren();
  select.replaceChildren();
  const devices = view.devices || [];
  selector.hidden = devices.length === 0;
  const layout = document.querySelector('.dashboard-layout');
  applySidebarLayout(layout);
  const compactIds = sidebarCompactIds(devices);
  for(const [deviceIndex, device] of devices.entries()){
    const active = device.device_id === dashboardState.selectedDeviceId && !['devices', 'tokens', 'diagnostics'].includes(dashboardState.activePage);
    const label = deviceDisplayName(device);
    const status = normalizedDeviceStatus(device);
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'device-button';
    button.dataset.deviceId = device.device_id;
    button.dataset.status = status;
    button.dataset.deviceShort = compactIds[deviceIndex];
    button.setAttribute('aria-pressed', String(active));
    button.setAttribute('aria-label', `${label}，设备编号 ${device.device_id}，${statusText(status)}`);
    button.title = `${label} (${device.device_id})`;
    const name = document.createElement('span');
    name.className = 'device-button-name';
    name.textContent = label;
    const state = document.createElement('span');
    state.className = `device-status ${statusTone(status)}`;
    state.textContent = statusText(status);
    button.append(name, state);
    (device.client_type === 'virtual' ? virtual : physical).append(button);

    const option = document.createElement('option');
    option.value = device.device_id;
    option.textContent = `${label} — ${statusText(status)}`;
    option.selected = device.device_id === dashboardState.selectedDeviceId;
    select.append(option);
  }
  byId('allDevicesButton').setAttribute('aria-current', ['devices', 'tokens', 'diagnostics'].includes(dashboardState.activePage) ? 'page' : 'false');
  byId('virtualDeviceHeading').hidden = !devices.some(device => device.client_type === 'virtual');
  select.disabled = devices.length < 2;
  notice.textContent = dashboardState.deviceSelectionNotice;
  notice.hidden = !dashboardState.deviceSelectionNotice;
}

function renderDashboard(view){
  if(!document.documentElement.classList.contains('orbit-embedded')){
    const topology = view.document?.topology;
    document.body.classList.toggle('orbit-ui', topology?.version === 1 && Array.isArray(topology.nodes) && topology.nodes.length > 0);
  }
  dashboardState.view = view;
  dashboardState.activePage = dashboardPageForDocument(
    view.document, dashboardState.activePage, dashboardState.globalModulesStatus
  );
  renderDeviceSelector(view);
  if(dashboardState.activePage === 'diagnostics'){
    byId('dashboard').hidden = false;
    byId('pageState').hidden = true;
    byId('deviceHeader').hidden = true;
    renderDiagnosticsDeviceTabs(view);
    renderCollectionDiagnostics(view);
    if(!view.host) byId('collectionDiagnostics').textContent = '暂无可诊断设备';
    applyPageVisibility();
    return;
  }
  if(dashboardState.activePage !== 'devices') window.HardwareTopology?.suspend();
  const globalScope = ['devices', 'tokens', 'diagnostics'].includes(dashboardState.activePage);
  byId('deviceHeader').hidden = globalScope || !view.host;
  if(view.host){
    const label = deviceDisplayName(view.host);
    byId('deviceHeaderName').textContent = label;
    byId('deviceHeaderName').title = label;
    const status = normalizedDeviceStatus(view.host);
    byId('deviceHeaderStatus').className = `device-header-status badge ${statusTone(status)}`;
    byId('deviceHeaderStatus').textContent = statusText(status);
    byId('deviceDiagnosticsButton').disabled = false;
  }
  renderServerBuildFooter(view.document);
  if(dashboardState.activePage === 'devices'){
    byId('dashboard').hidden = false;
    byId('pageState').hidden = true;
    renderGlobalOverview(view.devices || []);
    if(window.HardwareOrbit) window.HardwareOrbit.render(view.document, {buildViewModel, resourceRing, topologyComponentEvidence, cpuTemperatureValue, formatCelsius, unifiGatewayDiskUsage, formatBytes, usageBand});
    else window.HardwareTopology?.render(view.document, {buildViewModel, resourceRing, topologyComponentEvidence});
    applyPageVisibility();
    return;
  }
  if(dashboardState.activePage === 'tokens' && (dashboardState.globalTokensEnabled || dashboardState.globalModulesStatus === 'unavailable')){
    byId('dashboard').hidden = false;
    byId('pageState').hidden = true;
    renderGlobalOverview(view.devices || []);
    applyPageVisibility();
    renderTokensPage();
    return;
  }
  byId('pageState').hidden = false;
  const hasHost = Boolean(view.host);
  byId('dashboard').hidden = !hasHost;
  if(!hasHost){
    closeProfileModal();
		closeDeviceDiagnostics();
    setPageState(dashboardCondition(view));
    return;
  }
  renderOverview(view);
	renderHardware(view);
  renderHardwareDetails(view);
  renderProfiles(view);
	renderContainers(view);
	renderLucky(view);
	renderEasyTier(view);
  renderUniFi(view);
  renderCollectionDiagnostics(view);
  if(!byId('deviceDiagnosticsModal').hidden) renderDeviceDiagnostics(view);
  applyComponentAvailability(view);
  applyPageVisibility();
  setPageState(dashboardCondition(view, null,
    dashboardState.activePage === 'home' && document.documentElement.classList.contains('orbit-embedded-physical')));
  if(dashboardState.selectedProfileIndex !== null){
    if(view.profiles[dashboardState.selectedProfileIndex]) renderProfileModal(view.profiles[dashboardState.selectedProfileIndex]);
    else closeProfileModal();
  }
}

function renderServerBuildFooter(documentValue){
  const footer = byId('serverBuildFooter');
  if(!footer) return;
  const build = safeObject(documentValue?.build);
  const server = safeObject(build.server);
  const version = textOrDash(server.version || build.version);
  const revision = textOrDash(server.revision || build.revision);
  const environment = textOrDash(server.deployment || build.deployment);
  const schema = textOrDash(documentValue?.schema_version || build.stats_schema);
  footer.textContent = version === '-' || version === 'unknown'
    ? 'HardwareStatus · 服务端版本未观测'
    : `HardwareStatus · 服务端 ${version}`;
  footer.title = `Revision ${revision} · Stats Schema ${schema} · 部署环境 ${environment}`;
}

function applyComponentAvailability(view){
  const configured = new Set(deviceConfiguredCollectors(view.host));
  const pageRules = {
    hardware: ['hardware', 'filesystem', 'smart'],
    docker: ['docker'], unifi: ['unifi'], lucky: ['lucky'], easytier: ['easytier']
  };
  for(const [page, names] of Object.entries(pageRules)){
    const panel = byId(`${page}Page`);
    const empty = byId(`${page}Disabled`);
    if(!panel || !empty) continue;
    const enabled = names.some(name => configured.has(name));
    panel.dataset.disabled = String(!enabled);
    empty.hidden = enabled;
  }
}

function replaceDashboardHash(){
  if(typeof window === 'undefined') return;
  const nextHash = canonicalDashboardHash(
    dashboardState.activePage,
    dashboardState.selectedDeviceId
  );
  if(window.location.hash !== nextHash) window.history.replaceState(null, '', nextHash);
}

function selectDevice(deviceId, options = {}){
  const devices = selectableDevices(dashboardState.currentStats);
  if(!devices.some(device => device.device_id === deviceId)) return false;
  const wasGlobal = ['devices', 'tokens', 'diagnostics'].includes(dashboardState.activePage);
  dashboardState.selectedDeviceId = deviceId;
  if(wasGlobal) dashboardState.activePage = 'home';
  dashboardState.deviceSelectionNotice = options.notice || '';
  writeStoredDeviceId(
    options.storage || browserStorage(),
    deviceId
  );
  renderDashboard(buildViewModel(dashboardState.currentStats, deviceId));
  if(options.updateHash !== false) replaceDashboardHash();
  return true;
}

function applyPageVisibility(){
	let activePage = dashboardPageForDocument(
    dashboardState.currentStats || dashboardState.view?.document,
    dashboardState.activePage,
    dashboardState.globalModulesStatus
  );
	const pages = ['devices', 'home', 'hardware', 'unifi', 'docker', 'lucky', 'easytier', 'diagnostics', 'tokens'];
	const pageChanged = activePage !== dashboardState.activePage;
	dashboardState.activePage = activePage;
	if(pageChanged) replaceDashboardHash();
	const globalScope = ['devices', 'tokens', 'diagnostics'].includes(activePage);
	const selector = byId('deviceSelector');
	if(selector) selector.hidden = ['tokens', 'diagnostics'].includes(activePage) || !dashboardState.view?.devices?.length ||
    (activePage === 'devices' && Boolean(window.HardwareOrbit?.isActive() || window.HardwareTopology?.isActive()));
  document.querySelector('.dashboard-layout')?.classList.toggle('has-topology', activePage === 'devices' && Boolean(window.HardwareOrbit?.isActive() || window.HardwareTopology?.isActive()));
  const physicalDetail = document.documentElement.classList.contains('orbit-embedded-physical');
  if(physicalDetail) byId('homeTab').textContent = '概览';
	for(const tab of document.querySelectorAll('[data-page-target]')){
		const page = tab.dataset.pageTarget;
		tab.hidden = physicalDetail ? !['home', 'hardware', 'docker'].includes(page) :
      globalScope ? !['devices', 'tokens', 'diagnostics'].includes(page) : false;
		if(page === 'tokens' && !dashboardState.globalTokensEnabled && dashboardState.globalModulesStatus !== 'unavailable') tab.hidden = true;
	}
	byId('deviceHeader').hidden = globalScope || !dashboardState.view?.host;
	for(const page of pages){
    const active = page === activePage;
    const tab = byId(`${page}Tab`);
    const panel = byId(`${page}Page`);
    if(tab){
      tab.classList.toggle('active', active);
      tab.setAttribute('aria-selected', String(active));
      tab.setAttribute('tabindex', active ? '0' : '-1');
      if(active) tab.setAttribute('aria-current', 'page');
      else tab.removeAttribute('aria-current');
    }
    if(panel) panel.hidden = !active;
  }
}

function setActivePage(page, options = {}){
  const requestedPage = normalizePageName(page);
	const nextPage = dashboardPageForDocument(
    dashboardState.currentStats, requestedPage, dashboardState.globalModulesStatus
  );
  dashboardState.activePage = nextPage;
  if(nextPage !== 'home') closeProfileModal();
  applyPageVisibility();
	if(['devices', 'tokens', 'diagnostics'].includes(nextPage)){
		if(dashboardState.currentStats) renderDashboard(buildViewModel(dashboardState.currentStats, dashboardState.selectedDeviceId));
		if(nextPage === 'tokens') void fetchGlobalTokens();
  }else if(dashboardState.currentStats){
    renderDashboard(buildViewModel(dashboardState.currentStats, dashboardState.selectedDeviceId));
  }
  if(options.updateHash !== false && typeof window !== 'undefined'){
    replaceDashboardHash();
  }
  if(nextPage === 'home') requestAnimationFrame(fitOverviewSingleLineValues);
  return dashboardState.activePage;
}

function renderTokensPage(){
  const content = byId('tokensContent');
  const status = byId('tokensStatus');
  const moduleUnavailable = dashboardState.globalModulesStatus === 'unavailable';
  if(!content || !status || (!dashboardState.globalTokensEnabled && !moduleUnavailable)) return;
  if(moduleUnavailable){
    status.textContent = '模块状态暂不可用';
    status.dataset.status = 'unavailable';
    content.innerHTML = `<div class="tokens-state-message" data-status="unavailable"><strong>无法确认 Tokens.ci 模块状态</strong><span>模块发现接口暂时不可用；这不代表模块已禁用。</span><span>恢复连接后可重试。为避免误报，不显示旧快照。</span></div>`;
    return;
  }
  if(dashboardState.globalModulesError || dashboardState.globalTokensError){
    const moduleError = dashboardState.globalModulesError === 'module_discovery_unavailable';
    status.textContent = moduleError ? '模块状态暂不可用' : '缓存读取暂不可用';
    status.dataset.status = 'unavailable';
    content.innerHTML = `<div class="tokens-state-message" data-status="unavailable"><strong>${moduleError ? '无法确认 Tokens.ci 模块状态' : 'Tokens.ci 缓存暂不可用'}</strong><span>暂不显示旧快照；请稍后重试。</span></div>`;
    return;
  }
  const collectorStatus = dashboardState.globalTokensState?.collector?.status || (dashboardState.globalTokensError ? 'unavailable' : 'initial');
  status.textContent = tokensStatusText(dashboardState.globalTokensState);
  status.dataset.status = collectorStatus;
  content.innerHTML = tokensGlobalMarkup(dashboardState.globalTokensState, dashboardState.tokensRangeDays, dashboardState.globalTokensError);
}

function detailRow(label, value, extraClass = ''){
  return `<div class="detail-row"><dt>${escapeHtml(label)}</dt><dd class="${extraClass}">${value}</dd></div>`;
}

function shortRevision(value){
  const revision = textOrDash(value);
  return revision === '-' ? revision : [...revision].slice(0, 12).join('');
}

function revisionMarkup(value){
  const revision = textOrDash(value);
  return revision === '-'
    ? '-'
    : `<span class="mono" title="${escapeHtml(revision)}">${escapeHtml(shortRevision(revision))}</span>`;
}

function deviceDiagnosticsMarkup(view){
  const host = safeObject(view?.host);
  const clientBuild = safeObject(host.client_build || view?.document?.client_build);
  const expectation = safeObject(view?.easytierExpectation);
  const expected = safeObject(expectation.expected);
  const proxyCidrs = Array.isArray(expected.proxy_cidrs)
    ? expected.proxy_cidrs.map(textOrDash).join(' / ')
    : '-';
  const expectationConfigured = expectation.configured === true;
  const lastSeen = host.last_seen_at || host.last_seen || host.received_at;
  const lastAccepted = host.last_accepted_at || host.accepted_at || host.collected_at || host.last_collected_at || view?.hardware?.updated_at;
  return [
    ['Device ID', textOrDash(host.device_id)],
    ['显示名称', deviceDisplayName(host)],
    ['状态', statusText(normalizedDeviceStatus(host))],
    ['身份状态', statusText(host.identity_status)],
    ['协议模式', textOrDash(host.protocol_mode)],
    ['客户端类型', clientFunctionName(host)],
    ['协议隔离类型', host.client_type === 'virtual' ? 'Virtual' : host.client_type === 'physical' ? 'Physical' : 'Physical（旧客户端默认）'],
    ['采集执行位置', textOrDash(host.execution_location)],
    ['客户端版本', textOrDash(clientBuild.version)],
    ['已启用', host.enabled === false || host.disabled === true ? '否' : '是'],
    ['接入模式', textOrDash(host.ingestion_mode)],
    ['最后上线', formatDateTime(lastSeen)],
    ['最后接受 / 采集', formatDateTime(lastAccepted)],
    ['EasyTier 预期已配置', expectationConfigured ? '是' : '否'],
    ['预期网络', expectationConfigured ? textOrDash(expected.network_name) : '-'],
    ['预期 Overlay IP', expectationConfigured ? textOrDash(expected.overlay_ipv4) : '-'],
    ['预期 Proxy CIDRs', expectationConfigured ? (proxyCidrs || '-') : '-']
  ].map(([label, value]) => detailRow(label, escapeHtml(value), 'wrap-value')).join('') +
    detailRow('客户端 Revision', revisionMarkup(clientBuild.revision), 'wrap-value');
}

function renderDeviceDiagnostics(view){
  byId('deviceDiagnosticsContent').innerHTML = deviceDiagnosticsMarkup(view);
}

function booleanText(value){
  if(value === true) return '是';
  if(value === false) return '否';
  return '-';
}

function tokenSourceText(value){
  const labels = {
    hermes_api_payload: 'Hermes API',
    local_session_state: '本地会话状态',
    local_logs: '本地运行快照',
    unavailable: '不可用'
  };
  return labels[value] || textOrDash(value);
}

function modalMetric(label, value, extraClass = ''){
  return `<div><span>${escapeHtml(label)}</span><strong class="${extraClass}" title="${escapeHtml(textOrDash(value))}">${escapeHtml(textOrDash(value))}</strong></div>`;
}

function auxiliaryModelRows(config){
  const rows = Array.isArray(config?.auxiliary_models) ? config.auxiliary_models : [];
  if(!rows.length) return '<tr><td colspan="7" class="table-empty">暂无辅助模型配置</td></tr>';
  return rows.map(item => `
    <tr>
      <td class="strong-cell">${escapeHtml(textOrDash(item.name))}</td>
      <td class="bounded-cell" title="${escapeHtml(textOrDash(item.effective_model))}">${escapeHtml(textOrDash(item.effective_model))}</td>
      <td class="bounded-cell" title="${escapeHtml(textOrDash(item.effective_provider))}">${escapeHtml(textOrDash(item.effective_provider))}</td>
      <td>${escapeHtml(item.source === 'main_model' ? '继承主模型' : '独立配置')}</td>
      <td>${escapeHtml(textOrDash(item.timeout_seconds))}</td>
      <td>${escapeHtml(textOrDash(item.max_concurrency))}</td>
      <td>${escapeHtml(textOrDash(item.base_url_display))}</td>
    </tr>`).join('');
}

function volumeRows(config){
  const rows = Array.isArray(config?.docker_volumes) ? config.docker_volumes : [];
  if(!rows.length) return '<tr><td class="table-empty">暂无容器挂载配置</td></tr>';
  return rows.map(value => `<tr><td class="mono wrap-value">${escapeHtml(textOrDash(value))}</td></tr>`).join('');
}

function profileModalMarkup(profile){
  const config = safeObject(profile?.config_summary);
  const main = safeObject(config.main_model);
  const delegation = safeObject(config.delegation);
  const moa = safeObject(profile?.mixture_of_agents);
  const usage = safeObject(profile?.usage);
  const errorText = profile?.error ? textOrDash(profile.error.message || profile.error.code) : '-';
  const tokenWindow = usage.window_start || usage.window_end
    ? `${formatDateTime(usage.window_start)} / ${formatDateTime(usage.window_end)}`
    : '-';
  const delegationText = [delegation.provider, delegation.model].map(textOrDash).join(' / ');
  const moaStatus = moa.available ? (moa.enabled === false ? '可用 / 未启用' : '可用') : '不可用';
  const moaTools = Array.isArray(moa.tools) && moa.tools.length ? moa.tools.join(', ') : '-';
  return `
    <div class="profile-status-grid">
      <div><span>服务状态</span><span class="modal-status-value" title="${escapeHtml(textOrDash(profile.service_status))}">${badge(profile.service_status)}</span></div>
      <div><span>网关状态</span><span class="modal-status-value" title="${escapeHtml(textOrDash(profile.gateway_service))}">${badge(profile.gateway_service)}</span></div>
      <div><span>API 状态</span><span class="modal-status-value" title="${escapeHtml(textOrDash(profile.api_status))}">${badge(profile.api_status)}</span></div>
      <div><span>运行模式</span><strong title="${escapeHtml(textOrDash(profile.manager_mode))}">${escapeHtml(textOrDash(profile.manager_mode))}</strong></div>
    </div>
    <section class="modal-section">
      <h3>运行概览</h3>
      <dl class="detail-list">
        ${detailRow('配置/Profile', escapeHtml(textOrDash(profile.profile)), 'mono')}
        ${detailRow('Agent 版本', escapeHtml(textOrDash(profile.agent_version)), 'mono')}
        ${detailRow('主模型', escapeHtml(textOrDash(profile.model)), 'wrap-value')}
        ${detailRow('模型提供商', escapeHtml(textOrDash(profile.provider)), 'wrap-value')}
        ${detailRow('使用模式', escapeHtml(textOrDash(profile.usage_mode)))}
        ${detailRow('Provider/模型配置刷新时间', escapeHtml(formatDateTime(profile.auth_refreshed_at)))}
        ${detailRow('定时任务 活动/总数', escapeHtml(formatPair(profile.scheduled_jobs_active, profile.scheduled_jobs_total)))}
        ${detailRow('会话 活动/总数', escapeHtml(formatPair(profile.sessions_active, profile.sessions_total)) + (profile.sessions_has_more ? ' <span class="estimate-mark">分页上限</span>' : ''))}
        ${detailRow('输入/输出/总 Token', escapeHtml(tokenBreakdown(usage)) + (usage.estimated ? ' <span class="estimate-mark">估算</span>' : ''), 'mono')}
        ${detailRow('Token 来源', escapeHtml(tokenSourceText(usage.source)))}
        ${detailRow('Token 窗口 起/止', escapeHtml(tokenWindow), 'wrap-value')}
      </dl>
    </section>
    <section class="modal-section">
      <h3>配置摘要</h3>
      <div class="modal-metric-grid">
        ${modalMetric('主模型', main.model || profile.model)}
        ${modalMetric('提供商', main.provider || profile.provider)}
        ${modalMetric('Base URL', main.base_url, 'mono')}
        ${modalMetric('并发 / 超时', `${textOrDash(main.concurrency)} / ${textOrDash(main.timeout_seconds)} s`)}
      </div>
      <dl class="detail-list compact-details">
        ${detailRow('Delegation 模型', escapeHtml(delegationText), 'wrap-value')}
        ${detailRow('Delegation 推理强度', escapeHtml(textOrDash(delegation.reasoning_effort)))}
        ${detailRow('子任务并发 / 深度 / 超时', escapeHtml(`${textOrDash(delegation.max_concurrent_children)} / ${textOrDash(delegation.max_spawn_depth)} / ${textOrDash(delegation.child_timeout_seconds)} s`))}
      </dl>
      <div class="modal-table-wrap">
        <table class="data modal-data-table auxiliary-table">
          <thead><tr><th>辅助模型</th><th>模型</th><th>提供商</th><th>来源</th><th>超时(s)</th><th>并发</th><th>Base URL</th></tr></thead>
          <tbody>${auxiliaryModelRows(config)}</tbody>
        </table>
      </div>
    </section>
    <section class="modal-section modal-two-column">
      <div>
        <h3>容器挂载点</h3>
        <div class="modal-table-wrap"><table class="data modal-data-table volumes-table"><thead><tr><th>挂载路径</th></tr></thead><tbody>${volumeRows(config)}</tbody></table></div>
      </div>
      <div>
        <h3>Mixture of Agents</h3>
        <dl class="detail-list compact-details">
          ${detailRow('状态', escapeHtml(moaStatus))}
          ${detailRow('名称', escapeHtml(textOrDash(moa.label || moa.name)), 'wrap-value')}
          ${detailRow('已配置', escapeHtml(booleanText(moa.configured)))}
          ${detailRow('工具', escapeHtml(moaTools), 'wrap-value mono')}
          ${detailRow('错误', escapeHtml(textOrDash(moa.error)), 'wrap-value')}
        </dl>
      </div>
    </section>
    <section class="modal-section">
      <h3>采集状态</h3>
      <dl class="detail-list compact-details">
        ${detailRow('数据更新时间', escapeHtml(formatDateTime(profile.updated_at)))}
        ${detailRow('快照接收时间', escapeHtml(formatDateTime(profile.received_at)))}
        ${detailRow('数据状态', profile.stale ? '<span class="badge warn">陈旧</span>' : '<span class="badge ok">最新</span>')}
        ${detailRow('采集错误', escapeHtml(errorText), 'wrap-value')}
      </dl>
    </section>`;
}

function renderProfileModal(profile){
  byId('profileModalTitle').textContent = `${textOrDash(profile.profile)} 详情`;
  const stateBadge = byId('profileModalState');
  stateBadge.className = `badge ${statusTone(profile.service_status)}`;
  stateBadge.textContent = statusText(profile.service_status);
  stateBadge.title = textOrDash(profile.service_status);
  byId('profileModalContent').innerHTML = profileModalMarkup(profile);
}

function openProfileModal(index, trigger){
  const profile = dashboardState.view?.profiles?.[index];
  if(!profile) return;
	closeDeviceDiagnostics();
  dashboardState.selectedProfileIndex = index;
  dashboardState.modalTrigger = trigger || document.activeElement;
  renderProfileModal(profile);
  byId('profileModal').hidden = false;
  document.body.classList.add('modal-open');
  byId('profileModalClose').focus();
}

function closeProfileModal(){
  const modal = typeof document === 'undefined' ? null : byId('profileModal');
  if(!modal || modal.hidden) return;
  modal.hidden = true;
  document.body.classList.remove('modal-open');
  dashboardState.selectedProfileIndex = null;
  dashboardState.modalTrigger?.focus?.();
  dashboardState.modalTrigger = null;
}

function openDeviceDiagnostics(trigger){
  if(!dashboardState.view?.host) return;
  closeProfileModal();
  dashboardState.deviceDiagnosticsTrigger = trigger || document.activeElement;
  renderDeviceDiagnostics(dashboardState.view);
  byId('deviceDiagnosticsModal').hidden = false;
  document.body.classList.add('modal-open');
  byId('deviceDiagnosticsClose').focus();
}

function closeDeviceDiagnostics(){
  const modal = typeof document === 'undefined' ? null : byId('deviceDiagnosticsModal');
  if(!modal || modal.hidden) return;
  modal.hidden = true;
  document.body.classList.remove('modal-open');
  dashboardState.deviceDiagnosticsTrigger?.focus?.();
  dashboardState.deviceDiagnosticsTrigger = null;
}

function statsUrl(){
  return `/json/stats.json?_=${Date.now()}`;
}

async function fetchStats(fetchImplementation = fetch){
  const response = await fetchImplementation(statsUrl(), { cache: 'no-store' });
  if(!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function fetchGlobalTokens(fetchImplementation = fetch, expectedGeneration = dashboardState.globalModulesGeneration){
  if(!dashboardState.globalTokensEnabled || dashboardState.globalModulesStatus === 'unavailable') return null;
  try{
    const response = await fetchImplementation(`/json/global/tokens.json?_=${Date.now()}`, {cache: 'no-store'});
    if(!response.ok) throw new Error('global tokens cache unavailable');
    const state = await response.json();
    if(expectedGeneration !== dashboardState.globalModulesGeneration || !dashboardState.globalTokensEnabled) return null;
    dashboardState.globalTokensState = state;
    dashboardState.globalTokensError = null;
  }catch(_error){
    if(expectedGeneration !== dashboardState.globalModulesGeneration || !dashboardState.globalTokensEnabled) return null;
    dashboardState.globalTokensState = null;
    dashboardState.globalTokensError = 'dashboard_read_failed';
  }
  if(dashboardState.activePage === 'tokens') renderTokensPage();
  if(dashboardState.activePage === 'devices' && dashboardState.currentStats){
    renderGlobalOverview(selectableDevices(dashboardState.currentStats));
  }
  return dashboardState.globalTokensState;
}

async function refreshGlobalModules(fetchImplementation = fetch){
  const requestId = ++dashboardState.globalModulesRequestId;
  const requestGeneration = ++dashboardState.globalModulesGeneration;
  try{
    const response = await fetchImplementation(`/json/global/modules.json?_=${Date.now()}`, {cache: 'no-store'});
    if(!response.ok) throw new Error('global module discovery unavailable');
    const documentValue = await response.json();
    if(!Array.isArray(documentValue?.modules)) throw new Error('invalid global module discovery response');
    if(requestId !== dashboardState.globalModulesRequestId) return dashboardState.globalTokensEnabled;
    dashboardState.globalModulesLoaded = true;
    dashboardState.globalModulesStatus = 'available';
    dashboardState.globalModulesError = null;
    dashboardState.globalTokensEnabled = documentValue.modules.some(module => module?.id === 'tokens');
    dashboardState.globalTokensState = null;
    dashboardState.globalTokensError = null;
    if(!dashboardState.globalTokensEnabled){
      dashboardState.globalModulesStatus = 'disabled';
      dashboardState.globalTokensState = null;
      dashboardState.globalTokensError = null;
      const summary = byId('globalTokensSummary');
      if(summary) summary.innerHTML = '';
    }
  }catch(_error){
    if(requestId !== dashboardState.globalModulesRequestId) return dashboardState.globalTokensEnabled;
    dashboardState.globalModulesStatus = 'unavailable';
    dashboardState.globalModulesError = 'module_discovery_unavailable';
    dashboardState.globalTokensState = null;
    dashboardState.globalTokensError = null;
  }
  const tab = byId('tokensTab');
  if(tab) tab.hidden = !dashboardState.globalTokensEnabled && dashboardState.globalModulesStatus !== 'unavailable';
  const pageBeforeVisibility = dashboardState.activePage;
  applyPageVisibility();
  if(pageBeforeVisibility !== dashboardState.activePage && dashboardState.currentStats){
    renderDashboard(buildViewModel(dashboardState.currentStats, dashboardState.selectedDeviceId));
  }
  if(dashboardState.globalTokensEnabled){
    if(dashboardState.activePage === 'tokens'){
      if(byId('dashboard')) byId('dashboard').hidden = false;
      if(byId('pageState')) byId('pageState').hidden = true;
    }
    if(dashboardState.activePage === 'devices' && dashboardState.currentStats) renderGlobalOverview(selectableDevices(dashboardState.currentStats));
    if(dashboardState.globalModulesError){
      if(dashboardState.activePage === 'tokens') renderTokensPage();
      if(dashboardState.activePage === 'devices' && dashboardState.currentStats) renderGlobalOverview(selectableDevices(dashboardState.currentStats));
    }else{
      await fetchGlobalTokens(fetchImplementation, requestGeneration);
    }
  }else if(dashboardState.globalModulesStatus === 'disabled' && dashboardState.activePage === 'devices' && dashboardState.currentStats){
    renderGlobalOverview(selectableDevices(dashboardState.currentStats));
  }else if(dashboardState.globalModulesStatus === 'unavailable'){
    if(dashboardState.activePage === 'tokens'){
      if(byId('dashboard')) byId('dashboard').hidden = false;
      if(byId('pageState')) byId('pageState').hidden = true;
      renderGlobalOverview(selectableDevices(dashboardState.currentStats));
      applyPageVisibility();
      renderTokensPage();
    }else if(dashboardState.activePage === 'devices' && dashboardState.currentStats){
      renderGlobalOverview(selectableDevices(dashboardState.currentStats));
    }
  }
  return dashboardState.globalTokensEnabled;
}

function createRefreshController(options){
  const fetchStatsDocument = options.fetchStats;
  const onSuccess = options.onSuccess || (() => {});
  const onError = options.onError || (() => {});
  const onBusy = options.onBusy || (() => {});
  const setIntervalImplementation = options.setIntervalFn || setInterval;
  const clearIntervalImplementation = options.clearIntervalFn || clearInterval;
  let intervalId = null;
  let busy = false;

  async function refresh(reason = 'manual'){
    if(busy) return false;
    busy = true;
    onBusy(true, reason);
    try{
      const documentValue = await fetchStatsDocument(reason);
      onSuccess(documentValue, reason);
      return true;
    }catch(error){
      onError(error, reason);
      return false;
    }finally{
      busy = false;
      onBusy(false, reason);
    }
  }

  function stop(){
    if(intervalId !== null){
      clearIntervalImplementation(intervalId);
      intervalId = null;
    }
  }

  function start(){
    stop();
    intervalId = setIntervalImplementation(() => refresh('auto'), REFRESH_INTERVAL_MS);
    return intervalId;
  }

  return { refresh, start, stop, isBusy: () => busy };
}

function updateRefreshState(isBusy){
  const button = byId('refreshButton');
  button.disabled = isBusy;
  button.setAttribute('aria-busy', String(isBusy));
  button.classList.toggle('is-loading', isBusy);
  button.title = isBusy ? '正在刷新' : '刷新数据';
  button.setAttribute('aria-label', button.title);
}

function applySuccessfulDocument(documentValue){
  const currentStats = normalizeStatsPayload(documentValue);
  const route = parseDashboardHash(
    typeof window === 'undefined' ? '' : window.location.hash
  );
  const storedDeviceId = readStoredDeviceId(browserStorage());
  const activePage = dashboardPageForDocument(
    currentStats, route.page, dashboardState.globalModulesStatus
  );
  const globalRoute = ['devices', 'tokens', 'diagnostics'].includes(activePage);
  const devices = selectableDevices(currentStats);
  const retainedSelection = route.deviceId || dashboardState.selectedDeviceId || storedDeviceId;
  const selection = globalRoute
    ? {selectedDeviceId: devices.some(device => device.device_id === retainedSelection) ? retainedSelection : resolveDeviceSelection(currentStats, null, storedDeviceId).selectedDeviceId, recovered: false}
    : resolveDeviceSelection(currentStats, route.deviceId, dashboardState.selectedDeviceId || storedDeviceId);
  dashboardState.currentStats = currentStats;
  dashboardState.activePage = activePage;
  dashboardState.selectedDeviceId = selection.selectedDeviceId;
  dashboardState.deviceSelectionNotice = selection.recovered || route.needsRewrite
    ? '原设备选择已失效，已恢复到可用设备。'
    : '';
  if(selection.selectedDeviceId) writeStoredDeviceId(browserStorage(), selection.selectedDeviceId);
  dashboardState.lastSuccessAt = new Date();
  const view = buildViewModel(currentStats, selection.selectedDeviceId);
  renderDashboard(view);
  replaceDashboardHash();
  byId('lastUpdate').textContent = `上次刷新 ${formatDateTime(dashboardState.lastSuccessAt)}`;
  void refreshGlobalModules();
}

function applyRefreshError(error){
  if(dashboardState.activePage === 'tokens' && (dashboardState.globalTokensEnabled || dashboardState.globalModulesStatus === 'unavailable')){
    byId('dashboard').hidden = false;
    byId('deviceSelector').hidden = true;
    byId('pageState').hidden = true;
    renderTokensPage();
    return;
  }
  if(!dashboardState.currentStats) byId('dashboard').hidden = true;
  setPageState(dashboardCondition(dashboardState.view || {host: null}, error));
}

function bindInteractions(){
  let light = false;
  try { light = window.localStorage.getItem('hardwarestatus.theme') === 'light'; } catch(_error){}
  document.body.classList.toggle('light', light);
  window.HardwareTopology?.bind({
    refresh: () => { if(dashboardState.view) renderDashboard(dashboardState.view); },
    open: (id, page) => { if(selectDevice(id) && page !== 'home') setActivePage(page); }
  });
  window.HardwareOrbit?.bind({
    open: (id, page) => { if(selectDevice(id) && page && page !== 'home') setActivePage(page); }
  });
  byId('refreshButton').addEventListener('click', () => {
    dashboardState.controller?.refresh('manual');
    if(dashboardState.activePage === 'tokens') void fetchGlobalTokens();
  });
  byId('deviceDiagnosticsButton').addEventListener('click', event => openDeviceDiagnostics(event.currentTarget));
  byId('allDevicesButton').addEventListener('click', () => setActivePage('devices'));
  const openCard = event => {
    const card = event.target.closest('.global-device-card');
    if(card) selectDevice(card.dataset.deviceId);
  };
  for(const container of [byId('globalPhysicalCards'), byId('globalVirtualCards')]){
    container.addEventListener('click', openCard);
    container.addEventListener('keydown', event => {
      if(!['Enter', ' '].includes(event.key)) return;
      const card = event.target.closest('.global-device-card');
      if(!card) return;
      event.preventDefault();
      selectDevice(card.dataset.deviceId);
    });
  }
  const diagnosticTabs = byId('diagnosticsDeviceTabs');
  const selectDiagnosticTab = button => {
    const id = button?.dataset.diagnosticDevice;
    if(!selectableDevices(dashboardState.currentStats).some(device => device.device_id === id)) return;
    dashboardState.selectedDeviceId = id;
    writeStoredDeviceId(browserStorage(), id);
    renderDashboard(buildViewModel(dashboardState.currentStats, id));
    replaceDashboardHash();
    diagnosticTabs.querySelector('[aria-selected="true"]')?.focus();
  };
  diagnosticTabs.addEventListener('click', event => selectDiagnosticTab(event.target.closest('[data-diagnostic-device]')));
  diagnosticTabs.addEventListener('keydown', event => {
    if(!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    const tabs = [...diagnosticTabs.querySelectorAll('[data-diagnostic-device]')];
    if(!tabs.length) return;
    event.preventDefault();
    const current = tabs.indexOf(document.activeElement);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 :
      (current + (event.key === 'ArrowLeft' ? -1 : 1) + tabs.length) % tabs.length;
    selectDiagnosticTab(tabs[next]);
  });
  byId('globalTokensSummary').addEventListener('click', () => setActivePage('tokens'));
  byId('globalTokensSummary').addEventListener('keydown', event => {
    if(event.key === 'Enter' || event.key === ' '){ event.preventDefault(); setActivePage('tokens'); }
  });
  for(const tab of document.querySelectorAll('[data-page-target]')){
    tab.addEventListener('click', () => setActivePage(tab.dataset.pageTarget));
    tab.addEventListener('keydown', event => {
      if(!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const pages = [...document.querySelectorAll('[data-page-target]')].filter(item => !item.hidden).map(item => item.dataset.pageTarget);
			const current = pages.indexOf(dashboardState.activePage);
			const nextPage = event.key === 'Home' ? pages[0] : event.key === 'End' ? pages[pages.length - 1] : event.key === 'ArrowLeft' ? pages[(current - 1 + pages.length) % pages.length] : pages[(current + 1) % pages.length];
      setActivePage(nextPage);
      byId(`${nextPage}Tab`).focus();
    });
  }
  byId('tokensContent').addEventListener('change', event => {
    if(event.target?.id !== 'tokensRange') return;
    const value = Number(event.target.value);
    if([7, 30, 90].includes(value)) dashboardState.tokensRangeDays = value;
    renderTokensPage();
  });
  const selectSidebarDevice = event => {
    const button = event.target.closest('.device-button');
    if(button) selectDevice(button.dataset.deviceId);
  };
  for(const group of [byId('physicalDeviceButtons'), byId('virtualDeviceButtons')]) group.addEventListener('click', selectSidebarDevice);
  byId('deviceSelect').addEventListener('change', event => {
    selectDevice(event.target.value);
  });
  byId('sidebarCollapseButton').addEventListener('click', () => {
    const layout = document.querySelector('.dashboard-layout');
    if(!layout) return;
    const storage = browserStorage();
    const compactViewport = window.matchMedia?.('(min-width: 721px) and (max-width: 1024px)').matches === true;
    if(compactViewport){
      const collapsed = layout.classList.contains('sidebar-collapsed');
      if(collapsed){
        if(storage?.getItem?.('hardwarestatus.sidebarCollapsed') === 'true') storage?.setItem?.('hardwarestatus.sidebarCollapsed', 'false');
        dashboardState.sidebarAutoExpanded = true;
      } else {
        dashboardState.sidebarAutoExpanded = false;
      }
    } else {
      const collapsed = !layout.classList.contains('sidebar-collapsed');
      storage?.setItem?.('hardwarestatus.sidebarCollapsed', String(collapsed));
      dashboardState.sidebarAutoExpanded = false;
    }
    applySidebarLayout(layout);
  });
  if(!dashboardState.resizeHandler){
    dashboardState.resizeHandler = () => {
      if(dashboardState.resizeFrame !== null) return;
      dashboardState.resizeFrame = requestAnimationFrame(() => {
        dashboardState.resizeFrame = null;
        applySidebarLayout(document.querySelector('.dashboard-layout'));
      });
    };
    window.addEventListener('resize', dashboardState.resizeHandler, {passive: true});
  }
  const resizeHandle = byId('sidebarResizeHandle');
  resizeHandle.addEventListener('pointerdown', event => {
    if(event.button !== 0) return;
    const layout = document.querySelector('.dashboard-layout');
    if(!layout || layout.classList.contains('sidebar-collapsed')) return;
    event.preventDefault();
    resizeHandle.setPointerCapture(event.pointerId);
    const move = moveEvent => {
      const width = clamp(moveEvent.clientX - layout.getBoundingClientRect().left, 180, 360);
      layout.style.setProperty('--device-sidebar-width', `${width}px`);
      browserStorage()?.setItem?.('hardwarestatus.sidebarWidth', String(Math.round(width)));
    };
    const done = () => {
      resizeHandle.removeEventListener('pointermove', move);
      resizeHandle.removeEventListener('pointerup', done);
      resizeHandle.removeEventListener('pointercancel', done);
    };
    resizeHandle.addEventListener('pointermove', move);
    resizeHandle.addEventListener('pointerup', done);
    resizeHandle.addEventListener('pointercancel', done);
  });
  resizeHandle.addEventListener('keydown', event => {
    if(!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const layout = document.querySelector('.dashboard-layout');
    if(!layout) return;
    const current = Number.parseInt(getComputedStyle(layout).getPropertyValue('--device-sidebar-width'), 10) || 250;
    const next = event.key === 'Home' ? 180 : event.key === 'End' ? 360 : clamp(current + (event.key === 'ArrowRight' ? 12 : -12), 180, 360);
    layout.style.setProperty('--device-sidebar-width', `${next}px`);
    browserStorage()?.setItem?.('hardwarestatus.sidebarWidth', String(next));
  });
  const unifiPorts = byId('unifiPorts');
  unifiPorts.addEventListener('click', event => {
    const tab = event.target.closest('[data-unifi-device-tab]');
    if(tab) setUniFiDeviceTab(unifiPorts, tab.dataset.unifiDeviceTab);
  });
  unifiPorts.addEventListener('keydown', event => {
    const tab = event.target.closest('[data-unifi-device-tab]');
    if(!tab || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const tabs = [...unifiPorts.querySelectorAll('[data-unifi-device-tab]')];
    const current = tabs.indexOf(tab);
    const nextIndex = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (current + (event.key === 'ArrowLeft' ? -1 : 1) + tabs.length) % tabs.length;
    const next = tabs[nextIndex];
    setUniFiDeviceTab(unifiPorts, next.dataset.unifiDeviceTab);
    next.focus();
  });
  byId('profilesBody').addEventListener('click', event => {
    const row = event.target.closest('.profile-row');
    if(row) openProfileModal(Number(row.dataset.profileIndex), row);
  });
  byId('profilesBody').addEventListener('keydown', event => {
    const row = event.target.closest('.profile-row');
    if(row && (event.key === 'Enter' || event.key === ' ')){
      event.preventDefault();
      openProfileModal(Number(row.dataset.profileIndex), row);
    }
  });
  byId('profileModalClose').addEventListener('click', closeProfileModal);
  byId('profileModal').addEventListener('click', event => {
    if(event.target === byId('profileModal')) closeProfileModal();
  });
  byId('deviceDiagnosticsClose').addEventListener('click', closeDeviceDiagnostics);
  byId('deviceDiagnosticsModal').addEventListener('click', event => {
    if(event.target === byId('deviceDiagnosticsModal')) closeDeviceDiagnostics();
  });
  document.addEventListener('keydown', event => {
    if(event.key === 'Escape'){
      if(!byId('deviceDiagnosticsModal').hidden) closeDeviceDiagnostics();
      else closeProfileModal();
    }
  });
}

function initDashboard(){
  dashboardState.controller?.stop();
  const initialRoute = parseDashboardHash(window.location.hash);
  dashboardState.activePage = initialRoute.page;
  applyPageVisibility();
  setPageState({kind: 'loading', title: '正在加载', message: '正在读取 stats.json'});
  bindInteractions();
  dashboardState.controller = createRefreshController({
    fetchStats: () => fetchStats(),
    onSuccess: applySuccessfulDocument,
    onError: applyRefreshError,
    onBusy: updateRefreshState
  });
  dashboardState.controller.refresh('initial');
  dashboardState.controller.start();
  void refreshGlobalModules();
  if(dashboardState.resizeHandler) window.removeEventListener('resize', dashboardState.resizeHandler);
  dashboardState.resizeHandler = () => {
    if(dashboardState.resizeFrame !== null) cancelAnimationFrame(dashboardState.resizeFrame);
    dashboardState.resizeFrame = requestAnimationFrame(() => {
      dashboardState.resizeFrame = null;
      fitOverviewSingleLineValues();
    });
  };
  window.addEventListener('resize', dashboardState.resizeHandler);
  if(dashboardState.hashchangeHandler) window.removeEventListener('hashchange', dashboardState.hashchangeHandler);
  dashboardState.hashchangeHandler = () => {
    const route = parseDashboardHash(window.location.hash);
    if(!dashboardState.currentStats) return;
    const current = dashboardState.currentStats;
    const stored = readStoredDeviceId(browserStorage());
    const activePage = dashboardPageForDocument(
      current, route.page, dashboardState.globalModulesStatus
    );
    if(['devices', 'tokens'].includes(activePage)){
      const devices = selectableDevices(current);
      const retained = route.deviceId || dashboardState.selectedDeviceId || stored;
      dashboardState.selectedDeviceId = devices.some(device => device.device_id === retained)
        ? retained
        : resolveDeviceSelection(current, null, stored).selectedDeviceId;
      dashboardState.activePage = activePage;
      dashboardState.deviceSelectionNotice = route.needsRewrite ? '无效的页面参数已清理。' : '';
      renderDashboard(buildViewModel(current, dashboardState.selectedDeviceId));
      replaceDashboardHash();
      return;
    }
    const selection = resolveDeviceSelection(current, route.deviceId, dashboardState.selectedDeviceId || stored);
    dashboardState.selectedDeviceId = selection.selectedDeviceId;
    dashboardState.activePage = activePage;
    dashboardState.deviceSelectionNotice = selection.recovered || route.needsRewrite
      ? '原设备选择已失效，已恢复到可用设备。'
      : '';
    if(selection.selectedDeviceId) writeStoredDeviceId(browserStorage(), selection.selectedDeviceId);
    renderDashboard(buildViewModel(current, selection.selectedDeviceId));
    replaceDashboardHash();
  };
  window.addEventListener('hashchange', dashboardState.hashchangeHandler);
  if(dashboardState.pagehideHandler) window.removeEventListener('pagehide', dashboardState.pagehideHandler);
  dashboardState.pagehideHandler = () => {
    dashboardState.controller?.stop();
    window.removeEventListener('resize', dashboardState.resizeHandler);
    window.removeEventListener('hashchange', dashboardState.hashchangeHandler);
    if(dashboardState.resizeFrame !== null) cancelAnimationFrame(dashboardState.resizeFrame);
  };
  window.addEventListener('pagehide', dashboardState.pagehideHandler, { once: true });
}

const exported = {
  REFRESH_INTERVAL_MS,
  DEVICE_STORAGE_KEY,
  LEGACY_DEVICE_STORAGE_KEY,
  MAX_UI_DEVICES,
  approximateDays,
  buildViewModel,
  physicalOverviewMarkup,
	globalDeviceCardMarkup,
	globalComponentRows,
	deviceConfiguredCollectors,
  collectorConfigurationState,
	collectorRuntimeState,
  collectorDataEvidence,
	collectorDataState,
	sidebarCompactIds,
	sidebarLayoutPreferences,
	tokensOverviewMarkup,
  canonicalDashboardHash,
  cleanCpuModel,
  conciseOsVersion,
  collectWarnings,
  cpuLogicalProcessorText,
  createRefreshController,
  dashboardCondition,
  deviceDisplayName,
	deviceDiagnosticsMarkup,
	collectionDiagnosticsMarkup,
	deviceShortName,
	luckyIsConfigured,
	easytierIsConfigured,
  unifiIsConfigured,
  unifiErrorText,
  unifiTransportSummary,
  unifiApiStatusText,
  unifiCollectionStatus,
  unifiCollectionStatusText,
  unifiCollectionStatusMarkup,
  unifiApiTelemetryMarkup,
  unifiPortTelemetryMarkup,
  unifiPortStatusMarkup,
  unifiPortErrorText,
  unifiPortConnectorText,
  unifiWanMarkup,
  unifiPortLinkText,
  unifiPortMaxSpeedText,
  unifiPortPoeText,
  unifiPortRate,
  unifiLinkBandwidth,
  unifiSystemRows,
  unifiSystemCards,
  unifiFanRows,
  unifiPowerRows,
  unifiPowerSectionVisible,
  unifiRPSSectionVisible,
  unifiRPSMarkup,
  unifiStorageRows,
  unifiGatewayDiskUsage,
  unifiStorageMarkup,
  fittedFontSize,
  formatBytes,
	formatCelsius,
  formatTrafficBytes,
  formatUptimeHours,
	filesystemBackingDisks,
	easytierCommandAvailable,
	easytierOverviewText,
	filesystemItemsForView,
	dataFilesystemItemsForView,
	luckyServiceSummaryItems,
  diskPowerOnText,
  homeDiskUsage,
	memoryDetailsForView,
	memoryUsedPercent,
	ipv6UdpDirectText,
  maximumTemperature,
  physicalDisksForView,
  renderFilesystemDetails,
  renderPhysicalDiskRows,
  formatPair,
  profileSummary,
  modelBreakdown,
  normalizeStatsPayload,
  normalizedDeviceStatus,
  percentage,
  pageFromHash,
  dashboardPageForDocument,
  parseDashboardHash,
  profileModalMarkup,
  readStoredDeviceId,
  resolveDeviceSelection,
  normalizePageName,
  selectableDevices,
  selectSingleHost,
  statsUrl,
  statusTone,
	smartHomeMarkup,
  tokenSourceText,
  tokenBreakdown,
	tokensCompactCount,
	tokensGlobalMarkup,
	tokensRangeUsage,
	tokensDistribution,
	temperatureSensorEntries,
  usageBand,
  validDeviceId,
  writeStoredDeviceId
};

if(typeof module !== 'undefined' && module.exports) module.exports = exported;
if(typeof window !== 'undefined'){
  window.HardwareStatusDashboard = exported;
  window.HermesStatusDashboard = exported;
}
if(typeof document !== 'undefined') document.addEventListener('DOMContentLoaded', initDashboard, { once: true });
