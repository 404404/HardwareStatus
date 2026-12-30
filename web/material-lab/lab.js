import {SURFACE_FNS, calculateRefractionProfile, generateDisplacementMap, generateSpecularMap} from './vendor/archisvaze-svg.js';
import {vertex, fragment} from '../vendor/archisvaze/shaders.js';
import {createLiquidGlass, supportsRefraction} from './vendor/nordify-glass.js';

const $ = s => document.querySelector(s);
const NS = 'http://www.w3.org/2000/svg';
const svgBackdrop = typeof window.chrome === 'object' && CSS.supports('backdrop-filter','url(#test)');
const defaults = {blur:4, refraction:1, thickness:12, edge:0.65, transparency:0.92, dispersion:0, shadow:0.35};
const specs = [
  ['blur','高斯模糊',0,12,1,' px'], ['refraction','折射强度',0,2,0.05,'×'],
  ['thickness','玻璃厚度',2,24,1,' px'], ['edge','边缘反光',0,1,0.05,''],
  ['transparency','背景透明度',0.2,1,0.01,''], ['dispersion','色散',0,1,0.05,''],
  ['shadow','阴影',0,1,0.05,'']
];
let params = {...defaults}, cards = [], panels = [], image = null, localUrl = '', timer, serial = 0;
const nord = [], svgCache = new Map(), baseScale = new WeakMap();
let nordKey = '';
const stages = [
  ['classic','Classic','传统卡片 · 无光学渲染'],
  ['a1','A1 · archisvaze SVG','原项目位移贴图与反光，CSS 背景采样'],
  ['a2','A2 · archisvaze WebGL','原项目着色器，共享一个 WebGL 上下文'],
  ['b','B · nordify CSS/SVG','原项目 CSS 层与 SVG 位移滤镜']
];
function svg(tag, attrs = {}) {
  const n = document.createElementNS(NS,tag);
  for (const [k,v] of Object.entries(attrs)) n.setAttribute(k,String(v));
  return n;
}
function append(parent, tag, attrs) {const n=svg(tag,attrs); parent.append(n); return n;}
function controlValues() {
  for (const [key,,,,,unit] of specs) {
    const input = $(`#param-${key}`), out = $(`#value-${key}`);
    if (input) {input.value=params[key]; out.textContent=Number(params[key].toFixed(2))+unit;}
  }
  document.querySelectorAll('[data-blur]').forEach(b => b.setAttribute('aria-pressed',String(+b.dataset.blur===params.blur)));
}
for (const [key,label,min,max,step,unit] of specs) {
  const wrap=document.createElement('label'); wrap.className='lab-slider';
  wrap.innerHTML=`<span>${label}</span><output id="value-${key}"></output><input id="param-${key}" type="range" min="${min}" max="${max}" step="${step}" aria-label="${label}">`;
  $('#sliders').append(wrap);
  wrap.querySelector('input').addEventListener('input', e => {params[key]=+e.target.value; controlValues(); schedule();});
}
function makePanels() {
  for (const [key,title,description] of stages) {
    const panel=document.createElement('section'); panel.className='lab-panel'; panel.dataset.renderer=key;
    panel.innerHTML=`<h2>${title}</h2><p>${description}</p><div class="lab-stage-wrap"><div class="lab-stage"></div></div><p class="lab-status" role="status"></p>`;
    $('#panels').append(panel);
    const stage=panel.querySelector('.lab-stage'); stage.classList.add('orbit-dashboard');
    if (key==='a2') {const c=document.createElement('canvas'); c.className='lab-gl-canvas'; stage.append(c);}
    const shells=cards.map((card,i) => {
      const shell=document.createElement('div'); shell.className='lab-shell '+(i===0?'or-card-layout':'or-card-row');
      Object.assign(shell.style,{left:`${card.x}px`,top:`${card.y}px`,width:`${card.w}px`,height:`${card.h}px`});
      if(key==='classic') shell.dataset.classic='';
      if(key==='a1') {const s=document.createElement('div'); s.className='lab-surface'; shell.append(s);}
      shell.insertAdjacentHTML('beforeend',card.html);
      bindCard(shell);
      stage.append(shell); return shell;
    });
    panels.push({key,panel,stage,shells,status:panel.querySelector('.lab-status')});
  }
}
function bindCard(shell) {
  shell.querySelectorAll('button[data-open]').forEach(b=>{b.tabIndex=-1;b.addEventListener('click',e=>e.preventDefault());});
  shell.querySelectorAll('[data-wan-index]').forEach(b=>b.addEventListener('click',()=>{
    const index=Number(b.dataset.wanIndex);
    for(const panel of panels) {
      const host=panel.shells[0], card=host.querySelector('.or-card'), t=document.createElement('template');
      t.innerHTML=index===1?cards[0].wan2:cards[0].html;
      card.replaceWith(t.content.firstElementChild);bindCard(host);
    }
  }));
}
function archSvg(panel) {
  const defs=$('#lab-defs'); defs.replaceChildren();
  panel.shells.forEach((shell,i) => {
    const {w:fw,h:fh}=cards[i], w=Math.round(fw), h=Math.round(fh), radius=15;
    const bezel=Math.max(1,Math.min(params.thickness, radius-1));
    const cacheKey=[w,h,bezel,params.thickness].join('/');
    let maps=svgCache.get(cacheKey);
    if(!maps) {
      const profile=calculateRefractionProfile(params.thickness,bezel,SURFACE_FNS.convex_squircle,1.5,128);
      const maxDisp=Math.max(...Array.from(profile,Math.abs))||1;
      maps={disp:generateDisplacementMap(w,h,radius,bezel,profile,maxDisp),spec:generateSpecularMap(w,h,radius,bezel*2.5),maxDisp};
      if(svgCache.size>24) svgCache.clear(); svgCache.set(cacheKey,maps);
    }
    const id=`arch-filter-${++serial}`, f=append(defs,'filter',{id,x:'0%',y:'0%',width:'100%',height:'100%','color-interpolation-filters':'sRGB'});
    append(f,'feGaussianBlur',{in:'SourceGraphic',stdDeviation:params.blur,result:'blurred_source'});
    append(f,'feImage',{href:maps.disp,x:0,y:0,width:fw,height:fh,result:'disp_map'});
    const scale=maps.maxDisp*params.refraction;
    if(params.dispersion>0) {
      const channels=['R','G','B'];
      channels.forEach((channel,j) => {
        append(f,'feDisplacementMap',{in:'blurred_source',in2:'disp_map',scale:scale*(1+(j-1)*params.dispersion*0.15),xChannelSelector:'R',yChannelSelector:'G',result:`d${channel}`});
        const values=Array(20).fill(0); values[j*5+j]=1; values[19]=1;
        append(f,'feColorMatrix',{in:`d${channel}`,type:'matrix',values:values.join(' '),result:`c${channel}`});
      });
      append(f,'feComposite',{in:'cR',in2:'cG',operator:'arithmetic',k2:1,k3:1,result:'rg'});
      append(f,'feComposite',{in:'rg',in2:'cB',operator:'arithmetic',k2:1,k3:1,result:'displaced'});
    } else append(f,'feDisplacementMap',{in:'blurred_source',in2:'disp_map',scale,xChannelSelector:'R',yChannelSelector:'G',result:'displaced'});
    append(f,'feColorMatrix',{in:'displaced',type:'saturate',values:1,result:'displaced_sat'});
    append(f,'feImage',{href:maps.spec,x:0,y:0,width:fw,height:fh,result:'spec_layer'});
    append(f,'feComposite',{in:'displaced_sat',in2:'spec_layer',operator:'in',result:'spec_masked'});
    const transfer=append(f,'feComponentTransfer',{in:'spec_layer',result:'spec_faded'});
    append(transfer,'feFuncA',{type:'linear',slope:params.edge});
    append(f,'feBlend',{in:'spec_masked',in2:'displaced',mode:'normal',result:'with_sat'});
    append(f,'feBlend',{in:'spec_faded',in2:'with_sat',mode:'normal'});
    const surface=shell.querySelector('.lab-surface');
    const filter=svgBackdrop?`url(#${id})`:`blur(${params.blur || 4}px)`;
    surface.style.webkitBackdropFilter=filter; surface.style.backdropFilter=filter;
    surface.style.opacity=params.transparency;
    surface.style.boxShadow=`0 ${8*params.shadow}px ${30*params.shadow}px rgba(0,0,0,${params.shadow})`;
  });
  const supported=svgBackdrop || CSS.supports('backdrop-filter','blur(4px)') || CSS.supports('-webkit-backdrop-filter','blur(4px)');
  panel.shells.forEach(s=>{if(supported) delete s.dataset.classic; else s.dataset.classic='';});
  panel.status.textContent=svgBackdrop?'SVG 背景滤镜已配置；以网格像素验收结果为准':supported?'CSS 模糊回退 · 无 SVG 折射':'滤镜不可用 · 回退 Classic';
}
function tuneNord() {
  for(const shell of panels[3].shells) {
    shell.style.setProperty('--lg-shadow-o',String(params.shadow));
    shell.style.setProperty('--lg-spec',String(params.edge));
    shell.style.setProperty('--lg-underlay',String((1-params.transparency)*0.25));
    shell.style.setProperty('--lg-caustic-o',String(params.edge*0.5));
    shell.style.setProperty('--lab-transparency',String(params.transparency));
    shell.querySelectorAll('filter[id^="lg-refract-"] feDisplacementMap, filter[id^="lg-glass-"] feDisplacementMap:first-of-type, filter[id^="lg-stretch-"] feDisplacementMap:first-of-type').forEach(n=>{
      if(!baseScale.has(n)) baseScale.set(n,Number(n.getAttribute('scale'))||0);
      n.setAttribute('scale',String(baseScale.get(n)*params.refraction));
    });
    // Add optional RGB passes to the upstream merged filter; HTML stays sharp.
    shell.querySelectorAll('filter[id^="lg-glass-"], filter[id^="lg-stretch-"]').forEach(f=>{
      f.querySelectorAll('[data-lab-dispersion]').forEach(n=>n.remove());
      const base=f.querySelector('feDisplacementMap');
      if(!base || !params.dispersion) return;
      const scale=Number(base.getAttribute('scale'))||0, nodes=[];
      ['R','G','B'].forEach((channel,j)=>{
        const d=base.cloneNode(true); d.setAttribute('data-lab-dispersion','');
        d.setAttribute('scale',String(scale*(1+(j-1)*params.dispersion*0.15)));d.setAttribute('result',`labD${channel}`);nodes.push(d);
        const v=Array(20).fill(0);v[j*5+j]=1;v[19]=1;
        nodes.push(svg('feColorMatrix',{'data-lab-dispersion':'',in:`labD${channel}`,type:'matrix',values:v.join(' '),result:`labC${channel}`}));
      });
      nodes.push(svg('feComposite',{'data-lab-dispersion':'',in:'labCR',in2:'labCG',operator:'arithmetic',k2:1,k3:1,result:'labRG'}));
      nodes.push(svg('feComposite',{'data-lab-dispersion':'',in:'labRG',in2:'labCB',operator:'arithmetic',k2:1,k3:1,result:'bent'}));
      base.after(...nodes);
    });
  }
}
function nordRender() {
  const key=[params.blur,params.thickness,params.edge].join('/');
  if(key===nordKey) {tuneNord();return;}
  nordKey=key;
  nord.splice(0).forEach(x=>x.destroy());
  for(const shell of panels[3].shells) {
    shell.classList.remove('lg-host');
    nord.push(createLiquidGlass(shell,{radius:15,rim:Math.max(0.5,params.thickness/8),blur:params.blur,saturate:1,reflect:true,reflectStrength:params.edge*4,promote:false}));
  }
  tuneNord();
  setTimeout(tuneNord,1200);
  panels[3].status.textContent=supportsRefraction?'上游 SVG 背景滤镜路径 · 色散作用于合并滤镜':'上游 CSS 模糊回退 · 无折射及色散';
}

