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
      interface:'接口',availability:'按已记录的在线与离线时长计算',expandNode:'展开下层节点',collapseNode:'收起下层节点',
      active:'主用',backup:'备用',up:'连接',down:'断开',online:'在线',offline:'离线',running:'运行中',stopped:'已停止',
      stale:'数据过期',disabled:'未开启',failed:'采集失败',degraded:'部分异常',never_seen:'从未上线',identity_error:'身份异常',unsupported:'不适用',
      clients:'客户端',view:'视图',filters:'筛选',language:'切换语言',close:'关闭',peers:'连接',directPeers:'直连',relay:'中继',
      cameras:'摄像头在线',paired:'已配对',reader:'Reader',ai:'AI',listName:'名称',type:'类型',status:'状态',location:'站点',count:'项',
      canvas:'拓扑画布',zoomIn:'放大',zoomOut:'缩小',fit:'居中适配',canvasHint:'拖动平移 · 滚轮缩放',touchHint:'拖动平移 · 双指缩放'},
    en:{title:'Infrastructure overview',subtitle:'Sites, devices and service status',preview:'Synthetic data · Design preview',sites:'Sites',devices:'Physical machines',services:'Services',attention:'Needs attention',
      topology:'Topology',cards:'Cards',list:'List',search:'Search names, IPs or subnets',allSites:'All sites',allClients:'All client types',allServices:'All services',
      abnormal:'Attention only',collapse:'Collapse site',expand:'Expand site',noResults:'No matching devices or services',clear:'Clear filters',
      gateway:'Gateway',site:'Site',device:'Physical machine',service:'Service',internet:'Internet',direct:'Connected to site or gateway',unassigned:'Unassigned',
      ip:'IP addresses',subnets:'Subnets',memory:'Memory',disk:'Disk',rx:'Download',tx:'Upload',unknown:'Not observed',details:'Details',full:'Open in new tab',
      source:'Collection source',components:'Component status',wan:'WAN links',role:'Role',link:'Link',reach:'Reachability',isp:'ISP',
      interface:'Interface',availability:'Calculated from recorded online and offline duration',expandNode:'Expand child nodes',collapseNode:'Collapse child nodes',
      active:'Primary',backup:'Standby',up:'Up',down:'Down',online:'Online',offline:'Offline',running:'Running',stopped:'Stopped',
      stale:'Stale',disabled:'Disabled',failed:'Collection failed',degraded:'Degraded',never_seen:'Never seen',identity_error:'Identity error',unsupported:'Not applicable',
      clients:'Clients',view:'View',filters:'Filters',language:'Change language',close:'Close',peers:'Peers',directPeers:'Direct',relay:'Relay',
      cameras:'Cameras online',paired:'Paired',reader:'Reader',ai:'AI',listName:'Name',type:'Type',status:'Status',location:'Site',count:'items',
      canvas:'Topology canvas',zoomIn:'Zoom in',zoomOut:'Zoom out',fit:'Fit and center',canvasHint:'Drag to pan · Scroll to zoom',touchHint:'Drag to pan · Pinch to zoom'}
  };
  const key = 'hardwarestatus.orbitPreview';
  let state = {view:'topology',lang:'zh',site:'',client:'',service:'',query:'',attention:false};
  try {
    const saved = JSON.parse(localStorage.getItem(key) || '{}');
    if(['topology','cards'].includes(saved.view)) state.view=saved.view;
    if(saved.lang==='en') state.lang='en';
  } catch(_e){}
  const folded = new Set();
  const wanSelections = new Map();
  let foldAnchor=null;
  let root, data, helpers, model, bound, active=false, observer, frame=0, lastBody='', lastFocus=null;
  let canvasNodes=[], canvasKey='', canvasViewport=null, canvasBounds={width:0,height:0};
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
    const role=w.role==='backup'||w.standby===true?wds.backup:w.role==='active'||w.active===true?wds.active:'';
    const label=(w,i)=>w.name||w.interface||'WAN '+(i+1);
    const tabs=links.length>1 ? '<div class="or-wan-tabs" role="tablist" aria-label="'+esc(wds.wan)+'">'+
      links.map((link,i)=>'<button type="button" role="tab" data-wan-index="'+i+'" aria-selected="'+(i===index)+'" tabindex="'+(i===index?0:-1)+'">'+
        esc(label(link,i))+'</button>').join('')+'</div>' : '';
    const quality=[];
    if(!stale){
      if(Number.isFinite(w.latency_ms)) quality.push(w.latency_ms+' ms');
      if(w.speedtest?.observed===true){
        if(Number.isFinite(w.speedtest.download_mbps)) quality.push('↓ '+w.speedtest.download_mbps+' Mbps');
        if(Number.isFinite(w.speedtest.upload_mbps)) quality.push('↑ '+w.speedtest.upload_mbps+' Mbps');
      }
    }
    const toneClass=stale?'neutral':w.online===false?'bad':w.online===true?'ok':'neutral';
    return '<div class="or-wan-panel" data-wan-node="'+esc(n.id)+'">'+tabs+
      '<div class="or-wan-detail"'+(tabs?' role="tabpanel" aria-label="'+esc(label(w,index))+'"':'')+'>'+
      '<div class="or-isp"><span>'+esc(w.isp||wds.unknown)+'</span><b class="'+toneClass+'" title="'+esc(wds.availability)+'">'+
      (percent===null?'—':percent+'%')+'</b></div>'+
      '<div class="or-wan-field"><span>'+esc(wds.interface)+'</span><span>'+esc(w.interface||label(w,index))+(role?' · '+esc(role):'')+'</span></div>'+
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
      if(arr(n.addresses).length) body+='<div class="or-address">'+arr(n.addresses).map(esc).join(' · ')+'</div>';
      body+=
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
      body+='<div class="or-metrics">'+metric('CPU',r.cpuPercent)+metric(t().memory,r.memoryPercent)+metric(t().disk,r.diskPercent)+'</div>';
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
    const toggle=fold?'<button type="button" class="or-fold" data-fold="'+esc(fold)+'" aria-expanded="'+(!folded.has(fold))+'" aria-label="'+
      esc(folded.has(fold)?t().expandNode:t().collapseNode)+'">'+icon('down')+'</button>':'';
    return '<article class="or-card or-'+esc(n.type)+'" data-collector="'+esc(n.collector||'')+'" data-graph-id="'+esc(n.id)+'" data-parent="'+esc(parentId)+'" data-card-id="'+esc(n.id)+'"'+
      (site?' data-site-alias="'+esc(site.id)+'"':'')+'>'+
      '<div class="or-card-head"><div class="or-card-title">'+
      (n.type==='device'?'':'<small>'+esc(label)+'</small>')+
      '<button type="button" class="or-name" data-open="'+esc(n.id)+'">'+esc(n.display_name)+
      (n.type==='device'?' <span class="or-name-kind">('+esc(t().device)+')</span>':'')+'</button>'+titleExtra+'</div>'+
      (n.type==='device'?toggle+badge(s):(n.type!=='site'?badge(s):'')+toggle)+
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
      if(folded.has(site.id)) continue;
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
      const markup=item.n ? card(item.n,item.parent?.n?.id||'',item.site,item.fold) :
        '<div class="or-card or-canvas-internet">'+icon('internet')+'<strong>'+esc(t().internet)+'</strong></div>';
      return '<div class="or-canvas-node" data-layout-index="'+index+'">'+markup+'</div>';
    }).join('');
    const control=(action,label,graphic)=>'<button type="button" data-camera="'+action+'" aria-label="'+esc(label)+'" title="'+esc(label)+'">'+icon(graphic)+'</button>';
    return '<div class="or-canvas" tabindex="0" role="region" aria-label="'+esc(t().canvas)+'">'+
      '<div class="or-canvas-stage"><svg class="or-canvas-lines" aria-hidden="true"></svg>'+cards+'</div>'+
      '<div class="or-canvas-hint" aria-hidden="true"><span>'+esc(t().canvasHint)+'</span><span>'+esc(t().touchHint)+'</span></div>'+
      '<div class="or-canvas-controls">'+control('out',t().zoomOut,'minus')+
      '<span class="or-zoom-value" aria-live="polite">100%</span>'+control('in',t().zoomIn,'plus')+
      control('fit',t().fit,'fit')+'</div></div>';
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
    if(state.view==='topology') return canvasContent(visible);
    const groups=model.sites.map(site=>{
      const entries=model.entries.filter(e=>e.site?.id===site.id && visible.has(e.n.id));
      if(!entries.length) return '';
      const isFolded=folded.has(site.id);
      const heading='<button type="button" class="or-group-heading" data-fold="'+esc(site.id)+'" aria-expanded="'+(!isFolded)+'">'+
        icon('down')+'<strong>'+esc(site.display_name)+'</strong><span>'+entries.length+' '+esc(w.count)+'</span>'+
        '<span class="or-group-subnets">'+arr(site.subnets).map(esc).join(' · ')+'</span></button>';
      const items=entries.filter(e=>matches(e));
      return '<section class="or-site-section" data-site="'+esc(site.id)+'">'+heading+
        (isFolded?'':cardGroup(site,items))+'</section>';
    }).join('');
    return groups;
  }
  let viewportSize={width:0,height:0};
  function applyCamera(){
    if(!canvasViewport) return;
    canvasViewport.querySelector('.or-canvas-stage').style.transform=
      'translate('+camera.x+'px,'+camera.y+'px) scale('+camera.scale+')';
    canvasViewport.querySelector('.or-zoom-value').textContent=Math.round(camera.scale*100)+'%';
  }
  function fitCanvas(){
    if(!canvasViewport || !canvasBounds.width || !canvasBounds.height) return;
    const w=canvasViewport.clientWidth, h=canvasViewport.clientHeight;
    if(!w || !h) return;
    camera.scale=Math.min(1,Math.max(.02,Math.min((w-32)/canvasBounds.width,(h-32)/canvasBounds.height)));
    camera.x=(w-canvasBounds.width*camera.scale)/2;
    camera.y=(h-canvasBounds.height*camera.scale)/2;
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
    const heights=elements.map(e=>e.offsetHeight), spans=[], positions=[];
    function measure(node,depth){
      const childHeight=node.children.map(c=>measure(c,depth+1)).reduce((a,b)=>a+b,0)+
        Math.max(0,node.children.length-1)*nodeGap;
      const height=Math.max(heights[node.index],childHeight);
      spans[node.index]={height,childHeight,depth};
      return height;
    }
    measure(canvasNodes[0],0);
    let maxDepth=0;
    function place(node,top){
      const span=spans[node.index], x=canvasPadding+span.depth*(nodeWidth+levelGap);
      const y=top+(span.height-heights[node.index])/2;
      positions[node.index]={x,y,mid:y+heights[node.index]/2};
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
    canvasBounds={width:canvasPadding*2+nodeWidth+maxDepth*(nodeWidth+levelGap),
      height:canvasPadding*2+spans[0].height};
    stage.style.width=canvasBounds.width+'px';
    stage.style.height=canvasBounds.height+'px';
    svg.setAttribute('viewBox','0 0 '+canvasBounds.width+' '+canvasBounds.height);
    svg.innerHTML=canvasNodes.filter(n=>n.parent).map(n=>{
      const a=positions[n.parent.index], b=positions[n.index];
      if(!a || !b) return '';
      const start=a.x+nodeWidth, mid=(start+b.x)/2;
      return '<path d="M '+start+' '+a.mid+' C '+mid+' '+a.mid+' '+mid+' '+b.mid+' '+b.x+' '+b.mid+'"/>';
    }).join('');
    const size={width:viewport.clientWidth,height:viewport.clientHeight};
    if(foldAnchor){
      const item=canvasNodes.find(n=>n.fold===foldAnchor.id);
      if(item && positions[item.index]){
        const p=positions[item.index];
        camera.x=foldAnchor.x-(p.x+nodeWidth/2)*camera.scale;
        camera.y=foldAnchor.y-p.mid*camera.scale;
        camera.autoFit=false;
      }
      foldAnchor=null;
    }
    if(camera.autoFit) fitCanvas();
    else {
      camera.x+=(size.width-viewportSize.width)/2;
      camera.y+=(size.height-viewportSize.height)/2;
      applyCamera();
    }
    viewportSize=size;
  }
  function schedule(){ if(!frame) frame=requestAnimationFrame(draw); }
  function update(){
    if(!root || !data || !model) return;
    chrome();
    const html=content(), area=root.querySelector('.or-content');
    if(state.view!=='topology' || !area.querySelector('.or-canvas') && !html.includes('or-canvas-stage')){
      canvasViewport=null; canvasKey=''; camera.autoFit=true; viewportSize={width:0,height:0};
    }
    area.dataset.view=state.view;
    if(html!==lastBody){
      area.innerHTML=html; lastBody=html;
      if(observer) observer.disconnect();
      if(typeof ResizeObserver!=='undefined'){
        observer=new ResizeObserver(schedule);
        for(const element of area.querySelectorAll('.or-canvas, .or-canvas-node')) observer.observe(element);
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
    root.addEventListener('input',e=>{
      if(e.target.matches('[data-query]')){state.query=e.target.value;update();}
    });
    root.addEventListener('change',e=>{
      const f=e.target.dataset.filter;
      if(f){state[f]=e.target.value;update();}
      if(e.target.matches('[data-attention]')){state.attention=e.target.checked;update();}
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
      else if(b.dataset.view){const v=b.dataset.view;state.view=v;save();update();root.querySelector('[data-view="'+v+'"]')?.focus();}
      else if(b.hasAttribute('data-filters-toggle')){
        const expanded=b.getAttribute('aria-expanded')!=='true';
        b.setAttribute('aria-expanded',String(expanded));
        root.querySelector('.or-filters').classList.toggle('is-open',expanded);
      }
      else if(b.hasAttribute('data-language')){state.lang=state.lang==='zh'?'en':'zh';save();model=buildModel();update();}
      else if(b.dataset.fold){
        const id=b.dataset.fold;
        if(state.view==='topology' && canvasViewport){
          const card=b.closest('.or-card').getBoundingClientRect(), view=canvasViewport.getBoundingClientRect();
          foldAnchor={id,x:card.left-view.left+card.width/2,y:card.top-view.top+card.height/2};
        }
        folded.has(id)?folded.delete(id):folded.add(id);
        update();root.querySelector('[data-fold="'+CSS.escape(id)+'"]')?.focus({preventScroll:true});
      }
      else if(b.hasAttribute('data-clear')){Object.assign(state,{site:'',client:'',service:'',query:'',attention:false});update();}
      else if(b.dataset.close!==undefined) root.querySelector('dialog').close();
      else if(b.dataset.open) drawer(b.dataset.open);
    });
    window.addEventListener('resize',schedule);
  }
  window.HardwareOrbit={render,bind,isActive:()=>active};
})();
