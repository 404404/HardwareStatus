/* Independent web presentation of the existing topology projection. */
(function(){
  'use strict';
  const icons = {
    internet:'<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c5 5 5 13 0 18-5-5-5-13 0-18Z"/>',
    topology:'<rect x="3" y="9" width="5" height="6" rx="1"/><rect x="16" y="3" width="5" height="6" rx="1"/><rect x="16" y="15" width="5" height="6" rx="1"/><path d="M8 12h4V6h4m-4 6v6h4"/>',
    grid:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    down:'<path d="m6 9 6 6 6-6"/>',
    right:'<path d="m9 6 6 6-6 6"/>',
    close:'<path d="m6 6 12 12M18 6 6 18"/>',
    pulse:'<path d="M2 12h5l3-7 4 14 3-7h5"/>',
    alert:'<path d="m12 3 10 17H2Z"/><path d="M12 9v4m0 3v1"/>',
    arrow:'<path d="M5 12h14m-6-6 6 6-6 6"/>'
  };
  const icon = name => '<svg class="or-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(icons[name] || '')+'</svg>';
  const esc = x => String(x ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const arr = x => Array.isArray(x) ? x : [];
  const obj = x => x && typeof x === 'object' ? x : {};
  const words = {
    zh:{title:'设备总览',subtitle:'站点、设备与服务的运行状态',preview:'合成数据 · 设计预览',sites:'站点',devices:'物理机',services:'服务',attention:'需关注',
      topology:'拓扑',cards:'卡片',list:'列表',search:'搜索名称、IP 或网段',allSites:'全部站点',allClients:'全部客户端类型',allServices:'全部服务',
      abnormal:'仅显示异常',collapse:'折叠站点',expand:'展开站点',noResults:'没有匹配的设备或服务',clear:'清除筛选',
      gateway:'网关',site:'站点',device:'物理机',service:'服务',internet:'互联网',direct:'直接挂接站点或网关',unassigned:'未归属',
      ip:'IP 地址',subnets:'网段',memory:'内存',disk:'磁盘',rx:'下载',tx:'上传',unknown:'未观测',details:'详情',full:'独立页面',
      source:'采集来源',components:'组件状态',wan:'WAN 链路',role:'角色',link:'链路',reach:'可达性',isp:'运营商',
      active:'主用',backup:'备用',up:'连接',down:'断开',online:'在线',offline:'离线',running:'运行中',stopped:'已停止',
      stale:'数据过期',disabled:'未开启',failed:'采集失败',degraded:'部分异常',never_seen:'从未上线',identity_error:'身份异常',unsupported:'不适用',
      clients:'客户端',view:'视图',filters:'筛选',language:'切换语言',close:'关闭',peers:'连接',directPeers:'直连',relay:'中继',
      cameras:'摄像头在线',paired:'已配对',reader:'Reader',ai:'AI',listName:'名称',type:'类型',status:'状态',location:'站点',count:'项'},
    en:{title:'Infrastructure overview',subtitle:'Sites, devices and service status',preview:'Synthetic data · Design preview',sites:'Sites',devices:'Physical machines',services:'Services',attention:'Needs attention',
      topology:'Topology',cards:'Cards',list:'List',search:'Search names, IPs or subnets',allSites:'All sites',allClients:'All client types',allServices:'All services',
      abnormal:'Attention only',collapse:'Collapse site',expand:'Expand site',noResults:'No matching devices or services',clear:'Clear filters',
      gateway:'Gateway',site:'Site',device:'Physical machine',service:'Service',internet:'Internet',direct:'Connected to site or gateway',unassigned:'Unassigned',
      ip:'IP addresses',subnets:'Subnets',memory:'Memory',disk:'Disk',rx:'Download',tx:'Upload',unknown:'Not observed',details:'Details',full:'Open in new tab',
      source:'Collection source',components:'Component status',wan:'WAN links',role:'Role',link:'Link',reach:'Reachability',isp:'ISP',
      active:'Primary',backup:'Standby',up:'Up',down:'Down',online:'Online',offline:'Offline',running:'Running',stopped:'Stopped',
      stale:'Stale',disabled:'Disabled',failed:'Collection failed',degraded:'Degraded',never_seen:'Never seen',identity_error:'Identity error',unsupported:'Not applicable',
      clients:'Clients',view:'View',filters:'Filters',language:'Change language',close:'Close',peers:'Peers',directPeers:'Direct',relay:'Relay',
      cameras:'Cameras online',paired:'Paired',reader:'Reader',ai:'AI',listName:'Name',type:'Type',status:'Status',location:'Site',count:'items'}
  };
  const key = 'hardwarestatus.orbitPreview';
  let state = {view:'topology',lang:'zh',site:'',client:'',service:'',query:'',attention:false};
  try {
    const saved = JSON.parse(localStorage.getItem(key) || '{}');
    if(['topology','cards'].includes(saved.view)) state.view=saved.view;
    if(saved.lang==='en') state.lang='en';
  } catch(_e){}
  const folded = new Set();
  let root, data, helpers, model, bound, active=false, observer, frame=0, lastBody='', lastFocus=null;
  const t = () => words[state.lang];
  const topo = () => window.HardwareTopology;
  const save = () => { try { localStorage.setItem(key,JSON.stringify({view:state.view,lang:state.lang})); } catch(_e){} };
  const tone = s => ['online','running','active','connected','adopted'].includes(s) ? 'ok' :
    ['offline','stopped','failed','identity_error'].includes(s) ? 'bad' :
    ['stale','degraded','standby'].includes(s) ? 'warn' : 'neutral';
  const status = s => t()[s] || t().unknown;
  const badge = s => '<span class="or-status '+tone(s)+'"><i></i>'+esc(status(s))+'</span>';
  const serviceNames = {unifi:'UniFi',easytier:'EasyTier',lucky:'Lucky',hermes:'Hermes',keystone:'Keystone'};
  const kind = n => n.type==='gateway' ? t().gateway : n.type==='device' ? t().device :
    n.type==='service' ? (serviceNames[n.collector] || n.collector || t().service) : t().site;
  const source = n => topo().sourceFor(n,data.servers,data.keystone);
  const isAttention = s => ['offline','stopped','failed','identity_error','stale','degraded'].includes(s);
  const addresses = n => arr(n.addresses).length ? arr(n.addresses) : source(n).device?.host ? [source(n).device.host] : [];
  const chips = values => arr(values).map(v=>'<span class="or-chip">'+esc(v)+'</span>').join('');
  function buildModel(){
    const projected = topo().withUnassigned(data.topology,data.servers,state.lang);
    const nodes = arr(projected.nodes).filter(n=>n.visible!==false);
    const byId = new Map(nodes.map(n=>[n.id,n]));
    const parent = n => byId.get(n.parent || n.site_id);
    const siteOf = n => {
      const seen=new Set();
      while(n && !seen.has(n.id)){ if(n.type==='site') return n; seen.add(n.id); n=parent(n); }
      return null;
    };
    const sites=nodes.filter(n=>n.type==='site').sort((a,b)=>(a.order||0)-(b.order||0)||a.display_name.localeCompare(b.display_name));
    const entries=nodes.filter(n=>['gateway','device','service'].includes(n.type)).map(n=>({
      n,site:siteOf(n),s:source(n).state || 'unknown'
    }));
    return {nodes,byId,parent,siteOf,sites,entries};
  }
  function matches(e){
    const n=e.n, s=e.s, site=e.site;
    if(state.site && site?.id!==state.site) return false;
    if(state.client && source(n).device?.client_type!==state.client) return false;
    if(state.service && n.collector!==state.service) return false;
    if(state.attention && !isAttention(s)) return false;
    const q=state.query.trim().toLocaleLowerCase();
    if(!q) return true;
    return [n.display_name,n.id,n.collector,...addresses(n),site?.display_name,...arr(site?.subnets),
      source(n).device?.display_name].filter(Boolean).join(' ').toLocaleLowerCase().includes(q);
  }
  function header(){
    root.innerHTML='<div class="or-heading"><div><h1></h1><p></p></div><span class="or-preview"></span></div>'+
      '<div class="or-summary"></div><div class="or-toolbar">'+
      '<div class="or-views" role="group"></div><div class="or-tools">'+
      '<label class="or-search">'+icon('search')+'<input type="search" data-query></label>'+
      '<button type="button" class="or-filters-toggle" data-filters-toggle aria-expanded="false"></button><div class="or-filters">'+
      '<select data-filter="site"></select><select data-filter="client"></select><select data-filter="service"></select>'+
      '<label class="or-attention"><input type="checkbox" data-attention>'+icon('alert')+'<span></span></label></div>'+
      '<button type="button" class="or-language" data-language></button></div></div><div class="or-content"></div>'+
      '<dialog class="or-drawer" aria-labelledby="or-drawer-title"><div class="or-drawer-inner"></div></dialog>';
    root.querySelector('dialog').addEventListener('close',()=>{
      root.querySelector('.or-drawer-inner').replaceChildren();
      if(lastFocus?.isConnected) lastFocus.focus();
    });
    root.querySelector('dialog').addEventListener('click',e=>{ if(e.target===root.querySelector('dialog')) root.querySelector('dialog').close(); });
  }
  function options(select,items,value){
    const html=items.map(([v,label])=>'<option value="'+esc(v)+'">'+esc(label)+'</option>').join('');
    if(select.innerHTML!==html) select.innerHTML=html;
    select.value=value;
  }
  function chrome(){
    const w=t();
    root.querySelector('h1').textContent=w.title;
    root.querySelector('.or-heading p').textContent=w.subtitle;
    root.querySelector('.or-preview').textContent=w.preview;
    root.querySelector('.or-preview').hidden=data.build?.version!=='3.3-preview';
    root.querySelector('.or-summary').innerHTML=[
      ['site',w.sites,model.sites.filter(s=>!s.unassignedGroup).length],['device',w.devices,model.entries.filter(e=>e.n.type==='device').length],
      ['service',w.services,model.entries.filter(e=>e.n.type==='service').length],
      ['alert',w.attention,model.entries.filter(e=>isAttention(e.s)).length]
    ].map(([i,label,count])=>'<div class="or-stat '+(i==='alert'?'or-stat-warn':'')+'"><div><strong>'+count+'</strong><span>'+esc(label)+'</span></div></div>').join('');
    const views=root.querySelector('.or-views');
    views.setAttribute('aria-label',w.view);
    const viewHTML=[['topology','topology'],['cards','grid']].map(([v,i])=>
      '<button type="button" data-view="'+v+'" aria-pressed="'+(state.view===v)+'">'+icon(i)+'<span>'+esc(w[v])+'</span></button>').join('');
    if(views.innerHTML!==viewHTML) views.innerHTML=viewHTML;
    const q=root.querySelector('[data-query]');
    q.placeholder=w.search; q.setAttribute('aria-label',w.search);
    if(q.value!==state.query) q.value=state.query;
    const siteSelect=root.querySelector('[data-filter="site"]');
    options(siteSelect,[['',w.allSites],...model.sites.map(s=>[s.id,s.display_name])],state.site);
    siteSelect.setAttribute('aria-label',w.sites);
    const clients=root.querySelector('[data-filter="client"]');
    options(clients,[['',w.allClients],['physical',w.device],['virtual',w.clients+' · '+(state.lang==='zh'?'采集':'Collection')]],state.client);
    clients.setAttribute('aria-label',w.clients);
    const services=root.querySelector('[data-filter="service"]');
    const collectors=[...new Set(model.entries.map(e=>e.n.collector).filter(Boolean))].sort();
    options(services,[['',w.allServices],...collectors.map(v=>[v,v])],state.service);
    services.setAttribute('aria-label',w.services);
    root.querySelector('[data-attention]').checked=state.attention;
    root.querySelector('.or-attention span').textContent=w.abnormal;
    const filterCount=[state.site,state.client,state.service,state.attention].filter(Boolean).length;
    root.querySelector('[data-filters-toggle]').textContent=w.filters+(filterCount?' · '+filterCount:'');
    const lang=root.querySelector('[data-language]');
    lang.textContent=state.lang==='zh'?'English':'中文'; lang.setAttribute('aria-label',w.language);
  }
  function metric(label,value){
    const valid=typeof value==='number' && Number.isFinite(value) && value>=0;
    const percent=valid?Math.min(100,value):0;
    return '<div class="or-metric"><div><span>'+esc(label)+'</span><b>'+(valid?Math.round(percent)+'%':'—')+'</b></div>'+
      '<span class="or-track"><i style="width:'+percent+'%"></i></span></div>';
  }
  function wan(n){
    const src=source(n), stale=src.state==='stale';
    const links=arr(obj(obj(src.domain).api).telemetry?.wans);
    if(!links.length) return '<div class="or-muted">WAN · '+esc(t().unknown)+'</div>';
    return '<div class="or-wans">'+links.map(w=>{
      const role=w.role==='backup'||w.standby===true?t().backup:w.role==='active'||w.active===true?t().active:t().unknown;
      const reach=stale?t().unknown:w.online===true?t().online:w.online===false?t().offline:t().unknown;
      const link=stale?t().unknown:(t()[w.link_state]||w.link_state||t().unknown);
      const quality=[];
      if(!stale){
        if(Number.isFinite(w.latency_ms)) quality.push(w.latency_ms+' ms');
        if(Number.isFinite(w.rx_bps)) quality.push('↓ '+topo().rate(w.rx_bps/8));
        if(Number.isFinite(w.tx_bps)) quality.push('↑ '+topo().rate(w.tx_bps/8));
        if(w.speedtest?.observed===true){
          if(Number.isFinite(w.speedtest.download_mbps)) quality.push('↓ '+w.speedtest.download_mbps+' Mbps');
          if(Number.isFinite(w.speedtest.upload_mbps)) quality.push('↑ '+w.speedtest.upload_mbps+' Mbps');
          if(Number.isFinite(w.speedtest.latency_ms)) quality.push(w.speedtest.latency_ms+' ms');
        }
      }
      return '<div class="or-wan"><div><b>'+esc(w.name||w.interface||'WAN')+'</b><span class="or-role">'+esc(role)+'</span></div>'+
        '<span>'+esc(w.isp||t().unknown)+(w.interface?' · '+esc(w.interface):'')+'</span>'+
        '<small>'+esc(t().link)+' '+esc(link)+' · '+esc(t().reach)+' '+esc(reach)+'</small>'+
        (quality.length?'<small>'+esc(quality.join(' · '))+'</small>':'')+'</div>';
    }).join('')+'</div>';
  }
  function serviceBody(n){
    const src=source(n), d=obj(src.domain), old=src.state==='stale';
    if(n.collector==='easytier'){
      const node=obj(d.node), peers=obj(d.peers);
      return (node.overlay_ipv4?'<div class="or-address">'+esc(node.overlay_ipv4)+'</div>':'<div class="or-muted">'+esc(t().ip)+' · '+esc(t().unknown)+'</div>')+
        (!old && Number.isInteger(peers.total) && src.state!=='unknown' && src.state!=='failed' ?
        '<div class="or-service-meta">'+esc(t().peers)+' '+peers.total+
        (Number.isInteger(peers.direct)?' · '+esc(t().directPeers)+' '+peers.direct:'')+
        (Number.isInteger(peers.relay)?' · '+esc(t().relay)+' '+peers.relay:'')+'</div>':'');
    }
    if(n.collector==='keystone'){
      return !old && Number.isInteger(d.cameras?.online) && Number.isInteger(d.cameras?.total) ?
        '<div class="or-service-meta">'+esc(t().cameras)+' <b>'+d.cameras.online+' / '+d.cameras.total+'</b></div>' :
        '<div class="or-muted">'+esc(t().cameras)+' · '+esc(t().unknown)+'</div>';
    }
    if(n.collector==='lucky' && !old && Number.isInteger(d.web_services?.total))
      return '<div class="or-service-meta">Web · '+d.web_services.total+'</div>';
    if(n.collector==='hermes' && !old && arr(d.profiles).length)
      return '<div class="or-service-meta">'+arr(d.profiles).map(p=>esc(p.profile)).filter(Boolean).join(' · ')+'</div>';
    return '';
  }
  function card(n, parentId='', site=null, fold=false){
    const src=source(n), d=src.device, s=src.state||'unknown';
    let body='', titleExtra='';
    if(site) body+='<div class="or-chips">'+chips(site.subnets)+'</div>';
    if(n.type==='gateway'){
      const system=['online','running','active'].includes(s) ? obj(src.domain?.system) : {};
      body+='<div class="or-address">'+arr(n.addresses).map(esc).join(' · ')+'</div>'+
        '<div class="or-metrics or-gateway-metrics">'+metric('CPU',system.cpu_usage_percent)+
        metric(t().memory,system.memory?.used_percent)+'</div>'+wan(n);
    } else if(n.type==='site'){
      if(!site) body+='<div class="or-chips">'+chips(n.subnets)+'</div>';
    } else if(n.type==='device'){
      const view=d?helpers.buildViewModel({servers:[d]},d.device_id):null;
      const old=!d || d.stale===true || ['offline','stale','never_seen','disabled','identity_error'].includes(s);
      const r=old?{}:obj(view?.resources);
      const addressText=addresses(n).join(' · ')||t().unknown;
      titleExtra='<div class="or-address or-device-address" tabindex="0" title="'+esc(addressText)+'">'+esc(addressText)+'</div>';
      body+='<div class="or-metrics">'+metric('CPU',r.cpuPercent)+metric(t().memory,r.memoryPercent)+metric(t().disk,r.diskPercent)+'</div>'+
        '<div class="or-rates"><span>↓ '+esc(t().rx)+' <b>'+esc(topo().rate(old?null:d?.network_rx))+'</b></span>'+
        '<span>↑ '+esc(t().tx)+' <b>'+esc(topo().rate(old?null:d?.network_tx))+'</b></span></div>';
      const components=d ? helpers.topologyComponentEvidence(d) : [];
      if(components.length){
        body+='<div class="or-components">'+components.slice(0,3).map(c=>{
          const label=topo().labels[state.lang][c.name]||c.name;
          const value=old?'stale':c.runtime==='not_observed'?'unknown':c.runtime;
          const description=label+' · '+status(value)+' · '+(topo().labels[state.lang][c.collection]||status(c.collection));
          return '<span title="'+esc(description)+'"><i class="'+tone(value)+'"></i>'+esc(label)+'</span>';
        }).join('')+(components.length>3?'<span>+'+(components.length-3)+'</span>':'')+'</div>';
      }
    } else if(n.type==='service') body+=serviceBody(n);
    const siteName=site?.display_name?.replace(/^站点 · /,'');
    const label=site && n.type==='gateway' ? (siteName===n.display_name?t().site:site.display_name)+' / UniFi' : kind(n);
    return '<article class="or-card or-'+esc(n.type)+'" data-collector="'+esc(n.collector||'')+'" data-graph-id="'+esc(n.id)+'" data-parent="'+esc(parentId)+'" data-card-id="'+esc(n.id)+'"'+
      (site?' data-site-alias="'+esc(site.id)+'"':'')+'>'+
      '<div class="or-card-head"><div class="or-card-title">'+
      '<small>'+esc(label)+'</small><button type="button" class="or-name" data-open="'+esc(n.id)+'">'+esc(n.display_name)+'</button>'+titleExtra+'</div>'+
      (n.type!=='site'?badge(s):'')+
      (fold?'<button type="button" class="or-fold" data-fold="'+esc(fold)+'" aria-expanded="'+(!folded.has(fold))+'" aria-label="'+esc(folded.has(fold)?t().expand:t().collapse)+'">'+icon('down')+'</button>':'')+
      '</div>'+body+'</article>';
  }
  function graph(site, gateway, entries, first){
    const hub=gateway||site, hubId=hub.id, foldedHere=folded.has(site.id);
    const rootCard=card(hub,'',first?site:null,first?site.id:false);
    if(foldedHere) return first?'<div class="or-graph or-folded">'+rootCard+'</div>':'';
    const direct=entries.filter(e=>e.n.id!==hubId && (e.n.parent===hubId || (first && e.n.parent===site.id)));
    function branch(n, parentId, seen){
      if(seen.has(n.id)) return '';
      const next=new Set(seen); next.add(n.id);
      const kids=entries.filter(e=>e.n.parent===n.id && !next.has(e.n.id));
      const kidsHTML=kids.map(e=>branch(e.n,n.id,next)).join('');
      return '<div class="or-branch"><div class="or-branch-main">'+card(n,parentId)+'</div>'+
        (kidsHTML?'<div class="or-branch-children">'+kidsHTML+'</div>':'')+'</div>';
    }
    const branches=direct.map(e=>branch(e.n,e.n.parent===site.id?site.id:hubId,new Set([hubId]))).join('');
    return '<div class="or-graph"><svg class="or-lines" aria-hidden="true"></svg><div class="or-hub">'+rootCard+'</div>'+
      '<div class="or-branches">'+branches+'</div></div>';
  }
  function cardGroup(site, entries){
    const gateways=model.entries.filter(e=>e.site?.id===site.id && e.n.type==='gateway');
    const machines=entries.filter(e=>e.n.type==='device');
    const services=entries.filter(e=>e.n.type==='service');
    const upstream=gateways.length ? gateways.map(e=>card(e.n,'',site)).join('') : card(site,'',site);
    const row=items=>items.length?'<div class="or-card-row">'+items.map(e=>card(e.n)).join('')+'</div>':'';
    return '<div class="or-card-layout'+(machines.length && services.length?' or-span-upstream':'')+'"><div class="or-card-upstream">'+upstream+'</div>'+
      '<div class="or-card-rows">'+row(machines)+row(services)+'</div></div>';
  }
  function content(){
    const w=t(), matchesList=model.entries.filter(matches);
    const visible=new Set(matchesList.map(e=>e.n.id));
    if(state.view==='topology'){
      for(const e of matchesList){
        let n=model.parent(e.n), seen=new Set();
        while(n && !seen.has(n.id)){ seen.add(n.id); visible.add(n.id); n=model.parent(n); }
      }
    }
    if(!matchesList.length) return '<div class="or-empty">'+icon('search')+'<strong>'+esc(w.noResults)+'</strong><button type="button" data-clear>'+esc(w.clear)+'</button></div>';
    const groups=model.sites.map(site=>{
      const entries=model.entries.filter(e=>e.site?.id===site.id && visible.has(e.n.id));
      if(!entries.length) return '';
      if(state.view==='topology'){
        const gateways=entries.filter(e=>e.n.type==='gateway').map(e=>e.n);
        return '<section class="or-site-section" data-site="'+esc(site.id)+'">'+
          (gateways.length?gateways.map((g,i)=>graph(site,g,entries,i===0)).join(''):graph(site,null,entries,true))+'</section>';
      }
      const isFolded=folded.has(site.id);
      const heading='<button type="button" class="or-group-heading" data-fold="'+esc(site.id)+'" aria-expanded="'+(!isFolded)+'">'+
        icon('down')+'<strong>'+esc(site.display_name)+'</strong><span>'+entries.length+' '+esc(w.count)+'</span>'+
        '<span class="or-group-subnets">'+arr(site.subnets).map(esc).join(' · ')+'</span></button>';
      const items=entries.filter(e=>matches(e));
      return '<section class="or-site-section" data-site="'+esc(site.id)+'">'+heading+
        (isFolded?'':cardGroup(site,items))+'</section>';
    }).join('');
    return (state.view==='topology'?'<div class="or-network"><span>'+icon('internet')+esc(w.internet)+'</span><small>'+esc(w.topology)+'</small></div>':'')+groups;
  }
  function draw(){
    frame=0;
    if(!active || state.view!=='topology') return;
    for(const graph of root.querySelectorAll('.or-graph')){
      const svg=graph.querySelector('.or-lines');
      if(!svg) continue;
      if(matchMedia('(max-width: 950px)').matches){
        svg.replaceChildren();
        graph.closest('.or-site-section')?.style.removeProperty('--or-hub-mid');
        continue;
      }
      const bounds=graph.getBoundingClientRect(), rects=new Map(), paths=[];
      for(const card of graph.querySelectorAll('[data-graph-id]')){
        const r=card.getBoundingClientRect();
        const box={left:r.left-bounds.left,right:r.right-bounds.left,mid:r.top-bounds.top+r.height/2};
        rects.set(card.dataset.graphId,box);
        if(card.dataset.siteAlias) rects.set(card.dataset.siteAlias,box);
      }
      for(const card of graph.querySelectorAll('[data-graph-id][data-parent]')){
        const a=rects.get(card.dataset.parent), b=rects.get(card.dataset.graphId);
        if(!a||!b||a===b||b.left<=a.right) continue;
        const x=(a.right+b.left)/2;
        paths.push('<path d="M '+a.right+' '+a.mid+' H '+x+' V '+b.mid+' H '+b.left+'"/>');
      }
      svg.setAttribute('viewBox','0 0 '+bounds.width+' '+bounds.height);
      svg.innerHTML=paths.join('');
      const section=graph.closest('.or-site-section'), hub=graph.querySelector('.or-hub');
      if(section && hub && graph===section.querySelector('.or-graph')){
        const h=hub.getBoundingClientRect(), s=section.getBoundingClientRect();
        section.style.setProperty('--or-hub-mid',(h.top-s.top+h.height/2)+'px');
      }
    }
  }
  function schedule(){ if(!frame) frame=requestAnimationFrame(draw); }
  function update(){
    if(!root || !data || !model) return;
    chrome();
    const html=content(), area=root.querySelector('.or-content');
    area.dataset.view=state.view;
    if(html!==lastBody){
      area.innerHTML=html; lastBody=html;
      if(observer) observer.disconnect();
      if(typeof ResizeObserver!=='undefined'){
        observer=new ResizeObserver(schedule);
        for(const graph of area.querySelectorAll('.or-graph')) observer.observe(graph);
      }
    }
    schedule();
  }
  function drawer(id){
    const n=model.byId.get(id);
    if(!n) return;
    const src=source(n), site=model.siteOf(n), w=t();
    const dialog=root.querySelector('dialog'), inner=dialog.querySelector('.or-drawer-inner');
    const page=n.type==='device'?'home':n.collector==='unifi'?'unifi':
      ['easytier','lucky'].includes(n.collector)?n.collector:'home';
    lastFocus=document.activeElement;
    if(src.device){
      const standalone=new URL(window.location.href);
      standalone.searchParams.delete('orbitDetail');
      standalone.hash=page+'?device='+encodeURIComponent(src.device.device_id);
      const embedded=new URL(standalone);
      embedded.searchParams.set('orbitDetail','1');
      inner.innerHTML='<div class="or-drawer-head"><div><strong id="or-drawer-title">'+esc(n.display_name)+'</strong>'+
        '<span>'+esc(kind(n))+(site?' · '+esc(site.display_name):'')+'</span></div>'+
        '<div><a class="or-standalone" target="_blank" rel="noopener" href="'+esc(standalone.href)+'">'+esc(w.full)+icon('arrow')+'</a>'+
        '<button type="button" data-close aria-label="'+esc(w.close)+'">'+icon('close')+'</button></div></div>';
      const frameElement=document.createElement('iframe');
      frameElement.className='or-detail-frame';
      frameElement.title=n.display_name+' · '+w.details;
      frameElement.addEventListener('load',()=>{
        try {
          frameElement.contentDocument?.addEventListener('keydown',e=>{
            if(e.key==='Escape'){e.preventDefault();dialog.close();}
          });
        } catch(_e){}
      });
      frameElement.src=embedded.href;
      inner.append(frameElement);
      dialog.classList.add('or-has-detail');
      if(!dialog.open) dialog.showModal();
      inner.querySelector('[data-close]').focus();
      return;
    }
    dialog.classList.remove('or-has-detail');
    let extra='';
    if(n.type==='device' && src.device){
      const rows=helpers.topologyComponentEvidence(src.device);
      extra='<h3>'+esc(w.components)+'</h3><div class="or-detail-rows">'+rows.map(r=>
        '<div><span>'+esc(topo().labels[state.lang][r.name]||r.name)+'</span><b>'+
        esc(topo().labels[state.lang][r.runtime]||status(r.runtime))+' · '+esc(topo().labels[state.lang][r.collection]||status(r.collection))+'</b></div>').join('')+'</div>';
    }
    inner.innerHTML='<div class="or-drawer-head"><span>'+esc(w.details)+'</span><button type="button" data-close aria-label="'+esc(w.close)+'">'+icon('close')+'</button></div>'+
      '<h2 id="or-drawer-title">'+esc(n.display_name)+'</h2><p>'+esc(kind(n))+(site?' · '+esc(site.display_name):'')+'</p>'+
      card(n,'')+extra;
    if(!dialog.open) dialog.showModal();
    inner.querySelector('[data-close]').focus();
  }
  function render(documentValue, h){
    root=document.getElementById('orbitDashboard'); if(!root) return;
    data=documentValue; helpers=h;
    const available=data?.topology?.version===1 && arr(data.topology.nodes).length>0;
    active=Boolean(available);
    root.hidden=!active;
    document.body.classList.toggle('orbit-ui',active);
    const old=document.getElementById('topologyView'), controls=document.getElementById('topologyControls');
    const legacy=document.getElementById('legacyDeviceOverview'), warning=document.getElementById('topologyWarning');
    controls.hidden=true; old.hidden=true; legacy.hidden=active;
    warning.hidden=!data?.topology_error;
    if(!active){lastBody='';return;}
    if(!root.firstElementChild) header();
    model=buildModel(); update();
  }
  function bind(h){
    bound=h; root=document.getElementById('orbitDashboard'); if(!root) return;
    root.addEventListener('input',e=>{
      if(e.target.matches('[data-query]')){state.query=e.target.value;update();}
    });
    root.addEventListener('change',e=>{
      const f=e.target.dataset.filter;
      if(f){state[f]=e.target.value;update();}
      if(e.target.matches('[data-attention]')){state.attention=e.target.checked;update();}
    });
    root.addEventListener('click',e=>{
      const b=e.target.closest('button');
      if(!b){const card=e.target.closest('.or-card');if(card && !card.closest('dialog')) drawer(card.dataset.cardId);return;}
      if(b.dataset.view){const v=b.dataset.view;state.view=v;save();update();root.querySelector('[data-view="'+v+'"]')?.focus();}
      else if(b.hasAttribute('data-filters-toggle')){
        const expanded=b.getAttribute('aria-expanded')!=='true';
        b.setAttribute('aria-expanded',String(expanded));
        root.querySelector('.or-filters').classList.toggle('is-open',expanded);
      }
      else if(b.hasAttribute('data-language')){state.lang=state.lang==='zh'?'en':'zh';save();model=buildModel();update();}
      else if(b.dataset.fold){const id=b.dataset.fold;folded.has(id)?folded.delete(id):folded.add(id);update();root.querySelector('[data-fold="'+CSS.escape(id)+'"]')?.focus({preventScroll:true});}
      else if(b.hasAttribute('data-clear')){Object.assign(state,{site:'',client:'',service:'',query:'',attention:false});update();}
      else if(b.dataset.close!==undefined) root.querySelector('dialog').close();
      else if(b.dataset.open) drawer(b.dataset.open);
    });
    window.addEventListener('resize',schedule);
  }
  window.HardwareOrbit={render,bind,isActive:()=>active};
})();
