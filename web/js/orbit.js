/* Independent web presentation of the existing topology projection. */
(function(){
  'use strict';
  const icons = {
    plus:'<path d="M12 5v14M5 12h14"/>',
    minus:'<path d="M5 12h14"/>',
    fit:'<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>',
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
      ipv4:'IPv4 地址',monthly:'每月数据用量',diskUnavailable:'不支持或未安装',interface:'接口',availability:'按已记录的在线与离线时长计算',expandNode:'展开下层节点',collapseNode:'收起下层节点',
      active:'主用',backup:'备用',up:'连接',down:'断开',online:'在线',offline:'离线',running:'运行中',stopped:'已停止',
      stale:'数据过期',disabled:'未开启',failed:'采集失败',degraded:'部分异常',never_seen:'从未上线',identity_error:'身份异常',unsupported:'不适用',
      clients:'客户端',view:'视图',filters:'筛选',language:'切换语言',close:'关闭',peers:'连接',directPeers:'直连',relay:'中继',
      analysis:'分析状态',transferring:'传输中 / 已配对',cameras:'摄像头在线',paired:'已配对',frames:'已分析 / 总采样帧',smart:'启动后智能检测',reader:'Reader',ai:'AI',listName:'名称',type:'类型',status:'状态',location:'站点',count:'项',
      canvas:'拓扑画布',zoomIn:'放大',zoomOut:'缩小',fit:'居中适配',canvasHint:'拖动平移 · 滚轮缩放',touchHint:'拖动平移 · 双指缩放'},
    en:{title:'Infrastructure overview',subtitle:'Sites, devices and service status',preview:'Synthetic data · Design preview',sites:'Sites',devices:'Physical machines',services:'Services',attention:'Needs attention',
      topology:'Topology',cards:'Cards',list:'List',search:'Search names, IPs or subnets',allSites:'All sites',allClients:'All client types',allServices:'All services',
      abnormal:'Attention only',collapse:'Collapse site',expand:'Expand site',noResults:'No matching devices or services',clear:'Clear filters',
      gateway:'Gateway',site:'Site',device:'Physical machine',service:'Service',internet:'Internet',direct:'Connected to site or gateway',unassigned:'Unassigned',
      ip:'IP addresses',subnets:'Subnets',memory:'Memory',disk:'Disk',rx:'Download',tx:'Upload',unknown:'Not observed',details:'Details',full:'Open in new tab',
      source:'Collection source',components:'Component status',wan:'WAN links',role:'Role',link:'Link',reach:'Reachability',isp:'ISP',
      ipv4:'IPv4 address',monthly:'Monthly data usage',diskUnavailable:'Unsupported or not installed',interface:'Interface',availability:'Calculated from recorded online and offline duration',expandNode:'Expand child nodes',collapseNode:'Collapse child nodes',
      active:'Primary',backup:'Standby',up:'Up',down:'Down',online:'Online',offline:'Offline',running:'Running',stopped:'Stopped',
      stale:'Stale',disabled:'Disabled',failed:'Collection failed',degraded:'Degraded',never_seen:'Never seen',identity_error:'Identity error',unsupported:'Not applicable',
      clients:'Clients',view:'View',filters:'Filters',language:'Change language',close:'Close',peers:'Peers',directPeers:'Direct',relay:'Relay',
      analysis:'Analysis status',transferring:'Transmitting / paired',cameras:'Cameras online',paired:'Paired',frames:'Analyzed / sampled frames',smart:'Smart events since start',reader:'Reader',ai:'AI',listName:'Name',type:'Type',status:'Status',location:'Site',count:'items',
      canvas:'Topology canvas',zoomIn:'Zoom in',zoomOut:'Zoom out',fit:'Fit and center',canvasHint:'Drag to pan · Scroll to zoom',touchHint:'Drag to pan · Pinch to zoom'}
  };
  const key = 'hardwarestatus.orbitPreview';
  let state = {view:'topology',lang:'zh'};
  try {
    const saved = JSON.parse(localStorage.getItem(key) || '{}');
    if(['topology','cards'].includes(saved.view)) state.view=saved.view;
    if(saved.lang==='en') state.lang='en';
  } catch(_e){}
  if(window.HardwareDesign?.initialView) state.view=window.HardwareDesign.initialView;
  const folded = new Set();
  const wanSelections = new Map();
  let foldAnchor=null;
  let root, data, helpers, model, bound, active=false, observer, frame=0, lastBody='', lastFocus=null;
  let canvasNodes=[], canvasKey='', canvasViewport=null, canvasBounds={width:0,height:0};
  let cardFrame=0, cardWidth=0, cardObserver;
  let cardMetricMode='bars';
  let camera={x:0,y:0,scale:1,autoFit:true}, pointers=new Map(), gesture=null, suppressClick=false;
  const nodeWidth=280, levelGap=56, nodeGap=18, canvasPadding=32;
  const t = () => words[state.lang];
  const topo = () => window.HardwareTopology;
  const save = () => { try { localStorage.setItem(key,JSON.stringify({view:state.view,lang:state.lang})); } catch(_e){} };
  const tone = s => ['online','running','active','connected','adopted'].includes(s) ? 'ok' :
    ['offline','stopped','failed','identity_error'].includes(s) ? 'bad' :
    ['stale','degraded','standby'].includes(s) ? 'warn' : 'neutral';
  const status = s => t()[s] || t().unknown;
  const badge = s => '<span class="or-status '+tone(s)+'"><i></i>'+esc(status(s))+'</span>';
  function healthBadge(s, temperature){
    const value=typeof helpers.formatCelsius==='function'?helpers.formatCelsius(temperature):'-';
    const label=state.lang==='zh'?'处理器温度':'CPU temperature';
    return '<span class="or-health-meta"><span class="or-cpu-temp" title="'+esc(label)+'" aria-label="'+esc(label+' '+(value==='-'?'—':value))+'">'+esc(value==='-'?'—':value)+'</span>'+badge(s)+'</span>';
  }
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
  function header(){
    root.innerHTML='<div class="or-heading"><div><h1></h1><div class="or-caption"><p></p><span class="or-preview"></span></div></div>'+
      '<div class="or-views" role="group"></div></div><div class="or-summary"></div><div class="or-content"></div>'+
      '<dialog class="or-drawer" aria-labelledby="or-drawer-title"><div class="or-drawer-inner"></div></dialog>';
    root.querySelector('dialog').addEventListener('close',()=>{
      root.querySelector('.or-drawer-inner').replaceChildren();
      if(lastFocus?.isConnected) lastFocus.focus();
    });
    root.querySelector('dialog').addEventListener('click',e=>{ if(e.target===root.querySelector('dialog')) root.querySelector('dialog').close(); });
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
    ].map(([i,label,count])=>'<div class="or-stat '+(i==='alert'?'or-stat-warn':'')+'">'+(window.HardwareDesign?.statGlyph(i)||'')+'<div><strong>'+count+'</strong><span>'+esc(label)+'</span></div></div>').join('');
    const views=root.querySelector('.or-views');
    views.setAttribute('aria-label',w.view);
    const viewHTML=[['cards','grid'],['topology','topology']].map(([v,i])=>
      '<button type="button" data-view="'+v+'" aria-pressed="'+(state.view===v)+'">'+icon(i)+'<span>'+esc(w[v])+'</span></button>').join('');
    if(views.innerHTML!==viewHTML) views.innerHTML=viewHTML;
    const lang=document.getElementById('orbitLanguageButton');
    if(lang){lang.textContent=state.lang==='zh'?'English':'中文';lang.setAttribute('aria-label',w.language);}

  }
  function metric(label,value,emptyLabel='—',hint=''){
    const valid=typeof value==='number' && Number.isFinite(value) && value>=0;
    const percent=valid?Math.min(100,value):0;
    const band=valid && typeof helpers.usageBand==='function' ? helpers.usageBand(percent) : 'unknown';
    return '<div class="or-metric" data-band="'+esc(band)+'"><div><span>'+esc(label)+'</span><b'+
      (hint?' title="'+esc(hint)+'"':'')+'>'+(valid?Math.round(percent)+'%':esc(emptyLabel))+'</b></div>'+
      '<span class="or-track" aria-hidden="true"><i style="width:'+percent+'%"></i></span></div>';
  }
  function wanLinks(n){
    return arr(obj(obj(source(n).domain).api).telemetry?.wans).map(obj);
  }
  const wanKey = (w,i) => String(w.id || w.interface || w.name || i);
  function availability(w,stale){
    const up=w.uptime_seconds, down=w.downtime_seconds;
    if(stale || !Number.isFinite(up) || !Number.isFinite(down) || up<0 || down<0 || up+down<=0) return null;
    return Math.round(up/(up+down)*10000)/100;
  }
  function wan(n){
    const src=source(n), stale=!['online','running','active'].includes(src.state);
    const links=wanLinks(n), wds=t();
    if(!links.length) return '<div class="or-muted">WAN · '+esc(wds.unknown)+'</div>';
    let index=links.findIndex((w,i)=>wanKey(w,i)===wanSelections.get(n.id));
    if(index<0) index=links.findIndex(w=>w.active===true || w.role==='active');
    if(index<0) index=0;
    const w=links[index], percent=availability(w,stale);
    const roleOf=w=>w.role==='backup'||w.standby===true?wds.backup:w.role==='active'||w.active===true?wds.active:'';
    const label=(w,i)=>w.name||w.interface||'WAN '+(i+1);
    const description=(w,i)=>[wds.interface,w.interface||label(w,i),roleOf(w)].filter(Boolean).join(' · ');
    const tabs=links.length>1 ? '<div class="or-wan-tabs" role="tablist" aria-label="'+esc(wds.wan)+'">'+
      links.map((link,i)=>'<button type="button" role="tab" data-wan-index="'+i+'" title="'+esc(description(link,i))+'" aria-selected="'+(i===index)+'" tabindex="'+(i===index?0:-1)+'">'+
        esc(label(link,i))+'</button>').join('')+'</div>' : '';
    const quality=[];
    if(!stale){
      if(Number.isFinite(w.latency_ms)) quality.push(w.latency_ms+' ms');
      if(w.speedtest?.observed===true){
        if(Number.isFinite(w.speedtest.download_mbps)) quality.push('↓ '+w.speedtest.download_mbps+' Mbps');
        if(Number.isFinite(w.speedtest.upload_mbps)) quality.push('↑ '+w.speedtest.upload_mbps+' Mbps');
      }
    }
    const ipv4=!stale && typeof w.ipv4_address==='string' && /^(?:\d{1,3}\.){3}\d{1,3}$/.test(w.ipv4_address) && w.ipv4_address.split('.').every(part=>Number(part)<=255) ? w.ipv4_address : '—';
    const monthly=!stale && Number.isSafeInteger(w.monthly_usage_bytes) && w.monthly_usage_bytes>=0 && typeof helpers.formatBytes==='function' ? helpers.formatBytes(w.monthly_usage_bytes) : '—';
    const toneClass=stale?'neutral':w.online===false?'bad':w.online===true?'ok':'neutral';
    return '<div class="or-wan-panel" data-wan-node="'+esc(n.id)+'">'+tabs+
      '<div class="or-wan-detail" title="'+esc(description(w,index))+'"'+(tabs?' role="tabpanel" aria-label="'+esc(label(w,index))+'"':'')+'>'+
      '<div class="or-isp"><span>'+esc(w.isp||wds.unknown)+'</span><b class="'+toneClass+'" title="'+esc(wds.availability)+'">'+
      (percent===null?'—':percent+'%')+'</b></div>'+
      '<div class="or-service-stats or-wan-stats">'+[[wds.ipv4,ipv4],[wds.monthly,monthly]].map(([label,value])=>
        '<div><span>'+esc(label)+'</span><b>'+esc(value)+'</b></div>').join('')+'</div>'+
      (quality.length?'<div class="or-wan-quality">'+esc(quality.join(' · '))+'</div>':'')+'</div></div>';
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
      const count=x=>Number.isSafeInteger(x) && x>=0 ? x.toLocaleString(state.lang==='zh'?'zh-CN':'en-US') : '—';
      const analysis=!old && ['running','stopped','disabled'].includes(d.components?.ai) ? d.components.ai : 'unknown';
      const cameras=old?{}:obj(d.cameras);
      return '<div class="or-service-stats or-keystone-stats">'+
        '<div><span>'+esc(t().analysis)+'</span><b class="or-analysis-state '+tone(analysis)+'">'+esc(status(analysis))+'</b></div>'+
        '<div><span>'+esc(t().transferring)+'</span><b>'+esc(count(cameras.relay_running)+' / '+count(cameras.paired))+'</b></div></div>';
    }
    if(n.collector==='lucky' && !old && Number.isInteger(d.web_services?.total))
      return '<div class="or-service-meta">Web · '+d.web_services.total+'</div>';
    if(n.collector==='hermes' && !old && arr(d.profiles).length)
      return '<div class="or-service-meta">'+arr(d.profiles).map(p=>esc(p.profile)).filter(Boolean).join(' · ')+'</div>';
    return '';
  }
  function serviceHost(n){
    const seen=new Set([n.id]);
    for(let parent=model.parent(n);parent && !seen.has(parent.id);parent=model.parent(parent)){
      if(parent.type==='device') return parent.display_name || '';
      seen.add(parent.id);
    }
    return '';
  }
  function card(n, parentId='', site=null){
    const src=source(n), d=src.device, s=src.state||'unknown';
    let body='', titleExtra='', temperature=null;
    if(site && n.type!=='gateway') body+='<div class="or-chips">'+chips(site.subnets)+'</div>';
    if(n.type==='gateway'){
      const system=['online','running','active'].includes(s) ? obj(src.domain?.system) : {};
      temperature=system.cpu_temperature_c ?? null;
      const disk=['online','running','active'].includes(s) && typeof helpers.unifiGatewayDiskUsage==='function' ? helpers.unifiGatewayDiskUsage(src.domain) : {percent:null,unavailable:false};
      if(arr(n.addresses).length) body+='<div class="or-address">'+arr(n.addresses).map(esc).join(' · ')+'</div>';
      body+=(state.view==='cards' && cardMetricMode==='rings' && typeof helpers.resourceRing==='function'
        ? '<div class="or-resource-rings or-gateway-rings">'+helpers.resourceRing(system.cpu_usage_percent,'CPU')+helpers.resourceRing(system.memory?.used_percent,t().memory)+helpers.resourceRing(disk.percent,t().disk,disk.unavailable?'N/A':'—',disk.unavailable?t().diskUnavailable:'')+'</div>'
        : '<div class="or-metrics or-gateway-metrics">'+metric('CPU',system.cpu_usage_percent)+metric(t().memory,system.memory?.used_percent)+
          metric(t().disk,disk.percent,disk.unavailable?'N/A':'—',disk.unavailable?t().diskUnavailable:'')+'</div>')+wan(n);
    } else if(n.type==='site'){
      if(!site) body+='<div class="or-chips">'+chips(n.subnets)+'</div>';
    } else if(n.type==='device'){
      const view=d?helpers.buildViewModel({servers:[d]},d.device_id):null;
      const old=!d || d.stale===true || ['offline','stale','never_seen','disabled','identity_error'].includes(s);
      const r=old?{}:obj(view?.resources);
      if(!old && typeof helpers.cpuTemperatureValue==='function') temperature=helpers.cpuTemperatureValue(view?.hardware);
      const addressText=addresses(n).join(' · ')||t().unknown;
      titleExtra='<div class="or-address or-device-address" tabindex="0" title="'+esc(addressText)+'">'+esc(addressText)+'</div>';
      body+=state.view==='cards' && cardMetricMode==='rings' && typeof helpers.resourceRing==='function'
        ? '<div class="or-resource-rings">'+helpers.resourceRing(r.cpuPercent,'CPU')+helpers.resourceRing(r.memoryPercent,t().memory)+helpers.resourceRing(r.diskPercent,t().disk)+'</div>'
        : '<div class="or-metrics">'+metric('CPU',r.cpuPercent)+metric(t().memory,r.memoryPercent)+metric(t().disk,r.diskPercent)+'</div>';
    } else if(n.type==='service') body+=serviceBody(n);
    const label=kind(n);
    const host=n.type==='service'?serviceHost(n):'';
    const heading=n.type==='service'?kind(n):n.display_name;
    return '<article class="or-card or-'+esc(n.type)+'" data-collector="'+esc(n.collector||'')+'" data-graph-id="'+esc(n.id)+'" data-parent="'+esc(parentId)+'" data-card-id="'+esc(n.id)+'"'+
      (site?' data-site-alias="'+esc(site.id)+'"':'')+'>'+
      '<div class="or-card-head">'+(window.HardwareDesign?.glyph(n)||'')+'<div class="or-card-title">'+
      (['device','service','gateway'].includes(n.type)?'':'<small>'+esc(label)+'</small>')+
      '<button type="button" class="or-name" data-open="'+esc(n.id)+'">'+esc(heading)+
      (n.type==='device'||n.type==='gateway'?' <span class="or-name-kind">('+esc(n.type==='gateway'?t().gateway:t().device)+')</span>':
        n.type==='service' && host?' <span class="or-name-kind">('+esc(host)+')</span>':'')+'</button>'+titleExtra+'</div>'+
      (n.type==='device'||n.type==='gateway'?healthBadge(s,temperature):n.type!=='site'?badge(s):'')+
      '</div>'+body+'</article>';
  }
  function canvasContent(visible){
    const nodes=[];
    function add(n, site=null, fold=false){
      const item={index:nodes.length,n,site,fold,parent:null,children:[]};
      nodes.push(item);
      return item;
    }
    function link(item, parent){
      for(let p=parent;p;p=p.parent){
        if(p===item){parent=internet;break;}
      }
      item.parent=parent;
      parent.children.push(item);
    }
    const internet=add(null);
    for(const site of model.sites){
      const entries=model.entries.filter(e=>e.site?.id===site.id && visible.has(e.n.id));
      if(!entries.length) continue;
      const gateways=entries.filter(e=>e.n.type==='gateway');
      const single=gateways.length===1 ? gateways[0].n : null;
      const hub=add(single||site,site,site.id);
      link(hub,internet);
      const byId=new Map([[site.id,hub]]);
      if(single) byId.set(single.id,hub);
      const children=[];
      for(const {n} of entries){
        if(n.id===single?.id) continue;
        const item=add(n);
        byId.set(n.id,item);
        children.push(item);
      }
      for(const item of children){
        const parent=byId.get(item.n.parent || item.n.site_id);
        link(item,parent && parent!==item ? parent : hub);
      }
      hub.fold=hub.children.length ? site.id : false;
    }
    const visibleNodes=[];
    function visit(item){
      item.index=visibleNodes.length;
      visibleNodes.push(item);
      if(item.n && item.children.length && !item.fold) item.fold=item.n.id;
      if(item.fold && folded.has(item.fold)) item.children=[];
      for(const child of item.children) visit(child);
    }
    visit(internet);
    const key=JSON.stringify(visibleNodes.map(n=>[n.n?.id||null,n.parent?.n?.id||null,n.fold||false]));
    if(key!==canvasKey){canvasKey=key;camera.autoFit=!foldAnchor;}
    canvasNodes=visibleNodes;
    const cards=visibleNodes.map((item,index)=>{
      const markup=item.n ? card(item.n,item.parent?.n?.id||'',item.site) :
        '<div class="or-card or-canvas-internet">'+icon('internet')+'<strong>'+esc(t().internet)+'</strong></div>';
      const toggle=item.fold?'<button type="button" class="or-edge-toggle" data-fold="'+esc(item.fold)+'" aria-expanded="'+
        (!folded.has(item.fold))+'" aria-label="'+esc(folded.has(item.fold)?t().expandNode:t().collapseNode)+'">'+
        icon(folded.has(item.fold)?'plus':'minus')+'</button>':'';
      return '<div class="or-canvas-node" data-kind="'+esc(item.n?.type||'internet')+'" data-layout-index="'+index+'">'+markup+toggle+'</div>';
    }).join('');
    const control=(action,label,graphic)=>'<button type="button" data-camera="'+action+'" aria-label="'+esc(label)+'" title="'+esc(label)+'">'+icon(graphic)+'</button>';
    return '<div class="or-canvas" tabindex="0" role="region" aria-label="'+esc(t().canvas)+'">'+
      '<div class="or-canvas-stage"><svg class="or-canvas-lines" aria-hidden="true"></svg>'+cards+'</div>'+
      '<div class="or-canvas-hint" aria-hidden="true"><span>'+esc(t().canvasHint)+'</span><span>'+esc(t().touchHint)+'</span></div>'+
      '<div class="or-canvas-controls">'+control('out',t().zoomOut,'minus')+
      '<span class="or-zoom-value" aria-live="polite">100%</span>'+control('in',t().zoomIn,'plus')+
      control('fit',t().fit,'fit')+'<button type="button" class="lab-fullscreen" data-lab-fullscreen aria-label="Fullscreen" title="Fullscreen">'+icon('fit')+'</button></div></div>';
  }
  function cardGroup(site, entries){
    const gateways=model.entries.filter(e=>e.site?.id===site.id && e.n.type==='gateway');
    const machines=entries.filter(e=>e.n.type==='device');
    const services=entries.filter(e=>e.n.type==='service');
    const upstream=gateways.length ? gateways.map(e=>card(e.n,'',site)).join('') : card(site,'',site);
    const row=items=>items.length?'<div class="or-card-row">'+items.map(e=>card(e.n)).join('')+'</div>':'';
    return '<div class="or-card-layout'+(machines.length && services.length?' or-span-upstream':machines.length || services.length?' or-single-row-upstream':'')+'"><div class="or-card-upstream">'+upstream+'</div>'+
      '<div class="or-card-rows">'+row(machines)+row(services)+'</div></div>';
  }
  function content(){
    const w=t(), matchesList=model.entries;
    const visible=new Set(matchesList.map(e=>e.n.id));
    if(state.view==='topology'){
      for(const e of matchesList){
        let n=model.parent(e.n), seen=new Set();
        while(n && !seen.has(n.id)){ seen.add(n.id); visible.add(n.id); n=model.parent(n); }
      }
    }
    if(!matchesList.length) return '<div class="or-empty"><strong>'+esc(w.noResults)+'</strong></div>';
    if(state.view==='topology') return canvasContent(visible);
    const groups=model.sites.map(site=>{
      const entries=model.entries.filter(e=>e.site?.id===site.id && visible.has(e.n.id));
      if(!entries.length) return '';
      const isFolded=folded.has(site.id);
      const heading='<button type="button" class="or-group-heading" data-fold="'+esc(site.id)+'" aria-expanded="'+(!isFolded)+'">'+
        icon('down')+'<strong>'+esc(site.display_name)+'</strong><span>'+entries.length+' '+esc(w.count)+'</span>'+
        '<span class="or-group-subnets">'+arr(site.subnets).map(esc).join(' · ')+'</span></button>';
      const items=entries;
      return '<section class="or-site-section" data-site="'+esc(site.id)+'">'+heading+
        (isFolded?'':cardGroup(site,items))+'</section>';
    }).join('');
    return groups;
  }
  let viewportSize={width:0,height:0};
  function applyCamera(){
    if(!canvasViewport) return;
    const stage=canvasViewport.querySelector('.or-canvas-stage');
    stage.style.transform='translate('+camera.x+'px,'+camera.y+'px) scale('+camera.scale+')';
    stage.style.setProperty('--or-toggle-scale',Math.min(1.7,1/camera.scale));
    canvasViewport.querySelector('.or-zoom-value').textContent=Math.round(camera.scale*100)+'%';
  }
  function fitCanvas(preferReadable = false){
    if(!canvasViewport || !canvasBounds.width || !canvasBounds.height) return;
    const w=canvasViewport.clientWidth, h=canvasViewport.clientHeight;
    if(!w || !h) return;
    camera.scale=Math.min(1,Math.max(.02,Math.min((w-32)/canvasBounds.width,(h-32)/canvasBounds.height)));
    // Keep labels readable on entry; the fit control still shows the whole graph.
      if (preferReadable && document.documentElement.dataset.design !== 'classic') {
        camera.scale = Math.max(0.95, camera.scale);
      }
      camera.x=(w-canvasBounds.width*camera.scale)/2;
    camera.y=(h-canvasBounds.height*camera.scale)/2;
      if (preferReadable && document.documentElement.dataset.design !== 'classic') {
        const viewport = document.querySelector('.or-canvas');
        const firstGateway = viewport?.querySelector('.or-canvas-node[data-kind="gateway"]');
        camera.y = Math.max(18, camera.y);
        if (viewport?.clientWidth < 640 && firstGateway) {
          camera.x = 16 - firstGateway.offsetLeft * camera.scale;
        }
      }
    camera.autoFit=true;
    applyCamera();
  }
  function zoomAt(scale,x,y){
    const next=Math.max(.02,Math.min(2.5,scale)), ratio=next/camera.scale;
    camera.x=x-(x-camera.x)*ratio;
    camera.y=y-(y-camera.y)*ratio;
    camera.scale=next;
    camera.autoFit=false;
    applyCamera();
  }
  function draw(){
    frame=0;
    if(!active || state.view!=='topology') return;
    const viewport=root.querySelector('.or-canvas');
    if(!viewport){canvasViewport=null;return;}
    canvasViewport=viewport;
    const stage=viewport.querySelector('.or-canvas-stage'), svg=stage.querySelector('svg');
    const elements=[...stage.querySelectorAll('.or-canvas-node')];
    if(elements.length!==canvasNodes.length || !elements.length) return;
    const heights=elements.map(e=>e.offsetHeight), widths=elements.map(e=>e.offsetWidth), spans=[], positions=[], levelWidths=[];
    const gap=window.HardwareDesign?.isClassic()?levelGap:44;
    function measure(node,depth){
      const childHeight=node.children.map(c=>measure(c,depth+1)).reduce((a,b)=>a+b,0)+
        Math.max(0,node.children.length-1)*nodeGap;
      const height=Math.max(heights[node.index],childHeight);
      spans[node.index]={height,childHeight,depth};
      levelWidths[depth]=Math.max(levelWidths[depth]||0,widths[node.index]);
      return height;
    }
    measure(canvasNodes[0],0);
    let maxDepth=0;
    function place(node,top){
      const span=spans[node.index], x=canvasPadding+levelWidths.slice(0,span.depth).reduce((a,b)=>a+b+gap,0);
      const y=top+(span.height-heights[node.index])/2;
      positions[node.index]={x,y,width:widths[node.index],mid:y+heights[node.index]/2};
      maxDepth=Math.max(maxDepth,span.depth);
      elements[node.index].style.left=x+'px';
      elements[node.index].style.top=y+'px';
      let childTop=top+(span.height-span.childHeight)/2;
      for(const child of node.children){
        place(child,childTop);
        childTop+=spans[child.index].height+nodeGap;
      }
    }
    place(canvasNodes[0],canvasPadding);
    canvasBounds={width:canvasPadding*2+levelWidths.reduce((a,b)=>a+b,0)+maxDepth*gap,
      height:canvasPadding*2+spans[0].height};
    stage.style.width=canvasBounds.width+'px';
    stage.style.height=canvasBounds.height+'px';
    svg.setAttribute('viewBox','0 0 '+canvasBounds.width+' '+canvasBounds.height);
    const trunks=canvasNodes.filter(n=>n.fold).map(n=>{
      const p=positions[n.index];
      return '<path d="M '+(p.x+p.width)+' '+p.mid+' h 28"/>';
    }).join('');
    const branches=canvasNodes.filter(n=>n.parent).map(n=>{
      const a=positions[n.parent.index], b=positions[n.index];
      if(!a || !b) return '';
      const start=a.x+a.width+(n.parent.fold?28:0), mid=(start+b.x)/2;
      const path='M '+start+' '+a.mid+' C '+mid+' '+a.mid+' '+mid+' '+b.mid+' '+b.x+' '+b.mid;
      const attrs=' data-from="'+n.parent.index+'" data-to="'+n.index+'"';
      return '<path'+attrs+' d="'+path+'"/><path class="lab-flow"'+attrs+' d="'+path+'"/>';
    }).join('');
    svg.innerHTML=trunks+branches;
    const size={width:viewport.clientWidth,height:viewport.clientHeight};
    if(foldAnchor){
      const item=canvasNodes.find(n=>n.fold===foldAnchor.id);
      if(item && positions[item.index]){
        const p=positions[item.index];
        camera.x=foldAnchor.x-(p.x+p.width/2)*camera.scale;
        camera.y=foldAnchor.y-p.mid*camera.scale;
        camera.autoFit=false;
      }
      foldAnchor=null;
    }
    if(camera.autoFit) fitCanvas(true);
    else {
      camera.x+=(size.width-viewportSize.width)/2;
      camera.y+=(size.height-viewportSize.height)/2;
      applyCamera();
    }
    viewportSize=size;
  }
  function schedule(){ if(!frame) frame=requestAnimationFrame(draw); }
  // Match the natural height of machine and service cards across all visible sites.
  // Gateway cards keep their own spanning layout and never set the row height.
  function scheduleCardRows(){
    if(cardFrame || state.view!=='cards' || !root) return;
    cardFrame=requestAnimationFrame(()=>{
      cardFrame=0;
      if(state.view!=='cards' || !root) return;
      const area=root.querySelector('.or-content');
      if(!area || !area.clientWidth) return;
      if(!cardObserver && typeof ResizeObserver!=='undefined'){
        cardWidth=area.clientWidth;
        cardObserver=new ResizeObserver(()=>{
          const width=area.clientWidth;
          if(width && width!==cardWidth){cardWidth=width;scheduleCardRows();}
        });
        cardObserver.observe(area);
        document.fonts?.ready.then(scheduleCardRows);
      }
      const cards=[...area.querySelectorAll('.or-card-row > .or-card')];
      if(!cards.length){area.style.removeProperty('--or-card-row-height');return;}
      // Reserve a title and two detail rows. Measure outside the stretched grid.
      const probe=document.createElement('div');
      probe.className='or-card-measure';
      probe.setAttribute('aria-hidden','true');
      probe.inert=true;
      const reference=document.createElement('article');
      reference.className='or-card or-service';
      reference.style.width=Math.min(...cards.map(c=>c.getBoundingClientRect().width))+'px';
      reference.innerHTML='<div class="or-card-head"><div class="or-card-title"><span class="or-name">Service</span></div><span class="or-status">●</span></div>'+
        '<div class="or-service-stats"><div><span>Detail</span><b>—</b></div><div><span>Detail</span><b>—</b></div></div>';
      probe.append(reference);
      const devices=cards.filter(c=>c.classList.contains('or-device'));
      const samples=devices.map(card=>{
        const bars=card.cloneNode(true), rings=card.cloneNode(true);
        for(const copy of [bars,rings]){
          copy.style.width=card.getBoundingClientRect().width+'px';
          copy.style.height='auto';copy.style.minHeight='0';probe.append(copy);
        }
        const metrics=bars.querySelector('.or-metrics, .or-resource-rings');
        if(metrics) metrics.outerHTML='<div class="or-metrics">'+metric('CPU',0)+metric(t().memory,0)+metric(t().disk,0)+'</div>';
        const ringMetrics=rings.querySelector('.or-metrics, .or-resource-rings');
        if(ringMetrics && typeof helpers.resourceRing==='function')
          ringMetrics.outerHTML='<div class="or-resource-rings">'+helpers.resourceRing(null,'CPU')+helpers.resourceRing(null,t().memory)+helpers.resourceRing(null,t().disk)+'</div>';
        return {bars,rings};
      });
      area.append(probe);
      const height=Math.ceil(Math.max(reference.getBoundingClientRect().height,...samples.map(s=>s.bars.getBoundingClientRect().height)));
      const ringsFit=samples.length>0 && typeof helpers.resourceRing==='function' &&
        samples.every(s=>s.rings.getBoundingClientRect().height<=height);
      probe.remove();
      if(height>0) area.style.setProperty('--or-card-row-height',height+'px');
      const mode=ringsFit?'rings':'bars';
      if(mode!==cardMetricMode){cardMetricMode=mode;update();}

    });
  }
  function update(){
    if(!root || !data || !model) return;
    chrome();
    const html=content(), area=root.querySelector('.or-content');
    if(state.view!=='topology' || !area.querySelector('.or-canvas') && !html.includes('or-canvas-stage')){
      canvasViewport=null; canvasKey=''; camera.autoFit=true; viewportSize={width:0,height:0};
    }
    area.dataset.view=state.view;
    const changed=html!==lastBody;
    if(changed){
      area.innerHTML=html; lastBody=html;
      if(observer) observer.disconnect();
      if(typeof ResizeObserver!=='undefined'){
        observer=new ResizeObserver(schedule);
        for(const element of area.querySelectorAll('.or-canvas, .or-canvas-node')) observer.observe(element);
      }
    }
    if(state.view==='cards' && (changed || !area.style.getPropertyValue('--or-card-row-height'))) scheduleCardRows();
    schedule();
  }
  function drawer(id){
    const n=model.byId.get(id);
    if(!n) return;
    const src=source(n), site=model.siteOf(n), w=t();
    const dialog=root.querySelector('dialog'), inner=dialog.querySelector('.or-drawer-inner');
    const page=n.type==='device'?'home':n.collector==='unifi'?'unifi':
      n.collector==='hermes'?'home':['easytier','lucky'].includes(n.collector)?n.collector:null;
    lastFocus=document.activeElement;
    if(src.device && page){
      const standalone=new URL(window.location.href);
      standalone.searchParams.delete('orbitDetail');
      standalone.hash=page+'?device='+encodeURIComponent(src.device.device_id);
      const embedded=new URL(standalone);
      embedded.searchParams.set('orbitDetail','1');
      if(n.type==='device') embedded.searchParams.set('orbitSection','physical');
      if(n.collector==='hermes') embedded.searchParams.set('orbitSection','hermes');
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
    const extra='';
    inner.innerHTML='<div class="or-drawer-head"><span>'+esc(w.details)+'</span><button type="button" data-close aria-label="'+esc(w.close)+'">'+icon('close')+'</button></div>'+
      '<h2 id="or-drawer-title">'+esc(n.display_name)+'</h2><p>'+esc(kind(n))+(site?' · '+esc(site.display_name):'')+'</p>'+
      card(n,'')+extra;
    if(!dialog.open) dialog.showModal();
    inner.querySelector('[data-close]').focus();
  }
  function render(documentValue, h){
    document.documentElement.lang = state.lang === 'en' ? 'en' : 'zh-CN';
    syncOrbitNavigationLanguage();
    root=document.getElementById('orbitDashboard'); if(!root) return;
    data=documentValue; helpers=h;
    const available=data?.topology?.version===1 && arr(data.topology.nodes).length>0;
    active=Boolean(available);
    const languageButton=document.getElementById('orbitLanguageButton');
    if(languageButton) languageButton.hidden=!active;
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
    document.getElementById('orbitLanguageButton')?.addEventListener('click',()=>{
      if(!active) return;
      state.lang=state.lang==='zh'?'en':'zh';save();model=buildModel();update();
    document.documentElement.lang = state.lang === 'en' ? 'en' : 'zh-CN';
    syncOrbitNavigationLanguage();
    });
    root.addEventListener('wheel',e=>{
      const viewport=e.target.closest('.or-canvas');
      if(!viewport || e.target.closest('.or-canvas-controls, .or-device-address')) return;
      e.preventDefault();
      const r=viewport.getBoundingClientRect();
      const delta=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?r.height:1);
      zoomAt(camera.scale*Math.exp(-Math.max(-100,Math.min(100,delta))*.002),e.clientX-r.left,e.clientY-r.top);
    },{passive:false});
    root.addEventListener('pointerdown',e=>{
      const viewport=e.target.closest('.or-canvas');
      if(!viewport || e.button!==0 || e.target.closest('button,a,input,select,textarea,.or-device-address,.or-canvas-controls')) return;
      if(!pointers.size) gesture={viewport,moved:false,startX:e.clientX,startY:e.clientY};
      if(gesture?.viewport!==viewport) return;
      pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
      if(pointers.size>1) gesture.moved=true;
    });
    const pair=()=>{
      const [a,b]=[...pointers.values()];
      return b ? {x:(a.x+b.x)/2,y:(a.y+b.y)/2,d:Math.hypot(a.x-b.x,a.y-b.y)} : null;
    };
    window.addEventListener('pointermove',e=>{
      const previous=pointers.get(e.pointerId);
      if(!previous || !gesture) return;
      const before=pair(), dx=e.clientX-previous.x, dy=e.clientY-previous.y;
      pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
      if(!gesture.moved && Math.hypot(e.clientX-gesture.startX,e.clientY-gesture.startY)<5) return;
      gesture.moved=true;
      gesture.viewport.classList.add('is-panning');
      try { gesture.viewport.setPointerCapture(e.pointerId); } catch(_e){}
      if(before){
        const after=pair(), r=gesture.viewport.getBoundingClientRect();
        if(before.d>0 && after.d>0) zoomAt(camera.scale*after.d/before.d,before.x-r.left,before.y-r.top);
        camera.x+=after.x-before.x; camera.y+=after.y-before.y;
      } else { camera.x+=dx; camera.y+=dy; camera.autoFit=false; }
      applyCamera();
    });
    const endGesture=e=>{
      if(!pointers.has(e.pointerId)) return;
      pointers.delete(e.pointerId);
      if(pointers.size) return;
      if(gesture?.moved){
        suppressClick=true;
        setTimeout(()=>{suppressClick=false;},120);
      }
      gesture?.viewport.classList.remove('is-panning');
      gesture=null;
    };
    window.addEventListener('pointerup',endGesture);
    window.addEventListener('pointercancel',endGesture);
    root.addEventListener('keydown',e=>{
      const tab=e.target.closest('[data-wan-index]');
      if(tab && ['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){
        const tabs=[...tab.parentElement.querySelectorAll('[data-wan-index]')], i=tabs.indexOf(tab);
        const next=e.key==='Home'?0:e.key==='End'?tabs.length-1:(i+(e.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;
        selectWan(tabs[next]);
        e.preventDefault();
        return;
      }
      if(!e.target.matches('.or-canvas')) return;
      const w=e.target.clientWidth,h=e.target.clientHeight;
      if(e.key==='+' || e.key==='=') zoomAt(camera.scale*1.2,w/2,h/2);
      else if(e.key==='-') zoomAt(camera.scale/1.2,w/2,h/2);
      else if(e.key==='0') fitCanvas();
      else if(['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key)){
        camera.x+=e.key==='ArrowLeft'?40:e.key==='ArrowRight'?-40:0;
        camera.y+=e.key==='ArrowUp'?40:e.key==='ArrowDown'?-40:0;
        camera.autoFit=false; applyCamera();
      } else return;
      e.preventDefault();
    });
    function selectWan(button){
      const panel=button.closest('[data-wan-node]'), n=model.byId.get(panel?.dataset.wanNode);
      if(!n) return;
      const index=Number(button.dataset.wanIndex), link=wanLinks(n)[index];
      if(!link) return;
      wanSelections.set(n.id,wanKey(link,index));
      const parent=panel.parentElement;
      panel.outerHTML=wan(n);
      parent.querySelector('[data-wan-index="'+index+'"]')?.focus({preventScroll:true});
      schedule();
    }
    root.addEventListener('click',e=>{
      if(suppressClick){e.preventDefault();e.stopPropagation();suppressClick=false;return;}
      const b=e.target.closest('button');
      if(!b){const card=e.target.closest('.or-card');if(card && !card.closest('dialog')) drawer(card.dataset.cardId);return;}
      if(b.hasAttribute('data-wan-index')) selectWan(b);
      else if(b.dataset.camera){
        if(b.dataset.camera==='fit') fitCanvas();
        else if(canvasViewport){
          const w=canvasViewport.clientWidth,h=canvasViewport.clientHeight;
          zoomAt(camera.scale*(b.dataset.camera==='in'?1.25:1/1.25),w/2,h/2);
        }
      }
      else if(b.dataset.view){const v=b.dataset.view;state.view=v;window.HardwareDesign?.setView(v);save();update();root.querySelector('[data-view="'+v+'"]')?.focus();}
      else if(b.dataset.fold){
        const id=b.dataset.fold;
        if(state.view==='topology' && canvasViewport){
          const card=b.closest('.or-canvas-node').querySelector('.or-card').getBoundingClientRect(), view=canvasViewport.getBoundingClientRect();
          foldAnchor={id,x:card.left-view.left+card.width/2,y:card.top-view.top+card.height/2};
        }
        folded.has(id)?folded.delete(id):folded.add(id);
        update();root.querySelector('[data-fold="'+CSS.escape(id)+'"]')?.focus({preventScroll:true});
      }
      else if(b.dataset.close!==undefined) root.querySelector('dialog').close();
      else if(b.dataset.open) drawer(b.dataset.open);
    });
    window.addEventListener('resize',()=>{schedule();scheduleCardRows();});
  }
  window.HardwareOrbit={render,bind,isActive:()=>active};
})();

function syncOrbitNavigationLanguage() {
  const english = document.documentElement.lang === 'en';
  const labels = {
    devicesTab: english ? 'Devices' : '设备总览',
    tokensTab: 'Tokens',
    diagnosticsTab: english ? 'Component diagnostics' : '组件诊断'
  };
  for (const [id, label] of Object.entries(labels)) {
    const button = document.getElementById(id);
    if (button) button.textContent = label;
  }
  const background = document.querySelector('#backgroundButton span');
  if (background) background.textContent = english ? 'Background' : '背景';
}