let glState = null;
const glDiagnostics={context:false,vertex:false,fragment:false,linked:false,texture:false,draw:false,renderer:'unknown',fallback:null};
function initGL(canvas) {
  const gl=canvas.getContext('webgl',{alpha:true,premultipliedAlpha:false,antialias:false,preserveDrawingBuffer:true});
  glDiagnostics.context=!!gl;
  if(!gl) {glDiagnostics.fallback='context_unavailable';return null;}
  const debug=gl.getExtension('WEBGL_debug_renderer_info');
  if(debug) {const renderer=String(gl.getParameter(debug.UNMASKED_RENDERER_WEBGL));glDiagnostics.renderer=/swiftshader|llvmpipe|software|softpipe/i.test(renderer)?'software':'hardware_or_virtual';}
  const compile=(type,src)=>{const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);return gl.getShaderParameter(s,gl.COMPILE_STATUS)?s:null;};
  const vs=compile(gl.VERTEX_SHADER,vertex);
  const fs=compile(gl.FRAGMENT_SHADER,fragment.replace('uniform float uShadow;','uniform float uShadow;\nuniform float uDispersion;').replace('vec3 color = sampleBgBlurred(refractedUV, uBlur);','vec3 color = sampleBgBlurred(refractedUV, uBlur);\n  if (uDispersion > 0.0) { vec2 ca = offset * uDispersion * 0.15; color.r = sampleBgBlurred(refractedUV + ca, uBlur).r; color.b = sampleBgBlurred(refractedUV - ca, uBlur).b; }'));
  glDiagnostics.vertex=!!vs;glDiagnostics.fragment=!!fs;
  if(!vs||!fs) {glDiagnostics.fallback=!vs?'vertex_compile':'fragment_compile';return null;}
  const program=gl.createProgram();gl.attachShader(program,vs);gl.attachShader(program,fs);gl.linkProgram(program);
  glDiagnostics.linked=!!gl.getProgramParameter(program,gl.LINK_STATUS);
  if(!glDiagnostics.linked) {glDiagnostics.fallback='link';return null;}
  gl.useProgram(program);
  const attrib=(name,data,size)=>{const b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(data),gl.STATIC_DRAW);const loc=gl.getAttribLocation(program,name);gl.enableVertexAttribArray(loc);gl.vertexAttribPointer(loc,size,gl.FLOAT,false,0,0);};
  attrib('position',[-1,-1,0,1,-1,0,-1,1,0,-1,1,0,1,-1,0,1,1,0],3);
  attrib('uv',[0,0,1,0,0,1,0,1,1,0,1,1],2);
  const texture=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,texture);
  for(const p of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D,p,gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
  canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();glState=null;glDiagnostics.fallback='context_lost';canvas.hidden=true;panels[2].shells.forEach(s=>s.dataset.classic='');panels[2].status.textContent='WebGL 上下文丢失 · 回退 Classic';});
  canvas.addEventListener('webglcontextrestored',()=>{glState=initGL(canvas); drawGL();},{once:true});
  return {gl,program,texture,canvas};
}
function drawGL() {
  const panel=panels[2], canvas=panel.stage.querySelector('canvas');
  if(!glState || !image) {canvas.hidden=true;panel.shells.forEach(s=>s.dataset.classic='');panel.status.textContent='WebGL 不可用 · 回退 Classic';return;}
  const {gl,program}=glState, w=535.4375,h=204.453125, dpr=Math.min(devicePixelRatio||1,2);
  canvas.hidden=false; canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);
  canvas.style.opacity=String(params.transparency);
  try {
    gl.useProgram(program);gl.bindTexture(gl.TEXTURE_2D,glState.texture);
    // Three.js flips DOM image textures by default; preserve that convention.
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,true);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);
    glDiagnostics.texture=gl.getError()===gl.NO_ERROR;
    if(!glDiagnostics.texture) throw Error();
    gl.viewport(0,0,canvas.width,canvas.height);gl.disable(gl.SCISSOR_TEST);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
    gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
    const loc=n=>gl.getUniformLocation(program,n), one=(n,v)=>gl.uniform1f(loc(n),v), two=(n,a,b)=>gl.uniform2f(loc(n),a,b);
    two('uResolution',w,h);one('uBgAspect',image.naturalWidth/image.naturalHeight);
    one('uRadius',15);one('uBezel',Math.min(params.thickness,14));one('uThickness',params.thickness*params.refraction);
    one('uIOR',1.5);one('uBlur',params.blur);one('uSpecular',params.edge);one('uTint',0);one('uShadow',params.shadow);one('uDispersion',params.dispersion);
    gl.uniform1i(loc('uBgTex'),0); gl.enable(gl.SCISSOR_TEST);
    for(const c of cards) {
      two('uGlassCenter',c.x+c.w/2,c.y+c.h/2);two('uGlassSize',c.w,c.h);
      const x=Math.max(0,Math.floor((c.x-8)*dpr)), y=Math.max(0,Math.floor((h-c.y-c.h-8)*dpr));
      const sw=Math.min(canvas.width-x,Math.ceil((c.w+16)*dpr)), sh=Math.min(canvas.height-y,Math.ceil((c.h+16)*dpr));
      gl.scissor(x,y,sw,sh);gl.drawArrays(gl.TRIANGLES,0,6);
    }
    gl.disable(gl.SCISSOR_TEST);const ok=gl.getError()===gl.NO_ERROR;
    glDiagnostics.draw=ok;glDiagnostics.fallback=ok?null:'draw_error';
    panel.shells.forEach(s=>{if(ok) delete s.dataset.classic; else s.dataset.classic='';});
    if(!ok) canvas.hidden=true;
    panel.status.textContent=ok?'WebGL 着色器编译、链接及绘制成功 · 单一上下文':'WebGL 绘制失败 · 回退 Classic';
  } catch {glDiagnostics.fallback='texture_or_draw';canvas.hidden=true;panel.shells.forEach(s=>s.dataset.classic='');panel.status.textContent='背景纹理不可用 · 回退 Classic';}
}
function render() {if(!cards.length)return; archSvg(panels[1]);nordRender();drawGL();}
let revision=0;
function refreshData(only) {
  revision++;
  // Apply the same synthetic CPU update to every renderer without rebuilding glass.
  for(const panel of panels) if(typeof only!=='string' || panel.key===only) for(const shell of panel.shells) {
    const metric=[...shell.querySelectorAll('.or-metric')].find(n=>n.querySelector('span')?.textContent.trim()==='CPU');
    if(metric) {const value=metric.querySelector('b');if(value) value.textContent=`${(shell.querySelector('.or-gateway')?12:23)+(revision%2)}%`;}
  }
}
function schedule() {clearTimeout(timer);timer=setTimeout(render,180);}
async function setScene(kind, fileUrl) {
  let url=fileUrl;
  if(kind==='shared') {
    try {const r=await fetch('/json/background',{cache:'no-store'});if(!r.ok)throw Error();const b=await r.blob();if(localUrl)URL.revokeObjectURL(localUrl);localUrl=URL.createObjectURL(b);url=localUrl;}
    catch {$('#notice').textContent='共享背景不可用，已保留当前背景。';return;}
  } else if(!url) url=new URL(kind==='grid'?'../assets/optics-grid.svg':'../assets/liquid-glass.webp',import.meta.url).href;
  if(kind==='solid') {
    const c=document.createElement('canvas');c.width=536;c.height=205;const ctx=c.getContext('2d');ctx.fillStyle=document.body.classList.contains('light')?'#dce5f3':'#263446';ctx.fillRect(0,0,c.width,c.height);url=c.toDataURL();
  }
  const next=new Image();
  next.onload=()=>{
    image=next;panels.forEach(p=>p.stage.style.backgroundImage=`url(${JSON.stringify(url)})`);
    try {
      const sample=document.createElement('canvas');sample.width=sample.height=1;const ctx=sample.getContext('2d');ctx.drawImage(next,0,0,1,1);
      const [r,g,b]=ctx.getImageData(0,0,1,1).data, dark=(0.2126*r+0.7152*g+0.0722*b)<128;
      panels[3].shells.forEach(s=>{if(dark)s.setAttribute('data-lg-dark','');else s.removeAttribute('data-lg-dark');});
    } catch { /* Keep the existing neutral material if sampling is unavailable. */ }
    $('#notice').textContent='';drawGL();
  };
  next.onerror=()=>{$('#notice').textContent='图片无法读取，已保留当前背景。';};next.src=url;
}
$('#scene').addEventListener('change',e=>setScene(e.target.value));
$('#upload').addEventListener('change',e=>{const f=e.target.files[0];if(!f)return;if(localUrl)URL.revokeObjectURL(localUrl);localUrl=URL.createObjectURL(f);setScene('custom',localUrl);});
$('#light-theme').addEventListener('change',e=>{document.body.classList.toggle('light',e.target.checked);if($('#scene').value==='solid')setScene('solid');});
document.querySelectorAll('[data-blur]').forEach(b=>b.addEventListener('click',()=>{params.blur=+b.dataset.blur;controlValues();schedule();}));
$('#reset').addEventListener('click',()=>{params={...defaults};controlValues();render();});
$('#refresh-data').addEventListener('click',refreshData);
window.materialLab={setParams(p){params={...params,...p};controlValues();render();},setScene,refresh:refreshData,getStatus:()=>panels.map(p=>p.status.textContent),getDiagnostics:()=>({...glDiagnostics,svgBackdrop})};
try {
  const r=await fetch('material-lab/cards.json');if(!r.ok)throw Error();cards=await r.json();makePanels();
  glState=initGL(panels[2].stage.querySelector('canvas'));controlValues();render();await setScene('light');
} catch {$('#notice').textContent='实验页加载失败，请刷新后重试。';}
