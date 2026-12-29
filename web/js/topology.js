/* The topology is operator configured; all telemetry comes from the Server projection. */
(function(root, factory){
  const api = factory();
  if(typeof module === 'object' && module.exports) module.exports = api;
  if(root) root.HardwareTopology = api;
})(typeof window === 'undefined' ? null : window, function(){
  'use strict';
  const labels = {
    zh: {title:'基础设施拓扑', topology:'拓扑视图', legacy:'设备列表', language:'拓扑语言',
      internet:'互联网', site:'站点', gateway:'UniFi 网关', device:'物理机', service:'服务',
      unknown:'未观测', stale:'数据过期', disabled:'未开启', failed:'采集失败', unsupported:'不适用',
      degraded:'部分异常', never_seen:'从未上线', identity_error:'身份异常', online:'在线', offline:'离线', running:'运行中', stopped:'已停止', standby:'备用', active:'主用',
      interface:'接口', link:'链路', reach:'网络可达', isp:'运营商', role:'角色', source:'采集来源', configured:'配置地址',
      subnet:'网段', rx:'下载', tx:'上传', components:'组件与诊断', details:'查看详情',
      collector:'采集状态', yes:'是', no:'否', unassigned:'未归属', invalid:'拓扑配置无效，已显示设备列表。',
      runtime:'运行状态', available:'采集成功', partial:'部分可用', not_observed:'未观测', not_applicable:'不适用',
      hardware:'硬件', filesystem:'文件系统', smart:'SMART / RAID', docker:'Docker', hermes:'Hermes', unifi:'UniFi', lucky:'Lucky', easytier:'EasyTier',
      preview:'合成预览数据，仅用于界面验收', empty:'未绑定采集来源', notConfigured:'未配置', keystone:'Keystone 尚无已验证的数据源'},
    en: {title:'Infrastructure topology', topology:'Topology', legacy:'Device list', language:'Topology language',
      internet:'Internet', site:'Site', gateway:'UniFi gateway', device:'Physical machine', service:'Service',
      unknown:'Not observed', stale:'Stale', disabled:'Disabled', failed:'Collection failed', unsupported:'Not applicable',
      degraded:'Degraded', never_seen:'Never seen', identity_error:'Identity error', online:'Online', offline:'Offline', running:'Running', stopped:'Stopped', standby:'Standby', active:'Active',
      interface:'Interface', link:'Link', reach:'Reachability', isp:'ISP', role:'Role', source:'Source', configured:'Configured address',
      subnet:'Subnet', rx:'Download', tx:'Upload', components:'Components and diagnostics', details:'View details',
      collector:'Collection', yes:'Yes', no:'No', unassigned:'Unassigned', invalid:'Invalid topology; showing device list.',
      runtime:'Runtime', available:'Collected', partial:'Partial', not_observed:'Not observed', not_applicable:'Not applicable',
      hardware:'Hardware', filesystem:'Filesystem', smart:'SMART / RAID', docker:'Docker', hermes:'Hermes', unifi:'UniFi', lucky:'Lucky', easytier:'EasyTier',
      preview:'Synthetic preview data · UI review only', empty:'No source bound', notConfigured:'Not configured', keystone:'No verified Keystone source'}
  };
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const obj = value => value && typeof value === 'object' && !Array.isArray(value) ? value : {};
  const array = value => Array.isArray(value) ? value : [];
  const col = {internet:1, site:2, gateway:2, device:3, service:4};
  const tone = state => ['online','running','active'].includes(state) ? 'ok' :
    ['offline','stopped','failed'].includes(state) ? 'err' :
    ['stale','standby','degraded'].includes(state) ? 'warn' : 'neutral';

  function rate(value){
    if(typeof value !== 'number' || !Number.isFinite(value) || value < 0) return '—';
    let bits = value * 8, unit = 0;
    const units = ['bps','Kbps','Mbps','Gbps'];
    while(bits >= 1000 && unit < units.length - 1){ bits /= 1000; unit++; }
    return (unit ? bits.toFixed(1) : Math.round(bits)) + ' ' + units[unit];
  }

  function sourceFor(node, servers, keystone){
    if(node.collector === 'keystone'){
      const snapshot = obj(keystone);
      if(snapshot.status === 'collection_failed') return {state:'failed'};
      const target = array(snapshot.targets).find(t => t.target_id === node.target_id);
      return target ? {domain:target, state:target.stale ? 'stale' : target.state} : {state:'unknown'};
    }
    const byID = new Map(array(servers).map(device => [device.device_id, device]));
    let fallback = null, fallbackRank = Infinity;
    const remember = (candidate, rank) => {
      if(rank < fallbackRank){ fallback = candidate; fallbackRank = rank; }
    };
    for(const binding of array(node.bindings)){
      const device = byID.get(binding.device_id);
      if(!device) continue;
      if(node.type === 'device') return {device, state: device.status || 'unknown'};
      const domain = obj(device[node.collector]);
      if(device.client_type === 'virtual'){
        const context = obj(obj(device.collection_context).collectors)[node.collector];
        if(!context || context.target_id !== node.target_id) continue;
      }
      if(Array.isArray(device.configured_collectors) && !device.configured_collectors.includes(node.collector)){
        const candidate = {device, domain, state:'disabled'};
        remember(candidate, 3);
        continue;
      }
      if(!Object.keys(domain).length) continue;
      let state = 'unknown';
      const error = obj(domain.error).code;
      const status = String(domain.status || '').toLowerCase();
      if(error === 'not_reported' || status === 'not_reported' || status === 'not_observed') state = 'unknown';
      else if(error === 'not_configured' || status === 'not_configured' || domain.configured === false) state = 'disabled';
      else if(error === 'not_installed' || status === 'unsupported' || status === 'unsupported_version') state = 'unsupported';
      else if(error || ['error','unavailable','invalid_data'].includes(status)) state = 'failed';
      else {
        let runtime = node.collector === 'unifi' ? obj(obj(obj(domain.api).telemetry).identity).status :
          node.collector === 'easytier' ? obj(domain.node).state :
          node.collector === 'lucky' ? obj(domain.service).state :
          node.collector === 'hermes' ? array(domain.profiles).map(p => p.service_status).find(Boolean) : null;
        runtime = String(runtime || '').toLowerCase();
        if(['running','stopped','online','offline','active','disabled'].includes(runtime)) state = runtime;
        else if(runtime === 'connected' || runtime === 'adopted') state = 'online';
      }
      const old = device.stale === true || ['stale','offline','never_seen','disabled','identity_error'].includes(device.status) ||
        domain.stale === true || status === 'stale';
      const candidate = {device, domain, state: old && !['disabled','unsupported'].includes(state) ? 'stale' : state};
      // A failed collector must not hide a healthy secondary source. An
      // explicitly reported target outage remains a valid observation.
      const unconfigured = domain.configured === false || status === 'not_configured' || error === 'not_configured';
      if(!old && !unconfigured && !['failed','unknown'].includes(state)) return candidate;
      remember(candidate, unconfigured ? 3 : old ? 2 : 1);
    }
    return fallback || {state:'unknown'};
  }

  // Registry devices without an explicit physical node remain visible without
  // assigning them to a site. Colons cannot occur in configured topology IDs.
  function withUnassigned(topology, servers, lang){
    const nodes = array(obj(topology).nodes);
    const bound = new Set(nodes.filter(n=>n.type === 'device').flatMap(n=>array(n.bindings).map(b=>b.device_id)));
    const unassigned = array(servers).filter(d=>d && d.client_type !== 'virtual' &&
      typeof d.device_id === 'string' && d.device_id && !bound.has(d.device_id));
    if(!unassigned.length) return topology;
    const group = {id:'unassigned:',type:'site',display_name:(labels[lang] || labels.zh).unassigned,
      unassignedGroup:true,order:Number.MAX_SAFE_INTEGER};
    return {...topology,nodes:[...nodes,group,...unassigned.map((d,i)=>({
      id:'unassigned:'+d.device_id,type:'device',display_name:d.display_name || d.device_id,
      parent:group.id,bindings:[{device_id:d.device_id}],order:i
    }))]};
  }

  // Place each subtree in a CSS grid. A site and its gateway share column two.
  function layoutNodes(topology){
    const nodes = array(obj(topology).nodes).filter(n => n && col[n.type]);
    const all = new Map(nodes.map(n => [n.id,n]));
    const visible = nodes.filter(n => n.visible !== false);
    const vis = new Set(visible.map(n => n.id));
    const parent = new Map(), children = new Map();
    for(const node of visible){
      let p = node.parent || node.site_id || '', seen = new Set([node.id]);
      while(p && !vis.has(p) && !seen.has(p)){ seen.add(p); p = all.get(p)?.parent || ''; }
      if(!vis.has(p) || seen.has(p)) p = '';
      parent.set(node.id,p);
      if(!children.has(p)) children.set(p,[]);
      children.get(p).push(node);
    }
    const sort = list => list.sort((a,b) => (a.order || 0) - (b.order || 0) || a.id.localeCompare(b.id));
    for(const list of children.values()) sort(list);
    const result = [], visited = new Set();
    let cursor = 1;
    function visit(node, depth){
      if(visited.has(node.id)) return;
      visited.add(node.id);
      const start = cursor, kids = children.get(node.id) || [];
      if(!kids.length || kids.some(k => col[k.type] === col[node.type])) cursor++;
      for(const child of kids) visit(child, depth + 1);
      if(cursor === start) cursor++;
      result.push({node, parent:parent.get(node.id), column:col[node.type], start, end:cursor, cardEnd:kids.some(k => col[k.type] === col[node.type]) ? start+1 : cursor, depth});
    }
    for(const node of children.get('') || []) visit(node,0);
    for(const node of visible) if(!visited.has(node.id)) visit(node,0);
    return result.sort((a,b) => a.start-b.start || a.column-b.column);
  }

  function stateLabel(state, t){ return t[state] || t.unknown; }
  function badge(state,t){
    return '<span class="topology-badge '+tone(state)+'"><i class="status-light '+tone(state)+'" aria-hidden="true"></i>'+escape(stateLabel(state,t))+'</span>';
  }
  function addressList(values, label){
    const list = array(values);
    return list.length ? '<div class="topology-meta"><span>'+escape(label)+'</span><div>'+list.map(v=>'<code>'+escape(v)+'</code>').join(' ')+'</div></div>' : '';
  }
  function wanMarkup(domain, stale, t){
    const wans = array(obj(obj(domain.api).telemetry).wans);
    if(!wans.length) return '<p class="topology-muted">'+escape(t.unknown)+' · WAN</p>';
    return '<div class="topology-wans">'+wans.map(wan => {
      const role = wan.role === 'backup' || wan.standby === true ? t.standby :
        wan.role === 'active' || wan.active === true ? t.active : t.unknown;
      const link = stale ? t.stale : (wan.link_state || t.unknown);
      const reach = stale ? t.stale : wan.online === true ? t.online : wan.online === false ? t.offline : t.unknown;
      return '<div class="topology-wan"><strong>'+escape(wan.name || wan.interface || wan.id || 'WAN')+'</strong>'+
        '<span>'+escape(wan.isp || t.unknown)+'</span>'+(wan.interface && wan.interface !== wan.name ? '<small>'+escape(t.interface)+': '+escape(wan.interface)+'</small>' : '')+'<small>'+escape(t.link)+': '+escape(link)+' · '+escape(t.reach)+': '+escape(reach)+' · '+escape(role)+'</small>'+
        (wan.sla_status ? '<small>SLA: '+escape(stale ? t.stale : wan.sla_status)+'</small>' : '')+'</div>';
    }).join('')+'</div>';
  }

  function componentMarkup(device, helpers, t){
    const rows = helpers.topologyComponentEvidence ? helpers.topologyComponentEvidence(device) : [];
    if(!rows.length) return '<p class="topology-muted">'+escape(t.unknown)+'</p>';
    return '<div class="global-component-list"><strong>'+escape(t.components)+'</strong><strong>'+escape(t.runtime)+'</strong><strong>'+escape(t.collector)+'</strong>'+
      rows.map(row=>'<span>'+escape(t[row.name] || row.name)+'</span><span>'+escape(t[row.runtime] || t.unknown)+'</span><span>'+escape(t[row.collection] || t.unknown)+'</span>').join('')+'</div>';
  }

  function cardMarkup(item, servers, lang, helpers, keystone){
    const n = item.node, t = labels[lang] || labels.zh, source = sourceFor(n, servers, keystone);
    const device = source.device, domain = obj(source.domain);
    let state = source.state, body = '', action = '';
    if(n.type === 'internet' || n.type === 'site') state = '';
    if(n.type === 'site' && !n.unassignedGroup) body += addressList(n.subnets, t.subnet);
    if(n.type === 'gateway'){
      body += addressList(n.addresses, t.configured);
      body += wanMarkup(domain, state === 'stale', t);
    }
    if(n.type === 'device'){
      const view = device ? helpers.buildViewModel({servers:[device]}, device.device_id) : null;
      const stale = !device || device.stale === true || ['offline','stale','never_seen','disabled'].includes(device.status);
      body += addressList(array(n.addresses).length ? n.addresses : device?.host ? [device.host] : [], t.configured);
      body += '<div class="global-resource-rings topology-rings">'+
        helpers.resourceRing(stale ? null : view?.resources?.cpuPercent,'CPU')+
        helpers.resourceRing(stale ? null : view?.resources?.memoryPercent,lang === 'en' ? 'Memory' : '内存')+
        helpers.resourceRing(stale ? null : view?.resources?.diskPercent,lang === 'en' ? 'Disk' : '硬盘')+'</div>';
      body += '<div class="topology-rates"><span>'+escape(t.rx)+' <b>'+rate(stale ? null : device?.network_rx)+'</b></span>'+
        '<span>'+escape(t.tx)+' <b>'+rate(stale ? null : device?.network_tx)+'</b></span></div>';
      if(device) body += '<details class="topology-components"><summary>'+escape(t.components)+'</summary>'+componentMarkup(device,helpers,t)+'</details>';
    }
    if(n.type === 'service'){
      if(n.collector === 'keystone'){
        if(!source.domain && state === 'unknown') body += '<p class="topology-muted">'+escape(t.keystone)+'</p>';
        if(Number.isInteger(domain.cameras?.online) && Number.isInteger(domain.cameras?.total) && state !== 'stale') body += '<p>'+escape(domain.cameras.online)+' / '+escape(domain.cameras.total)+' '+escape(lang === 'en' ? 'cameras online' : '摄像头在线')+'</p>';
        if(Number.isInteger(domain.cameras?.paired) && state !== 'stale') body += '<p>'+escape(domain.cameras.paired)+' '+escape(lang === 'en' ? 'paired cameras' : '已配对摄像头')+
          (Number.isInteger(domain.cameras.relay_running) ? ' · '+escape(domain.cameras.relay_running)+' '+escape(lang === 'en' ? 'relays running' : '转发运行中') : '')+'</p>';
        if(domain.components && state !== 'stale') body += '<p class="topology-muted">'+Object.entries(domain.components).map(([key,value])=>escape(key)+': '+escape(stateLabel(value,t))).join(' · ')+'</p>';
      }
      else if(n.collector === 'easytier'){
        const node = obj(domain.node);
        body += '<p class="topology-muted">'+escape(node.instance_name || t.unknown)+'</p>'+
          addressList(node.overlay_ipv4 ? [node.overlay_ipv4] : [], 'IP');
      }else if(n.collector === 'lucky'){
        const web = obj(domain.web_services);
        if(Number.isInteger(web.total) && state !== 'stale') body += '<p>'+escape(web.total)+' '+escape(lang === 'en' ? 'web services' : '网站服务')+'</p>';
      }else if(n.collector === 'hermes'){
        const profiles = array(domain.profiles).map(p=>p.profile).filter(Boolean);
        if(profiles.length) body += '<p class="topology-muted">'+escape(profiles.join(' · '))+'</p>';
      }
      if(!device && n.collector !== 'keystone') body += '<p class="topology-muted">'+escape(t.empty)+'</p>';
    }
    if(device && n.type !== 'site' && n.type !== 'internet'){
      const page = n.type === 'device' ? 'home' : n.collector === 'unifi' ? 'unifi' :
        n.collector === 'easytier' || n.collector === 'lucky' ? n.collector : 'home';
      action = '<button type="button" class="topology-detail" data-topology-device="'+escape(device.device_id)+'" data-topology-page="'+escape(page)+'">'+escape(t.details)+'</button>';
      if(n.type !== 'device') body += '<p class="topology-source">'+escape(t.source)+': '+escape(device.display_name || device.device_id)+'</p>';
    }
    const placement = 'grid-column:'+item.column+';grid-row:'+item.start+' / '+item.cardEnd+';--depth:'+Math.min(item.depth,4);
    return '<article class="topology-card topology-'+escape(n.type)+'" data-node="'+escape(n.id)+'" style="'+placement+'">'+
      '<div class="topology-card-head"><div><small>'+escape(t[n.type])+'</small><strong>'+escape(n.display_name)+'</strong></div>'+
      (state ? badge(state,t) : '')+'</div>'+body+action+'</article>';
  }

  let observer = null, frame = 0, lastMarkup = '', lastEdges = '', observing = false, currentMode = null, availableNow = false;
  function drawLines(canvas, layout){
    const svg = canvas.querySelector('.topology-lines');
    if(!svg || !canvas.isConnected) return;
    if(window.matchMedia('(max-width: 1099px)').matches){ svg.replaceChildren(); return; }
    const origin = canvas.getBoundingClientRect(), rects = new Map();
    for(const card of canvas.querySelectorAll('[data-node]')){
      const r = card.getBoundingClientRect();
      rects.set(card.dataset.node,{left:r.left-origin.left,right:r.right-origin.left,mid:r.top-origin.top+r.height/2});
    }
    const paths = [];
    let lane = 0;
    for(const item of layout){
      const from = rects.get(item.parent), to = rects.get(item.node.id);
      if(!from || !to) continue;
      let d;
      if(item.column === col[layout.find(x=>x.node.id === item.parent)?.node.type]){
        const x = Math.min(from.left,to.left)-12;
        d = 'M '+from.left+' '+from.mid+' H '+x+' V '+to.mid+' H '+to.left;
      }else if(item.column - col[layout.find(x=>x.node.id === item.parent)?.node.type] > 1){
        const y = origin.height - 8 - (lane++ % 8)*7;
        d = 'M '+from.right+' '+from.mid+' H '+(from.right+12)+' V '+y+' H '+(to.left-12)+' V '+to.mid+' H '+to.left;
      }else{
        const x = (from.right+to.left)/2;
        d = 'M '+from.right+' '+from.mid+' H '+x+' V '+to.mid+' H '+to.left;
      }
      paths.push('<path d="'+d+'"/>');
    }
    svg.innerHTML = paths.join('');
  }
  function schedule(canvas, layout){
    if(frame) cancelAnimationFrame(frame);
    frame = requestAnimationFrame(()=>{ frame=0; drawLines(canvas,layout); });
  }
  function render(documentValue, helpers){
    const section = document.getElementById('topologyView');
    if(!section) return;
    const topology = obj(documentValue?.topology);
    const available = topology.version === 1 && array(topology.nodes).length > 0;
    availableNow = available;
    const toggle = document.getElementById('topologyControls');
    const legacy = document.getElementById('legacyDeviceOverview');
    const warning = document.getElementById('topologyWarning');
    toggle.hidden = !available;
    warning.hidden = !documentValue?.topology_error;
    warning.textContent = (labels[currentMode?.lang] || labels.zh).invalid;
    if(!available){ const notice = document.getElementById('topologyPreviewNotice'); if(notice) notice.hidden=true; section.hidden=true; legacy.hidden=false; lastMarkup=''; if(observer) observer.disconnect(); observing=false; return; }
    if(!currentMode){
      let saved = {};
      try { saved = JSON.parse(window.localStorage.getItem('hardwarestatus.topologyView') || '{}'); } catch(_e){}
      currentMode = {view:saved.view === 'legacy' ? 'legacy' : 'topology',lang:saved.lang === 'en' ? 'en' : 'zh'};
    }
    const t = labels[currentMode.lang];
    section.hidden = currentMode.view !== 'topology';
    legacy.hidden = currentMode.view !== 'legacy';
    toggle.querySelector('[data-view-toggle]').textContent = currentMode.view === 'topology' ? t.legacy : t.topology;
    toggle.querySelector('[data-lang-toggle]').textContent = currentMode.lang === 'zh' ? 'English' : '中文';
    toggle.querySelector('[data-lang-toggle]').setAttribute('aria-label',t.language);
    document.getElementById('topologyTitle').textContent = t.title;
    if(section.hidden){ const notice = document.getElementById('topologyPreviewNotice'); if(notice) notice.hidden=true; if(observer) observer.disconnect(); observing=false; return; }
    const notice = document.getElementById('topologyPreviewNotice');
    if(notice){ notice.hidden = documentValue?.build?.version !== '3.3-preview'; notice.textContent = t.preview; }
    const layout = layoutNodes(withUnassigned(topology,documentValue.servers,currentMode.lang));
    const markup = layout.map(item=>cardMarkup(item,documentValue.servers,currentMode.lang,helpers,documentValue.keystone)).join('');
    const canvas = section.querySelector('.topology-canvas');
    const edges = JSON.stringify(layout.map(item=>[item.node.id,item.parent]));
    if(markup === lastMarkup && edges === lastEdges && observing) return;
    if(markup !== lastMarkup){
      const open = new Set([...canvas.querySelectorAll('[data-node] details[open]')].map(el=>el.closest('[data-node]').dataset.node));
      const focused = canvas.contains(document.activeElement) ? document.activeElement.closest('[data-node]')?.dataset.node : null;
      const focusTag = document.activeElement?.tagName;
      canvas.innerHTML = '<svg class="topology-lines" aria-hidden="true"></svg>'+markup;
      for(const card of canvas.querySelectorAll('[data-node]')){
        if(open.has(card.dataset.node)) card.querySelector('details')?.setAttribute('open','');
        if(card.dataset.node === focused){
          const target = focusTag === 'SUMMARY' ? card.querySelector('summary') : card.querySelector('button');
          target?.focus({preventScroll:true});
        }
      }
      lastMarkup = markup;
    }
    lastEdges = edges;
    const byID = new Map(layout.map(item=>[item.node.id,item]));
    const skips = layout.filter(item => {
      const p = byID.get(item.parent);
      return p && item.column-p.column > 1;
    }).length;
    canvas.classList.toggle('has-skip-lines',skips > 0);
    canvas.style.setProperty('--lanes',Math.min(skips,8));
    if(observer) observer.disconnect();
    if(typeof ResizeObserver !== 'undefined'){
      observer = new ResizeObserver(()=>schedule(canvas,layout));
      observer.observe(canvas);
      for(const card of canvas.querySelectorAll('[data-node]')) observer.observe(card);
    }
    observing = true;
    schedule(canvas,layout);
  }
  function bind(helpers){
    const controls = document.getElementById('topologyControls');
    const section = document.getElementById('topologyView');
    if(!controls || !section) return;
    controls.addEventListener('click',event=>{
      if(!currentMode) return;
      if(event.target.closest('[data-view-toggle]')) currentMode.view = currentMode.view === 'topology' ? 'legacy' : 'topology';
      else if(event.target.closest('[data-lang-toggle]')) currentMode.lang = currentMode.lang === 'zh' ? 'en' : 'zh';
      else return;
      try { window.localStorage.setItem('hardwarestatus.topologyView',JSON.stringify(currentMode)); } catch(_e){}
      helpers.refresh();
    });
    section.addEventListener('click',event=>{
      const button = event.target.closest('[data-topology-device]');
      if(button) helpers.open(button.dataset.topologyDevice,button.dataset.topologyPage);
    });
  }
  function suspend(){ if(observer) observer.disconnect(); if(frame) cancelAnimationFrame(frame); frame=0; observing=false; }
  function isActive(){ return availableNow && currentMode?.view === 'topology'; }
  return {rate,sourceFor,withUnassigned,layoutNodes,cardMarkup,render,bind,suspend,isActive,labels};
});
