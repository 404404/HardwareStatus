/* Preview only. All designs use the existing dashboard projection and controls. */
(function(){
  'use strict';
  const designs=['classic','homelab','glass','fusion'];
  const labels={classic:'A · Classic',homelab:'B · HomeLab',glass:'C · Glass',fusion:'D · Fusion'};
  const scenarios=['normal','offline','hot','memory','disk-na','long-name','multi-ip','dual-wan','same-service','wallpaper-dark','wallpaper-light','wallpaper-complex'];
  const storage='hardwarestatus.designLab.v1';
  const params=new URLSearchParams(location.search);
  let saved={};
  try { saved=JSON.parse(localStorage.getItem(storage)||'{}'); } catch(_e){}
  const choose=(value,allowed,fallback)=>allowed.includes(value)?value:fallback;
  let design=choose(params.get('design'),designs,choose(saved.design,designs,'fusion'));
  let view=choose(params.get('view'),['cards','topology'],null);
  let motion=typeof saved.motion==='boolean'?saved.motion: false;
  let shared=typeof saved.shared==='boolean'?saved.shared:true;
  let scenario=choose(params.get('scenario'),scenarios,'normal');
  const html=document.documentElement;
  function paint(){
    html.dataset.design=design;
    html.classList.toggle('lab-motion-off',!motion);
    html.classList.toggle('lab-default-background',!shared);
    html.dataset.scenario=scenario;
  }
  function save(){
    try{localStorage.setItem(storage,JSON.stringify({design,motion,shared}));}catch(_e){}
  }
  function url(){
    const u=new URL(location.href);u.searchParams.set('design',design);
    if(view)u.searchParams.set('view',view);
    if(scenario!=='normal')u.searchParams.set('scenario',scenario);else u.searchParams.delete('scenario');
    history.replaceState(null,'',u);
  }
  function setView(v){view=v;url();}
  function setDesign(d){if(!designs.includes(d))return;design=d;paint();save();url();sync();window.dispatchEvent(new Event('resize'));}
  const glyphs={
    gatewayRack:'<rect x="3" y="11" width="34" height="17" rx="2.5"/><path d="M6 15h28M6 24h8m3 0h3m3 0h3m3 0h4"/><circle cx="8" cy="19" r="1"/>',
    gatewayDesk:'<path d="m6 13 4-5h20l4 5v16H6z"/><path d="M6 15h28M11 23h4m3 0h4m3 0h4"/><circle cx="10" cy="19" r="1"/>',
    gatewayRound:'<ellipse cx="20" cy="9" rx="9" ry="4"/><path d="M11 9v20c0 5 18 5 18 0V9M11 28c0 5 18 5 18 0"/><path d="M18 13h4"/>',
    nas:'<rect x="2.5" y="10" width="35" height="21" rx="2.5"/><path d="M7 13h5v15H7zm7 0h5v15h-5zm7 0h5v15h-5zm7 0h5v15h-5zM35 15v11"/>',
    mini:'<path d="m5 15 5-5h20l5 5v13l-5 3H10l-5-3z"/><path d="M5 16h30m-25 9h5m3 0h4m5-1h4"/>',
    miniPorts:'<path d="m5 15 5-5h20l5 5v13l-5 3H10l-5-3z"/><path d="M5 16h30m-24 5h7v5h-7zm11 0h7v5h-7z"/>',
    machine:'<rect x="7" y="8" width="26" height="22" rx="3"/><path d="M11 15h18m-18 6h12m-12 5h5"/>',
    easytier:'<circle cx="8" cy="20" r="4"/><circle cx="29" cy="9" r="4"/><circle cx="29" cy="31" r="4"/><path d="m12 18 13-7m-13 11 13 7m4-16v14"/>',
    lucky:'<rect x="5" y="8" width="30" height="24" rx="4"/><path d="M5 14h30m-24 7h8m-4-4 4 4-4 4m7 1h6"/>',
    keystone:'<rect x="5" y="10" width="23" height="20" rx="4"/><circle cx="16.5" cy="20" r="5"/><path d="m28 16 7-4v16l-7-4z"/>',
    service:'<path d="m20 5 14 8v14l-14 8-14-8V13zM6 13l14 8 14-8m-14 8v14"/>'
  };
  const statPaths={
    site:'<path d="M3 20h18M5 20V8l7-4 7 4v12M9 11h2m3 0h2m-7 4h2m3 0h2"/>',
    device:'<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/>',
    service:'<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9"/>',
    alert:'<path d="m12 3 9 17H3zM12 9v4m0 3v1"/>'
  };
  function glyph(n){
    const name=String(n.display_name||'').toLowerCase();
    let k=n.type==='service'?(glyphs[n.collector]?n.collector:'service'):
      n.type==='gateway'?(name.includes('udm se')?'gatewayRack':name.includes('ucg')?'gatewayDesk':name==='udm'?'gatewayRound':'gatewayDesk'):
      n.type==='device'?(name.includes('rs820')?'nas':name.includes('gk50')?'miniPorts':name.includes('mqi12')?'mini':'machine'):'machine';
    return '<span class="lab-glyph" aria-hidden="true"><svg viewBox="0 0 40 40" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'+glyphs[k]+'</svg></span>';
  }
  function statGlyph(k){return '<span class="lab-stat-glyph" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'+(statPaths[k]||'')+'</svg></span>';}
  window.HardwareDesign={initialView:view,isClassic:()=>design==='classic',glyph,statGlyph,setView};
  paint();
  html.classList.toggle('lab-low-power',(navigator.deviceMemory>0 && navigator.deviceMemory<=2) || (navigator.hardwareConcurrency>0 && navigator.hardwareConcurrency<=2));
  document.addEventListener('visibilitychange',()=>html.classList.toggle('lab-paused',document.hidden));

  // Scenario changes are applied to the preview response in the browser only.
  const originalFetch=window.fetch.bind(window);
  function scenarioData(d){
    if(scenario==='normal')return d;
    const servers=Array.isArray(d.servers)?d.servers:[];
    const nodes=d.topology?.nodes||[];
    const machine=nodes.find(n=>n.type==='device');
    const host=servers.find(s=>s.device_id===machine?.id);
    if(scenario==='offline' && host){host.stale=true;host.status='offline';}
    if(scenario==='hot' && host){if(host.hardware)host.hardware.cpu_temperature_c=95;host.cpu_temperature_c=95;}
    if(scenario==='memory' && host){if(host.memory && typeof host.memory==='object')host.memory.used_percent=96;host.memory_percent=96;}
    if(scenario==='disk-na' && host){host.disk=null;host.storage=null;}
    if(scenario==='long-name' && machine){machine.display_name='RS820+ · '+('Long physical machine name · '.repeat(3));if(host)host.name=machine.display_name;}
    if(scenario==='multi-ip' && machine)machine.addresses=['192.168.88.11','192.168.88.12','192.168.22.11','192.168.110.11'];
    if(scenario==='same-service'){
      const service=nodes.find(n=>n.type==='service' && n.collector==='lucky');
      const other=nodes.filter(n=>n.type==='device')[1];
      if(service&&other){const copy=JSON.parse(JSON.stringify(service));copy.id+='-scenario';copy.parent=other.id;nodes.push(copy);}
    }
    return d;
  }
  window.fetch=async function(input,options){
    const u=new URL(typeof input==='string'?input:input.url,location.href);
    const response=await originalFetch(input,options);
    if(scenario==='normal'||!response.ok||!(/^\/json\/(?:global(?:\/[^/]+)?|stats)(?:\.json)?$/.test(u.pathname)))return response;
    try{
      const d=scenarioData(await response.clone().json());
      return new Response(JSON.stringify(/^\/json\/global\/modules(?:\.json)?$/.test(u.pathname) ? {modules:[{id:'tokens',label:'Tokens'}]} : d),{status:response.status,headers:{'Content-Type':'application/json'}});
    }catch(_e){return response;}
  };
  function english(){return document.getElementById('orbitLanguageButton')?.textContent==='中文';}
  let dialog,openButton;
  function sync(){
    if(!dialog)return;
    const en=english();
    openButton.textContent=en?'Design lab':'设计实验';
    openButton.setAttribute('aria-label',en?'Design lab':'设计实验');
    dialog.querySelector('[data-lab-title]').textContent=en?'Design lab':'设计实验';
    dialog.querySelectorAll('[data-design-choice]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.designChoice===design)));
    dialog.querySelector('[data-motion]').checked=motion;
    dialog.querySelector('[data-shared]').checked=shared;
    dialog.querySelector('[data-scenario]').value=scenario;
    dialog.querySelector('[data-current]').textContent=labels[design];
    dialog.querySelectorAll('[data-zh]').forEach(e=>{e.textContent=en?e.dataset.en:e.dataset.zh;});
  }
  function clearPath(){
    document.querySelectorAll('.lab-related,.lab-path-focus,.lab-path-dim,.lab-node-dim').forEach(e=>e.classList.remove('lab-related','lab-path-focus','lab-path-dim','lab-node-dim'));
  }
  function highlight(node){
    if(design==='classic'||!node)return;
    const stage=node.closest('.or-canvas-stage');if(!stage)return;
    clearPath();
    const edges=[...stage.querySelectorAll('path:not(.lab-flow)[data-from]')];
    const selected=Number(node.dataset.layoutIndex), related=new Set([selected]);
    let current=selected;
    for(let i=0;i<edges.length;i++){const e=edges.find(e=>Number(e.dataset.to)===current);if(!e)break;current=Number(e.dataset.from);if(related.has(current))break;related.add(current);}
    const descendants=new Set([selected]);
    for(let i=0;i<edges.length;i++)for(const e of edges)if(descendants.has(Number(e.dataset.from)))descendants.add(Number(e.dataset.to));
    descendants.forEach(i=>related.add(i));
    stage.querySelectorAll('.or-canvas-node').forEach(n=>n.classList.add(related.has(Number(n.dataset.layoutIndex))?'lab-related':'lab-node-dim'));
    stage.querySelectorAll('path[data-from]').forEach(e=>e.classList.add(related.has(Number(e.dataset.from))&&related.has(Number(e.dataset.to))?'lab-path-focus':'lab-path-dim'));
  }
  document.addEventListener('DOMContentLoaded',()=>{
    const actions=document.querySelector('.topbar .actions');if(!actions)return;
    openButton=document.createElement('button');openButton.type='button';openButton.className='tool-button lab-entry';openButton.setAttribute('aria-haspopup','dialog');actions.prepend(openButton);
    dialog=document.createElement('dialog');dialog.className='lab-dialog';dialog.setAttribute('aria-labelledby','lab-dialog-title');
    dialog.innerHTML='<div class="lab-dialog-head"><strong id="lab-dialog-title" data-lab-title></strong><button type="button" data-close aria-label="关闭 / Close">×</button></div>'+
      '<div class="lab-designs">'+designs.map(d=>'<button type="button" data-design-choice="'+d+'">'+labels[d]+'</button>').join('')+'</div>'+
      '<p class="lab-current"><span data-zh="当前方案" data-en="Current design"></span> <b data-current></b></p>'+
      '<label><input type="checkbox" data-motion> <span data-zh="动态连线" data-en="Animated links"></span></label>'+
      '<label><input type="checkbox" data-shared> <span data-zh="使用共享背景" data-en="Use shared background"></span></label>'+
      '<label class="lab-scenario-label"><span data-zh="合成测试场景" data-en="Synthetic test scenario"></span><select data-scenario>'+scenarios.map(s=>'<option value="'+s+'">'+s+'</option>').join('')+'</select></label>'+
      '<div class="lab-dialog-actions"><button type="button" data-copy data-zh="复制方案链接" data-en="Copy link"></button><button type="button" data-reset data-zh="重置本机偏好" data-en="Reset local preferences"></button><button type="button" data-full data-zh="拓扑全屏" data-en="Fullscreen topology"></button></div><p class="lab-message" role="status"></p>';
    document.body.append(dialog);sync();
    openButton.addEventListener('click',()=>{sync();dialog.showModal();});
    dialog.querySelector('[data-close]').onclick=()=>dialog.close();
    dialog.addEventListener('click',e=>{if(e.target===dialog)dialog.close();});
    dialog.querySelectorAll('[data-design-choice]').forEach(b=>b.onclick=()=>setDesign(b.dataset.designChoice));
    dialog.querySelector('[data-motion]').onchange=e=>{motion=e.target.checked;paint();save();};
    dialog.querySelector('[data-shared]').onchange=e=>{shared=e.target.checked;paint();save();};
    dialog.querySelector('[data-scenario]').onchange=e=>{scenario=e.target.value;paint();url();document.getElementById('refreshButton')?.click();};
    dialog.querySelector('[data-reset]').onclick=()=>{motion = false;shared=true;scenario='normal';setDesign('fusion');paint();save();url();document.getElementById('refreshButton')?.click();};
    dialog.querySelector('[data-copy]').onclick=async()=>{
      url();let ok=false;
      try{await navigator.clipboard.writeText(location.href);ok=true;}catch(_e){
        const field=document.createElement('textarea');field.value=location.href;dialog.append(field);field.select();
        try{ok=document.execCommand('copy');}catch(_ignored){}field.remove();
      }
      dialog.querySelector('.lab-message').textContent=ok?(english()?'Link copied':'链接已复制'):(english()?'Copy the address bar link':'请复制地址栏链接');
    };
    dialog.querySelector('[data-full]').onclick=()=>{dialog.close();document.querySelector('[data-view="topology"]')?.click();setTimeout(fullscreen,150);};
    document.getElementById('orbitLanguageButton')?.addEventListener('click',()=>setTimeout(sync,0));
  });
  function fullscreen(){
    const c=document.querySelector('.or-canvas');if(!c)return;
    if(document.fullscreenElement)document.exitFullscreen?.().catch(()=>{});
    else hardwareLabEnterFullscreen(c).catch(()=>{});
  }
  document.addEventListener('click',e=>{
    if(e.target.closest('[data-lab-fullscreen]')){e.preventDefault();fullscreen();return;}
    if(e.target.closest('.or-canvas')&&!e.target.closest('.or-canvas-node'))clearPath();
  });
  document.addEventListener('pointerover',e=>{const n=e.target.closest('.or-canvas-node');if(n && e.pointerType!=='touch')highlight(n);});
  document.addEventListener('pointerout',e=>{const n=e.target.closest('.or-canvas-node');if(n&&!n.contains(e.relatedTarget))clearPath();});
  document.addEventListener('focusin',e=>{const n=e.target.closest('.or-canvas-node');if(n)highlight(n);});
  document.addEventListener('focusout',e=>{if(e.target.closest('.or-canvas-node'))clearPath();});
  document.addEventListener('pointerdown',e=>{if(e.pointerType==='touch')highlight(e.target.closest('.or-canvas-node'));});
})();

// Keep the canvas usable when native fullscreen is unavailable or denied.
function hardwareLabEnterFullscreen(canvas) {
  const fallback = () => { canvas.classList.add('lab-pseudo-fullscreen'); };
  if (!canvas.requestFullscreen) { fallback(); return Promise.resolve(); }
  return canvas.requestFullscreen().catch(fallback);
}
document.addEventListener('click', event => {
  const button = event.target.closest('[data-lab-fullscreen]');
  const canvas = button?.closest('.lab-pseudo-fullscreen');
  if (canvas) { event.preventDefault(); event.stopImmediatePropagation(); canvas.classList.remove('lab-pseudo-fullscreen'); }
}, true);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') document.querySelector('.lab-pseudo-fullscreen')?.classList.remove('lab-pseudo-fullscreen');
});
