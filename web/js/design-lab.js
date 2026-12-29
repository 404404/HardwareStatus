/* Preview only. All designs use the existing dashboard projection and controls. */
(function(){
  'use strict';
  const designs=['classic','homelab','glass','fusion','liquid-glass','neutral-glass','refractive-glass','optical-glass','web-liquid-glass'];
  const labels={classic:'A · Classic',homelab:'B · HomeLab',glass:'C · Glass',fusion:'D · Fusion','liquid-glass':'E · Liquid Glass',
    'neutral-glass':'F · Neutral Glass','refractive-glass':'G · Refractive Glass','optical-glass':'H · Optical Glass','web-liquid-glass':'Liquid Glass · Web'};
  const scenarios=['normal','offline','hot','memory','disk-na','long-name','multi-ip','dual-wan','same-service','wallpaper-dark','wallpaper-light','wallpaper-complex'];
  const storage='hardwarestatus.designLab.v1';
  const params=new URLSearchParams(location.search);
  let saved={};
  try { saved=JSON.parse(localStorage.getItem(storage)||'{}'); } catch(_e){}
  const choose=(value,allowed,fallback)=>allowed.includes(value)?value:fallback;
  let productMode='auto';
  try{productMode=choose(localStorage.getItem('hardwarestatus.materialMode'),['auto','classic','liquid'], 'auto');}catch(_e){}
  productMode=choose(params.get('mode'),['auto','classic','liquid'],productMode);
  let design=choose(params.get('design'),designs,productMode==='classic'?'classic':'web-liquid-glass');
  let view=choose(params.get('view'),['cards','topology'],null);
  let motion=typeof saved.motion==='boolean'?saved.motion: false;
  let shared=typeof saved.shared==='boolean'?saved.shared:true;
  let scenario=choose(params.get('scenario'),scenarios,'normal');
  const presets=['subtle','balanced','crystal'], scenes=['original','lightfield','optics-grid'];
  let preset=choose(params.get('material'),presets,choose(saved.preset,presets,'balanced'));
  let scene=choose(params.get('scene'),scenes,choose(saved.scene,scenes,'original'));
  const html=document.documentElement;
  function paint(){
    html.dataset.design=design;
    html.classList.toggle('lab-motion-off',!motion);
    html.classList.toggle('lab-default-background',!shared);
    html.dataset.scenario=scenario;
    html.dataset.lgPreset=preset;
    html.dataset.labScene=scene;
  }
  function save(){
    try{localStorage.setItem(storage,JSON.stringify({design,motion,shared,preset,scene}));}catch(_e){}
  }
  function url(){
    const u=new URL(location.href);u.searchParams.set('design',design);
    if(u.searchParams.has('mode'))u.searchParams.set('mode',productMode);
    if(view)u.searchParams.set('view',view);
    if(scenario!=='normal')u.searchParams.set('scenario',scenario);else u.searchParams.delete('scenario');
    if(design==='liquid-glass')u.searchParams.set('material',preset);else u.searchParams.delete('material');
    if(scene!=='original')u.searchParams.set('scene',scene);else u.searchParams.delete('scene');
    history.replaceState(null,'',u);
  }
  function setView(v){view=v;url();}
  function setDesign(d){if(!designs.includes(d))return;design=d;paint();save();url();sync();}
  window.HardwareDesign={initialView:view,setView,setProductMode(mode){
    if(!['auto','classic','liquid'].includes(mode))return;
    productMode=mode;try{localStorage.setItem('hardwarestatus.materialMode',mode);}catch(_e){}
    setDesign(mode==='classic'?'classic':'web-liquid-glass');
    window.dispatchEvent(new CustomEvent('hardware-material-mode',{detail:mode}));
  },getProductMode:()=>productMode};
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
    dialog.querySelector('.lab-materials').hidden=design!=='liquid-glass';
    dialog.querySelectorAll('[data-preset]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.preset===preset)));
    dialog.querySelector('[data-scene]').value=scene;
    dialog.querySelector('[data-current]').textContent=labels[design];
    dialog.querySelectorAll('[data-zh]').forEach(e=>{e.textContent=en?e.dataset.en:e.dataset.zh;});
  }
  document.addEventListener('DOMContentLoaded',()=>{
    const actions=document.querySelector('.topbar .actions');if(!actions)return;
    openButton=document.createElement('button');openButton.type='button';openButton.className='tool-button lab-entry';openButton.setAttribute('aria-haspopup','dialog');actions.prepend(openButton);
    dialog=document.createElement('dialog');dialog.className='lab-dialog';dialog.setAttribute('aria-labelledby','lab-dialog-title');
    dialog.innerHTML='<div class="lab-dialog-head"><strong id="lab-dialog-title" data-lab-title></strong><button type="button" data-close aria-label="关闭 / Close">×</button></div>'+
      '<div class="lab-designs">'+designs.map(d=>'<button type="button" data-design-choice="'+d+'">'+labels[d]+'</button>').join('')+'</div>'+
      '<p class="lab-current"><span data-zh="当前方案" data-en="Current design"></span> <b data-current></b></p>'+
      '<section class="lab-materials" hidden><strong data-zh="玻璃材质" data-en="Glass material"></strong><div class="lab-material-options">'+presets.map(p=>'<button type="button" data-preset="'+p+'">'+p[0].toUpperCase()+p.slice(1)+'</button>').join('')+'</div></section>'+
      '<label><input type="checkbox" data-motion> <span data-zh="动态连线" data-en="Animated links"></span></label>'+
      '<label><input type="checkbox" data-shared> <span data-zh="使用共享背景" data-en="Use shared background"></span></label>'+
      '<label><span data-zh="对照背景" data-en="Comparison background"></span><select data-scene><option value="original" data-zh="原有背景" data-en="Original"></option><option value="lightfield" data-zh="光影背景" data-en="Light field"></option><option value="optics-grid" data-zh="光学校验网格" data-en="Optical test grid"></option></select></label>'+
      '<label class="lab-scenario-label"><span data-zh="合成测试场景" data-en="Synthetic test scenario"></span><select data-scenario>'+scenarios.map(s=>'<option value="'+s+'">'+s+'</option>').join('')+'</select></label>'+
      '<div class="lab-dialog-actions"><a href="material-lab.html" data-zh="第三方材质实验" data-en="Renderer lab"></a><button type="button" data-copy data-zh="复制方案链接" data-en="Copy link"></button><button type="button" data-reset data-zh="重置本机偏好" data-en="Reset local preferences"></button><button type="button" data-full data-zh="拓扑全屏" data-en="Fullscreen topology"></button></div><p class="lab-message" role="status"></p>';
    document.body.append(dialog);sync();
    openButton.addEventListener('click',()=>{sync();dialog.showModal();});
    dialog.querySelector('[data-close]').onclick=()=>dialog.close();
    dialog.addEventListener('click',e=>{if(e.target===dialog)dialog.close();});
    dialog.querySelectorAll('[data-design-choice]').forEach(b=>b.onclick=()=>setDesign(b.dataset.designChoice));
    dialog.querySelectorAll('[data-preset]').forEach(b=>b.onclick=()=>{preset=b.dataset.preset;paint();save();url();sync();});
    dialog.querySelector('[data-scene]').onchange=e=>{scene=e.target.value;paint();save();url();};
    dialog.querySelector('[data-motion]').onchange=e=>{motion=e.target.checked;paint();save();};
    dialog.querySelector('[data-shared]').onchange=e=>{shared=e.target.checked;paint();save();};
    dialog.querySelector('[data-scenario]').onchange=e=>{scenario=e.target.value;paint();url();document.getElementById('refreshButton')?.click();};
    dialog.querySelector('[data-reset]').onclick=()=>{motion=false;shared=true;scenario='normal';preset='balanced';scene='original';window.HardwareDesign.setProductMode('auto');paint();save();url();document.getElementById('refreshButton')?.click();};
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
    if(e.target.closest('[data-lab-fullscreen]')){e.preventDefault();fullscreen();}
  });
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
